"""Run the Z3 model against the configuration that is live on the engine, and replay its witness on the engine.

The solver answers questions about the model; Medusa answers what money changes hands. A witness is reported
as agreeing only when the engine returns the same total and the same discount per promotion.
"""
from __future__ import annotations

from redtag.adapter.base import EngineAdapter
from redtag.assess.contribution import engine_contribution
from redtag.assess.findings import EPS
from redtag.model.rules import Scenario, Semantics
from redtag.search.enumerate import basket_key
from redtag.search.z3_model import Z3Result, below_floor, min_contribution
from redtag.store.db import Store


def semantics_from_learned(learned: dict[str, str]) -> tuple[Semantics, str]:
    """Learned probe values -> (model semantics, rounding). Untested threshold basis falls back to pre_discount."""
    tb = learned.get("threshold_basis")
    sem = Semantics(threshold_basis=tb if tb in ("pre_discount", "post_item_discounts") else "pre_discount")
    rounding = learned.get("rounding", "exact")
    return sem, ("exact" if rounding in ("exact", "untested") else rounding)


def replay_witness(sc: Scenario, adapter: EngineAdapter, store: Store, scan_id: str, r: Z3Result,
                   config_hash: str, kind: str, source: str) -> dict | None:
    if r.status != "sat" or not r.witness:
        return None
    items = r.witness["basket"]
    run = adapter.create_cart(items, config_hash=config_hash)
    rid = store.add_run(scan_id, kind, run, label=basket_key(items), source=source)
    eng = run.receipt.discount_by_code()
    model = r.witness["discounts"]
    contribution = engine_contribution(sc, run.receipt).contribution
    agrees = (abs(run.receipt.total - r.witness["total"]) < EPS and eng.keys() == model.keys()
              and all(abs(eng[c] - model[c]) < EPS for c in model))
    return {"basket": items, "basket_key": basket_key(items), "run_id": rid,
            "model_total": r.witness["total"], "engine_total": run.receipt.total,
            "model_discounts": model, "engine_discounts": eng,
            "model_contribution": r.witness["contribution"], "engine_contribution": contribution,
            "agrees": agrees}


EXHAUSTIVE = "exhaustive within the modelled subset and stated bounds"


def exhaustive_in_model(z: dict | None) -> bool:
    """The claim may be made only when the config was fully modelled, Z3 returned unsat for
    'contribution below the margin floor' within the bounds, and the engine did not disagree with the
    model on the replayed minimum-contribution basket (a disagreement means the model has drifted)."""
    return bool(z and z.get("modelled") and (z.get("below_floor") or {}).get("status") == "unsat"
                and z.get("agrees") is not False)


def solve_on_engine(sc: Scenario, adapter: EngineAdapter, store: Store, scan_id: str, config_hash: str,
                    learned: dict[str, str], *, source: str = "z3", kind: str = "z3_witness") -> dict:
    """Z3 on the engine's live configuration: minimum-contribution basket (replayed) + below-floor query."""
    cfg = adapter.export_config()
    prices = {c.handle: c.price for c in sc.catalogue} | {c.handle: c.price for c in cfg.catalogue}
    sem, rounding = semantics_from_learned(learned)
    mn = min_contribution(sc, cfg.promotions, sem, rounding, prices)
    bf = below_floor(sc, cfg.promotions, sem, rounding, prices)
    replay = replay_witness(sc, adapter, store, scan_id, mn, config_hash, kind, source)
    bf_replay = None
    if bf.status == "sat" and bf.witness and bf.witness["basket"] != mn.witness["basket"]:
        bf_replay = replay_witness(sc, adapter, store, scan_id, bf, config_hash, kind, source)
    out = {
        "solver": mn.solver,
        "semantics": mn.semantics,
        "modelled": mn.status != "unsupported",
        "unsupported_reason": mn.reason if mn.status == "unsupported" else "",
        "min_contribution": mn.model_dump(),
        "min_replay": replay,
        "below_floor": bf.model_dump(),
        "below_floor_replay": bf_replay or (replay if bf.status == "sat" else None),
        "agrees": None if replay is None else replay["agrees"] and (bf_replay or {"agrees": True})["agrees"],
        "config_hash": config_hash,
    }
    out["claim"] = EXHAUSTIVE if exhaustive_in_model(out) else "heuristic"
    return out
