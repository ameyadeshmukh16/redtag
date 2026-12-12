"""S5: Sandcovery create / exec / destroy, cold start timing, egress, tooling in default image."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from medusa_http import ROOT, dump  # noqa: E402  (also loads .env)

from sandcovery import Sandcovery  # noqa: E402


def as_dict(obj):
    for attr in ("model_dump", "to_dict", "dict"):
        if hasattr(obj, attr):
            try:
                return getattr(obj, attr)()
            except Exception:
                pass
    return getattr(obj, "__dict__", str(obj))


def main():
    out = {"steps": []}
    with Sandcovery(os.environ["SANDCOVERY_API_KEY"]) as sc:
        t0 = time.monotonic()
        sb = sc.sandboxes.create(ttl_seconds=600)
        t_create = time.monotonic() - t0
        out["sandbox"] = {k: v for k, v in as_dict(sb).items() if "key" not in k.lower()} if isinstance(as_dict(sb), dict) else as_dict(sb)
        out["create_s"] = round(t_create, 2)
        try:
            cmds = [
                "uname -a",
                "python3 --version || true",
                "node --version || true",
                "curl -sS -o /dev/null -w '%{http_code}' https://example.com || wget -qO- https://example.com | head -c 50 || true",
            ]
            t1 = time.monotonic()
            for i, cmd in enumerate(cmds):
                r = sc.sandboxes.exec(sb.id, cmd)
                if i == 0:
                    out["first_exec_s"] = round(time.monotonic() - t1, 2)
                out["steps"].append({"cmd": cmd, "exit_code": r.exit_code, "stdout": (r.stdout or "")[:500], "stderr": (getattr(r, "stderr", "") or "")[:500]})
            # 10 sequential execs to estimate per-call overhead
            t2 = time.monotonic()
            for _ in range(5):
                sc.sandboxes.exec(sb.id, "true")
            out["exec_overhead_s"] = round((time.monotonic() - t2) / 5, 3)
        finally:
            sc.sandboxes.destroy(sb.id)
            out["destroyed"] = True
    out["total_s"] = round(time.monotonic() - t0, 2)
    dump(ROOT / "evidence" / "s5_sandcovery.json", out)
    for k in ("create_s", "first_exec_s", "exec_overhead_s", "total_s"):
        print(k, out.get(k))
    for s in out["steps"]:
        print(s["exit_code"], s["cmd"][:40], "->", s["stdout"].strip()[:120], s["stderr"].strip()[:120])
    print("provider:", {k: out["sandbox"].get(k) for k in ("provider", "slug", "status", "image") if isinstance(out["sandbox"], dict)})


if __name__ == "__main__":
    main()
