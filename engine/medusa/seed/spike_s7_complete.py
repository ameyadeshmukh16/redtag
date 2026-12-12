"""S7: complete a 3-lotion cart to an order (free shipping + system payment provider)."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from medusa_http import ROOT, Store, dump  # noqa: E402


def now():
    return datetime.now(timezone.utc).isoformat()


def main():
    st = json.loads((ROOT / "evidence" / "seed_state_worked_example.json").read_text())
    s = Store()
    seq = []
    addr = {"first_name": "Synthetic", "last_name": "Buyer", "address_1": "1 Test Rd", "city": "Pune", "postal_code": "411001", "country_code": "in"}
    cart = s.post(
        "/store/carts",
        {
            "region_id": st["region_id"],
            "email": "synthetic-buyer@example.com",
            "shipping_address": addr,
            "billing_address": addr,
            "items": [{"variant_id": st["products"]["body-lotion"]["variant_id"], "quantity": 3}],
        },
    )["cart"]
    seq.append({"t": now(), "step": "cart_created", "cart_id": cart["id"], "total": cart.get("total")})

    opts = s.get("/store/shipping-options", cart_id=cart["id"])["shipping_options"]
    seq.append({"t": now(), "step": "shipping_options", "ids": [o["id"] for o in opts]})
    opt = next(o for o in opts if o["id"] == st["shipping_option_id"])
    cart = s.post(f"/store/carts/{cart['id']}/shipping-methods", {"option_id": opt["id"]})["cart"]
    seq.append({"t": now(), "step": "shipping_method_added", "total": cart.get("total")})

    pc = s.post("/store/payment-collections", {"cart_id": cart["id"]})["payment_collection"]
    seq.append({"t": now(), "step": "payment_collection", "id": pc["id"], "amount": pc.get("amount")})
    pc = s.post(f"/store/payment-collections/{pc['id']}/payment-sessions", {"provider_id": "pp_system_default"})["payment_collection"]
    seq.append({"t": now(), "step": "payment_session", "sessions": [x.get("provider_id") for x in pc.get("payment_sessions", [])]})

    res = s.post(f"/store/carts/{cart['id']}/complete")
    seq.append({"t": now(), "step": "complete", "type": res.get("type")})
    order = res.get("order") or {}
    summary = {
        "type": res.get("type"),
        "order_id": order.get("id"),
        "display_id": order.get("display_id"),
        "order_total": order.get("total"),
        "order_discount_total": order.get("discount_total"),
        "payment_status": order.get("payment_status"),
        "error": res.get("error"),
    }
    dump(ROOT / "evidence" / "s7_order_completion.json", {"captured_at": now(), "sequence": seq, "summary": summary, "response": res})
    print(json.dumps({"sequence": seq, "summary": summary}, indent=2, default=str))


if __name__ == "__main__":
    main()
