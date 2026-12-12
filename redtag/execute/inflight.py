"""In-flight redemption exposure test (L2 step 4).

A temporary code promotion with a usage budget (Medusa promotion `limit`) is entered in many carts at once,
before any of them checks out (phase A). Then all carts check out at once (phase B). Per cart we record:
created, promotion applied, order completed, discount on the order. Medusa's own `used` counter is read after.

Each run is classified against the declared campaign policy (wording approved by Ameya, 13 Dec):

  expected_in_flight_validity  carts may show the discount beyond the budget, but completed orders carrying it
                               stay within the budget (or the declared cap is soft / none)
  policy_mismatch              more orders completed with the discount than the budget, while the declared
                               cap is hard
  enforcement_failure          Medusa's own usage counter disagrees with the orders it completed with the code

This measures promotion application and order completion only. It makes no claim about timing outside
the runs it reports.

Usage: python -m redtag.execute.inflight [scan_id|latest] [--carts 130] [--budget 100] [--runs 3] [--workers 16]
"""
from __future__ import annotations

import argparse
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from redtag.adapter.medusa import MedusaAdapter
from redtag.model.rules import ApplicationMethod, Promotion
from redtag.store.db import Store, now

LABELS = {
    "expected_in_flight_validity": "expected in-flight validity",
    "policy_mismatch": "policy mismatch",
    "enforcement_failure": "enforcement failure",
}


def classify(budget: int, cap_type: str, completed_with_code: int, used: int | None) -> str:
    if used is None or used != completed_with_code:
        return "enforcement_failure"
    if cap_type == "hard" and completed_with_code > budget:
        return "policy_mismatch"
    return "expected_in_flight_validity"


def one_run(adapter: MedusaAdapter, *, sku: str, budget: int, carts: int, workers: int, discount: float,
            cap_type: str, progress=lambda *a: None) -> dict:
    code = f"{adapter.managed_prefix}PROBE-INFLIGHT-{uuid.uuid4().hex[:6].upper()}"
    promo = Promotion(code=code, type="standard", is_automatic=False, status="active",
                      application_method=ApplicationMethod(type="fixed", target_type="order", value=discount,
                                                           currency_code=adapter.currency_code))
    adapter.products(refresh=True)
    adapter.add_temp_promotion(promo, limit=budget)
    t0 = time.monotonic()
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            phase_a = list(pool.map(lambda _: _safe(lambda: adapter.cart_with_code({sku: 1}, code)), range(carts)))
            t_a = time.monotonic() - t0
            progress("inflight_phase_a", {"carts": carts, "applied": sum(1 for x in phase_a if x.get("applied"))})
            ids = [x["cart_id"] for x in phase_a if x.get("cart_id")]
            phase_b = list(pool.map(lambda cid: _safe(lambda: adapter.complete_cart(cid, code)), ids))
        t_b = time.monotonic() - t0 - t_a
        usage = adapter.promotion_usage(code)
    finally:
        adapter.delete_promotion(code)

    by_cart = {x["cart_id"]: x for x in phase_b if x.get("cart_id")}
    rows = [{**a, **{k: v for k, v in by_cart.get(a.get("cart_id"), {}).items() if k != "cart_id"}} for a in phase_a]
    created = sum(1 for r in rows if r.get("cart_id"))
    applied = sum(1 for r in rows if r.get("applied"))
    completed = sum(1 for r in rows if r.get("completed"))
    with_code = sum(1 for r in rows if r.get("order_has_code"))
    errors = sorted({(r.get("error") or "")[:160] for r in rows if r.get("error")})
    # customer-side observations (not part of the classification): what happened to carts that showed the code
    shown_refused = sum(1 for r in rows if r.get("applied") and r.get("cart_id") and not r.get("completed"))
    shown_paid_more = sum(1 for r in rows if r.get("applied") and r.get("completed") and not r.get("order_has_code")
                          and (r.get("order_total") or 0) > (r.get("total") or 0) + 0.005)
    status = classify(budget, cap_type, with_code, usage.get("used"))
    return {
        "code": code, "budget": budget, "cap_type": cap_type, "discount": discount, "sku": sku,
        "carts": carts, "workers": workers,
        "created": created, "applied_in_carts": applied, "completed_orders": completed,
        "completed_with_code": with_code, "engine_used_counter": usage.get("used"), "engine_limit": usage.get("limit"),
        "shown_beyond_budget": max(0, applied - budget),
        "discount_given_beyond_budget": round(max(0, with_code - budget) * discount, 2),
        "shown_then_refused_at_checkout": shown_refused,
        "shown_then_completed_at_higher_price": shown_paid_more,
        "status": status, "label": LABELS[status],
        "phase_a_s": round(t_a, 2), "phase_b_s": round(t_b, 2),
        "distinct_errors": errors[:5], "per_cart": rows,
    }


def _safe(fn):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 - one failing cart must not stop the run; it is recorded
        return {"error": f"{type(e).__name__}: {e}"[:400]}


def run_inflight(adapter: MedusaAdapter, *, sku: str, budget: int = 100, carts: int = 130, runs: int = 3,
                 workers: int = 16, discount: float = 50.0, cap_type: str = "hard", progress=lambda *a: None) -> dict:
    results = []
    for i in range(runs):
        r = one_run(adapter, sku=sku, budget=budget, carts=carts, workers=workers, discount=discount,
                    cap_type=cap_type, progress=progress)
        progress("inflight_run", {k: r[k] for k in ("applied_in_carts", "completed_with_code",
                                                    "engine_used_counter", "label")} | {"run": i + 1})
        results.append(r)

    def rng(k):
        vals = [r[k] for r in results if r[k] is not None]
        return [min(vals), max(vals)] if vals else None

    statuses = sorted({r["status"] for r in results})
    return {
        "test": "in-flight redemption exposure test",
        "engine": adapter.get_version().model_dump(), "at": now(),
        "declared_policy": {"cap_type": cap_type, "usage_budget": budget,
                            "note": "test promotion only: a code promotion with a Medusa usage limit"},
        "setup": {"carts_per_run": carts, "parallel_clients": workers, "runs": runs, "basket": {sku: 1},
                  "discount": discount, "runner": "local thread pool"},
        "range": {k: rng(k) for k in ("applied_in_carts", "completed_orders", "completed_with_code",
                                      "engine_used_counter", "shown_beyond_budget", "discount_given_beyond_budget",
                                      "shown_then_refused_at_checkout", "shown_then_completed_at_higher_price")},
        "statuses": statuses,
        "label": ", ".join(LABELS[s] for s in statuses),
        "max_exposure_within_tested_limits": max(r["discount_given_beyond_budget"] for r in results),
        "runs": [{k: v for k, v in r.items() if k != "per_cart"} for r in results],
        "per_cart": [r["per_cart"] for r in results],
        "scope": "measures promotion application and order completion on this engine, for the runs listed; "
                 "nothing about other loads, timings or engines",
    }


def main() -> None:
    from dotenv import load_dotenv

    from redtag.scan import ROOT, make_adapter
    from redtag.model.rules import Scenario

    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("scan", nargs="?", default="latest")
    ap.add_argument("--carts", type=int, default=130)
    ap.add_argument("--budget", type=int, default=100)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--cap", default="hard", choices=["hard", "soft", "none"])
    args = ap.parse_args()
    st = Store()
    sid = st.list_scans(1)[0]["id"] if args.scan == "latest" else args.scan
    scan = st.get_scan(sid)
    sc = Scenario.load(ROOT / "engine" / "medusa" / "seed" / f"{scan['scenario']}.json")
    ad = make_adapter(sc)
    res = run_inflight(ad, sku=sc.scope_skus()[0], budget=args.budget, carts=args.carts, runs=args.runs,
                       workers=args.workers, cap_type=args.cap,
                       progress=lambda s, i: print(f"[{s}] {i}", flush=True))
    st.update_summary(sid, "inflight", res)
    print(f"scan {sid}: {res['label']}; range {res['range']}; max exposure {res['max_exposure_within_tested_limits']}")


if __name__ == "__main__":
    main()
