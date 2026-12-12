"""Deploy RedTag fully hosted on BoxLite: an engine box (Postgres + Medusa) and an app box (RedTag).

Runs inside the local SDK image (the boxlite SDK has no Windows wheel):
  docker build -t redtag-boxctl -f deploy/boxlite/Dockerfile.ctl deploy/boxlite
  docker run --rm -v <repo>:/w redtag-boxctl python deploy/boxlite/deploy.py up [--sha <commit>]
  ... deploy.py status | stop <box> | start
  ... deploy.py readonly [--no-record]   after the deadline: record a clean run, app read-only, engine box stopped
  ... deploy.py live                     undo readonly

Both boxes git-clone the public repo at a pinned commit, so no files are copied in (copy_in corrupts files, S6).
Secrets: the OpenRouter key is a BoxLite Secret (injected into HTTPS headers by the host proxy, never inside the
box); the Medusa admin login goes in box env. Nothing secret is printed or written to deployment.json.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import secrets as pysecrets
import subprocess
import time
from pathlib import Path

import boxlite
import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
ENV = dotenv_values(ROOT / ".env")
REPO = "https://github.com/ameyadeshmukh16/redtag"
OUT = ROOT / "deploy" / "boxlite" / "deployment.json"
ENGINE, APP = "redtag-medusa", "redtag-app"
RUNTIME_KEYS = ("LLM_PROVIDER", "LLM_MODEL", "LLM_FALLBACK_MODELS", "LLM_MAX_TOKENS", "LLM_REASONING_EFFORT",
                "LLM_TIMEOUT_S", "LLM_BUDGET_S")


def runtime():
    return boxlite.Boxlite.rest(boxlite.BoxliteRestOptions(
        url=ENV.get("BOXLITE_REST_URL") or "https://api.boxlite.ai",
        credential=boxlite.ApiKeyCredential(ENV["BOXLITE_API_KEY"])))


async def _read(stream):
    if stream is None:
        return ""
    out = []
    async for chunk in stream:
        out.append(chunk if isinstance(chunk, str) else chunk.decode(errors="replace"))
    return "".join(out)


async def sh(box, cmd: str, quiet=False) -> tuple[int, str]:
    ex = await box.exec("sh", args=["-c", cmd])
    so, se = await asyncio.gather(_read(ex.stdout()), _read(ex.stderr()))
    code = await ex.wait()
    code = getattr(code, "exit_code", code)
    if not quiet:
        print(f"  $ {cmd[:90]}\n    -> exit {code}: {(so + se).strip()[-600:]}")
    return code, so + se


async def sh_long(box, cmd: str, marker: str, log: str, timeout_s=1500) -> None:
    """Run a long command detached (exec calls are not built for 10-minute waits) and poll its log."""
    await sh(box, f"nohup sh -c '{cmd}; echo EXIT=$?' > {log} 2>&1 &", quiet=True)
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        await asyncio.sleep(10)
        _, tail = await sh(box, f"tail -c 1500 {log}", quiet=True)
        if marker in tail:
            print(f"  {marker} after {time.monotonic() - t0:.0f} s")
            return
        if "EXIT=" in tail:
            raise RuntimeError(f"{cmd} failed:\n{tail[-1500:]}")
        print(f"  … {time.monotonic() - t0:.0f} s: {tail.strip().splitlines()[-1][:120] if tail.strip() else ''}")
    raise TimeoutError(cmd)


def clone_cmd(sha: str) -> str:
    return (f"(command -v git >/dev/null || (apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git ca-certificates >/dev/null)) && "
            f"(test -d /srv/redtag/.git || git clone -q {REPO} /srv/redtag) && cd /srv/redtag && "
            f"git fetch -q origin && git checkout -q {sha} && git log --oneline -1")


async def get_or_create(rt, name: str, **opts):
    try:
        info = await rt.get_info(name)
    except Exception:
        info = None
    if info is not None:
        box = await rt.get(name)
        if not info.state.running:
            await box.start()
        print(f"[{name}] reusing box")
        return box, False
    box = await rt.create(boxlite.BoxOptions(
        auto_stop=0, auto_delete=0, detach=True, disk_size_gb=10,
        network=boxlite.NetworkSpec(inbound=boxlite.InboundNetworkSpec(mode="enabled")), **opts), name=name)
    await box.start()
    print(f"[{name}] created")
    return box, True


async def tunnel(box, port: int) -> str:
    t = await box.network.tunnel(("127.0.0.1", port))
    return (t.uri() if callable(getattr(t, "uri", None)) else str(t)).rstrip("/")


async def wait_url(url: str, path: str, tries=30) -> int:
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
        for _ in range(tries):
            try:
                r = await c.get(url + path)
                if r.status_code < 500:
                    return r.status_code
            except Exception:
                pass
            await asyncio.sleep(3)
    return 0


async def up(sha: str):
    rt = runtime()
    t0 = time.monotonic()
    state = {"commit": sha, "repo": REPO}

    # ---- engine box
    engine_env = [
        ("DATABASE_URL", "postgres://medusa:medusa@127.0.0.1:5432/medusa"),
        ("JWT_SECRET", pysecrets.token_hex(24)), ("COOKIE_SECRET", pysecrets.token_hex(24)),
        ("STORE_CORS", "http://localhost"), ("ADMIN_CORS", "http://localhost"), ("AUTH_CORS", "http://localhost"),
        ("MEDUSA_DISABLE_ADMIN", "true"), ("NODE_OPTIONS", "--max-old-space-size=1536"),
        ("MEDUSA_ADMIN_EMAIL", ENV["MEDUSA_ADMIN_EMAIL"]), ("MEDUSA_ADMIN_PASSWORD", ENV["MEDUSA_ADMIN_PASSWORD"]),
    ]
    eng, new = await get_or_create(rt, ENGINE, image="node:22-bookworm-slim", cpus=1, memory_mib=2048, env=engine_env)
    await sh(eng, clone_cmd(sha))
    code, _ = await sh(eng, "test -f /srv/medusa_version", quiet=True)
    if code != 0:
        await sh_long(eng, "sh /srv/redtag/deploy/boxlite/medusa_box.sh setup", "SETUP_DONE", "/srv/setup.log")
    await sh_long(eng, "sh /srv/redtag/deploy/boxlite/medusa_box.sh start", "START_DONE", "/srv/start.log", 400)
    _, version = await sh(eng, "cat /srv/medusa_version", quiet=True)
    medusa_url = await tunnel(eng, 9000)
    print(f"[{ENGINE}] Medusa {version.strip()} at {medusa_url} -> /health {await wait_url(medusa_url, '/health')}")
    state.update(medusa_url=medusa_url, medusa_version=version.strip())

    # ---- app box
    llm_key = (ENV.get("LLM_API_KEY") or "").strip()
    provider = (ENV.get("LLM_PROVIDER") or "openrouter").strip()
    app_env = [
        ("MEDUSA_BACKEND_URL", medusa_url),
        ("MEDUSA_ADMIN_EMAIL", ENV["MEDUSA_ADMIN_EMAIL"]), ("MEDUSA_ADMIN_PASSWORD", ENV["MEDUSA_ADMIN_PASSWORD"]),
        ("MEDUSA_VERSION", version.strip()),
        ("MEDUSA_VERSION_SOURCE", "installed @medusajs/medusa on the BoxLite engine box (read at deploy)"),
        ("REDTAG_DB_PATH", "/srv/data/redtag.db"), ("REDTAG_WORKERS", "3"),
        ("SSL_CERT_FILE", "/etc/ssl/certs/ca-certificates.crt"),
    ]
    secret_list = []
    if llm_key and provider == "openrouter":
        secret_list.append(boxlite.Secret(name="openrouter", value=llm_key, hosts=["openrouter.ai"],
                                          headers={"Authorization": "Bearer {value}"}))
        app_env.append(("LLM_API_KEY", "<BOXLITE_SECRET:openrouter>"))
    app, _ = await get_or_create(rt, APP, image="python:3.12-slim", cpus=1, memory_mib=1024, env=app_env,
                                 secrets=secret_list)
    await sh(app, clone_cmd(sha))
    await write_runtime_env(app, medusa_url, readonly=False)
    await sh_long(app, "sh /srv/redtag/deploy/boxlite/redtag_box.sh setup", "SETUP_DONE", "/srv/setup.log", 900)
    await sh_long(app, "sh /srv/redtag/deploy/boxlite/redtag_box.sh seed", "SEED_DONE", "/srv/seedrun.log", 600)
    await sh_long(app, "sh /srv/redtag/deploy/boxlite/redtag_box.sh start", "START_DONE", "/srv/start.log", 120)
    app_url = await tunnel(app, 8080)
    print(f"[{APP}] RedTag at {app_url} -> /api/health {await wait_url(app_url, '/api/health')}")
    state.update(app_url=app_url, deployed_in_s=round(time.monotonic() - t0), deployed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    OUT.write_text(json.dumps(state, indent=2))
    print(json.dumps(state, indent=2))


async def write_runtime_env(app, medusa_url: str, readonly: bool) -> None:
    """Non-secret runtime settings, exported by redtag_box.sh start. Box env is fixed at creation and recreating
    the box would change its public URL, so anything that can change (LLM chain, engine URL, read-only) goes here."""
    lines = [f"{k}={ENV[k]}" for k in RUNTIME_KEYS if ENV.get(k)] + [f"MEDUSA_BACKEND_URL={medusa_url}"]
    if readonly:
        lines.append("REDTAG_READONLY=1")
    text = "\n".join(lines) + "\n"
    await sh(app, f"echo {base64.b64encode(text.encode()).decode()} | base64 -d > /srv/runtime.env && cut -d= -f1 /srv/runtime.env | tr '\\n' ' '")


async def record_run(app_url: str) -> dict:
    """One clean end-to-end run on the live engine, so the read-only site shows a complete story:
    reset -> scan -> AI draft (ready-made threshold change if the AI is unavailable) -> approve -> prove."""
    async with httpx.AsyncClient(base_url=app_url, timeout=180) as c:
        async def job(path, body=None):
            r = await c.post(path, json=body)
            r.raise_for_status()
            jid = r.json()["job_id"]
            while True:
                j = (await c.get(f"/api/jobs/{jid}")).json()
                if j["status"] != "running":
                    return j
                await asyncio.sleep(1)

        assert (await job("/api/engine/reset"))["status"] == "done"
        scan = await job("/api/scans")
        assert scan["status"] == "done", scan["error"]
        f = (await c.get("/api/story")).json()["scan"]["findings"][0]
        d = await job(f"/api/findings/{f['id']}/fixes", {"mode": "llm"})
        if d["status"] == "done":
            fix_id, source = d["result"]["fix_id"], "ai"
        else:
            cs = {"changes": [{"op": "update_promotion_rule", "promotion": f["unexpected_promotions"][0],
                               "attribute": "subtotal", "new_values": ["2000"]}],
                  "explanation": "Raise the threshold so a basket that only spends ₹1,000 after the free item no longer qualifies."}
            fix_id, source = (await c.post(f"/api/findings/{f['id']}/fixes", json={"mode": "manual", "changeset": cs})).json()["fix"]["id"], "ready-made"
        (await c.post(f"/api/fixes/{fix_id}/decision", json={"decision": "approve", "by": "RedTag demo"})).raise_for_status()
        a = await job(f"/api/fixes/{fix_id}/apply")
        out = {"scan_id": scan["result"]["scan_id"], "fix_id": fix_id, "fix_source": source, "fix_status": a["result"]["status"]}
        print("  recorded run:", out)
        return out


async def readonly_mode(record: bool = True):
    """After the deadline: keep the app box serving the last recorded run, stop the engine box (≈ $0.08/h saved)."""
    rt = runtime()
    state = json.loads(OUT.read_text())
    if record:
        state["recorded_run"] = await record_run(state["app_url"])
    app = await rt.get(APP)
    await write_runtime_env(app, state["medusa_url"], readonly=True)
    await sh_long(app, "sh /srv/redtag/deploy/boxlite/redtag_box.sh start", "START_DONE", "/srv/start.log", 120)
    await (await rt.get(ENGINE)).stop()
    print(f"[{ENGINE}]", (await rt.get_info(ENGINE)).state.status)
    async with httpx.AsyncClient(base_url=state["app_url"], timeout=60) as c:
        s = (await c.get("/api/story")).json()
        blocked = (await c.post("/api/scans")).status_code
    print(f"[{APP}] readonly={s['readonly']} engine_online={s['engine']['online']} scan={s['scan'] and s['scan']['id']} "
          f"POST /api/scans -> {blocked}")
    state.update(mode="readonly", mode_changed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    OUT.write_text(json.dumps(state, indent=2))


async def live_mode():
    """Undo readonly: start the engine box and Medusa, point the app at the engine's current URL, leave read-only."""
    rt = runtime()
    state = json.loads(OUT.read_text())
    eng = await rt.get(ENGINE)
    if not (await rt.get_info(ENGINE)).state.running:
        await eng.start()
    await sh_long(eng, "sh /srv/redtag/deploy/boxlite/medusa_box.sh start", "START_DONE", "/srv/start.log", 400)
    medusa_url = await tunnel(eng, 9000)
    print(f"[{ENGINE}] {medusa_url} -> /health {await wait_url(medusa_url, '/health')}"
          + ("" if medusa_url == state["medusa_url"] else " (URL changed after restart)"))
    app = await rt.get(APP)
    await write_runtime_env(app, medusa_url, readonly=False)
    await sh_long(app, "sh /srv/redtag/deploy/boxlite/redtag_box.sh start", "START_DONE", "/srv/start.log", 120)
    async with httpx.AsyncClient(base_url=state["app_url"], timeout=60) as c:
        e = (await c.get("/api/story")).json()["engine"]
    print(f"[{APP}] engine_online={e['online']} matches_declared={e.get('matches_declared')}")
    state.update(medusa_url=medusa_url, mode="live", mode_changed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    OUT.write_text(json.dumps(state, indent=2))


async def status():
    rt = runtime()
    for b in await rt.list_info():
        print(b.name, b.state.status, f"{b.cpus} vCPU", f"{b.memory_mib} MiB")


async def stop(name: str):
    rt = runtime()
    await (await rt.get(name)).stop()
    print(name, (await rt.get_info(name)).state.status)


async def start_all():
    """Restart processes after a box stop (box state and data persist on disk)."""
    rt = runtime()
    for name, script in ((ENGINE, "medusa_box.sh"), (APP, "redtag_box.sh")):
        box = await rt.get(name)
        if not (await rt.get_info(name)).state.running:
            await box.start()
        await sh_long(box, f"sh /srv/redtag/deploy/boxlite/{script} start", "START_DONE", "/srv/start.log", 400)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["up", "status", "stop", "start", "readonly", "live"])
    ap.add_argument("name", nargs="?")
    ap.add_argument("--sha")
    ap.add_argument("--no-record", action="store_true", help="readonly: keep the current last run instead of recording a fresh one")
    a = ap.parse_args()
    if a.cmd == "up":
        sha = a.sha or subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        asyncio.run(up(sha))
    elif a.cmd == "status":
        asyncio.run(status())
    elif a.cmd == "stop":
        asyncio.run(stop(a.name))
    elif a.cmd == "readonly":
        asyncio.run(readonly_mode(record=not a.no_record))
    elif a.cmd == "live":
        asyncio.run(live_mode())
    else:
        asyncio.run(start_all())
