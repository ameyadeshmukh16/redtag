"""Scan orchestrator (L1): import -> probe -> known-good baseline -> enumerate -> execute -> assess -> findings.

Usage: python -m redtag.scan [scenario.json] [--no-sync]
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Callable

from redtag.adapter.base import EngineAdapter
from redtag.agreement.sample import run_agreement
from redtag.assess.findings import assess_receipt, check_known_good, classify, same_receipt
from redtag.execute.runner import make_runner
from redtag.model.rules import Scenario
from redtag.probe.semantics import run_probes
from redtag.search.enumerate import basket_key, scenario_baskets
from redtag.search.solve import solve_on_engine
from redtag.store.db import Store

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCENARIO = ROOT / "engine" / "medusa" / "seed" / "worked_example.json"

Progress = Callable[[str, dict], None]


def _noop(stage: str, info: dict) -> None:
    pass


def basket_outcome(items: dict, run_id, receipt, a) -> dict:
    """Compact per-basket result for the story UI (engine numbers + intended comparison)."""
    return {
        "items": items, "basket_key": basket_key(items), "run_id": run_id, "status": a.status,
        "engine_paid": receipt.total, "intended_paid": a.intended_receipt.total if a.intended_receipt else None,
        "engine_contribution": a.engine.contribution,
        "intended_contribution": a.intended.contribution if a.intended else None,
        "discounts": receipt.discount_by_code(),
    }


def confirm_candidate(sc: Scenario, adapter: EngineAdapter, store: Store, sid: str, items: dict, first_run_id: int,
                      first_total: float, engine_hash: str, engine_version: str, *, source: str) -> dict | None:
    """A below-floor basket found outside enumeration (Z3 witness, LLM idea): replay it in a fresh cart and
    record it as a finding only if the engine confirms it. Returns the finding, or None if it is not one."""
    replay = adapter.create_cart(items, config_hash=engine_hash)
    a = assess_receipt(sc, replay.receipt)
    if a.status != "finding_candidate":
        return None
    replay_id = store.add_run(sid, "replay", replay, label=basket_key(items), source="replay")
    reproduced = abs(replay.receipt.total - first_total) < 0.005
    f = {"scan_id": sid, "basket": items, "basket_key": basket_key(items), "class": classify(sc, a),
         "source": source, "status": "confirmed" if reproduced else "not_reproduced",
         "reproduced": reproduced, "run_ids": [first_run_id, replay_id], "engine_version": engine_version,
         "config_hash": engine_hash, "engine_receipt": replay.receipt.model_dump(),
         "intended_receipt": a.intended_receipt.model_dump() if a.intended_receipt else None,
         "engine_contribution": a.engine.model_dump(),
         "intended_contribution": a.intended.model_dump() if a.intended else None,
         "confirmed_loss": round(max(0.0, -a.engine.contribution), 6) if reproduced else None,
         "shortfall_vs_intent": round(a.intended.contribution - a.engine.contribution, 6) if a.intended else None,
         "unexpected_promotions": a.unexpected_promotions, "missing_promotions": a.missing_promotions}
    f["id"] = store.add_finding(sid, f)
    return f


def make_adapter(sc: Scenario) -> EngineAdapter:
    from redtag.adapter.medusa import MedusaAdapter

    return MedusaAdapter(currency_code=sc.region.currency_code, region_name=sc.region.name,
                         catalogue_scope=[c.handle for c in sc.catalogue])


def run_scan(sc: Scenario, adapter: EngineAdapter, store: Store, *, sync: bool = True,
             progress: Progress = _noop) -> str:
    t0 = time.monotonic()
    version = adapter.get_version()
    declared_hash = sc.engine_config().config_hash()
    engine_hash = adapter.export_config().config_hash()
    synced = False
    if engine_hash != declared_hash and sync:
        engine_hash = adapter.load_promotions(sc.promotions)
        synced = True
    sid = store.create_scan(sc.scenario, engine=version.engine, engine_version=version.version,
                            adapter_version=adapter.adapter_version, config_hash=engine_hash,
                            intent_hash=sc.intent_hash(), bounds=sc.bounds.model_dump())
    progress("import", {"scan_id": sid, "engine": version.model_dump(), "config_hash": engine_hash,
                        "declared_hash": declared_hash, "synced": synced})

    # probes
    learned = run_probes(adapter, sc)
    for s in learned:
        ids = [store.add_run(sid, "probe", r, label=s.name, source="probe") for r in s.runs]
        store.add_semantic(sid, s.name, s.value, {"description": s.description, **s.detail}, ids)
    progress("probe", {"semantics": {s.name: s.value for s in learned}})

    # known-good baseline (before any fix)
    baseline = []
    for b in sc.declared_intent.known_good_baskets:
        run = adapter.create_cart(b.items, config_hash=engine_hash)
        rid = store.add_run(sid, "known_good", run, label=b.name, source="declared_intent")
        baseline.append(check_known_good(sc, b, run.receipt, rid).model_dump())
    progress("baseline", {"known_good": baseline})

    # enumerate + execute
    baskets = scenario_baskets(sc)
    progress("search", {"candidates": len(baskets), "method": "bounded enumeration"})
    runner = make_runner(adapter, store, sid, kind="enumeration", source="enumeration")
    results = runner.run(baskets, config_hash=engine_hash,
                         progress=lambda d, n: progress("execute", {"done": d, "total": n}))

    # assess
    counts = {"cleared": 0, "finding_candidate": 0, "differs_above_floor": 0, "unmodelled": 0, "error": 0}
    findings = []
    for r in results:
        if r.error:
            counts["error"] += 1
            continue
        a = assess_receipt(sc, r.run.receipt)
        counts[a.status] += 1
        progress("basket", basket_outcome(r.items, r.run_id, r.run.receipt, a))
        if a.status != "finding_candidate":
            continue
        replay = adapter.create_cart(r.items, config_hash=engine_hash)
        replay_id = store.add_run(sid, "replay", replay, label=basket_key(r.items), source="replay")
        reproduced = same_receipt(r.run.receipt, replay.receipt)
        f = {
            "scan_id": sid,
            "basket": r.items,
            "basket_key": basket_key(r.items),
            "class": classify(sc, a),
            "source": "enumeration",
            "status": "confirmed" if reproduced else "not_reproduced",
            "reproduced": reproduced,
            "run_ids": [r.run_id, replay_id],
            "engine_version": version.version,
            "config_hash": engine_hash,
            "engine_receipt": r.run.receipt.model_dump(),
            "intended_receipt": a.intended_receipt.model_dump() if a.intended_receipt else None,
            "engine_contribution": a.engine.model_dump(),
            "intended_contribution": a.intended.model_dump() if a.intended else None,
            "confirmed_loss": round(max(0.0, -a.engine.contribution), 6) if reproduced else None,
            "shortfall_vs_intent": round(a.intended.contribution - a.engine.contribution, 6) if a.intended else None,
            "unexpected_promotions": a.unexpected_promotions,
            "missing_promotions": a.missing_promotions,
        }
        f["id"] = store.add_finding(sid, f)
        findings.append(f)
        progress("finding", {"id": f["id"], "basket": f["basket_key"], "confirmed_loss": f["confirmed_loss"]})

    # Z3: minimum-contribution basket in the model (learned semantics), replayed on the engine
    learned_values = {s.name: s.value for s in learned}
    z = solve_on_engine(sc, adapter, store, sid, engine_hash, learned_values)
    w = z.get("below_floor_replay")
    if w and w["agrees"] and w["basket_key"] not in {f["basket_key"] for f in findings}:
        # the solver found a below-floor basket enumeration did not report: confirm like any other finding
        first = next(r for r in store.list_runs(sid, kind="z3_witness") if r["id"] == w["run_id"])
        f = confirm_candidate(sc, adapter, store, sid, w["basket"], w["run_id"], first["receipt"]["total"],
                              engine_hash, version.version, source="z3")
        if f:
            findings.append(f)
            progress("finding", {"id": f["id"], "basket": f["basket_key"], "confirmed_loss": f["confirmed_loss"]})
    progress("solve", {k: z[k] for k in ("solver", "modelled", "agrees", "unsupported_reason")}
             | {"min_basket": (z["min_replay"] or {}).get("basket_key"),
                "below_floor": z["below_floor"]["status"]})

    # sampled model-to-engine agreement (random / boundary / adversarial) + model vs every enumeration run
    agreement = run_agreement(sc, adapter, store, sid, engine_hash, learned_values, enumeration=results,
                              progress=progress)
    progress("agreement_done", {k: agreement.get(k) for k in ("status", "distinct_cases", "agree", "rate")}
             | {"disagreements": len(agreement.get("disagreements") or [])})

    summary = {
        "engine": version.model_dump(),
        "config_hash": engine_hash,
        "declared_config_hash": declared_hash,
        "synced_engine_to_declared": synced,
        "intent_hash": sc.intent_hash(),
        "semantics": {s.name: s.value for s in learned},
        "known_good_baseline": baseline,
        "search": {"method": "bounded enumeration + Z3 model" if z["modelled"] else "bounded enumeration",
                   "label": "heuristic", "candidates": len(baskets),
                   "bounds": sc.bounds.model_dump(), "skus": sc.scope_skus()},
        "z3": z,
        "agreement": agreement,
        "assessment_counts": counts,
        "findings": [f["id"] for f in findings],
        "confirmed_findings": sum(1 for f in findings if f["reproduced"]),
        "runner": runner.name,
        "duration_s": round(time.monotonic() - t0, 2),
        "llm_cost_usd": 0.0,
    }
    store.finish_scan(sid, "completed", summary)
    progress("done", {"scan_id": sid, "summary": summary})
    return sid


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", nargs="?", default=str(DEFAULT_SCENARIO))
    ap.add_argument("--no-sync", action="store_true", help="do not load the declared promotions into the engine")
    args = ap.parse_args()
    sc = Scenario.load(args.scenario)
    store = Store()

    def show(stage, info):
        if stage == "execute":
            return
        print(f"[{stage}] {json.dumps(info, default=str)[:400]}")

    sid = run_scan(sc, make_adapter(sc), store, sync=not args.no_sync, progress=show)
    for f in store.list_findings(sid):
        print(f"FINDING {f['id']} {f['basket_key']} class={f['class']} status={f['status']} "
              f"engine contribution={f['engine_contribution']['contribution']:g} "
              f"intended={f['intended_contribution']['contribution']:g} confirmed_loss={f['confirmed_loss']} "
              f"unexpected={f['unexpected_promotions']}")


if __name__ == "__main__":
    main()
