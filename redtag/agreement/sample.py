"""Sampled model-to-engine agreement (L2 step 3).

Three generators choose baskets within the scan bounds; every chosen basket is run on the engine in a fresh
cart and compared with the Z3 model's receipt for the same basket (same total, same discount per promotion).

  random       uniform sample of the baskets within bounds (seeded, so a scan can be repeated)
  boundary     baskets closest to a cart-total threshold (before or after item discounts) and at buy-get
               quantity edges, where order-of-operations semantics matter most
  adversarial  the lowest-contribution baskets in the model (Z3, one by one) plus neighbours of the optimum

Separately, every enumeration run of the scan is compared with the model (no extra engine calls).
The report shows counts per generator and per promotion combination, the agreement rate, and every
disagreement with both outputs. Agreement is sampled evidence, not a proof that model and engine match.
"""
from __future__ import annotations

import random

from redtag.adapter.base import EngineAdapter, Receipt
from redtag.assess.findings import EPS
from redtag.execute.runner import make_runner
from redtag.model.evaluate import TOTAL_ATTRS, Unsupported
from redtag.model.rules import Promotion, Scenario, parse_product_ref
from redtag.search.enumerate import basket_key, scenario_baskets
from redtag.search.solve import semantics_from_learned
from redtag.search.z3_model import SOLVER, evaluate_baskets, lowest_k
from redtag.store.db import Store

GENERATORS = ("random", "boundary", "adversarial")


def _bounded(sc: Scenario, items: dict[str, int]) -> bool:
    n = sum(items.values())
    return 0 < n <= sc.bounds.max_total_units and all(0 <= q <= sc.bounds.max_units_per_sku for q in items.values())


def gen_random(sc: Scenario, n: int, seed: int) -> list[dict]:
    space = scenario_baskets(sc)
    return random.Random(seed).sample(space, min(n, len(space)))


def gen_boundary(sc: Scenario, promotions: list[Promotion], model: dict[str, dict], n: int) -> list[dict]:
    """Rank baskets by distance to a threshold (pre- and post-item-discount totals) and buy-get quantity edges."""
    thresholds = [float(r.values[0]) for p in promotions if p.status == "active"
                  for r in p.rules if r.attribute in TOTAL_ATTRS]
    edges: dict[str, set[int]] = {}
    for p in promotions:
        am = p.application_method
        if p.type != "buyget" or p.status != "active":
            continue
        bm, gn = am.buy_rules_min_quantity or 1, am.apply_to_quantity or 1
        for r in am.buy_rules:
            for v in r.values:
                h = parse_product_ref(v) or v
                edges.setdefault(h, set()).update({bm - 1, bm, bm + gn - 1, bm + gn})
        for r in am.target_rules:
            for v in r.values:
                h = parse_product_ref(v) or v
                cap = am.max_quantity or 1
                edges.setdefault(h, set()).update({0, 1, cap, cap + 1})
    prices = {c.handle: c.price for c in sc.catalogue}
    unit = max(prices.values())

    def score(items: dict) -> float:
        m = model[basket_key(items)]
        item_disc = sum(v for c, v in m["discounts"].items() if c in model["__item_codes__"])
        post = m["subtotal"] - item_disc
        d = min((min(abs(m["subtotal"] - t), abs(post - t)) for t in thresholds), default=unit) / unit
        on_edge = sum(1 for h, qs in edges.items() if items.get(h, 0) in qs)
        return d - 0.25 * on_edge

    space = [b for b in scenario_baskets(sc)]
    return sorted(space, key=lambda b: (score(b), sum(b.values()), basket_key(b)))[:n]


def gen_adversarial(sc: Scenario, promotions, sem, rounding, prices, n: int) -> list[dict]:
    low = [w["basket"] for w in lowest_k(sc, n, promotions, sem, rounding, prices)]
    out = list(low)
    if low:
        best = low[0]
        for h in sc.scope_skus():
            for d in (-1, 1):
                nb = {**best, h: best.get(h, 0) + d}
                nb = {k: v for k, v in nb.items() if v > 0}
                if nb and _bounded(sc, nb):
                    out.append(nb)
    seen, uniq = set(), []
    for b in out:
        if basket_key(b) not in seen:
            seen.add(basket_key(b))
            uniq.append(b)
    return uniq[:n]


def compare(model: dict, receipt: Receipt) -> bool:
    eng = receipt.discount_by_code()
    md = model["discounts"]
    return (abs(receipt.total - model["total"]) < EPS and eng.keys() == md.keys()
            and all(abs(eng[c] - md[c]) < EPS for c in md))


def run_agreement(sc: Scenario, adapter: EngineAdapter, store: Store, scan_id: str, config_hash: str,
                  learned: dict[str, str], *, enumeration: list | None = None, n_per_generator: int = 12,
                  seed: int = 48, progress=lambda *a: None) -> dict:
    cfg = adapter.export_config()
    promotions = cfg.promotions
    prices = {c.handle: c.price for c in sc.catalogue} | {c.handle: c.price for c in cfg.catalogue}
    sem, rounding = semantics_from_learned(learned)
    key_of = {p.code: (p.key or p.code) for p in sc.promotions}
    space = scenario_baskets(sc)
    base = {"model": SOLVER, "semantics": {**sem.model_dump(), "rounding": rounding},
            "space": len(space), "seed": seed, "n_per_generator": n_per_generator, "config_hash": config_hash}
    try:
        model_list = evaluate_baskets(sc, space, promotions, sem, rounding, prices)
    except Unsupported as e:
        return {**base, "status": "not covered in this scan", "reason": f"configuration outside the model: {e}"}
    model = {basket_key(b): m for b, m in zip(space, model_list)}
    model["__item_codes__"] = {p.code for p in promotions
                               if p.type == "buyget" or p.application_method.target_type == "items"}

    chosen = {
        "random": gen_random(sc, n_per_generator, seed),
        "boundary": gen_boundary(sc, promotions, model, n_per_generator),
        "adversarial": gen_adversarial(sc, promotions, sem, rounding, prices, n_per_generator),
    }
    by_key: dict[str, dict] = {}
    gens_of: dict[str, list[str]] = {}
    for g, bs in chosen.items():
        for b in bs:
            by_key.setdefault(basket_key(b), b)
            gens_of.setdefault(basket_key(b), []).append(g)
    progress("agreement", {"generators": {g: len(bs) for g, bs in chosen.items()}, "distinct": len(by_key),
                           "space": len(space)})

    runner = make_runner(adapter, store, scan_id, kind="agreement", source="agreement")
    results = runner.run(list(by_key.values()), config_hash=config_hash)

    def combo(m: dict) -> str:
        return "+".join(sorted(key_of.get(c, c) for c in m["applied"])) or "none"

    per_gen = {g: {"cases": 0, "agree": 0, "errors": 0} for g in GENERATORS}
    per_combo: dict[str, dict] = {}
    disagreements, cases, agree, errors = [], 0, 0, 0
    for r in results:
        k = basket_key(r.items)
        m = model[k]
        if r.error:
            errors += 1
            for g in gens_of[k]:
                per_gen[g]["errors"] += 1
            continue
        ok = compare(m, r.run.receipt)
        cases += 1
        agree += ok
        for g in gens_of[k]:
            per_gen[g]["cases"] += 1
            per_gen[g]["agree"] += ok
        c = per_combo.setdefault(combo(m), {"cases": 0, "agree": 0})
        c["cases"] += 1
        c["agree"] += ok
        if not ok:
            disagreements.append({
                "basket": r.items, "basket_key": k, "generators": gens_of[k], "run_id": r.run_id,
                "model": {"total": m["total"], "discounts": m["discounts"]},
                "engine": {"total": r.run.receipt.total, "discounts": r.run.receipt.discount_by_code()},
            })
    for d in (*per_gen.values(), *per_combo.values()):
        d["rate"] = round(d["agree"] / d["cases"], 4) if d["cases"] else None

    enum_check = None
    if enumeration:
        e_cases = e_agree = 0
        e_dis = []
        for r in enumeration:
            if r.error:
                continue
            m = model[basket_key(r.items)]
            ok = compare(m, r.run.receipt)
            e_cases += 1
            e_agree += ok
            if not ok:
                e_dis.append({"basket": r.items, "basket_key": basket_key(r.items), "run_id": r.run_id,
                              "model": {"total": m["total"], "discounts": m["discounts"]},
                              "engine": {"total": r.run.receipt.total,
                                         "discounts": r.run.receipt.discount_by_code()}})
        enum_check = {"cases": e_cases, "agree": e_agree,
                      "rate": round(e_agree / e_cases, 4) if e_cases else None, "disagreements": e_dis}

    return {**base, "status": "run", "generators": per_gen, "by_combination": per_combo,
            "distinct_cases": cases, "agree": agree, "errors": errors,
            "rate": round(agree / cases, 4) if cases else None, "disagreements": disagreements,
            "enumeration_check": enum_check,
            "baskets": {g: [basket_key(b) for b in bs] for g, bs in chosen.items()}}
