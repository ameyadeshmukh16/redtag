"""Medusa v2 adapter (admin + store HTTP API). Verified against Medusa 2.23.2 (see STATUS.md)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel

from redtag.adapter.base import (
    Adjustment,
    CartRun,
    ChangeResult,
    ConfigSnapshot,
    EngineAdapter,
    EngineCall,
    EngineVersion,
    Receipt,
    utcnow,
)
from redtag.model.rules import (
    AddPromotionRule,
    ApplicationMethod,
    CatalogueEntry,
    EngineConfig,
    Promotion,
    RemovePromotionRule,
    Rule,
    SetPromotionStatus,
    UpdateApplicationMethod,
    UpdatePromotionRule,
    parse_product_ref,
    product_ref,
)

PROMO_FIELDS = (
    "*application_method,*application_method.target_rules,*application_method.target_rules.values,"
    "*application_method.buy_rules,*application_method.buy_rules.values,*rules,*rules.values"
)
CART_FIELDS = (
    "*items,*items.adjustments,*promotions,"
    "+subtotal,+item_subtotal,+item_total,+discount_total,+total,+original_total"
)
RULE_SCOPE_PATH = {"rules": "rules", "buy_rules": "buy-rules", "target_rules": "target-rules"}
ROOT = Path(__file__).resolve().parents[2]


class MedusaError(RuntimeError):
    pass


class MedusaAdapter(EngineAdapter):
    name = "medusa"
    adapter_version = "0.1.0"

    def __init__(
        self,
        base_url: str | None = None,
        admin_email: str | None = None,
        admin_password: str | None = None,
        publishable_key: str | None = None,
        currency_code: str = "inr",
        region_name: str | None = None,
        managed_prefix: str = "RT-",
        app_dir: str | Path | None = None,
        timeout: float = 60.0,
        catalogue_scope: list[str] | None = None,
    ):
        # Product handles that belong to the scenario. The exported catalogue (and so the config hash) is limited
        # to them, so other scenarios seeded into the same engine do not change this scenario's hash.
        self.catalogue_scope = set(catalogue_scope) if catalogue_scope else None
        self.base_url = (base_url or os.environ.get("MEDUSA_BACKEND_URL") or "http://localhost:9000").rstrip("/")
        self._email = admin_email or os.environ.get("MEDUSA_ADMIN_EMAIL", "")
        self._password = admin_password or os.environ.get("MEDUSA_ADMIN_PASSWORD", "")
        self._pk = publishable_key or os.environ.get("MEDUSA_PUBLISHABLE_KEY", "")
        self.currency_code = currency_code.lower()
        self.region_name = region_name
        self.managed_prefix = managed_prefix
        self.app_dir = Path(app_dir or os.environ.get("MEDUSA_APP_DIR") or ROOT / "engine" / "medusa" / "app")
        self.timeout = timeout
        self._admin: httpx.Client | None = None
        self._store = httpx.Client(base_url=self.base_url, headers={"x-publishable-api-key": self._pk}, timeout=timeout)
        self._region_id: str | None = None
        self._products: dict[str, dict] | None = None  # handle -> {id, variant_id, sku, price}
        self._version: EngineVersion | None = None

    # ------------------------------------------------------------------ http
    def _admin_client(self) -> httpx.Client:
        if self._admin is None:
            r = httpx.post(
                f"{self.base_url}/auth/user/emailpass",
                json={"email": self._email, "password": self._password},
                timeout=self.timeout,
            )
            if r.status_code >= 400:
                raise MedusaError(f"admin login failed: {r.status_code} {r.text[:300]}")
            self._admin = httpx.Client(
                base_url=self.base_url, headers={"Authorization": f"Bearer {r.json()['token']}"}, timeout=self.timeout
            )
        return self._admin

    def _call(self, client: httpx.Client, method: str, path: str, body: Any = None, params: dict | None = None,
              log: list[EngineCall] | None = None) -> dict:
        started = utcnow()
        r = client.request(method, path, json=body if method != "GET" else None, params=params)
        data = r.json() if r.content else {}
        if log is not None:
            log.append(EngineCall(method=method, path=path, request=body if body is not None else params,
                                  status=r.status_code, response=data, started_at=started, finished_at=utcnow()))
        if r.status_code >= 400:
            raise MedusaError(f"{method} {path} -> {r.status_code}: {json.dumps(data)[:1500]}")
        return data

    def _a(self, method, path, body=None, params=None, log=None):
        return self._call(self._admin_client(), method, path, body, params, log)

    def _s(self, method, path, body=None, params=None, log=None):
        return self._call(self._store, method, path, body, params, log)

    # ------------------------------------------------------------------ lookups
    def region_id(self) -> str:
        if self._region_id is None:
            regions = self._a("GET", "/admin/regions", params={"limit": 100})["regions"]
            match = [r for r in regions if (self.region_name and r["name"] == self.region_name)
                     or (not self.region_name and r["currency_code"].lower() == self.currency_code)]
            if not match:
                raise MedusaError(f"no region for currency {self.currency_code} / name {self.region_name}")
            self._region_id = match[0]["id"]
        return self._region_id

    def products(self, refresh: bool = False) -> dict[str, dict]:
        """Products priced in the adapter currency, by handle."""
        if self._products is None or refresh:
            out: dict[str, dict] = {}
            offset = 0
            while True:
                page = self._a("GET", "/admin/products", params={
                    "limit": 100, "offset": offset, "fields": "id,handle,title,*variants,*variants.prices"})
                for p in page["products"]:
                    for v in p.get("variants") or []:
                        price = next((x["amount"] for x in v.get("prices") or []
                                      if x["currency_code"].lower() == self.currency_code), None)
                        if price is not None:
                            out[p["handle"]] = {"id": p["id"], "variant_id": v["id"], "sku": v.get("sku"), "price": price}
                            break
                offset += len(page["products"])
                if offset >= page.get("count", 0) or not page["products"]:
                    break
            self._products = out
        return self._products

    def _id_to_handle(self) -> dict[str, str]:
        return {v["id"]: h for h, v in self.products().items()}

    # ------------------------------------------------------------------ interface
    def get_version(self) -> EngineVersion:
        if self._version is None:
            env_v = os.environ.get("MEDUSA_VERSION")
            pkg = self.app_dir / "node_modules" / "@medusajs" / "medusa" / "package.json"
            if pkg.exists():
                self._version = EngineVersion(engine="medusa", version=json.loads(pkg.read_text())["version"],
                                              source=f"installed @medusajs/medusa package.json ({pkg.relative_to(ROOT) if pkg.is_relative_to(ROOT) else pkg})")
            elif env_v:
                self._version = EngineVersion(engine="medusa", version=env_v,
                                              source=os.environ.get("MEDUSA_VERSION_SOURCE", "MEDUSA_VERSION env"))
            else:
                self._version = EngineVersion(engine="medusa", version="unknown", source="not found")
        return self._version

    def _raw_promotions(self) -> list[dict]:
        return self._a("GET", "/admin/promotions", params={"limit": 500, "fields": PROMO_FIELDS})["promotions"]

    def _normalise_rule(self, raw: dict, id2h: dict[str, str]) -> Rule:
        vals = [v["value"] if isinstance(v, dict) else v for v in raw.get("values") or []]
        if raw["attribute"].endswith("product.id"):
            vals = [product_ref(id2h[v]) if v in id2h else v for v in vals]
        return Rule(attribute=raw["attribute"], operator=raw["operator"], values=vals)

    def _normalise_promotion(self, raw: dict, id2h: dict[str, str]) -> Promotion:
        am = raw["application_method"]
        return Promotion(
            code=raw["code"],
            type=raw["type"],
            is_automatic=bool(raw.get("is_automatic")),
            status=raw.get("status") or "active",
            application_method=ApplicationMethod(
                type=am["type"],
                target_type=am["target_type"],
                value=am["value"],
                allocation=am.get("allocation"),
                currency_code=am.get("currency_code"),
                max_quantity=am.get("max_quantity"),
                buy_rules_min_quantity=am.get("buy_rules_min_quantity"),
                apply_to_quantity=am.get("apply_to_quantity"),
                buy_rules=[self._normalise_rule(r, id2h) for r in am.get("buy_rules") or []],
                target_rules=[self._normalise_rule(r, id2h) for r in am.get("target_rules") or []],
            ),
            rules=[self._normalise_rule(r, id2h) for r in raw.get("rules") or []],
        )

    PROBE_PREFIX = "redtag-probe-"

    def export_config(self) -> EngineConfig:
        id2h = {v["id"]: h for h, v in self.products(refresh=True).items()}
        promos = [self._normalise_promotion(p, id2h) for p in self._raw_promotions()
                  if not p["code"].startswith(self.managed_prefix + "PROBE-")]
        return EngineConfig(
            currency_code=self.currency_code,
            catalogue=[CatalogueEntry(handle=h, sku=v["sku"], price=v["price"]) for h, v in self.products().items()
                       if not h.startswith(self.PROBE_PREFIX)
                       and (self.catalogue_scope is None or h in self.catalogue_scope)],
            promotions=promos,
        )

    def ensure_probe_product(self, handle: str, price: float) -> str:
        """A probe-only product (excluded from export_config / config hash). Returns its handle."""
        if not handle.startswith(self.PROBE_PREFIX):
            handle = self.PROBE_PREFIX + handle
        if handle in self.products(refresh=True):
            return handle
        chans = self._a("GET", "/admin/sales-channels", params={"limit": 50})["sales_channels"]
        sc = next((c for c in chans if c["name"] == "Default Sales Channel"), chans[0])
        profs = self._a("GET", "/admin/shipping-profiles", params={"limit": 50})["shipping_profiles"]
        sp = next((p for p in profs if p.get("type") == "default"), profs[0])
        self._a("POST", "/admin/products", {
            "title": f"RedTag probe {handle}", "handle": handle, "status": "published",
            "options": [{"title": "Size", "values": ["Default"]}],
            "variants": [{"title": "Default", "sku": handle.upper(), "options": {"Size": "Default"},
                          "manage_inventory": False, "prices": [{"amount": price, "currency_code": self.currency_code}]}],
            "sales_channels": [{"id": sc["id"]}], "shipping_profile_id": sp["id"],
            "metadata": {"redtag_probe": True, "synthetic": True},
        })
        self.products(refresh=True)
        return handle

    def add_temp_promotion(self, p: Promotion, limit: int | None = None) -> str:
        """Create a probe promotion (code must start with <prefix>PROBE-). Returns its engine id.
        `limit` is Medusa's promotion usage limit (code promotions only)."""
        if not p.code.startswith(self.managed_prefix + "PROBE-"):
            raise MedusaError("temporary promotions must use the PROBE- code prefix")
        body = self._create_body(p)
        if limit is not None:
            body["limit"] = limit
        return self._a("POST", "/admin/promotions", body)["promotion"]["id"]

    def promotion_usage(self, code: str) -> dict:
        """Medusa's own usage counter for a promotion: {'limit', 'used'}."""
        ps = self._a("GET", "/admin/promotions", params={"code": code, "fields": "id,code,limit,used"})["promotions"]
        p = next((x for x in ps if x["code"] == code), None)
        if p is None:
            raise MedusaError(f"no promotion {code}")
        return {"limit": p.get("limit"), "used": p.get("used")}

    # ---------------------------------------------------------- checkout (in-flight redemption test, S7 flow)
    _ADDR = {"first_name": "Synthetic", "last_name": "Buyer", "address_1": "1 Test Rd", "city": "Pune",
             "postal_code": "411001", "country_code": "in"}

    def cart_with_code(self, items: dict[str, int], code: str) -> dict:
        """Create a checkout-ready cart and enter a promotion code. Returns what the cart shows."""
        prods = self.products()
        t0 = utcnow()
        cart = self._s("POST", "/store/carts", {
            "region_id": self.region_id(), "email": "synthetic-buyer@example.com",
            "shipping_address": self._ADDR, "billing_address": self._ADDR,
            "items": [{"variant_id": prods[h]["variant_id"], "quantity": q} for h, q in sorted(items.items()) if q > 0],
        })["cart"]
        self._s("POST", f"/store/carts/{cart['id']}/promotions", {"promo_codes": [code]})
        r = self.get_cart_totals(cart["id"])
        disc = sum(a.amount for a in r.adjustments if a.code == code)
        return {"cart_id": cart["id"], "applied": disc > 0, "discount": disc, "total": r.total,
                "created_at": t0, "applied_at": utcnow()}

    def complete_cart(self, cart_id: str, code: str) -> dict:
        """Shipping (first option), system payment, complete. Returns whether an order exists and carries `code`."""
        t0 = utcnow()
        try:
            opts = self._s("GET", "/store/shipping-options", params={"cart_id": cart_id})["shipping_options"]
            self._s("POST", f"/store/carts/{cart_id}/shipping-methods", {"option_id": opts[0]["id"]})
            pc = self._s("POST", "/store/payment-collections", {"cart_id": cart_id})["payment_collection"]
            self._s("POST", f"/store/payment-collections/{pc['id']}/payment-sessions", {"provider_id": "pp_system_default"})
            res = self._s("POST", f"/store/carts/{cart_id}/complete")
        except MedusaError as e:
            return {"cart_id": cart_id, "completed": False, "order_id": None, "order_has_code": False,
                    "order_discount": 0.0, "error": str(e)[:400], "started_at": t0, "finished_at": utcnow()}
        if res.get("type") != "order":
            err = res.get("error") or {}
            return {"cart_id": cart_id, "completed": False, "order_id": None, "order_has_code": False,
                    "order_discount": 0.0, "error": str(err.get("message") or err)[:400],
                    "started_at": t0, "finished_at": utcnow()}
        oid = res["order"]["id"]
        order = self._a("GET", f"/admin/orders/{oid}",
                        params={"fields": "id,total,discount_total,*items,*items.adjustments"})["order"]
        disc = sum(float(a["amount"]) for it in order.get("items") or [] for a in it.get("adjustments") or []
                   if a.get("code") == code)
        return {"cart_id": cart_id, "completed": True, "order_id": oid, "order_has_code": disc > 0,
                "order_discount": disc, "order_total": float(order.get("total") or 0), "error": None,
                "started_at": t0, "finished_at": utcnow()}

    def delete_promotion(self, code: str) -> None:
        for raw in self._raw_promotions():
            if raw["code"] == code:
                self._a("DELETE", f"/admin/promotions/{raw['id']}")

    def create_cart_incremental(self, items: dict[str, int], config_hash: str | None = None) -> CartRun:
        """Same basket built one unit per call (empty cart, then add-line-item calls)."""
        prods = self.products()
        started = utcnow()
        log: list[EngineCall] = []
        cart = self._s("POST", "/store/carts", {"region_id": self.region_id()}, log=log)["cart"]
        for h, q in sorted(items.items()):
            for _ in range(q):
                self._s("POST", f"/store/carts/{cart['id']}/line-items",
                        {"variant_id": prods[h]["variant_id"], "quantity": 1}, log=log)
        receipt = self.get_cart_totals(cart["id"], log=log)
        return CartRun(cart_id=cart["id"], items={h: q for h, q in items.items() if q > 0}, calls=log,
                       receipt=receipt, engine_version=self.get_version().version, config_hash=config_hash,
                       started_at=started, finished_at=utcnow())

    def config_hash(self) -> str:
        return self.export_config().config_hash()

    def create_cart(self, items: dict[str, int], config_hash: str | None = None) -> CartRun:
        prods = self.products()
        missing = set(items) - set(prods)
        if missing:
            raise MedusaError(f"unknown catalogue handles {sorted(missing)}")
        started = utcnow()
        log: list[EngineCall] = []
        body = {
            "region_id": self.region_id(),
            "items": [{"variant_id": prods[h]["variant_id"], "quantity": q} for h, q in sorted(items.items()) if q > 0],
        }
        cart = self._s("POST", "/store/carts", body, log=log)["cart"]
        receipt = self.get_cart_totals(cart["id"], log=log)
        return CartRun(cart_id=cart["id"], items={h: q for h, q in items.items() if q > 0}, calls=log,
                       receipt=receipt, engine_version=self.get_version().version, config_hash=config_hash,
                       started_at=started, finished_at=utcnow())

    def get_cart_totals(self, cart_id: str, log: list[EngineCall] | None = None) -> Receipt:
        cart = self._s("GET", f"/store/carts/{cart_id}", params={"fields": CART_FIELDS}, log=log)["cart"]
        vid2h = {v["variant_id"]: h for h, v in self.products().items()}
        items: dict[str, int] = {}
        adjustments: list[Adjustment] = []
        for it in cart.get("items") or []:
            h = vid2h.get(it.get("variant_id"), it.get("title"))
            items[h] = items.get(h, 0) + int(it["quantity"])
            for a in it.get("adjustments") or []:
                adjustments.append(Adjustment(code=a.get("code"), promotion_id=a.get("promotion_id"), item=h,
                                              amount=float(a["amount"])))
        return Receipt(
            cart_id=cart["id"],
            currency_code=cart.get("currency_code", self.currency_code),
            items=items,
            subtotal=float(cart.get("subtotal") or 0),
            item_subtotal=float(cart["item_subtotal"]) if cart.get("item_subtotal") is not None else None,
            discount_total=float(cart.get("discount_total") or 0),
            total=float(cart.get("total") or 0),
            promotions_applied=sorted(p.get("code") for p in cart.get("promotions") or []),
            adjustments=adjustments,
        )

    # ------------------------------------------------------------------ config writes
    def _promotion_by_code(self, code: str) -> dict:
        for p in self._raw_promotions():
            if p["code"] == code:
                return p
        raise MedusaError(f"no promotion with code {code!r}")

    def _rule_values_to_engine(self, attribute: str, values: list[str]) -> list[str]:
        out = []
        for v in values:
            h = parse_product_ref(v)
            out.append(self.products()[h]["id"] if h else v)
        return out

    def _rule_body(self, r: Rule) -> dict:
        return {"attribute": r.attribute, "operator": r.operator,
                "values": self._rule_values_to_engine(r.attribute, r.values)}

    def apply_config_change(self, change: BaseModel) -> ChangeResult:
        before = self.config_hash()
        log: list[EngineCall] = []
        raw = self._promotion_by_code(change.promotion)
        pid = raw["id"]
        if isinstance(change, (UpdatePromotionRule, RemovePromotionRule)):
            pool = raw["rules"] if change.scope == "rules" else raw["application_method"][change.scope]
            existing = next((r for r in pool or [] if r["attribute"] == change.attribute), None)
            if existing is None:
                raise MedusaError(f"{change.promotion} has no {change.scope} rule on {change.attribute!r}")
            path = f"/admin/promotions/{pid}/{RULE_SCOPE_PATH[change.scope]}/batch"
            if isinstance(change, RemovePromotionRule):
                self._a("POST", path, {"delete": [existing["id"]]}, log=log)
            else:
                cur_vals = [v["value"] for v in existing.get("values") or []]
                upd = {
                    "id": existing["id"],
                    "attribute": change.new_attribute or existing["attribute"],
                    "operator": change.new_operator or existing["operator"],
                    "values": self._rule_values_to_engine(existing["attribute"], change.new_values)
                    if change.new_values is not None else cur_vals,
                }
                self._a("POST", path, {"update": [upd]}, log=log)
        elif isinstance(change, AddPromotionRule):
            path = f"/admin/promotions/{pid}/{RULE_SCOPE_PATH[change.scope]}/batch"
            self._a("POST", path, {"create": [self._rule_body(change.rule)]}, log=log)
        elif isinstance(change, UpdateApplicationMethod):
            self._a("POST", f"/admin/promotions/{pid}", {"application_method": dict(change.fields)}, log=log)
        elif isinstance(change, SetPromotionStatus):
            self._a("POST", f"/admin/promotions/{pid}", {"status": change.status}, log=log)
        else:
            raise TypeError(f"unsupported change {type(change).__name__}")
        return ChangeResult(change=change.model_dump(mode="json"), calls=log,
                            config_hash_before=before, config_hash_after=self.config_hash())

    def _create_body(self, p: Promotion) -> dict:
        am = p.application_method
        am_body = {k: v for k, v in am.model_dump(exclude={"buy_rules", "target_rules"}).items() if v is not None}
        if am.buy_rules:
            am_body["buy_rules"] = [self._rule_body(r) for r in am.buy_rules]
        if am.target_rules:
            am_body["target_rules"] = [self._rule_body(r) for r in am.target_rules]
        body = {"code": p.code, "type": p.type, "is_automatic": p.is_automatic, "status": p.status,
                "application_method": am_body}
        if p.rules:
            body["rules"] = [self._rule_body(r) for r in p.rules]
        return body

    def load_promotions(self, promotions: list[Promotion]) -> str:
        for p in promotions:
            if not p.code.startswith(self.managed_prefix):
                raise MedusaError(f"refusing to manage promotion {p.code!r} outside prefix {self.managed_prefix!r}")
        for raw in self._raw_promotions():
            if raw["code"].startswith(self.managed_prefix):
                self._a("DELETE", f"/admin/promotions/{raw['id']}")
        for p in promotions:
            self._a("POST", "/admin/promotions", self._create_body(p))
        return self.config_hash()

    def snapshot(self) -> ConfigSnapshot:
        cfg = self.export_config()
        managed = [p for p in cfg.promotions if p.code.startswith(self.managed_prefix)]
        return ConfigSnapshot(taken_at=utcnow(), config_hash=cfg.config_hash(), promotions=managed)

    def restore(self, snapshot: ConfigSnapshot) -> str:
        return self.load_promotions(snapshot.promotions)
