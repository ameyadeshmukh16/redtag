"""Benchmark LLM models on RedTag's real fix-draft prompt, one model per request (no fallback).

Free models change availability daily. Run this before a demo to pick LLM_MODEL / LLM_FALLBACK_MODELS:
  python -m redtag.llm.bench                         # current chain plus every :free model OpenRouter lists
  python -m redtag.llm.bench a:free,b:free --trials 3
Needs a completed scan with a finding in the local store (run `python -m redtag.scan` first).
"""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
from dotenv import load_dotenv

from redtag.api import main as api
from redtag.fix.draft import SYSTEM, build_prompt, validate_changeset
from redtag.llm.client import LLMClient, extract_json
from redtag.model.rules import ChangeSet


def free_models() -> list[str]:
    data = httpx.get("https://openrouter.ai/api/v1/models", timeout=30).json()["data"]
    return [m["id"] for m in data if m["id"].endswith(":free")]


def main():
    load_dotenv(api.ROOT / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="?", help="comma list; default: current chain + all :free models")
    ap.add_argument("--trials", type=int, default=2)
    a = ap.parse_args()
    base = LLMClient.from_env()
    models = a.models.split(",") if a.models else list(dict.fromkeys(base.model_chain + free_models()))

    sc = api.scenario()
    scan = next(s for s in api.store.list_scans(50) if s["status"] == "completed" and api.store.list_findings(s["id"]))
    f = api.store.list_findings(scan["id"])[0]
    prompt = build_prompt(sc, f, sc.engine_config(), api._semantics(scan["id"]))
    sys_msg = (f"{SYSTEM}\n\nRespond with ONE JSON object only, no prose, no markdown fences. It must validate against "
               f"this JSON Schema:\n{json.dumps(ChangeSet.model_json_schema())}")

    def trial(model: str):
        c = LLMClient.from_env()
        t0 = time.monotonic()
        try:
            cs = ChangeSet.model_validate(extract_json(c.complete(sys_msg, prompt, model=model)))
            errs = validate_changeset(sc, sc.engine_config(), cs)[1]
            res = "valid" if not errs else f"invalid change: {errs[0][:60]}"
            what = json.dumps([{k: v for k, v in ch.model_dump().items() if v not in (None, [], {})} for ch in cs.changes])
        except Exception as e:
            res, what = f"{type(e).__name__}: {str(e)[:100]}", ""
        return model, round(time.monotonic() - t0, 1), res, what[:120]

    rows = []
    with ThreadPoolExecutor(4) as ex:
        for r in ex.map(trial, [m for m in models for _ in range(a.trials)]):
            rows.append(r)
            print(" | ".join(map(str, r)), flush=True)
    print("\nSummary (valid / trials, median seconds of valid replies):")
    for m in models:
        mine = [r for r in rows if r[0] == m]
        ok = sorted(r[1] for r in mine if r[2] == "valid")
        print(f"  {m}: {len(ok)}/{len(mine)}" + (f", {ok[len(ok) // 2]} s" if ok else ""))


if __name__ == "__main__":
    main()
