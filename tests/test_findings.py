from pathlib import Path

from redtag.adapter.base import Adjustment, Receipt
from redtag.assess.findings import assess_receipt, check_known_good, classify, same_receipt
from redtag.model.rules import Scenario

SC = Scenario.load(Path(__file__).resolve().parents[1] / "engine" / "medusa" / "seed" / "worked_example.json")
P1, P2 = "RT-P1-B2G1-LOTION", "RT-P2-300-OFF-1500"


def rec(q, total, adj):
    return Receipt(cart_id="c", currency_code="inr", items={"body-lotion": q}, subtotal=500 * q,
                   discount_total=sum(adj.values()), total=total, promotions_applied=sorted(adj),
                   adjustments=[Adjustment(code=c, item="body-lotion", amount=v) for c, v in adj.items()])


# Engine receipts as recorded on Medusa 2.23.2
ENGINE = {2: rec(2, 1000, {}), 3: rec(3, 700, {P1: 500, P2: 300}), 4: rec(4, 1200, {P1: 500, P2: 300}),
          6: rec(6, 1700, {P1: 1000, P2: 300})}


def test_worked_example_is_a_finding():
    a = assess_receipt(SC, ENGINE[3])
    assert a.status == "finding_candidate"
    assert a.engine.contribution == -50 and a.intended.contribution == 250
    assert a.unexpected_promotions == [P2] and a.missing_promotions == []
    assert classify(SC, a) == "order_of_operations"


def test_other_baskets_cleared():
    for q in (2, 4, 6):
        assert assess_receipt(SC, ENGINE[q]).status == "cleared", q


def test_above_floor_difference_is_not_a_finding():
    sc = SC.model_copy(deep=True)
    sc.declared_intent.margin_floor = -100
    assert assess_receipt(sc, ENGINE[3]).status == "differs_above_floor"


def test_known_good_check():
    kg = {b.name: b for b in SC.declared_intent.known_good_baskets}
    assert check_known_good(SC, kg["3 lotions, P1 only"], ENGINE[3]).passed is False
    assert check_known_good(SC, kg["6 lotions, P1 twice + P2"], ENGINE[6]).passed is True
    assert check_known_good(SC, kg["2 lotions, no promotion"], ENGINE[2]).passed is True
    # a fix that removes P2 entirely breaks the 6-lotion intent
    assert check_known_good(SC, kg["6 lotions, P1 twice + P2"], rec(6, 2000, {P1: 1000})).passed is False


def test_same_receipt():
    assert same_receipt(ENGINE[3], rec(3, 700, {P2: 300, P1: 500}))
    assert not same_receipt(ENGINE[3], rec(3, 1000, {P1: 500}))
