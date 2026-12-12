import json
from pathlib import Path

import httpx

from redtag.adapter.base import Adjustment, Receipt
from redtag.assess.findings import assess_receipt
from redtag.fix.draft import draft_fix, manual_fix
from redtag.llm.client import LLMClient
from redtag.model.rules import ChangeSet, Scenario

SC = Scenario.load(Path(__file__).resolve().parents[1] / "engine" / "medusa" / "seed" / "worked_example.json")
P1, P2 = "RT-P1-B2G1-LOTION", "RT-P2-300-OFF-1500"
SEM = {"threshold_basis": "pre_discount", "single_vs_across_calls": "same", "rounding": "exact"}


def _finding():
    r = Receipt(cart_id="c", currency_code="inr", items={"body-lotion": 3}, subtotal=1500, discount_total=800,
                total=700, promotions_applied=[P1, P2],
                adjustments=[Adjustment(code=P1, item="body-lotion", amount=500),
                             Adjustment(code=P2, item="body-lotion", amount=300)])
    a = assess_receipt(SC, r)
    return {"id": "fnd_test", "basket": {"body-lotion": 3}, "engine_version": "2.23.2",
            "engine_receipt": r.model_dump(), "intended_receipt": a.intended_receipt.model_dump(),
            "engine_contribution": a.engine.model_dump(), "intended_contribution": a.intended.model_dump(),
            "unexpected_promotions": a.unexpected_promotions, "missing_promotions": a.missing_promotions}


def _llm(reply: dict, monkeypatch) -> LLMClient:
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")

    def handler(req):
        body = json.loads(req.content)
        assert "learned_engine_semantics" in body["messages"][1]["content"]
        return httpx.Response(200, json={"model": "test/free", "usage": {"cost": 0},
                                         "choices": [{"message": {"content": json.dumps(reply)}, "finish_reason": "stop"}]})

    c = LLMClient.from_env(transport=httpx.MockTransport(handler))
    c.api_key = "k"
    return c


def test_llm_threshold_fix_predicted_to_hold(monkeypatch):
    reply = {"changes": [{"op": "update_promotion_rule", "promotion": P2, "attribute": "subtotal",
                          "new_values": ["2000"]}], "explanation": "raise threshold"}
    d = draft_fix(SC, _finding(), SC.engine_config(), SEM, llm=_llm(reply, monkeypatch))
    assert d.status == "drafted" and d.source == "llm" and d.llm["served_models"] == ["test/free"]
    assert d.prediction.finding_blocked and d.prediction.known_good_preserved
    assert "not engine evidence" in d.prediction.label


def test_deactivating_p2_is_predicted_to_break_intent():
    cs = ChangeSet.model_validate({"changes": [{"op": "set_promotion_status", "promotion": P2, "status": "inactive"}]})
    d = manual_fix(SC, _finding(), SC.engine_config(), SEM, cs)
    assert d.source == "human"
    assert d.prediction.finding_blocked is True and d.prediction.known_good_preserved is False


def test_attribute_switch_is_predicted_not_to_block_under_learned_semantics():
    cs = ChangeSet.model_validate({"changes": [{"op": "update_promotion_rule", "promotion": P2,
                                                "attribute": "subtotal", "new_attribute": "item_total"}]})
    d = manual_fix(SC, _finding(), SC.engine_config(), SEM, cs)
    assert d.prediction.finding_blocked is False


def test_unknown_promotion_is_invalid(monkeypatch):
    reply = {"changes": [{"op": "set_promotion_status", "promotion": "NOPE", "status": "inactive"}]}
    d = draft_fix(SC, _finding(), SC.engine_config(), SEM, llm=_llm(reply, monkeypatch))
    assert d.status == "invalid" and d.prediction is None and "NOPE" in d.validation_errors[0]
