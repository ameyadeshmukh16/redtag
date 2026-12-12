from pathlib import Path

import pytest

from redtag.model.evaluate import Unsupported, evaluate
from redtag.model.rules import Rule, Scenario, Semantics

SC = Scenario.load(Path(__file__).resolve().parents[1] / "engine" / "medusa" / "seed" / "worked_example.json")
PRICES = {c.handle: c.price for c in SC.catalogue}
P1, P2 = "RT-P1-B2G1-LOTION", "RT-P2-300-OFF-1500"

# Engine totals recorded on Medusa 2.23.2 (evidence/probe_p2_total_attribute.json, s3_quantity_sweep with max_quantity=2)
ENGINE_TOTALS = {1: 500, 2: 1000, 3: 700, 4: 1200, 6: 1700}


@pytest.mark.parametrize("q,total", sorted(ENGINE_TOTALS.items()))
def test_learned_semantics_reproduce_engine(q, total):
    m = evaluate(SC.promotions, {"body-lotion": q}, PRICES, Semantics(threshold_basis="pre_discount"))
    assert m.total == total


def test_intended_semantics_worked_example():
    intent = SC.declared_intent.semantics
    m3 = evaluate(SC.promotions, {"body-lotion": 3}, PRICES, intent)
    assert m3.discounts == {P1: 500} and m3.total == 1000 and m3.free_units == {"body-lotion": 1}
    m6 = evaluate(SC.promotions, {"body-lotion": 6}, PRICES, intent)
    assert m6.discounts == {P1: 1000, P2: 300} and m6.total == 1700
    m2 = evaluate(SC.promotions, {"body-lotion": 2}, PRICES, intent)
    assert m2.discounts == {} and m2.total == 1000


def test_known_good_baskets_match_declared_expectations():
    keys = {p.code: p.key for p in SC.promotions}
    for b in SC.declared_intent.known_good_baskets:
        m = evaluate(SC.promotions, b.items, PRICES, SC.declared_intent.semantics)
        assert {keys[c]: v for c, v in m.discounts.items()} == b.expected_adjustments, b.name


def test_buyget_cap_max_quantity():
    m = evaluate(SC.promotions, {"body-lotion": 9}, PRICES, Semantics())
    assert m.discounts[P1] == 1000  # capped at 2 free units


def test_unsupported_rule_raises():
    p2 = SC.promotion("P2").model_copy(deep=True)
    p2.rules = [Rule(attribute="customer.groups.id", operator="in", values=["vip"])]
    with pytest.raises(Unsupported):
        evaluate([p2], {"body-lotion": 3}, PRICES, Semantics())
