"""LLM attack hypotheses (L2 step 5). The LLM is stubbed: these tests check what RedTag does with its ideas."""
from pathlib import Path

import httpx
import pytest
from dotenv import load_dotenv

from redtag.model.rules import Scenario
from redtag.search.hypotheses import SOURCE, Hypotheses, _clean_basket, run_hypotheses

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
SC = Scenario.load(ROOT / "engine" / "medusa" / "seed" / "worked_example.json")

IDEAS = Hypotheses.model_validate({"hypotheses": [
    {"family": "free item counts toward threshold", "rationale": "the free lotion still counts toward 1500",
     "promotions": ["RT-P1-B2G1-LOTION", "RT-P2-300-OFF-1500"], "baskets": [{"body-lotion": 4}],
     "ranges": [{"sku": "body-lotion", "min": 3, "max": 6}]},
    {"family": "out of bounds", "rationale": "too many", "baskets": [{"body-lotion": 9}, {"shampoo": 1}]},
]})


class StubLLM:
    provider, model = "stub", "stub-model"

    def __init__(self):
        self.calls, self.attempts = [], []

    def complete_json(self, system, user, schema):
        assert "learned_engine_semantics" in user and schema is Hypotheses
        return IDEAS


def test_candidates_are_checked_against_bounds_and_catalogue():
    assert _clean_basket(SC, {"body-lotion": 3}) == ({"body-lotion": 3}, "")
    assert _clean_basket(SC, {"body-lotion": 9})[1] == "outside the stated bounds"
    assert "unknown products" in _clean_basket(SC, {"shampoo": 1})[1]
    assert _clean_basket(SC, {"body-lotion": 0})[1] == "empty basket"


def _medusa_up() -> bool:
    try:
        return httpx.get("http://localhost:9000/health", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.mark.integration
@pytest.mark.skipif(not _medusa_up(), reason="local Medusa is not running")
def test_ideas_run_on_the_engine_and_never_decide():
    from redtag.scan import make_adapter, run_scan
    from redtag.store.db import Store

    ad, st = make_adapter(SC), Store(":memory:")
    sid = run_scan(SC, ad, st)
    res = run_hypotheses(SC, ad, st, sid, llm=StubLLM())
    assert res["status"] == "run" and res["source_tag"] == SOURCE
    first, oob = res["hypotheses"]
    origins = {c["origin"]: c for c in first["candidates"]}
    assert origins["LLM basket"]["status"] == "cleared"                         # 4 lotions: engine says fine
    z = origins["Z3 inside LLM range"]
    assert z["basket_key"] == "body-lotionx3" and z["status"] == "finding_candidate" and z["already_a_finding"]
    assert len(oob["rejected"]) == 2 and not oob["candidates"]                  # never run
    assert res["new_findings"] == []                                            # the 3-lotion loss was already found
    assert all(r["source"] == SOURCE for r in st.list_runs(sid, kind="llm_hypothesis"))
