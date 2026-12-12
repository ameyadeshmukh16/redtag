"""S6: deploy a hello-world FastAPI on BoxLite Cloud and get a public HTTPS URL.

The boxlite SDK ships Linux/macOS wheels only, so run inside a Linux container:
  docker run --rm -v <repo>:/w -w /w python:3.12-slim sh -c "pip install -q boxlite python-dotenv httpx && python engine/medusa/seed/spike_s6_boxlite.py"
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

import boxlite

ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")
NAME = "redtag-hello"


async def main():
    out = {"steps": []}
    rt = boxlite.Boxlite.rest(
        boxlite.BoxliteRestOptions(
            url=os.environ.get("BOXLITE_REST_URL") or "https://api.boxlite.ai",
            credential=boxlite.ApiKeyCredential(os.environ["BOXLITE_API_KEY"]),
        )
    )
    try:
        await rt.remove(NAME, force=True)
    except Exception:
        pass
    t0 = time.monotonic()
    box = await rt.create(
        boxlite.BoxOptions(
            image="python:3.12-slim",
            auto_stop=0,
            auto_delete=0,
            detach=True,
            network=boxlite.NetworkSpec(inbound=boxlite.InboundNetworkSpec(mode="enabled")),
        ),
        name=NAME,
    )
    await box.start()
    out["create_start_s"] = round(time.monotonic() - t0, 2)

    async def run(cmd: str):
        ex = await box.exec("sh", args=["-c", cmd])
        stdout = await _read(ex.stdout())
        stderr = await _read(ex.stderr())
        code = await ex.wait()
        code = getattr(code, "exit_code", code)
        out["steps"].append({"cmd": cmd, "exit": code, "stdout": stdout[-400:], "stderr": stderr[-400:]})
        return code

    # copy_in left null bytes in a .py file (S6 first run); write via base64 through exec instead.
    import base64

    await box.copy_in(str(ROOT / "deploy" / "hello" / "main.py"), "/workspace/copied_main.py")
    await run("ls -la /workspace/copied_main.py; od -c /workspace/copied_main.py | head -3")
    src = base64.b64encode((ROOT / "deploy" / "hello" / "main.py").read_bytes()).decode()
    await run(f"mkdir -p /app && echo {src} | base64 -d > /app/main.py && head -2 /app/main.py")

    t1 = time.monotonic()
    await run("pip install -q fastapi uvicorn 2>&1 | tail -2")
    out["pip_s"] = round(time.monotonic() - t1, 2)
    await run("cd /app && nohup python -m uvicorn main:app --host 0.0.0.0 --port 8080 > /tmp/uv.log 2>&1 & sleep 3; cat /tmp/uv.log")
    await run("python -c \"import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8080/').read())\"")

    tunnel = await box.network.tunnel(("127.0.0.1", 8080))
    uri = tunnel.uri() if callable(getattr(tunnel, "uri", None)) else str(tunnel)
    out["tunnel_uri"] = uri
    # Check the URL from outside the box several times: is it reusable, or one-shot?
    checks = []
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
        for i in range(3):
            try:
                r = await c.get(uri)
                checks.append({"try": i, "status": r.status_code, "body": r.text[:200]})
            except Exception as e:
                checks.append({"try": i, "error": str(e)[:200]})
            await asyncio.sleep(2)
    out["external_checks"] = checks
    try:
        out["domains"] = str(await rt.domains.list())[:800]
    except Exception as e:
        out["domains"] = f"error: {e}"[:300]
    out["total_s"] = round(time.monotonic() - t0, 2)
    (ROOT / "evidence" / "s6_boxlite.json").write_text(json.dumps(out, indent=2, default=str))
    print(json.dumps(out, indent=2, default=str))


async def _read(stream):
    if stream is None:
        return ""
    chunks = []
    try:
        async for chunk in stream:
            chunks.append(chunk if isinstance(chunk, str) else chunk.decode(errors="replace"))
    except TypeError:
        return str(stream)
    return "".join(chunks)


if __name__ == "__main__":
    asyncio.run(main())
