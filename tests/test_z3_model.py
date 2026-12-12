"""Z3 model (L2 step 1): the encoding must agree with the reference evaluator on every basket in bounds,
and the solver optimum must equal the brute-force optimum."""
from __future__ import annotations

import json

import pytest

from redtag.assess.contribution import model_contribution
from redtag.model.evaluate import Unsupported, evaluate
from redtag.model.rules import Scenario, Semantics, UpdatePromotionRule, apply_change_to_config
from redtag.scan import DEFAULT_SCENARIO
from redtag.search.enumerate import scenario_baskets
from redtag.search.z3_model import below_floor, evaluate_basket, min_contribution

PRE, POST = Semantics(threshold_basis="pre_discount"), Semantics(threshold_basis="post_item_discounts")


def worked() -> Scenario:
    return Scenario.load(DEFAULT_SCENARIO)


def fixed_2000() -> Scenario:
    sc = worked()
    p2 = sc.promotion("P2").code
    cfg = apply_change_to_config(sc.engine_config(), UpdatePromotionRule(
        promotion=p2, attribute="subtotal", new_values=["2000"]))
    data = json.loads(sc.model_dump_json())
    keys = {p.code: p.key for p in sc.promotions}
    data["promotions"] = [{**p.model_dump(mode="json"), "key": keys[p.code]} for p in cfg.promotions]
    return Scenario.model_validate(data)


def two_skus() -> Scenario:
    """Buy 2 lotions get a cream 50% off (max 3), 10% off creams, 50 off each lotion (max 2),
    5% off orders >= 1000 with a declared reward liability."""
    lotion, cream = "{product:body-lotion}", "{product:hand-cream}"
    pid = lambda v: [{"attribute": "items.product.id", "operator": "eq", "values": [v]}]  # noqa: E731
    return Scenario.model_validate({
        "scenario": "two_skus",
        "region": {"name": "India (synthetic)", "currency_code": "inr", "countries": ["in"]},
        "catalogue": [
            {"handle": "body-lotion", "title": "Body lotion", "sku": "L", "price": 500, "cost": 250},
            {"handle": "hand-cream", "title": "Hand cream", "sku": "C", "price": 333.33, "cost": 120},
        ],
        "promotions": [
            {"key": "BG", "code": "A-BG", "type": "buyget", "is_automatic": True,
             "application_method": {"type": "percentage", "target_type": "items", "allocation": "each", "value": 50,
                                    "max_quantity": 3, "buy_rules_min_quantity": 2, "apply_to_quantity": 1,
                                    "buy_rules": pid(lotion), "target_rules": pid(cream)}},
            {"key": "CR", "code": "B-CREAM10", "type": "standard", "is_automatic": True,
             "application_method": {"type": "percentage", "target_type": "items", "allocation": "each",
                                    "value": 10, "target_rules": pid(cream)}},
            {"key": "LO", "code": "C-LOTION50", "type": "standard", "is_automatic": True,
             "application_method": {"type": "fixed", "target_type": "items", "allocation": "each", "value": 50,
                                    "max_quantity": 2, "target_rules": pid(lotion)}},
            {"key": "OR", "code": "D-ORDER5", "type": "standard", "is_automatic": True,
             "application_method": {"type": "percentage", "target_type": "order", "value": 5},
             "rules": [{"attribute": "subtotal", "operator": "gte", "values": ["1000"]}]},
        ],
        "declared_intent": {"margin_floor": 100, "reward_liabilities": {"OR": 40}},
        "bounds": {"max_units_per_sku": 4, "max_total_units": 7},
    })


def _reference(sc: Scenario, items: dict, sem: Semantics) -> tuple[float, float]:
    m = evaluate(sc.promotions, items, {c.handle: c.price for c in sc.catalogue}, sem, sc.region.currency_code)
    return m.total, model_contribution(sc, m).contribution, m.discounts


VD = Semantics(threshold_basis="pre_discount", standard_order="value_desc")   # Medusa 2.23 as probed
VD_POST = Semantics(threshold_basis="post_item_discounts", standard_order="value_desc")


def two_products() -> Scenario:
    return Scenario.load(DEFAULT_SCENARIO.parent / "two_products.json")


CASES = [(worked, PRE), (worked, POST), (worked, VD), (fixed_2000, PRE), (fixed_2000, POST), (fixed_2000, VD),
         (two_skus, PRE), (two_skus, POST), (two_skus, VD), (two_skus, VD_POST),
         (two_products, PRE), (two_products, VD), (two_products, VD_POST)]


@pytest.mark.parametrize("make,sem", CASES)
def test_encoding_matches_evaluator_on_every_basket(make, sem):
    sc = make()
    for items in scenario_baskets(sc):
        total, contribution, discounts = _reference(sc, items, sem)
        z = evaluate_basket(sc, items, semantics=sem)
        assert z["total"] == pytest.approx(total, abs=1e-6), items
        assert z["contribution"] == pytest.approx(contribution, abs=1e-6), items
        assert z["discounts"].keys() == discounts.keys(), items
        for c in discounts:
            assert z["discounts"][c] == pytest.approx(discounts[c], abs=1e-6), (items, c)


@pytest.mark.parametrize("make,sem", CASES)
def test_optimum_matches_brute_force(make, sem):
    sc = make()
    brute = min(_reference(sc, b, sem)[1] for b in scenario_baskets(sc))
    r = min_contribution(sc, semantics=sem)
    assert r.status == "sat"
    assert r.witness["contribution"] == pytest.approx(brute, abs=1e-6)
    assert _reference(sc, r.witness["basket"], sem)[1] == pytest.approx(brute, abs=1e-6)
    bf = below_floor(sc, semantics=sem)
    assert bf.status == ("sat" if brute < sc.declared_intent.margin_floor else "unsat")
    if bf.status == "sat":
        assert _reference(sc, bf.witness["basket"], sem)[1] < sc.declared_intent.margin_floor


def test_worked_example_finds_the_s3_basket_under_engine_semantics():
    r = min_contribution(worked(), semantics=PRE)
    assert r.witness["basket"] == {"body-lotion": 3}
    assert r.witness["total"] == 700 and r.witness["contribution"] == -50
    assert below_floor(worked(), semantics=PRE).status == "sat"
    assert below_floor(worked(), semantics=POST).status == "unsat"   # as intended: no loss


def test_fix_makes_below_floor_unsat_under_engine_semantics():
    assert below_floor(fixed_2000(), semantics=PRE).status == "unsat"


@pytest.mark.parametrize("items,total,x2", [
    ({"hand-cream": 6}, 1620.0, 180.0),                        # 300 off first, then 10% of 1800
    ({"body-lotion": 2, "hand-cream": 3}, 1401.5, 73.5),       # receipts returned by Medusa 2.23.2 (scan
    ({"body-lotion": 4, "hand-cream": 6}, 3189.0, 161.0),      # scan_20261212T223531_f0fe03, agreement runs)
])
def test_value_desc_reproduces_medusa_receipts(items, total, x2):
    sc = two_products()
    z = evaluate_basket(sc, items, semantics=VD)
    assert z["total"] == pytest.approx(total, abs=1e-6)
    assert z["discounts"]["RT-X2-CREAM-10PCT"] == pytest.approx(x2, abs=1e-6)
    # the documented order (items first) does not: this is the drift the agreement section caught
    assert evaluate_basket(sc, items, semantics=PRE)["total"] != pytest.approx(total, abs=1e-6)


def test_unsupported_is_reported_not_guessed():
    sc = worked()
    data = json.loads(sc.model_dump_json())
    data["promotions"][1]["rules"] = [{"attribute": "customer.groups.id", "operator": "in", "values": ["vip"]}]
    r = min_contribution(Scenario.model_validate(data), semantics=PRE)
    assert r.status == "unsupported" and "customer.groups.id" in r.reason
    with pytest.raises(Unsupported):
        evaluate_basket(sc, {"body-lotion": 1}, rounding="rounded(2 dp)")
