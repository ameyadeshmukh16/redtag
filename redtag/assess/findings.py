"""Assessment: compare each engine receipt with the declared intent; produce findings.

Finding = engine-confirmed basket whose contribution differs from the declared intent AND falls below
the margin floor (handoff L1 step 7). Every finding is replayed on the engine in a fresh cart; only a
reproduced result is reported as confirmed.

Money is reported as separate numbers, never summed:
  confirmed_loss        = -contribution on the engine, when negative (per reproduced basket)
  shortfall_vs_intent   = intended contribution - engine contribution
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from redtag.adapter.base import Receipt
from redtag.assess.contribution import Contribution, engine_contribution, model_contribution
from redtag.model.evaluate import ModelReceipt, Unsupported, evaluate
from redtag.model.rules import KnownGoodBasket, Scenario

EPS = 0.005


class Assessment(BaseModel):
    items: dict[str, int]
    status: str = Field(description="cleared | finding_candidate | differs_above_floor | unmodelled")
    engine: Contribution
    intended: Contribution | None = None
    intended_receipt: ModelReceipt | None = None
    unexpected_promotions: list[str] = Field(default_factory=list)
    missing_promotions: list[str] = Field(default_factory=list)
    note: str = ""


def _prices(sc: Scenario) -> dict[str, float]:
    return {c.handle: c.price for c in sc.catalogue}


def assess_receipt(sc: Scenario, receipt: Receipt) -> Assessment:
    eng = engine_contribution(sc, receipt)
    try:
        m = evaluate(sc.promotions, receipt.items, _prices(sc), sc.declared_intent.semantics, sc.region.currency_code)
    except Unsupported as e:
        return Assessment(items=receipt.items, status="unmodelled", engine=eng, note=f"intent not modelled: {e}")
    intended = model_contribution(sc, m)
    unexpected = sorted(set(receipt.promotions_applied) - set(m.applied))
    missing = sorted(set(m.applied) - set(receipt.promotions_applied))
    differs = abs(eng.contribution - intended.contribution) > EPS
    if not differs:
        status = "cleared"
    elif eng.contribution < sc.declared_intent.margin_floor - EPS:
        status = "finding_candidate"
    else:
        status = "differs_above_floor"
    return Assessment(items=receipt.items, status=status, engine=eng, intended=intended, intended_receipt=m,
                      unexpected_promotions=unexpected, missing_promotions=missing)


def classify(sc: Scenario, a: Assessment) -> str:
    """Attack class for the coverage matrix. A threshold promotion that applied against intent while an
    item-level discount was present is an order-of-operations defect."""
    from redtag.model.evaluate import TOTAL_ATTRS

    threshold_codes = {p.code for p in sc.promotions if any(r.attribute in TOTAL_ATTRS for r in p.rules)}
    if set(a.unexpected_promotions + a.missing_promotions) & threshold_codes:
        return "order_of_operations"
    return "unclassified"


def same_receipt(a: Receipt, b: Receipt) -> bool:
    return abs(a.total - b.total) < EPS and a.discount_by_code() == b.discount_by_code()


class KnownGoodResult(BaseModel):
    name: str
    items: dict[str, int]
    expected: dict[str, float]
    observed: dict[str, float]
    passed: bool
    run_id: int | None = None


def check_known_good(sc: Scenario, basket: KnownGoodBasket, receipt: Receipt, run_id: int | None = None) -> KnownGoodResult:
    """Did the engine give this known-good basket exactly the intended promotions (and amounts, if declared)?"""
    key_of = {p.code: (p.key or p.code) for p in sc.promotions}
    observed = {key_of.get(c, c): v for c, v in receipt.discount_by_code().items()}
    if basket.expected_adjustments is not None:
        expected = dict(basket.expected_adjustments)
        passed = set(observed) == set(expected) and all(abs(observed[k] - expected[k]) < EPS for k in expected)
    else:
        expected = {k: float("nan") for k in basket.expected_promotions}
        passed = set(observed) == set(basket.expected_promotions)
    return KnownGoodResult(name=basket.name, items=basket.items, expected=expected, observed=observed,
                           passed=passed, run_id=run_id)
