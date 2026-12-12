from pathlib import Path

from redtag.adapter.base import Adjustment, Receipt
from redtag.assess.contribution import engine_contribution, model_contribution
from redtag.model.evaluate import evaluate
from redtag.model.rules import Scenario

SC = Scenario.load(Path(__file__).resolve().parents[1] / "engine" / "medusa" / "seed" / "worked_example.json")
P1, P2 = "RT-P1-B2G1-LOTION", "RT-P2-300-OFF-1500"


def _engine_receipt_3_lotions() -> Receipt:
    # Shape and numbers as recorded on Medusa 2.23.2 (evidence/s3_worked_example.json)
    return Receipt(cart_id="cart_x", currency_code="inr", items={"body-lotion": 3}, subtotal=1500,
                   discount_total=800, total=700, promotions_applied=[P1, P2],
                   adjustments=[Adjustment(code=P1, item="body-lotion", amount=500),
                                Adjustment(code=P2, item="body-lotion", amount=300)])


def test_worked_example_engine_side():
    c = engine_contribution(SC, _engine_receipt_3_lotions())
    assert c.paid == 700
    assert c.cost_of_goods == 500 and c.cost_of_free_goods == 250  # 2 paid units + 1 free unit at 250
    assert c.reward_liabilities == 0
    assert c.contribution == -50


def test_worked_example_intended_side():
    m = evaluate(SC.promotions, {"body-lotion": 3}, {"body-lotion": 500}, SC.declared_intent.semantics)
    c = model_contribution(SC, m)
    assert c.paid == 1000 and c.contribution == 250


def test_reward_liabilities_are_subtracted_once_per_applied_promotion():
    sc = SC.model_copy(deep=True)
    sc.declared_intent.reward_liabilities = {"P2": 40}
    assert engine_contribution(sc, _engine_receipt_3_lotions()).contribution == -90
