"""LLM attack hypotheses (L2 step 5).

The LLM reads the promotion configuration and proposes attack families. It decides nothing:
  * every explicit basket it proposes is checked against the bounds and run on the engine;
  * every per-SKU quantity range it proposes becomes a Z3 query (lowest-contribution basket inside the range,
    within the bounds), and the solver's basket is run on the engine;
  * a below-floor result becomes a finding only after a fresh-cart replay confirms it (source "LLM idea").
Candidates outside the bounds or naming unknown products are recorded as rejected, never run.

Usage: python -m redtag.search.hypotheses [scan_id|latest]
"""
from __future__ import annotations

import json
import sys
import time

from pydantic import BaseModel, Field

from redtag.adapter.base import EngineAdapter
from redtag.assess.findings import assess_receipt
from redtag.execute.runner import make_runner
from redtag.llm.client import LLMClient, LLMUnavailable
from redtag.model.rules import Scenario
from redtag.search.enumerate import basket_key
from redtag.search.solve import semantics_from_learned
from redtag.search.z3_model import min_contribution
from redtag.store.db import Store

SOURCE = "LLM idea"

SYSTEM = """You are the attack-ideas assistant inside RedTag, a pre-release promotion assurance tool.
Read the promotion configuration and propose ways a customer basket could make the merchant lose money or get
more discount than the merchant intended (stacking, thresholds met with discounted or free items, quantity edges
of buy-get offers, max-quantity caps, order of application, rounding). Respect the learned engine semantics: they
were measured on the live engine. Each idea must name concrete baskets and/or per-product quantity ranges WITHIN
the stated bounds, using only the catalogue handles given. Your ideas are candidates only: every basket will be
run on the real engine, and only the engine's numbers count. Keep rationales to one or two plain sentences."""


class QtyRange(BaseModel):
    sku: str = Field(description="catalogue handle")
    min: int = Field(ge=0)
    max: int = Field(ge=0)


class Hypothesis(BaseModel):
    family: str = Field(description="short name of the attack family")
    rationale: str
    promotions: list[str] = Field(default_factory=list, description="promotion codes involved")
    baskets: list[dict[str, int]] = Field(default_factory=list, description="explicit baskets: handle -> quantity")
    ranges: list[QtyRange] = Field(default_factory=list, description="optional search region for the solver")


class Hypotheses(BaseModel):
    hypotheses: list[Hypothesis] = Field(min_length=1, max_length=6)


def build_prompt(sc: Scenario, config, learned: dict[str, str], found: list[str]) -> str:
    key_of = {p.code: p.key for p in sc.promotions}
    ctx = {
        "currency": sc.region.currency_code,
        "catalogue": [{"handle": c.handle, "price": c.price, "declared_cost": c.cost} for c in sc.catalogue
                      if c.handle in sc.scope_skus()],
        "promotions": [{"key": key_of.get(p.code), **p.canonical()} for p in config.promotions],
        "declared_intent": sc.declared_intent.note,
        "margin_floor": sc.declared_intent.margin_floor,
        "bounds": sc.bounds.model_dump(),
        "learned_engine_semantics": learned,
        "baskets_already_reported_as_findings": found,
    }
    return (f"Context (JSON):\n{json.dumps(ctx, indent=1)}\n\n"
            "Return 3 to 6 hypotheses. Each needs at least one basket or one range.")


def _clean_basket(sc: Scenario, b: dict) -> tuple[dict | None, str]:
    skus = set(sc.scope_skus())
    unknown = set(b) - skus
    if unknown:
        return None, f"unknown products {sorted(unknown)}"
    items = {h: int(q) for h, q in b.items() if int(q) > 0}
    if not items:
        return None, "empty basket"
    if any(q > sc.bounds.max_units_per_sku for q in items.values()) or sum(items.values()) > sc.bounds.max_total_units:
        return None, "outside the stated bounds"
    return items, ""


def run_hypotheses(sc: Scenario, adapter: EngineAdapter, store: Store, scan_id: str, *,
                   llm: LLMClient | None = None, progress=lambda *a: None) -> dict:
    t0 = time.monotonic()
    scan = store.get_scan(scan_id)
    engine_hash = scan["config_hash"]
    version = adapter.get_version().version
    learned = {x["name"]: x["value"] for x in store.list_semantics(scan_id)}
    config = adapter.export_config()
    if config.config_hash() != engine_hash:
        return {"status": "not run", "reason": "the engine config no longer matches the scan's config hash"}
    found = [f["basket_key"] for f in store.list_findings(scan_id)]
    llm = llm or LLMClient.from_env()
    n_calls, n_att = len(llm.calls), len(llm.attempts)
    try:
        hyps = llm.complete_json(SYSTEM, build_prompt(sc, config, learned, found), Hypotheses)
    except LLMUnavailable as e:
        return {"status": "llm unavailable", "reason": str(e)[:300]}
    calls = [c.__dict__ for c in llm.calls[n_calls:]]
    meta = {"provider": llm.provider, "served_models": sorted({c["model"] for c in calls}),
            "attempts": llm.attempts[n_att:], "cost_usd": sum((c.get("cost_usd") or 0) for c in calls)}
    progress("hypotheses", {"families": [h.family for h in hyps.hypotheses], "models": meta["served_models"]})

    sem, rounding = semantics_from_learned(learned)
    prices = {c.handle: c.price for c in sc.catalogue}
    rows, candidates = [], {}
    for h in hyps.hypotheses:
        row = {"family": h.family, "rationale": h.rationale, "promotions": h.promotions,
               "candidates": [], "rejected": []}
        for b in h.baskets:
            items, why = _clean_basket(sc, b)
            if items is None:
                row["rejected"].append({"basket": b, "reason": why})
                continue
            row["candidates"].append({"basket_key": basket_key(items), "origin": "LLM basket"})
            candidates.setdefault(basket_key(items), items)
        if h.ranges:
            bad = [r.sku for r in h.ranges if r.sku not in sc.scope_skus()]
            if bad:
                row["rejected"].append({"ranges": [r.model_dump() for r in h.ranges], "reason": f"unknown products {bad}"})
            else:
                rng = {r.sku: (min(r.min, r.max), max(r.min, r.max)) for r in h.ranges}
                z = min_contribution(sc, config.promotions, sem, rounding, prices, ranges=rng)
                if z.status == "sat" and z.witness:
                    items = z.witness["basket"]
                    row["candidates"].append({"basket_key": basket_key(items), "origin": "Z3 inside LLM range",
                                              "range": {k: list(v) for k, v in rng.items()},
                                              "model_contribution": z.witness["contribution"]})
                    candidates.setdefault(basket_key(items), items)
                else:
                    row["rejected"].append({"ranges": {k: list(v) for k, v in rng.items()},
                                            "reason": f"solver: {z.status} {z.reason}".strip()})
        rows.append(row)

    runner = make_runner(adapter, store, scan_id, kind="llm_hypothesis", source=SOURCE)
    results = {basket_key(r.items): r for r in runner.run(list(candidates.values()), config_hash=engine_hash)}

    from redtag.scan import confirm_candidate  # late import: scan imports search modules

    new_findings = []
    for row in rows:
        for c in row["candidates"]:
            r = results.get(c["basket_key"])
            if r is None or r.error:
                c.update({"status": "error", "error": getattr(r, "error", "not run")})
                continue
            a = assess_receipt(sc, r.run.receipt)
            c.update({"run_id": r.run_id, "status": a.status, "engine_paid": r.run.receipt.total,
                      "engine_contribution": a.engine.contribution,
                      "already_a_finding": c["basket_key"] in found})
            if a.status == "finding_candidate" and c["basket_key"] not in found:
                f = confirm_candidate(sc, adapter, store, scan_id, r.items, r.run_id, r.run.receipt.total,
                                      engine_hash, version, source=SOURCE)
                if f:
                    found.append(f["basket_key"])
                    new_findings.append(f["id"])
                    c["finding_id"] = f["id"]

    n_cand = sum(len(r["candidates"]) for r in rows)
    return {
        "status": "run", "source_tag": SOURCE, "llm": meta, "semantics": {**sem.model_dump(), "rounding": rounding},
        "hypotheses": rows, "families": len(rows), "candidates": n_cand, "distinct_baskets_run": len(candidates),
        "below_floor": sum(1 for r in rows for c in r["candidates"] if c.get("status") == "finding_candidate"),
        "hit_existing_findings": sum(1 for r in rows for c in r["candidates"] if c.get("already_a_finding")
                                     and c.get("status") == "finding_candidate"),
        "new_findings": new_findings,
        "rejected": sum(len(r["rejected"]) for r in rows),
        "duration_s": round(time.monotonic() - t0, 2),
        "note": "LLM ideas are candidates only; every basket was run on the engine and assessed like any other. "
                "Within these bounds the enumeration already ran every basket, so ideas mainly matter when the "
                "bounds are wider than what enumeration can run.",
    }


def main() -> None:
    from dotenv import load_dotenv

    from redtag.scan import ROOT, make_adapter

    load_dotenv(ROOT / ".env")
    st = Store()
    arg = sys.argv[1] if len(sys.argv) > 1 else "latest"
    sid = st.list_scans(1)[0]["id"] if arg == "latest" else arg
    sc = Scenario.load(ROOT / "engine" / "medusa" / "seed" / f"{st.get_scan(sid)['scenario']}.json")
    res = run_hypotheses(sc, make_adapter(sc), st, sid, progress=lambda s, i: print(f"[{s}] {i}", flush=True))
    st.update_summary(sid, "hypotheses", res)
    if res["status"] != "run":
        print(f"scan {sid}: {res['status']}: {res.get('reason')}")
        return
    for h in res["hypotheses"]:
        print(f"- {h['family']}: " + "; ".join(f"{c['basket_key']} ({c['origin']}) -> {c.get('status')} "
                                              f"paid {c.get('engine_paid')}" for c in h["candidates"])
              + (f" | rejected {len(h['rejected'])}" if h["rejected"] else ""))
    print(f"scan {sid}: {res['candidates']} candidates, {res['distinct_baskets_run']} baskets run, "
          f"{res['below_floor']} below floor, new findings {res['new_findings']}, {res['duration_s']} s")


if __name__ == "__main__":
    main()
