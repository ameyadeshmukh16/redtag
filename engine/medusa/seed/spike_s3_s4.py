"""S3 worked-example gate + S4 single call vs across calls.

Reads evidence/seed_state_worked_example.json (written by seed.py), builds carts on the
store API and writes the full responses to evidence/. Prints a summary; does not interpret.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from medusa_http import ROOT, Admin, Store, dump  # noqa: E402

CART_FIELDS = (
    "*items,*items.adjustments,*promotions,"
    "+subtotal,+item_subtotal,+item_total,+discount_total,+total,+original_total"
)


def now():
    return datetime.now(timezone.utc).isoformat()


def get_cart(s: Store, cid: str) -> dict:
    return s.get(f"/store/carts/{cid}", fields=CART_FIELDS)["cart"]


def summarise(cart: dict) -> dict:
    adj = []
    for it in cart.get("items", []):
        for a in it.get("adjustments") or []:
            adj.append({"item": it["title"], "qty": it["quantity"], "code": a.get("code"), "amount": a.get("amount")})
    return {
        "item_quantities": {it["title"]: it["quantity"] for it in cart.get("items", [])},
        "item_subtotal": cart.get("item_subtotal"),
        "subtotal": cart.get("subtotal"),
        "discount_total": cart.get("discount_total"),
        "total": cart.get("total"),
        "promotions": [p.get("code") for p in cart.get("promotions") or []],
        "adjustments": adj,
    }


def main():
    state = json.loads((ROOT / "evidence" / "seed_state_worked_example.json").read_text())
    variant = state["products"]["body-lotion"]["variant_id"]
    region = state["region_id"]
    s = Store()
    version = Admin().get("/admin/stores")  # touch admin auth; version captured separately in STATUS

    # S3: one call, 3 lotions
    log = []
    t0 = now()
    cart = s.post("/store/carts", {"region_id": region, "items": [{"variant_id": variant, "quantity": 3}]})["cart"]
    log.append({"t": t0, "req": "POST /store/carts items=[lotion x3]"})
    full = get_cart(s, cart["id"])
    dump(ROOT / "evidence" / "s3_worked_example.json", {"captured_at": now(), "requests": log, "cart": full})
    s3 = summarise(full)

    # S4a: empty cart, add one at a time (3 separate calls)
    c = s.post("/store/carts", {"region_id": region})["cart"]
    steps = []
    for i in range(3):
        s.post(f"/store/carts/{c['id']}/line-items", {"variant_id": variant, "quantity": 1})
        steps.append(summarise(get_cart(s, c["id"])))
    s4a = steps[-1]

    # S4b: add 1, then update the same line to quantity 3
    c2 = s.post("/store/carts", {"region_id": region, "items": [{"variant_id": variant, "quantity": 1}]})["cart"]
    c2 = get_cart(s, c2["id"])
    line_id = c2["items"][0]["id"]
    s.post(f"/store/carts/{c2['id']}/line-items/{line_id}", {"quantity": 3})
    s4b = summarise(get_cart(s, c2["id"]))

    dump(
        ROOT / "evidence" / "s4_single_vs_across.json",
        {"captured_at": now(), "single_call": s3, "add_one_at_a_time": steps, "update_quantity_1_to_3": s4b},
    )
    print(json.dumps({"S3": s3, "S4_add_one_at_a_time_final": s4a, "S4_update_qty": s4b}, indent=2))


if __name__ == "__main__":
    main()
