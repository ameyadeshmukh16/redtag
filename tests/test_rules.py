import json
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from redtag.model.rules import (
    ChangeSet,
    ConfigChange,
    EngineConfig,
    Scenario,
    SetPromotionStatus,
    UpdatePromotionRule,
    apply_change_to_config,
)

SCENARIO = Path(__file__).resolve().parents[1] / "engine" / "medusa" / "seed" / "worked_example.json"


@pytest.fixture
def sc() -> Scenario:
    return Scenario.load(SCENARIO)


def test_scenario_loads(sc):
    assert sc.item("body-lotion").cost == 250
    assert sc.promotion("P2").code == "RT-P2-300-OFF-1500"
    assert len(sc.declared_intent.known_good_baskets) == 3
    assert sc.scope_skus() == ["body-lotion"]


def test_config_hash_stable_under_reordering(sc):
    cfg = sc.engine_config()
    h = cfg.config_hash()
    data = cfg.model_dump(mode="json")
    data["promotions"].reverse()
    for p in data["promotions"]:
        p["application_method"]["value"] = str(p["application_method"]["value"])  # "300" vs 300
    assert EngineConfig.model_validate(data).config_hash() == h
    assert sc.engine_config().config_hash() == h  # deterministic across calls


def test_config_hash_ignores_scenario_keys_but_not_values(sc):
    cfg = sc.engine_config()
    data = cfg.model_dump(mode="json")
    for p in data["promotions"]:
        p["key"] = None
    assert EngineConfig.model_validate(data).config_hash() == cfg.config_hash()
    data["promotions"][1]["rules"][0]["values"] = ["1600"]
    assert EngineConfig.model_validate(data).config_hash() != cfg.config_hash()


def test_intent_hash_independent_of_config(sc):
    assert len(sc.intent_hash()) == 64
    assert sc.intent_hash() != sc.engine_config().config_hash()


def test_scenario_rejects_unknown_refs():
    data = json.loads(SCENARIO.read_text())
    data["declared_intent"]["known_good_baskets"][0]["items"] = {"ghost": 1}
    with pytest.raises(ValidationError):
        Scenario.model_validate(data)


def test_change_parsing_and_dry_run(sc):
    ta = TypeAdapter(ConfigChange)
    ch = ta.validate_python({"op": "update_promotion_rule", "promotion": "RT-P2-300-OFF-1500",
                             "attribute": "subtotal", "new_values": ["2000"]})
    assert isinstance(ch, UpdatePromotionRule)
    new = apply_change_to_config(sc.engine_config(), ch)
    p2 = next(p for p in new.promotions if p.code == "RT-P2-300-OFF-1500")
    assert p2.rules[0].values == ["2000"]
    assert new.config_hash() != sc.engine_config().config_hash()


def test_changeset_rejects_unknown_op():
    with pytest.raises(ValidationError):
        ChangeSet.model_validate({"changes": [{"op": "drop_database", "promotion": "x"}]})
    cs = ChangeSet.model_validate({"changes": [{"op": "set_promotion_status", "promotion": "x", "status": "inactive"}]})
    assert isinstance(cs.changes[0], SetPromotionStatus)
