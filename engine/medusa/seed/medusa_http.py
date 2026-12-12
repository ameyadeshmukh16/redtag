"""Minimal Medusa v2 HTTP helpers shared by seed and spike scripts."""
from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")

BASE = os.environ.get("MEDUSA_BACKEND_URL", "http://localhost:9000")


class MedusaError(RuntimeError):
    pass


def _check(r: httpx.Response) -> dict:
    if r.status_code >= 400:
        raise MedusaError(f"{r.request.method} {r.request.url} -> {r.status_code}: {r.text[:2000]}")
    return r.json() if r.content else {}


class Admin:
    def __init__(self, email: str | None = None, password: str | None = None):
        email = email or os.environ["MEDUSA_ADMIN_EMAIL"]
        password = password or os.environ["MEDUSA_ADMIN_PASSWORD"]
        tok = _check(httpx.post(f"{BASE}/auth/user/emailpass", json={"email": email, "password": password}))["token"]
        self.c = httpx.Client(base_url=BASE, headers={"Authorization": f"Bearer {tok}"}, timeout=60)

    def get(self, path, **params):
        return _check(self.c.get(path, params=params))

    def post(self, path, body=None, **params):
        return _check(self.c.post(path, json=body or {}, params=params))

    def delete(self, path):
        return _check(self.c.delete(path))


class Store:
    def __init__(self, publishable_key: str | None = None):
        key = publishable_key or os.environ["MEDUSA_PUBLISHABLE_KEY"]
        self.c = httpx.Client(base_url=BASE, headers={"x-publishable-api-key": key}, timeout=60)

    def get(self, path, **params):
        return _check(self.c.get(path, params=params))

    def post(self, path, body=None, **params):
        return _check(self.c.post(path, json=body or {}, params=params))

    def delete(self, path, **params):
        return _check(self.c.delete(path, params=params))


def update_env(key: str, value: str) -> None:
    """Write/replace KEY=value in the local .env (never committed)."""
    env = ROOT / ".env"
    lines = env.read_text().splitlines() if env.exists() else []
    out, found = [], False
    for ln in lines:
        if ln.split("=", 1)[0].strip() == key:
            out.append(f"{key}={value}")
            found = True
        else:
            out.append(ln)
    if not found:
        out.append(f"{key}={value}")
    env.write_text("\n".join(out) + "\n")
    os.environ[key] = value


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, default=str))
