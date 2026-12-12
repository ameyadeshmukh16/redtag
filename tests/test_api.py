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
