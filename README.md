# RedTag

RedTag is an independent promotion assurance layer. It searches systematically for harmful interactions in a promotion configuration, reproduces every finding on the target promotion engine, and produces reproducible evidence and a bounded verification report before release.

**Hackathon implementation:** this build demonstrates engine-backed promotion assurance against **Medusa v2** (the pinned version is recorded in [STATUS.md](STATUS.md) and in every report). Connecting to another promotion platform needs an adapter written for that platform.

> All catalogue, cost and promotion data in this repo is synthetic and illustrative.

Built for Agent Stack 48 (Track 01, Specialized AI Agents).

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

## Status
Work in progress. See [STATUS.md](STATUS.md) for spike results and [BUILD_LESSONS.md](BUILD_LESSONS.md) for build notes.

## Docs
- [Idea brief (source of truth)](docs/idea_brief_v3_final.md)
- [Build handoff](docs/BUILD_HANDOFF.md)
