"""Sampled model-to-engine agreement (L2 step 3) on the live local Medusa."""
from pathlib import Path

import httpx
import pytest
from dotenv import load_dotenv

from redtag.agreement.sample import gen_random
from redtag.model.rules import Scenario
from redtag.report.build import banned_words_in, build_report, render_html
from redtag.scan import make_adapter, run_scan
from redtag.store.db import Store

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
SEED = ROOT / "engine" / "medusa" / "seed"


def _medusa_up() -> bool:
    try:
        return httpx.get("http://localhost:9000/health", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


def test_random_generator_is_seeded_and_within_bounds():
    sc = Scenario.load(SEED / "two_products.json")
    a, b = gen_random(sc, 12, 48), gen_random(sc, 12, 48)
    assert a == b and len(a) == 12
    assert all(0 < sum(x.values()) <= sc.bounds.max_total_units for x in a)


@pytest.mark.integration
@pytest.mark.skipif(not _medusa_up(), reason="local Medusa is not running")
def test_worked_example_agreement_and_report():
    sc = Scenario.load(SEED / "worked_example.json")
    ad, st = make_adapter(sc), Store(":memory:")
    sid = run_scan(sc, ad, st)
    s = st.get_scan(sid)["summary"]
    ag = s["agreement"]
    assert ag["status"] == "run" and ag["semantics"]["standard_order"] == "value_desc"
    assert ag["distinct_cases"] == ag["space"] == 6 and ag["rate"] == 1.0 and ag["disagreements"] == []
    assert ag["enumeration_check"]["agree"] == ag["enumeration_check"]["cases"] == 6
    rep = build_report(st, sid, sc)
    assert rep["sampled_agreement"]["status"] == "run"
    assert not banned_words_in(render_html(rep))
