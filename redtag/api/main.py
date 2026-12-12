"""RedTag API + UI server.

Run: uvicorn redtag.api.main:app --port 8080   (UI at /, JSON under /api)

Long operations (scan, LLM fix draft, apply + regress) run as background jobs; the UI polls
/api/jobs/{id}. Engine-touching jobs are serialised by one lock because they change the engine's
promotion config. If the engine is unreachable the API serves recorded runs read-only.
"""
from __future__ import annotations

import os
import threading
import traceback
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

from redtag.fix.apply import apply_and_regress  # noqa: E402
from redtag.fix.approve import ApprovalError, decide, save_draft, scan_of  # noqa: E402
from redtag.fix.draft import draft_fix, manual_fix  # noqa: E402
from redtag.model.rules import ChangeSet, Scenario  # noqa: E402
from redtag.report.build import build_report, render_html, write_report  # noqa: E402
from redtag.scan import make_adapter, run_scan  # noqa: E402
from redtag.store.db import Store  # noqa: E402

SCENARIO_PATH = Path(os.environ.get("REDTAG_SCENARIO") or ROOT / "engine" / "medusa" / "seed" / "worked_example.json")
READONLY = os.environ.get("REDTAG_READONLY", "").lower() in ("1", "true", "yes")

app = FastAPI(title="RedTag", version="0.1.0")
store = Store()
_engine_lock = threading.Lock()
_jobs: dict[str, dict] = {}
_adapter = None


def scenario() -> Scenario:
    return Scenario.load(SCENARIO_PATH)


def adapter():
    global _adapter
    if _adapter is None:
        _adapter = make_adapter(scenario())
    return _adapter


def engine_status() -> dict:
    if READONLY:
        return {"online": False, "reason": "read-only deployment: showing recorded runs"}
    try:
        ad = adapter()
        v = ad.get_version()
        live = ad.export_config().config_hash()
        declared = scenario().engine_config().config_hash()
        return {"online": True, "engine": v.engine, "version": v.version, "version_source": v.source,
                "adapter_version": ad.adapter_version, "config_hash": live, "declared_config_hash": declared,
                "matches_declared": live == declared}
    except Exception as e:  # engine down or misconfigured
        return {"online": False, "reason": f"{type(e).__name__}: {str(e)[:200]}"}


# ------------------------------------------------------------------ jobs
def _start_job(kind: str, fn, *args) -> dict:
    if READONLY:
        raise HTTPException(503, "read-only deployment: the engine is not connected")
    if not _engine_lock.acquire(blocking=False):
        busy = next((j for j in _jobs.values() if j["status"] == "running"), None)
        raise HTTPException(409, f"engine busy with {busy['kind'] if busy else 'another job'}; try again shortly")
    jid = "job_" + uuid.uuid4().hex[:10]
    job = {"id": jid, "kind": kind, "status": "running", "events": [], "result": None, "error": None, "progress": None}
    _jobs[jid] = job

    def progress(stage: str, info: dict):
        if stage == "execute":
            job["progress"] = info  # high-frequency: keep latest only
        else:
            job["events"].append({"stage": stage, "info": info})

    def run():
        try:
            job["result"] = fn(progress, *args)
            job["status"] = "done"
        except Exception as e:
            job["status"] = "error"
            job["error"] = f"{type(e).__name__}: {e}"
            job["trace"] = traceback.format_exc()[-2000:]
        finally:
            _engine_lock.release()

    threading.Thread(target=run, daemon=True).start()
    return {"job_id": jid, "kind": kind}


@app.get("/api/jobs/{jid}")
def get_job(jid: str, after: int = 0):
    j = _jobs.get(jid)
    if not j:
        raise HTTPException(404, "no such job")
    return {**{k: v for k, v in j.items() if k not in ("events", "trace")}, "events": j["events"][after:],
            "event_count": len(j["events"])}


# ------------------------------------------------------------------ overview
@app.get("/api/health")
def health():
    return {"ok": True, "readonly": READONLY}


@app.get("/api/overview")
def overview():
    sc = scenario()
    return {"scenario": sc.model_dump(mode="json"), "declared_config_hash": sc.engine_config().config_hash(),
            "intent_hash": sc.intent_hash(), "engine": engine_status(), "readonly": READONLY,
            "scans": store.list_scans(20)}


# ------------------------------------------------------------------ story (guided UI)
def _story_scan(sid: str, sc: Scenario) -> dict:
    from redtag.adapter.base import Receipt
    from redtag.assess.explain import explain_finding
    from redtag.assess.findings import assess_receipt
    from redtag.scan import basket_outcome

    s = store.get_scan(sid)
    summ = s["summary"] or {}
    baskets = []
    for r in store.list_runs(sid, "enumeration"):
        rec = Receipt.model_validate(r["receipt"])
        baskets.append(basket_outcome(r["basket"], r["id"], rec, assess_receipt(sc, rec)))
    baskets.sort(key=lambda b: (sum(b["items"].values()), b["basket_key"]))
    findings = [{**f, "explain": explain_finding(sc, f)} for f in store.list_findings(sid)]
    return {"id": sid, "status": s["status"], "started_at": s["started_at"], "engine_version": s["engine_version"],
            "config_hash": s["config_hash"], "duration_s": summ.get("duration_s"),
            "semantics": summ.get("semantics", {}), "counts": summ.get("assessment_counts", {}),
            "known_good_baseline": summ.get("known_good_baseline", []), "baskets": baskets,
            "findings": findings, "fixes": store.list_fixes(sid)}


@app.get("/api/story")
def story(scan_id: str | None = None):
    from redtag.assess.explain import intent_plain, promo_detail, promo_title

    sc = scenario()
    if scan_id is None:
        done = [s for s in store.list_scans(20) if s["status"] == "completed" and s["scenario"] == sc.scenario]
        scan_id = done[0]["id"] if done else None
    unsupported = ["usage limits and budgets", "returns and refunds", "customer groups", "channels and dates",
                   "loyalty and store credit"]
    return {
        "engine": engine_status(),
        "readonly": READONLY,
        "scenario": {
            "name": sc.scenario, "synthetic": sc.synthetic, "currency": sc.region.currency_code,
            "catalogue": [c.model_dump() for c in sc.catalogue],
            "promotions": [{"key": p.key, "code": p.code, "type": p.type, "title": promo_title(sc, p), "detail": promo_detail(sc, p)}
                           for p in sc.promotions],
            "intent_note": intent_plain(sc), "intent_note_raw": sc.declared_intent.note,
            "known_good": [b.model_dump() for b in sc.declared_intent.known_good_baskets],
            "bounds": sc.bounds.model_dump(), "skus": sc.scope_skus(),
            "not_checked": unsupported,
        },
        "scan": _story_scan(scan_id, sc) if scan_id else None,
    }


# ------------------------------------------------------------------ scans
@app.post("/api/scans")
def start_scan():
    def job(progress):
        sc = scenario()
        return {"scan_id": run_scan(sc, adapter(), store, progress=progress)}

    return _start_job("scan", job)


@app.get("/api/scans")
def list_scans():
    return store.list_scans(50)


@app.get("/api/scans/{sid}")
def get_scan(sid: str):
    s = store.get_scan(sid)
    if not s:
        raise HTTPException(404, "no such scan")
    return {"scan": s, "semantics": store.list_semantics(sid), "findings": store.list_findings(sid),
            "fixes": store.list_fixes(sid), "runs": store.list_runs(sid)}


@app.get("/api/runs/{rid}")
def get_run(rid: int):
    r = store.get_run(rid)
    if not r:
        raise HTTPException(404, "no such run")
    return r


@app.get("/api/findings/{fid}")
def get_finding(fid: str):
    f = store.get_finding(fid)
    if not f:
        raise HTTPException(404, "no such finding")
    fixes = [x for x in store.list_fixes(f["scan_id"]) if x["finding_id"] == fid]
    return {"finding": f, "fixes": fixes, "scenario": scenario().model_dump(mode="json")}


# ------------------------------------------------------------------ fixes
class DraftRequest(BaseModel):
    mode: str = "llm"  # llm | manual
    changeset: dict | None = None


def _semantics(scan_id: str) -> dict:
    return {s["name"]: s["value"] for s in store.list_semantics(scan_id)}


@app.post("/api/findings/{fid}/fixes")
def create_fix(fid: str, req: DraftRequest):
    f = store.get_finding(fid)
    if not f:
        raise HTTPException(404, "no such finding")
    if req.mode == "manual":
        try:
            cs = ChangeSet.model_validate(req.changeset or {})
        except Exception as e:
            raise HTTPException(422, f"invalid change set: {e}")
        if READONLY:
            raise HTTPException(503, "read-only deployment")
        sc = scenario()
        d = manual_fix(sc, f, sc.engine_config(), _semantics(f["scan_id"]), cs)
        return {"fix": store.get_fix(save_draft(store, f["scan_id"], d))}

    def job(progress):
        sc = scenario()
        progress("llm", {"status": "drafting"})
        d = draft_fix(sc, f, sc.engine_config(), _semantics(f["scan_id"]))
        fix_id = save_draft(store, f["scan_id"], d)
        return {"fix_id": fix_id}

    # the LLM draft does not touch the engine, but keep one job at a time for a predictable demo
    return _start_job("draft_fix", job)


class Decision(BaseModel):
    decision: str
    by: str
    note: str = ""


@app.get("/api/fixes/{xid}")
def get_fix(xid: str):
    x = store.get_fix(xid)
    if not x:
        raise HTTPException(404, "no such fix")
    return {"fix": x, "finding": store.get_finding(x["finding_id"])}


@app.post("/api/fixes/{xid}/decision")
def decide_fix(xid: str, d: Decision):
    if READONLY:
        raise HTTPException(503, "read-only deployment: showing a recorded run")
    try:
        return {"fix": decide(store, xid, d.decision, d.by, d.note)}
    except ApprovalError as e:
        raise HTTPException(400, str(e))


@app.post("/api/fixes/{xid}/apply")
def apply_fix(xid: str):
    x = store.get_fix(xid)
    if not x:
        raise HTTPException(404, "no such fix")
    if x["status"] != "approved":
        raise HTTPException(400, f"fix is {x['status']}; approve it first")

    def job(progress):
        r = apply_and_regress(scenario(), adapter(), store, xid, progress=progress)
        return {"fix_id": xid, "status": r["status"]}

    return _start_job("apply_fix", job)


@app.post("/api/engine/reset")
def reset_engine():
    """Load the declared scenario promotions back into the engine (undo an applied fix)."""
    def job(progress):
        h = adapter().load_promotions(scenario().promotions)
        return {"config_hash": h}

    return _start_job("reset_engine", job)


# ------------------------------------------------------------------ report
@app.get("/api/scans/{sid}/report.json")
def report_json(sid: str):
    if not store.get_scan(sid):
        raise HTTPException(404, "no such scan")
    r = build_report(store, sid, scenario())
    if not READONLY:
        write_report(store, sid, scenario())
    return JSONResponse(r)


@app.get("/api/scans/{sid}/report.html", response_class=HTMLResponse)
def report_html(sid: str):
    if not store.get_scan(sid):
        raise HTTPException(404, "no such scan")
    return HTMLResponse(render_html(build_report(store, sid, scenario())))


# ------------------------------------------------------------------ UI
UI_DIR = ROOT / "ui"
app.mount("/static", StaticFiles(directory=UI_DIR), name="static")


@app.get("/", include_in_schema=False)
def index() -> Any:
    return FileResponse(UI_DIR / "index.html")


@app.get("/expert", include_in_schema=False)
def expert() -> Any:
    return FileResponse(UI_DIR / "expert.html")
