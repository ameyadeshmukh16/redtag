# RedTag

RedTag is an independent promotion assurance layer. It searches systematically for harmful interactions in a promotion configuration, reproduces every finding on the target promotion engine, and produces reproducible evidence and a bounded verification report before release.

**Hackathon implementation:** this build demonstrates engine-backed promotion assurance against **Medusa v2** (the pinned version is recorded in [STATUS.md](STATUS.md) and in every report). Connecting to another promotion platform needs an adapter written for that platform.

> All catalogue, cost and promotion data in this repo is synthetic and illustrative.

Built for Agent Stack 48 (Track 01, Specialized AI Agents).

## Live demo

**https://8080-d-555850507448616c56376c4a.proxy.boxlite.ai** (RedTag app box)

Fully hosted on [BoxLite](https://boxlite.ai): one box runs Postgres + Medusa v2.23.2, the other runs RedTag, which
drives Medusa over its REST API. The OpenRouter key is a BoxLite Secret, so it is injected by the host proxy and never
enters the box. Deploy script: `deploy/boxlite/deploy.py` (details in `deploy/boxlite/deployment.json`).
Synthetic data only.

## Run locally
```bash
docker compose up -d postgres                       # Postgres for Medusa
cd engine/medusa/app/apps/backend && npx medusa develop   # Medusa v2.23.2 on :9000
python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"
cp .env.example .env                                # fill in Medusa admin + OpenRouter key
python engine/medusa/seed/seed.py                   # region, catalogue, promotions via the admin API
uvicorn redtag.api.main:app --port 8080             # UI at http://localhost:8080
```
CLI: `python -m redtag.scan` runs a scan; `python -m redtag.report latest` writes the bounded verification report.

## How it works
```
 promotion config ──► probe engine semantics ──► search ──────────────► replay on Medusa ──► report
 (Medusa admin API)   (threshold basis, order,   bounded enumeration    every finding and      bounded verification
                       rounding, split calls)    + Z3 model             witness, fresh cart    report (HTML + JSON)
                                                 + LLM attack ideas            │
                                                                               ▼
                                         AI-drafted fix ──► human approves ──► apply ──► regression
                                                                                         (failing basket, known-good,
                                                                                          bounds sweep, Z3 re-check;
                                                                                          rollback on failure)
```
- **Medusa is the only source of truth for money.** Every number in a finding comes from a real Medusa cart.
- **Z3 model** of the promotion stage (buy-get, then standard promotions in the order the probes learned from the engine).
  When Z3 finds no loss-making basket and Medusa agrees on the replayed witness, the report says
  "exhaustive within the modelled subset and stated bounds"; otherwise the result is labelled heuristic.
- **Sampled agreement** (random, boundary, adversarial baskets) checks the model against Medusa, and every disagreement is listed.
- **The LLM only suggests**: attack hypotheses (run on the engine, tagged "LLM idea") and fix drafts (a human approves, then they are re-checked on Medusa).
- **In-flight test**: many carts hold a capped code at once, then all check out; results are labelled
  expected in-flight validity / policy mismatch / enforcement failure.

## Limitations
- One engine (Medusa v2.23.2). Another platform needs its own adapter.
- The Z3 model covers buy-get and standard promotions (each / across / order) with cart-total rules. Anything else falls back
  to basket enumeration only, and the report says so in its coverage matrix.
- Claims hold only within the stated quantity bounds and the scenario's catalogue.
- The in-flight test covers the usage limit only. It was run on a local Medusa; the hosted demo does not expose it.
- Scenarios are synthetic (a one-product worked example and a two-product scenario).

## Status
See [STATUS.md](STATUS.md) for layer status and spike results and [BUILD_LESSONS.md](BUILD_LESSONS.md) for build notes.

## Docs
- [Idea brief (source of truth)](docs/idea_brief_v3_final.md)
- [Build handoff](docs/BUILD_HANDOFF.md)
