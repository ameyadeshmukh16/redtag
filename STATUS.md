# STATUS

**Pinned engine:** Medusa v2 **2.23.2** (all `@medusajs/*` packages pinned to 2.23.2 in `engine/medusa/app/apps/backend/package.json`), Postgres 16 (docker compose), Node 24.18, no Redis (in-memory modules).
**Current layer:** L1 vertical slice. Steps 1–2 done (adapter + rule model, 17 tests green incl. live Medusa).

## L1 progress
| Step | Status | Notes |
|---|---|---|
| 1 EngineAdapter | **done** | `redtag/adapter/base.py`, `redtag/adapter/medusa.py`: get_version (installed package.json → 2.23.2), export_config, create_cart, get_cart_totals, apply_config_change (rule batch update/create/delete, application method, status), snapshot/restore, load_promotions (only `RT-` prefix managed). Live tests: `tests/test_adapter_medusa.py` |
| 2 Rule model | **done** | `redtag/model/rules.py`: Scenario (catalogue + costs, promotions, declared intent with expected adjustments, campaign policy, bounds), EngineConfig with SHA-256 config hash (product ids → `{product:handle}`, numbers normalised, lists sorted), intent hash, typed ConfigChange union + ChangeSet. The engine export hash equals the scenario declaration hash, and stays the same across reloads with new engine ids |
| 3–13 | pending | |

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
