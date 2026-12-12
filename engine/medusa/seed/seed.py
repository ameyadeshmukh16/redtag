"""S2: seed a scenario (region, catalogue, promotions) into Medusa via the admin API.

Idempotent: region/product/key are reused by name/handle; RedTag promotions (code prefix RT-)
are deleted and recreated so each run starts from the declared config.

Usage: python engine/medusa/seed/seed.py [scenario.json]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from medusa_http import ROOT, Admin, dump, update_env  # noqa: E402


def ensure_sales_channel(a: Admin) -> dict:
    chans = a.get("/admin/sales-channels", limit=50)["sales_channels"]
    for c in chans:
        if c["name"] == "Default Sales Channel":
            return c
    if chans:
        return chans[0]
    return a.post("/admin/sales-channels", {"name": "Default Sales Channel"})["sales_channel"]


def ensure_publishable_key(a: Admin, sc_id: str) -> str:
    keys = a.get("/admin/api-keys", type="publishable", limit=50)["api_keys"]
    key = next((k for k in keys if k["title"] == "RedTag" and not k.get("revoked_at")), None)
    if not key:
        key = a.post("/admin/api-keys", {"title": "RedTag", "type": "publishable"})["api_key"]
    a.post(f"/admin/api-keys/{key['id']}/sales-channels", {"add": [sc_id]})
    update_env("MEDUSA_PUBLISHABLE_KEY", key["token"])
    return key["token"]


def ensure_region(a: Admin, spec: dict) -> dict:
    regions = a.get("/admin/regions", limit=50)["regions"]
    for r in regions:
        if r["name"] == spec["name"]:
            return r
    return a.post(
        "/admin/regions",
        {
            "name": spec["name"],
            "currency_code": spec["currency_code"],
            "countries": spec["countries"],
            "payment_providers": ["pp_system_default"],
            "automatic_taxes": False,
        },
    )["region"]


def ensure_product(a: Admin, item: dict, sc_id: str, currency: str, shipping_profile_id: str | None) -> dict:
    found = a.get("/admin/products", handle=item["handle"], fields="*variants,*variants.prices")["products"]
    if found:
        return found[0]
    body = {
        "title": item["title"],
        "handle": item["handle"],
        "status": "published",
        "options": [{"title": "Size", "values": ["Default"]}],
        "variants": [
            {
                "title": "Default",
                "sku": item["sku"],
                "options": {"Size": "Default"},
                "manage_inventory": False,
                "prices": [{"amount": item["price"], "currency_code": currency}],
            }
        ],
        "sales_channels": [{"id": sc_id}],
        "metadata": {"redtag_cost": item["cost"], "synthetic": True},
    }
    if shipping_profile_id:
        body["shipping_profile_id"] = shipping_profile_id
    return a.post("/admin/products", body, fields="*variants,*variants.prices")["product"]


def default_shipping_profile(a: Admin) -> str | None:
    profs = a.get("/admin/shipping-profiles", limit=50).get("shipping_profiles", [])
    for p in profs:
        if p.get("type") == "default":
            return p["id"]
    return profs[0]["id"] if profs else None


def ensure_fulfillment(a: Admin, sc_id: str, shipping_profile_id: str, currency: str, country: str) -> dict:
    """Stock location + shipping fulfillment set + service zone + free flat shipping option for the region.

    Shipping is priced 0 so it never enters contribution (synthetic scenario).
    """
    name = "RedTag Warehouse (synthetic)"
    locs = a.get("/admin/stock-locations", limit=50, fields="id,name,*fulfillment_sets,*fulfillment_sets.service_zones")["stock_locations"]
    loc = next((l for l in locs if l["name"] == name), None)
    if not loc:
        loc = a.post("/admin/stock-locations", {"name": name, "address": {"address_1": "Synthetic", "country_code": country}})["stock_location"]
        a.post(f"/admin/stock-locations/{loc['id']}/sales-channels", {"add": [sc_id]})
        a.post(f"/admin/stock-locations/{loc['id']}/fulfillment-providers", {"add": ["manual_manual"]})
        loc = a.post(
            f"/admin/stock-locations/{loc['id']}/fulfillment-sets",
            {"name": "RedTag shipping", "type": "shipping"},
            fields="id,name,*fulfillment_sets,*fulfillment_sets.service_zones",
        )["stock_location"]
    fset = loc["fulfillment_sets"][0]
    zones = fset.get("service_zones") or []
    if not zones:
        a.post(
            f"/admin/fulfillment-sets/{fset['id']}/service-zones",
            {"name": "RedTag zone", "geo_zones": [{"type": "country", "country_code": country}]},
        )
        zones = a.get(
            f"/admin/stock-locations/{loc['id']}", fields="*fulfillment_sets,*fulfillment_sets.service_zones"
        )["stock_location"]["fulfillment_sets"][0]["service_zones"]
    zone = zones[0]
    opts = a.get("/admin/shipping-options", service_zone_id=zone["id"], limit=50)["shipping_options"]
    opt = next((o for o in opts if o["name"] == "RedTag free shipping"), None)
    if not opt:
        opt = a.post(
            "/admin/shipping-options",
            {
                "name": "RedTag free shipping",
                "price_type": "flat",
                "service_zone_id": zone["id"],
                "shipping_profile_id": shipping_profile_id,
                "provider_id": "manual_manual",
                "type": {"label": "Standard", "description": "Synthetic free shipping", "code": "redtag-standard"},
                "prices": [{"currency_code": currency, "amount": 0}],
                "rules": [
                    {"attribute": "enabled_in_store", "value": "true", "operator": "eq"},
                    {"attribute": "is_return", "value": "false", "operator": "eq"},
                ],
            },
        )["shipping_option"]
    return {"stock_location_id": loc["id"], "service_zone_id": zone["id"], "shipping_option_id": opt["id"]}


def _resolve(obj, products: dict):
    """Replace "{product:<handle>}" placeholders with product ids."""
    if isinstance(obj, dict):
        return {k: _resolve(v, products) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve(v, products) for v in obj]
    if isinstance(obj, str) and obj.startswith("{product:") and obj.endswith("}"):
        return products[obj[len("{product:"):-1]]["id"]
    return obj


def reset_redtag_promotions(a: Admin) -> None:
    promos = a.get("/admin/promotions", limit=200, fields="id,code")["promotions"]
    for p in promos:
        if p["code"].startswith("RT-"):
            a.delete(f"/admin/promotions/{p['id']}")


def create_promotions(a: Admin, specs: list[dict], products: dict) -> dict:
    out = {}
    for spec in specs:
        body = {k: v for k, v in spec.items() if k != "key"}
        body = _resolve(body, products)
        out[spec["key"]] = a.post("/admin/promotions", body)["promotion"]
    return out


def seed(scenario_path: Path) -> dict:
    sc = json.loads(scenario_path.read_text())
    a = Admin()
    channel = ensure_sales_channel(a)
    ensure_publishable_key(a, channel["id"])
    region = ensure_region(a, sc["region"])
    sp = default_shipping_profile(a)
    products = {
        item["handle"]: ensure_product(a, item, channel["id"], sc["region"]["currency_code"], sp)
        for item in sc["catalogue"]
    }
    fulfillment = ensure_fulfillment(a, channel["id"], sp, sc["region"]["currency_code"], sc["region"]["countries"][0])
    reset_redtag_promotions(a)
    promos = create_promotions(a, sc["promotions"], products)
    state = {
        "scenario": sc["scenario"],
        "sales_channel_id": channel["id"],
        "region_id": region["id"],
        "shipping_profile_id": sp,
        **fulfillment,
        "products": {h: {"id": p["id"], "variant_id": p["variants"][0]["id"]} for h, p in products.items()},
        "promotions": {k: {"id": p["id"], "code": p["code"]} for k, p in promos.items()},
    }
    dump(ROOT / "evidence" / f"seed_state_{sc['scenario']}.json", state)
    return state


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "worked_example.json"
    print(json.dumps(seed(path), indent=2))
