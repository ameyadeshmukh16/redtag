"""Apply an approved fix on the engine and regress (L1 step 10).

1. Start from the scan's baseline config (verified by config hash).
2. Apply the approved ChangeSet through the adapter (every admin call recorded).
3. Replay on the engine:
   a. every failing basket of the scan        -> must no longer fall below the margin floor
   b. every known-good basket                 -> must still get exactly the intended promotions
   c. every basket within the scan bounds     -> new below-floor findings fail the fix;
                                                 baskets now getting LESS than intended are a warning
4. Status (handoff vocabulary):
     fixed                                       a, b, c pass
     candidate_change                            a and c pass, no declared known-good baskets
     exploit_blocked_intent_regression_failed    a passes, b fails
     not_fixed                                   a or c finds a below-floor basket
5. Anything other than `fixed` / `candidate_change` is rolled back to the baseline.
"""
from __future__ import annotations

import time

from pydantic import TypeAdapter

from redtag.adapter.base import EngineAdapter
from redtag.assess.findings import assess_receipt, check_known_good
from redtag.execute.runner import LocalRunner
from redtag.model.rules import ConfigChange, Scenario
from redtag.search.enumerate import basket_key, scenario_baskets
from redtag.search.solve import solve_on_engine
from redtag.store.db import Store, now

_change = TypeAdapter(ConfigChange)


class ApplyError(RuntimeError):
    pass


def _ensure_baseline(sc: Scenario, adapter: EngineAdapter, baseline_hash: str) -> bool:
    if adapter.export_config().config_hash() == baseline_hash:
        return False
    if adapter.load_promotions(sc.promotions) != baseline_hash:
        raise ApplyError("engine cannot be returned to the scan's baseline config (hash mismatch)")
    return True


def apply_and_regress(sc: Scenario, adapter: EngineAdapter, store: Store, fix_id: str,
                      rollback_on_failure: bool = True, progress=lambda *a: None) -> dict:
    t0 = time.monotonic()
    fix = store.get_fix(fix_id)
    if fix is None:
        raise ApplyError(f"no fix {fix_id}")
    if fix["status"] != "approved" or (fix.get("approval") or {}).get("decision") != "approve":
        raise ApplyError(f"fix {fix_id} is {fix['status']}; it needs a stored human approval first")
    from redtag.fix.approve import scan_of

    scan_id = scan_of(store, fix_id)
    scan = store.get_scan(scan_id)
    baseline_hash = scan["config_hash"]

    restored = _ensure_baseline(sc, adapter, baseline_hash)
    snapshot = adapter.snapshot()
    progress("apply", {"fix_id": fix_id, "baseline_restored": restored})

    applied = []
    for ch in fix["changeset"]["changes"]:
        res = adapter.apply_config_change(_change.validate_python(ch))
        applied.append(res.model_dump(mode="json"))
    new_hash = adapter.export_config().config_hash()
    floor = sc.declared_intent.margin_floor

    def run(kind, items, label):
        r = adapter.create_cart(items, config_hash=new_hash)
        return r, store.add_run(scan_id, kind, r, label=label, source=f"fix:{fix_id}")

    # a. failing baskets
    failing = []
    for f in store.list_findings(scan_id):
        r, rid = run("regression_failing", f["basket"], f["basket_key"])
        a = assess_receipt(sc, r.receipt)
        failing.append({"finding_id": f["id"], "items": f["basket"], "run_id": rid,
                        "before_total": f["engine_receipt"]["total"], "after_total": r.receipt.total,
                        "after_discounts": r.receipt.discount_by_code(),
                        "after_contribution": a.engine.contribution,
                        "pass": a.engine.contribution >= floor - 1e-6})
    progress("regress_failing", {"results": failing})

    # b. known-good baskets
    known_good = []
    for b in sc.declared_intent.known_good_baskets:
        r, rid = run("regression_known_good", b.items, b.name)
        known_good.append(check_known_good(sc, b, r.receipt, rid).model_dump())
    progress("regress_known_good", {"results": known_good})

    # c. every basket within bounds
    runner = LocalRunner(adapter, store, scan_id, kind="regression_bounds", source=f"fix:{fix_id}")
    below_floor, under_intent, cleared = [], [], 0
    for rr in runner.run(scenario_baskets(sc), config_hash=new_hash):
        if rr.error:
            below_floor.append({"items": rr.items, "error": rr.error})
            continue
        a = assess_receipt(sc, rr.run.receipt)
        row = {"items": rr.items, "basket_key": basket_key(rr.items), "run_id": rr.run_id,
               "engine_total": rr.run.receipt.total,
               "intended_total": a.intended_receipt.total if a.intended_receipt else None,
               "engine_contribution": a.engine.contribution,
               "missing_promotions": a.missing_promotions, "unexpected_promotions": a.unexpected_promotions}
        if a.engine.contribution < floor - 1e-6:
            below_floor.append(row)
        elif a.intended_receipt and rr.run.receipt.total > a.intended_receipt.total + 1e-6:
            under_intent.append(row)  # customer now pays more than intended: promotion over-restricted
        else:
            cleared += 1
    bounds_check = {"baskets": len(scenario_baskets(sc)), "cleared": cleared, "below_floor": below_floor,
                    "gives_less_than_intended": under_intent, "bounds": sc.bounds.model_dump()}
    progress("regress_bounds", bounds_check)

    # d. Z3 on the changed config: is there ANY basket within bounds below the floor in the model?
    #    Informational for the status (the engine replays above decide it); it is what allows the report
    #    to call the class exhaustive within the modelled subset and stated bounds.
    learned = {x["name"]: x["value"] for x in store.list_semantics(scan_id)}
    z3_check = solve_on_engine(sc, adapter, store, scan_id, new_hash, learned,
                               source=f"fix:{fix_id}", kind="regression_z3")
    progress("regress_z3", {k: z3_check[k] for k in ("solver", "modelled", "agrees", "claim")}
             | {"below_floor": z3_check["below_floor"]["status"]})

    exploit_blocked = all(x["pass"] for x in failing) and not below_floor
    has_intent = bool(sc.declared_intent.known_good_baskets)
    intent_ok = all(x["passed"] for x in known_good)
    if not exploit_blocked:
        status = "not_fixed"
    elif not has_intent:
        status = "candidate_change"
    elif intent_ok:
        status = "fixed"
    else:
        status = "exploit_blocked_intent_regression_failed"

    rolled_back = False
    if status not in ("fixed", "candidate_change") and rollback_on_failure:
        rolled_back = adapter.restore(snapshot) == baseline_hash

    warnings = []
    if under_intent:
        warnings.append(f"gives less than intended on {len(under_intent)} basket(s) within bounds: "
                        + ", ".join(r["basket_key"] for r in under_intent))
    fix.pop("created_at", None)
    fix.pop("updated_at", None)
    fix.update({
        "status": status,
        "applied_at": now(),
        "applied_changes": applied,
        "config_hash_before": baseline_hash,
        "config_hash_after": new_hash,
        "rolled_back": rolled_back,
        "engine_config_hash_now": adapter.export_config().config_hash(),
        "regression": {"failing": failing, "known_good": known_good, "bounds": bounds_check, "z3": z3_check,
                       "exploit_blocked": exploit_blocked, "intent_preserved": intent_ok if has_intent else None,
                       "duration_s": round(time.monotonic() - t0, 2)},
        "warnings": warnings,
    })
    store.upsert_fix(scan_id, fix["finding_id"], fix)
    progress("done", {"fix_id": fix_id, "status": status, "rolled_back": rolled_back, "warnings": warnings})
    return store.get_fix(fix_id)
