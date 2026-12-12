# STATUS

**Pinned engine:** Medusa v2 **2.23.2** (all `@medusajs/*` packages pinned to 2.23.2 in `engine/medusa/app/apps/backend/package.json`), Postgres 16 (docker compose), Node 24.18, no Redis (in-memory modules).
**Current layer:** L1 vertical slice. Steps 1–12 done; 52 tests green (incl. live Medusa). UI: `uvicorn redtag.api.main:app --port 8080`. Run a scan with `python -m redtag.scan`.

## L1 progress
| Step | Status | Notes |
|---|---|---|
| 1 EngineAdapter | **done** | `redtag/adapter/base.py`, `redtag/adapter/medusa.py`: get_version (installed package.json → 2.23.2), export_config, create_cart, get_cart_totals, apply_config_change (rule batch update/create/delete, application method, status), snapshot/restore, load_promotions (only `RT-` prefix managed). Live tests: `tests/test_adapter_medusa.py` |
| 2 Rule model | **done** | `redtag/model/rules.py`: Scenario (catalogue + costs, promotions, declared intent with expected adjustments, campaign policy, bounds), EngineConfig with SHA-256 config hash (product ids → `{product:handle}`, numbers normalised, lists sorted), intent hash, typed ConfigChange union + ChangeSet. The engine export hash equals the scenario declaration hash, and stays the same across reloads with new engine ids |
| 3 Probes | **done** | `redtag/probe/semantics.py`: threshold_basis = **pre_discount**, single_vs_across_calls = **same**, rounding = **exact** (10% of 3 × 333.33 = 99.999, no rounding). Stored as a semantics table with probe runs as evidence. The rounding probe uses a probe-only product and a temporary `RT-PROBE-` promotion, both excluded from the config hash |
| 4 Enumeration | **done** | `redtag/search/enumerate.py`: all baskets within bounds (≤6 per SKU, ≤20 units), deterministic order. Worked example: 6 candidates |
| 5 Execute | **done** | `redtag/execute/runner.py` LocalRunner (thread pool, 4 workers). Each run stores request, full response, adjustments, timestamps, engine version and config hash in SQLite (`redtag/store/db.py`) |
| 6 Contribution | **done** | `redtag/assess/contribution.py`: paid − cost of goods − cost of free goods − reward liabilities. Worked example: engine 700 − 500 − 250 = **−50**; intended 1000 − 500 − 250 = **+250** |
| 7 Findings | **done** | `redtag/assess/findings.py` + `redtag/scan.py`. Live scan `scan_20261212T134816_a43908` (4.8 s): 5 cleared, **1 finding confirmed on Medusa v2.23.2** (3 lotions, order_of_operations, P2 applied against intent, confirmed loss ₹50, shortfall vs intent ₹300), reproduced on replay. Known-good baseline before the fix: the 3-lotion basket fails, as expected (it is the exploit); 2 and 6 lotions pass |
| 8 Fix draft | **done** | `redtag/fix/draft.py`: the LLM gets the finding, config, intent, known-good baskets and learned semantics, and returns a `ChangeSet` (Pydantic, allowed ops only). The draft is checked (promotion exists, change applies), and a dry-run under learned semantics gives a **model prediction (not engine evidence)**. A human-entered change goes through the same path (`manual_fix`). Live drafts at $0: meta/muse-ember-1.1:free proposed P2 threshold → 2000; nvidia/nemotron-3-ultra:free proposed → 2500. Both are predicted to block the finding and keep the 3 known-good baskets. Step 10 must also re-check every basket in bounds, because 2500 over-restricts the 4-lotion basket, which is not declared as known-good |
| 9 Approval | **done** | `redtag/fix/approve.py`: approve or reject is stored with approver, timestamp and note. Only `drafted` fixes can be decided, and only `approved` fixes can be applied |
| 10 Apply + regress | **done** | `redtag/fix/apply.py`: starts from the scan's baseline (hash-verified), applies the ChangeSet via the adapter, and replays on the engine (a) every failing basket, (b) every known-good basket, (c) every basket within bounds. Statuses: `fixed`, `candidate_change`, `exploit_blocked_intent_regression_failed`, `not_fixed`. Anything not fixed is rolled back to the baseline hash. A warning lists baskets that now get less than intended |
| 11 Report v0 | **done** | `redtag/report/build.py` (`python -m redtag.report [scan_id|latest]`) writes `reports/<scan>.json` + `.html` with all section 6 fields: engine and version, adapter version, config hash (+ match with the declared config), declared intent, learned semantics, supported and unsupported semantics, bounds, per-class search label (**heuristic** until Z3), replay status and best fix result per finding, fix regression detail, the three money numbers kept separate, sampled agreement ("not covered in this scan"), coverage matrix, run time and cost. Writing fails if any banned word appears. Recorded demo report: `reports/scan_20261212T141619_5a0146.html` |
| 12 UI | **done** | `redtag/api/main.py` (FastAPI) + `ui/` (vanilla JS, no build step). Pages: scenario overview (engine status, catalogue, promotions in plain language, declared intent, run scan with live progress), scans, scan detail (findings, semantics, known-good baseline, fixes), finding (intended vs engine receipt, raw evidence, LLM or manual draft), fix (change, model prediction, approve/reject, apply + regression, reset engine), engine run (raw request/response), report (embedded HTML + JSON). Long jobs run in the background with polling; engine jobs are serialised (409 when busy). `REDTAG_READONLY=1` serves recorded runs when no engine is connected. Full flow checked through the API and headless screenshots |
| UI revamp | done | Guided story at `/` (5 steps: offers → live basket test → leak receipts → AI fix + approval + engine proof → verdict) on `GET /api/story`. Old pages kept as Expert view (`#/expert`, `#/scan/…`). Plain explanations in `redtag/assess/explain.py` (deterministic, no LLM). |
| 13 Deploy | pending | |

## Live fix results (scan_20261212T140724_4adc3d, Medusa 2.23.2)
| Fix | Source | Engine result |
|---|---|---|
| P2 threshold → 2000 | human (= LLM draft 1 earlier) | **fixed**: 3 lotions pay 1000, known-good 3/3, all 6 baskets in bounds cleared (integration test) |
| P2 threshold → 2500 | human (= LLM draft 2 earlier) | **fixed**, with warning: gives less than intended on 4 lotions |
| P2 deactivated | human | **exploit blocked; business intent regression failed** (6 lotions lost P2), rolled back |
| P2 attribute → `total` | LLM (nemotron-3-nano reasoning, free) | **not fixed** (3 lotions still pay 700), rolled back. The draft's own prediction said `finding_blocked: false` |

## Engine semantics learned (Medusa 2.23.2)
- P2's cart-total rule sees the total **before** P1's buy-get discount for **all four** documented total attributes: `subtotal`, `item_subtotal`, `item_total`, `total`. 3 lotions pay 700 (−50) in every case. So switching the attribute is not a valid fix on this engine. Evidence: `evidence/probe_p2_total_attribute.json`.

## L0 spike table
| # | Spike | Result | Notes / fallback chosen |
|---|---|---|---|
| S1 | Medusa pinned | **pass** | `create-medusa-app@2.23.2 --version 2.23.2 --db-url ...`; migrations run; `/health` OK; admin login via `POST /auth/user/emailpass` OK |
| S2 | Catalogue and promotions via API | **pass** | `engine/medusa/seed/seed.py` + `worked_example.json`: INR region, body lotion ₹500 (cost ₹250 in metadata), P1 buyget automatic, P2 standard automatic ₹300 off order with rule `subtotal gte 1500`. Rerun is idempotent (product reused, RT- promotions recreated) |
| S3 | Worked-example GATE | **pass: matches brief §7** | 3 lotions: subtotal 1500, P1 −500, P2 −300, total 700, contribution 700 − 750 = **−50**. Evidence: `evidence/s3_worked_example.json`, sweep 1–6 units in `evidence/s3_quantity_sweep.json` |
| S4 | Single call vs across calls | **pass: no difference in final state** | One call with qty 3, three adds of 1, and add 1 then update qty to 3 all end at the same adjustments (P1 500, P2 300, total 700). Evidence: `evidence/s4_single_vs_across.json` |
| S5 | Sandcovery | **pass (with constraint)** | SDK `sandcovery` 0.43: create 5.7 s, exec ~1.9 s per call, destroy OK. Provider ec2/2x4, Python 3.9, no Node, outbound HTTPS OK. Sandboxes cannot reach local Medusa, so Medusa needs a public URL first. Plan: sandboxes act as parallel store-API clients for the L2 in-flight test (one batch script per sandbox, not one exec per basket). Enumeration stays on the local runner. Evidence: `evidence/s5_sandcovery.json` |
| S6 | BoxLite | **pass** | SDK `boxlite` 0.16.4 (Linux/macOS wheels only, so it runs in a `python:3.12-slim` Docker container on Windows). Box `python:3.12-slim` with inbound enabled starts in ~2.7 s. FastAPI on 0.0.0.0:8080, then `box.network.tunnel(("127.0.0.1", 8080))` gives a public `https://8080-d-….proxy.boxlite.ai` URL that answers 200 repeatedly from outside, so it is reusable rather than one-shot. **Bug:** `copy_in` wrote a correctly sized file of null bytes, so we write files through `exec` with base64 (or a tar pipe). `copy_in` cannot target `/tmp`. Domain allowance: 1 custom domain available. Evidence: `evidence/s6_boxlite.json` |
| S7 | Order completion | **pass** | Free flat shipping option (INR 0) via `manual_manual`, payment session `pp_system_default`, `POST /store/carts/:id/complete` returns `type: order`, order total 700, discount_total 800. Evidence: `evidence/s7_order_completion.json` |

## Decisions
- 2026-12-12: Ameya confirmed the S3 worked example (3 lotions, contribution −₹50) as the demo finding.
- 2026-12-12: P1 `max_quantity` set to 2 so the known-good 6-lotion basket gets P1 twice (paid 1700, matches intent). Evidence: `evidence/probe_p1_max_quantity_2.json`.
- 2026-12-12: The default LLM is OpenRouter free models (`google/gemma-4-31b-it:free`, with fallbacks), for zero spend. Paid providers (anthropic, openai) are available by changing `LLM_PROVIDER`.
