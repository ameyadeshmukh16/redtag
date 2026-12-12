"""Integration tests against the live local Medusa (skipped if it is not running)."""
from pathlib import Path

import httpx
import pytest
from dotenv import load_dotenv

from redtag.model.rules import Scenario, UpdateApplicationMethod, UpdatePromotionRule

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
SCENARIO = ROOT / "engine" / "medusa" / "seed" / "worked_example.json"


def _medusa_up() -> bool:
    try:
        return httpx.get("http://localhost:9000/health", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


pytestmark = [pytest.mark.integration, pytest.mark.skipif(not _medusa_up(), reason="Medusa not running")]


@pytest.fixture(scope="module")
def sc():
    return Scenario.load(SCENARIO)


@pytest.fixture(scope="module")
def ad(sc):
    from redtag.adapter.medusa import MedusaAdapter

    a = MedusaAdapter(currency_code=sc.region.currency_code, region_name=sc.region.name,
                      catalogue_scope=[c.handle for c in sc.catalogue])
    a.load_promotions(sc.promotions)
    yield a
    a.load_promotions(sc.promotions)  # leave the engine in the declared state


def test_version_pinned(ad):
    v = ad.get_version()
    assert v.engine == "medusa" and v.version == "2.23.2"


def test_export_matches_declared_config_and_is_stable(ad, sc):
    h1 = ad.config_hash()
    h2 = ad.config_hash()
    assert h1 == h2
    assert h1 == sc.engine_config().config_hash(), "engine export differs from the scenario declaration"


def test_hash_stable_across_reload(ad, sc):
    before = ad.config_hash()
    after = ad.load_promotions(sc.promotions)  # new engine ids, same config
    assert after == before


def test_worked_example_receipt(ad):
    run = ad.create_cart({"body-lotion": 3})
    r = run.receipt
    assert r.items == {"body-lotion": 3}
    assert r.subtotal == 1500 and r.total == 700 and r.discount_total == 800
    assert r.discount_by_code() == {"RT-P1-B2G1-LOTION": 500, "RT-P2-300-OFF-1500": 300}
    assert run.engine_version == "2.23.2"
    assert [c.path for c in run.calls][0] == "/store/carts"
    assert all(c.status < 400 for c in run.calls)


def test_apply_change_and_restore(ad):
    snap = ad.snapshot()
    res = ad.apply_config_change(UpdatePromotionRule(promotion="RT-P2-300-OFF-1500", attribute="subtotal",
                                                     new_values=["1600"]))
    assert res.config_hash_before == snap.config_hash and res.config_hash_after != snap.config_hash
    assert ad.create_cart({"body-lotion": 3}).receipt.total == 1000  # 1500 < 1600, P2 off
    ad.apply_config_change(UpdateApplicationMethod(promotion="RT-P2-300-OFF-1500", fields={"value": 250}))
    assert ad.create_cart({"body-lotion": 4}).receipt.discount_by_code()["RT-P2-300-OFF-1500"] == 250
    assert ad.restore(snap) == snap.config_hash
    assert ad.create_cart({"body-lotion": 3}).receipt.total == 700
