"""Report v0: fields, vocabulary and money rules. Builds from a live scan when Medusa is up."""
from pathlib import Path

import httpx
import pytest
from dotenv import load_dotenv

from redtag.report.build import BANNED, _money, banned_words_in

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def test_money_format():
    assert _money(-50) == "−₹50"
    assert _money(1000) == "₹1,000"
    assert _money(1234.5) == "₹1,234.50"
    assert _money(None) == "–"


def test_banned_words_detected():
    assert banned_words_in("This is GUARANTEED safe") == ["guaranteed"]
    assert banned_words_in("exhaustive within the modelled subset and stated bounds") == []
    assert len(BANNED) == 5


def _medusa_up() -> bool:
    try:
        return httpx.get("http://localhost:9000/health", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.mark.integration
@pytest.mark.skipif(not _medusa_up(), reason="Medusa not running")
def test_report_from_live_scan_and_fix(tmp_path):
    import json

    from redtag.fix.apply import apply_and_regress
    from redtag.fix.approve import decide, save_draft
    from redtag.fix.draft import manual_fix
    from redtag.model.rules import ChangeSet, Scenario
    from redtag.report.build import write_report
    from redtag.scan import make_adapter, run_scan
    from redtag.store.db import Store

    sc = Scenario.load(ROOT / "engine" / "medusa" / "seed" / "worked_example.json")
    st, ad = Store(":memory:"), make_adapter(sc)
    try:
        sid = run_scan(sc, ad, st)
        f = st.list_findings(sid)[0]
        sem = {s["name"]: s["value"] for s in st.list_semantics(sid)}
        cs = ChangeSet.model_validate({"changes": [{"op": "update_promotion_rule", "promotion": "RT-P2-300-OFF-1500",
                                                    "attribute": "subtotal", "new_values": ["2000"]}]})
        fid = save_draft(st, sid, manual_fix(sc, f, ad.export_config(), sem, cs))
        decide(st, fid, "approve", by="test")
        apply_and_regress(sc, ad, st, fid)
        jp, hp = write_report(st, sid, sc, out_dir=tmp_path)
    finally:
        ad.load_promotions(sc.promotions)
    r = json.loads(jp.read_text(encoding="utf-8"))
    for key in ("engine", "config_hash", "declared_intent", "supported_rule_types", "unsupported_semantics", "bounds",
                "search", "findings", "fixes", "money", "sampled_agreement", "coverage_matrix", "not_covered_classes", "run"):
        assert key in r, key
    assert r["engine"]["version"] == "2.23.2" and r["engine"]["adapter_version"]
    assert r["search"]["classes"][0]["label"] == "heuristic"
    assert r["findings"][0]["replay_status"] == "confirmed on Medusa v2.23.2 (reproduced on replay)"
    assert r["findings"][0]["fix_status"] == "fixed"
    m = r["money"]
    assert m["confirmed_loss_per_reproduced_basket"][0]["confirmed_loss"] == 50
    assert isinstance(m["maximum_exposure_within_tested_limits"], str)  # not measured yet; never summed
    # L2 step 6: coverage matrix, six classes from brief 5.2, statuses implemented / partial / unsupported
    cm = r["coverage_matrix"]
    assert [c["class"] for c in cm] == ["Order of operations", "Limits and concurrency", "Reversals",
                                        "Eligibility and identity", "Scope and context", "Cross-program"]
    assert all(c["status"] in ("implemented", "partial", "unsupported") for c in cm)
    ooo = cm[0]
    assert ooo["status"] == "implemented" and ooo["findings"] == 1
    assert all(k["status"] == "tested" and k["run_ids"] for k in ooo["checks"])
    assert {k["probe"]: k["value"] for k in ooo["checks"]}["standard_order"] == "value_desc"
    assert ooo["label"].startswith("exhaustive within the modelled subset and stated bounds after fix")
    assert all(c["this_scan"] == "not covered in this scan" and c["note"] for c in cm[1:])
    html = hp.read_text(encoding="utf-8")
    assert "confirmed on Medusa v2.23.2" in html and "−₹50" in html
    assert banned_words_in(html) == [] and banned_words_in(jp.read_text(encoding="utf-8")) == []
