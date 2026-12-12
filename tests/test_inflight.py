"""In-flight redemption exposure test (L2 step 4): classification (unit) and a small live run (integration)."""
from pathlib import Path

import httpx
import pytest
from dotenv import load_dotenv

from redtag.execute.inflight import classify, run_inflight
from redtag.model.rules import Scenario
from redtag.report.build import banned_words_in

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def test_classification_follows_the_approved_wording():
    assert classify(100, "hard", 100, 100) == "expected_in_flight_validity"
    assert classify(100, "hard", 104, 104) == "policy_mismatch"
    assert classify(100, "soft", 104, 104) == "expected_in_flight_validity"   # overshoot allowed by a soft cap
    assert classify(100, "hard", 100, 97) == "enforcement_failure"           # counter disagrees with orders
    assert classify(100, "hard", 100, None) == "enforcement_failure"


def _medusa_up() -> bool:
    try:
        return httpx.get("http://localhost:9000/health", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.mark.integration
@pytest.mark.skipif(not _medusa_up(), reason="local Medusa is not running")
def test_small_live_run_respects_the_usage_limit():
    from redtag.scan import make_adapter

    sc = Scenario.load(ROOT / "engine" / "medusa" / "seed" / "worked_example.json")
    ad = make_adapter(sc)
    before = ad.export_config().config_hash()
    r = run_inflight(ad, sku="body-lotion", budget=5, carts=8, runs=1, workers=8)
    run = r["runs"][0]
    assert run["applied_in_carts"] == 8                       # every cart showed the code before checkout
    assert run["completed_with_code"] == 5 == run["engine_used_counter"]
    assert run["status"] == "expected_in_flight_validity" and r["max_exposure_within_tested_limits"] == 0
    assert run["shown_then_refused_at_checkout"] + run["shown_then_completed_at_higher_price"] == 3
    assert ad.export_config().config_hash() == before          # the temporary promotion was removed
    assert not banned_words_in(str({k: v for k, v in r.items() if k != "per_cart"}))
