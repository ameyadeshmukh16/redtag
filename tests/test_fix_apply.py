"""Approval gating (unit) and apply + regress on the live local Medusa (integration)."""
from pathlib import Path

import httpx
import pytest
from dotenv import load_dotenv

from redtag.fix.apply import ApplyError, apply_and_regress
from redtag.fix.approve import ApprovalError, decide, save_draft
from redtag.fix.draft import FixDraft, manual_fix
from redtag.model.rules import ChangeSet, Scenario
from redtag.report.build import banned_words_in, build_report, render_html
from redtag.search.solve import EXHAUSTIVE
from redtag.store.db import Store

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
SC = Scenario.load(ROOT / "engine" / "medusa" / "seed" / "worked_example.json")
P2 = "RT-P2-300-OFF-1500"
CS_2000 = ChangeSet.model_validate({"changes": [{"op": "update_promotion_rule", "promotion": P2,
                                                 "attribute": "subtotal", "new_values": ["2000"]}]})
CS_OFF = ChangeSet.model_validate({"changes": [{"op": "set_promotion_status", "promotion": P2, "status": "inactive"}]})


def test_approval_gating():
    st = Store(":memory:")
    sid = st.create_scan("t")
    fid = save_draft(st, sid, FixDraft(finding_id="f1", changeset=CS_2000))
    with pytest.raises(ApplyError):
        apply_and_regress(SC, None, st, fid)  # not approved yet
    with pytest.raises(ApprovalError):
        decide(st, fid, "approve", by="  ")  # approver required
    fx = decide(st, fid, "approve", by="Ameya", note="ok")
    assert fx["status"] == "approved" and fx["approval"]["by"] == "Ameya" and fx["approval"]["at"]
    with pytest.raises(ApprovalError):
        decide(st, fid, "reject", by="Ameya")  # already decided
    rid = save_draft(st, sid, FixDraft(finding_id="f1", changeset=CS_OFF))
    assert decide(st, rid, "reject", by="Ameya")["status"] == "rejected"


def _medusa_up() -> bool:
    try:
        return httpx.get("http://localhost:9000/health", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.fixture(scope="module")
def live():
    if not _medusa_up():
        pytest.skip("Medusa not running")
    from redtag.scan import make_adapter, run_scan

    st = Store(":memory:")
    ad = make_adapter(SC)
    sid = run_scan(SC, ad, st)
    yield SC, ad, st, sid
    ad.load_promotions(SC.promotions)


def _apply(live, cs):
    sc, ad, st, sid = live
    f = st.list_findings(sid)[0]
    sem = {s["name"]: s["value"] for s in st.list_semantics(sid)}
    fid = save_draft(st, sid, manual_fix(sc, f, ad.export_config(), sem, cs))
    decide(st, fid, "approve", by="test")
    return apply_and_regress(sc, ad, st, fid)


@pytest.mark.integration
def test_threshold_2000_is_fixed_within_bounds(live):
    r = _apply(live, CS_2000)
    assert r["status"] == "fixed" and r["warnings"] == [] and not r["rolled_back"]
    assert all(x["pass"] for x in r["regression"]["failing"])
    assert all(x["passed"] for x in r["regression"]["known_good"])
    assert r["regression"]["bounds"]["cleared"] == r["regression"]["bounds"]["baskets"]
    assert r["config_hash_after"] != r["config_hash_before"]
    # L2 step 2: Z3 on the fixed config finds no below-floor basket, and the engine agrees with its witness
    z = r["regression"]["z3"]
    assert z["modelled"] and z["below_floor"]["status"] == "unsat" and z["agrees"] is True
    assert z["claim"] == EXHAUSTIVE
    assert z["min_replay"]["basket"] == {"body-lotion": 4} and z["min_replay"]["engine_contribution"] == 200
    sc, _, st, sid = live
    rep = build_report(st, sid, sc)
    after = [c for c in rep["search"]["classes"] if r["id"] in c["class"]]
    assert after and after[0]["label"] == EXHAUSTIVE
    assert rep["search"]["classes"][0]["label"] == "heuristic"          # the scanned config has the leak
    assert any(EXHAUSTIVE in c and r["id"] in c for c in rep["claims"])
    assert not banned_words_in(render_html(rep))


@pytest.mark.integration
def test_deactivating_p2_fails_intent_and_rolls_back(live):
    sc, ad, st, sid = live
    r = _apply(live, CS_OFF)
    assert r["status"] == "exploit_blocked_intent_regression_failed" and r["rolled_back"]
    assert r["engine_config_hash_now"] == st.get_scan(sid)["config_hash"]
