# BUILD_HANDOFF: RedTag (Agent Stack 48)

**For:** Claude Code, building with Ameya.
**Source of truth:** `idea_brief_v3_final.md` (locked). If anything here conflicts with the brief, the brief wins. If a build result contradicts the brief, stop and tell Ameya; the brief gets updated to match reality, never the reverse.
**Hard deadline:** Sun 13 Dec 2026, 21:30 IST (17:00 CET). Feature freeze Sun 16:00 IST. All code must be written inside the build window (started Fri 11 Dec 21:30 IST).
**Builder:** solo. Ameya approves every gate marked GATE.

---

## 0. Rules for Claude Code
1. Build in layers L0, L1, L2, L3. Each layer must end in a working, demoable state. Never start the next layer with the current one broken.
2. Medusa is the only source of truth for money. RedTag never reports a loss Medusa did not return.
3. The LLM suggests only (attack ideas, explanations, fix drafts). It never decides whether a loss is real, whether a fix is valid, or what was verified.
4. Never write the words "certified", "guaranteed", "no exploit exists", "race condition" or "unique" in UI, README or report output. Use the report vocabulary in section 6.
5. Every numeric example in UI, README and demo comes from a recorded engine run, labelled synthetic.
6. Verify every Medusa endpoint and payload against the official docs for the pinned version before coding against it. Do not trust endpoint shapes in this file; they are pointers, not facts.
7. Keep secrets in `.env` only. Never commit `.env`. Commit `.env.example`.
8. Append to `BUILD_LESSONS.md` (section 11) as you go, not only at the end.
9. Commit small and often, with clear messages, to the public repo.

---

## 1. Repo and layout
Public GitHub repo: `ameyadeshmukh16/redtag` (create if missing).

```
redtag/
  README.md
  BUILD_LESSONS.md
  .env.example
  docker-compose.yml          # medusa + postgres (+ redtag api) for local runs
  engine/medusa/              # pinned Medusa app, seed scripts
    seed/                     # catalogue, promotions, declared intent for each scenario
  redtag/
    adapter/base.py           # EngineAdapter interface
    adapter/medusa.py         # Medusa v2 adapter (admin + store API)
    model/rules.py            # Pydantic promotion rule model + catalogue + intent
    probe/                    # semantic probes
    agreement/                # sampled model-to-engine agreement
    search/enumerate.py       # bounded enumeration
    search/z3_model.py        # L2
    execute/runner.py         # local runner + Sandcovery runner behind one interface
    assess/contribution.py
    fix/                      # LLM fix drafts, apply, regression
    report/                   # bounded verification report (JSON + HTML)
    llm/client.py             # provider-agnostic, model from env
    store/db.py               # SQLite evidence store
    api/main.py               # FastAPI
  ui/                         # web UI
  benchmark/                  # L3 hand-seeded scenarios
  mcp/                        # L3 thin MCP tool
  .github/workflows/redtag.yml  # L3 gate
  tests/
```

## 2. Environment (`.env.example`)
```
MEDUSA_BACKEND_URL=http://localhost:9000
MEDUSA_ADMIN_EMAIL=
MEDUSA_ADMIN_PASSWORD=
MEDUSA_PUBLISHABLE_KEY=
DATABASE_URL=postgres://...        # Medusa's database
REDTAG_DB_PATH=./redtag.db
LLM_PROVIDER=anthropic             # or openai
LLM_API_KEY=
LLM_MODEL=
SANDCOVERY_API_KEY=
REDTAG_RUNNER=local                # local | sandcovery
```

---

## 3. L0 Spikes (target Sat ~19:00 IST). Do these first, in this order.

| # | Spike | Pass condition | Fallback if it fails |
|---|---|---|---|
| S1 | Medusa pinned | Latest stable Medusa v2 (2.11.0 or later) running locally with Postgres; admin login works; exact version written to `STATUS` and README | Try previous stable minor. If Medusa cannot run in 90 min, stop and tell Ameya (brief fallback is a labelled reference engine, needs his approval) |
| S2 | Catalogue and promotions via API | Region in INR, body lotion ₹500, P1 buy 2 get 1 (buyget, automatic), P2 ₹300 off with a cart-total rule ≥ ₹1,500 (standard, automatic), all created by a seed script through the admin API | Create via admin UI once, then export; note in lessons |
| S3 | **Worked-example GATE** | Cart with 3 lotions; capture full cart response and adjustment lines to `evidence/s3_worked_example.json`. Report the numbers to Ameya | If P2 is not applied, try the alternative realistic misconfigurations in brief section 7 (rule on another total attribute; two automatic promotions meant to be exclusive). Ameya picks the demo finding. Never force numbers |
| S4 | Single call vs across calls | Same basket built in one update vs item-by-item; record whether adjustments differ | Record result only |
| S5 | Sandcovery | Python SDK: create, exec, destroy; measure cold start; check whether Medusa can be reached from inside a sandbox (preview URL or public URL) | Runner stays `local` (asyncio pool); Sandcovery used only for parallel clients in L2, or dropped with a note |
| S6 | BoxLite | Hello-world FastAPI deployed on BoxLite Cloud with a public HTTPS URL | Any free host; note in lessons |
| S7 | Order completion | Can a cart be completed to an order via API (shipping option + system payment provider)? Needed for the L2 in-flight test | In-flight test measures promotion application only and says so, or moves to limitations |

**GATE L0:** show Ameya S3 output and the spike table filled in. Do not start L1 until he confirms the demo finding.

---

## 4. L1 Vertical slice (target Sun ~02:00 IST). Must ship.

| Step | Build | Acceptance criteria |
|---|---|---|
| 1 | `EngineAdapter` interface: `get_version`, `export_config`, `create_cart(items)`, `get_cart_totals(cart)`, `apply_config_change(change)`, `snapshot()/restore()` or reset | Medusa adapter implements all; unit tests against live local Medusa |
| 2 | Rule model (Pydantic): catalogue with cost per SKU, promotions, declared intent (known-good baskets with expected adjustments), campaign policy (soft or hard cap), bounds | Seed scenario loads; config hash (SHA-256 of normalised export) stable across runs |
| 3 | Probes | At least: threshold before or after buy-get; single vs across calls; rounding on a non-round price. Output: learned semantics table stored with evidence |
| 4 | Bounded enumeration | All baskets within bounds (e.g. up to 6 units per SKU, up to 20 items) for the scenario SKUs; deterministic order |
| 5 | Execute (local runner) | Each basket runs on Medusa; stored: request, full response, adjustment lines, timestamps, engine version, config hash |
| 6 | Contribution | Formula: paid − cost of goods − cost of free goods − declared reward liabilities. Unit tested with the worked example |
| 7 | Findings | Finding = engine-confirmed basket where contribution differs from declared intent and falls below the margin floor. Intended vs engine receipt shown side by side |
| 8 | Fix draft | LLM drafts the smallest config change as structured JSON (validated by Pydantic); shown to user with plain-language explanation |
| 9 | Human approval | UI approve or reject; approval stored with timestamp |
| 10 | Apply and regress | Change applied via adapter; replay all failing baskets (must no longer lose) and all known-good baskets (must still match expected adjustments). Status: `fixed`, `candidate_change` (no declared intent), or `exploit_blocked_intent_regression_failed` |
| 11 | Report v0 | JSON + HTML, fields from section 6; search labelled heuristic for anything not covered by Z3 yet |
| 12 | UI | Pages: scenario overview, run scan (progress), findings with receipt view, fix approval with regression results, report |
| 13 | Deploy | UI and API live on BoxLite with a public URL. Medusa reachable by the API (co-hosted or tunnelled). If live Medusa cannot be hosted, the URL shows the last recorded run plus a "run live" button that works when the engine is up; say so on the page |

**L1 done when:** one finding confirmed on Medusa with evidence, one approved fix passing both regressions, report v0 generated, URL live. **GATE:** Ameya reviews a screen recording or the live URL.

---

## 5. L2 Depth (target Sun ~12:00 IST)

| Step | Build | Acceptance criteria |
|---|---|---|
| 1 | Z3 model of the modelled subset (buy-get, cart-total threshold, fixed and percentage off, using semantics learned by probes) | For the scenario, Z3 returns the minimum-contribution basket within bounds; that basket is replayed on Medusa and agrees |
| 2 | Exhaustive-within-bounds claim | Report marks order-of-operations class "exhaustive in model within bounds" only when Z3 returned unsat for "contribution below floor" after the fix |
| 3 | Sampled model-to-engine agreement | Generators: random, boundary (around thresholds), adversarial (near Z3 optimum). Report: counts per generator and class, agreement rate, every disagreement with both outputs |
| 4 | In-flight redemption exposure test | Promotion with usage budget 100; N parallel carts (Sandcovery runners or local pool); record per cart: created, promotion applied, budget used value, order completed. Classify against declared policy: expected in-flight validity / policy mismatch / enforcement failure. Repeat 3 runs, report range. If S7 failed, measure applications only and label it |
| 5 | LLM attack hypotheses | LLM proposes attack families from the config; each becomes enumerated or Z3 candidates; source tagged "LLM idea" in evidence |
| 6 | Coverage matrix in report | Six classes from brief 5.2 with status implemented, partial, unsupported |

**GATE:** Ameya checks the in-flight classification wording before it goes in the demo. If unreliable, it moves to limitations.

---

## 6. Report vocabulary and fields
Fields: engine and exact version; adapter version; config hash; declared intent used; supported rule types; unsupported semantics; bounds; per class exhaustive (in model, within bounds) or heuristic; replay status per finding; fix status per finding; sampled agreement (cases, generators, classes, rate, disagreements); not covered classes; run time and cost.
Allowed phrases: "confirmed on Medusa vX.Y.Z", "exhaustive within the modelled subset and stated bounds", "sampled agreement", "not covered in this scan", "candidate change", "exploit blocked; business intent regression failed".
Money: three separate numbers, never summed: confirmed loss per reproduced basket; maximum exposure within tested limits; estimated campaign exposure under a stated demand model (L3, labelled assumption).

## 7. L3 Breadth (target Sun 16:00 IST). Each item ships only if it passes; otherwise it goes to the roadmap slide.

| Item | Acceptance criteria |
|---|---|
| Reversals (partial return, free gift recovery) | One scenario run end to end on Medusa against a declared return policy, or marked unsupported |
| Campaign exposure estimate | Demand model parameters visible in UI; number labelled as an estimate |
| Benchmark | About 20 hand-seeded scenarios; report detected, missed, false positives (defined in brief section 9), % reproduced on engine, time and cost per scan; README states hand-seeded |
| MCP tool | One tool `redtag_scan(scenario)` returning report JSON; tested from an MCP client |
| GitHub Action | On change to a promotion seed file, runs a scan and posts the report summary; fails the check on unfixed findings |
| Polish | README with architecture diagram, setup, demo steps, limitations; tests green; Docker compose up works from clean |

## 8. Cut list (cut in this order if behind)
1. GitHub Action
2. MCP tool
3. Campaign exposure estimate
4. Reversals class
5. Benchmark size (keep at least 8 scenarios)
6. LLM attack hypotheses (keep enumeration + Z3)
7. In-flight test (move to limitations)
Never cut: engine-confirmed finding, positive-intent regression, honest report, live URL.

## 9. Risks to watch first
- Medusa setup time and API shapes (S1, S2, S7).
- S3 outcome may change the demo finding.
- Hosting Medusa publicly for the demo URL.
- Sandcovery reaching a local Medusa (S5).
- Z3 model drifting from Medusa: agreement section must show it.

## 10. Demo script (record after freeze, about 3 minutes)
Follow brief section 8 exactly. Narration says "on Medusa v2" and shows the pinned version on screen. All numbers come from the recorded run.

## 11. BUILD_LESSONS.md (append during and after the build)
For each entry: date-time, layer, what broke or took longer than expected, root cause, what fixed it, time lost, what to reuse next hackathon. Add a final section: what we would do differently, which registry concepts were used, and candidate new registry concepts (for example delta of solver model vs engine, bounded verification, positive-intent regression).
