"""API smoke tests in read-only mode with an isolated database (no engine needed)."""
import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("REDTAG_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("REDTAG_READONLY", "1")
    import redtag.api.main as m

    m = importlib.reload(m)
    return TestClient(m.app), m


def test_health_overview_and_ui(client):
    c, _ = client
    assert c.get("/api/health").json() == {"ok": True, "readonly": True}
    o = c.get("/api/overview").json()
    assert o["engine"]["online"] is False and o["scenario"]["scenario"] == "worked_example"
    assert len(o["declared_config_hash"]) == 64
    r = c.get("/")
    assert r.status_code == 200 and "RedTag" in r.text
    assert c.get("/static/app.js").status_code == 200
    e = c.get("/expert")
    assert e.status_code == 200 and "/static/app.js" in e.text and "story.js" not in e.text
    assert "/static/story.js" in r.text


def test_readonly_blocks_engine_jobs(client):
    c, _ = client
    assert c.post("/api/scans").status_code == 503
    assert c.post("/api/engine/reset").status_code == 503


def test_not_found_and_validation(client):
    c, m = client
    assert c.get("/api/scans/nope").status_code == 404
    assert c.get("/api/findings/nope").status_code == 404
    assert c.get("/api/jobs/nope").status_code == 404
    sid = m.store.create_scan("worked_example")
    fid = m.store.add_finding(sid, {"basket": {"body-lotion": 3}, "scan_id": sid})
    bad = c.post(f"/api/findings/{fid}/fixes", json={"mode": "manual", "changeset": {"changes": [{"op": "drop_table"}]}})
    assert bad.status_code == 422


def test_decision_and_apply_gate(client):
    c, m = client
    from redtag.fix.approve import save_draft
    from redtag.fix.draft import FixDraft
    from redtag.model.rules import ChangeSet

    sid = m.store.create_scan("worked_example")
    cs = ChangeSet.model_validate({"changes": [{"op": "set_promotion_status", "promotion": "RT-P2-300-OFF-1500",
                                                "status": "inactive"}]})
    xid = save_draft(m.store, sid, FixDraft(finding_id="f1", changeset=cs))
    assert c.post(f"/api/fixes/{xid}/apply").status_code == 400  # not approved
    assert c.post(f"/api/fixes/{xid}/decision", json={"decision": "approve", "by": ""}).status_code == 400
    r = c.post(f"/api/fixes/{xid}/decision", json={"decision": "approve", "by": "Ameya"})
    assert r.status_code == 200 and r.json()["fix"]["status"] == "approved"
    assert c.post(f"/api/fixes/{xid}/apply").status_code == 503  # read-only: engine not connected


BANNED = ("certified", "guaranteed", "no exploit exists", "race condition", "unique")


def test_story_without_scan_is_plain(client):
    c, _ = client
    s = c.get("/api/story").json()
    assert s["scan"] is None and s["engine"]["online"] is False
    titles = [p["title"] for p in s["scenario"]["promotions"]]
    assert titles == ["Buy 2, get 1 free (body lotion)", "₹300 off orders of ₹1,500+"]
    assert "after free items" in s["scenario"]["intent_note"]
    assert c.get("/static/story.js").status_code == 200 and c.get("/static/story.css").status_code == 200


def test_explain_finding_worked_example():
    from redtag.assess.explain import explain_finding, intent_plain
    from redtag.model.rules import Scenario
    import json, pathlib

    sc = Scenario.model_validate(json.loads(pathlib.Path("engine/medusa/seed/worked_example.json").read_text(encoding="utf-8")))
    f = {"engine_receipt": {"subtotal": 1500, "total": 700, "adjustments": [
            {"code": "RT-P1-B2G1-LOTION", "amount": 500, "item": "x"}, {"code": "RT-P2-300-OFF-1500", "amount": 300, "item": "x"}]},
         "intended_receipt": {"total": 1000}, "confirmed_loss": 50, "engine_contribution": {"contribution": -50},
         "unexpected_promotions": ["RT-P2-300-OFF-1500"]}
    ex = explain_finding(sc, f)
    assert ex["headline"] == "Customer should pay ₹1,000. Medusa charged ₹700."
    assert ex["impact"] == "You lose ₹50 on every order like this."
    assert "₹1,000" in ex["why"] and "₹1,500" in ex["why"]
    text = " ".join([*ex.values(), intent_plain(sc)]).lower()
    assert not any(b in text for b in BANNED)


def test_ui_has_no_banned_words():
    import pathlib

    for p in ("ui/story.js", "ui/story.css", "ui/app.js", "ui/index.html", "ui/expert.html"):
        t = pathlib.Path(p).read_text(encoding="utf-8").lower()
        assert not any(b in t for b in BANNED), p


def test_story_ui_is_live_by_default():
    import pathlib

    js = pathlib.Path("ui/story.js").read_text(encoding="utf-8")
    assert "let MOCK = QS.get('mock') === '1';" in js  # fixtures only on request
    assert "if (!DEMO) return '';" in js  # no fixture switcher on the live page
    assert 'href="#/expert"' not in js and 'href="/expert"' in js
