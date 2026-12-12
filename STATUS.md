# STATUS

**Pinned engine:** Medusa v2 **2.23.2** (all `@medusajs/*` packages pinned to 2.23.2 in `engine/medusa/app/apps/backend/package.json`), Postgres 16 (docker compose), Node 24.18, no Redis (in-memory modules).
**Current layer:** L0 Spikes. Waiting at the S3 GATE for Ameya's decision.

## L0 spike table
| # | Spike | Result | Notes / fallback chosen |
|---|---|---|---|
| S1 | Medusa pinned | **pass** | `create-medusa-app@2.23.2 --version 2.23.2 --db-url ...`; migrations run; `/health` OK; admin login via `POST /auth/user/emailpass` OK |
| S2 | Catalogue and promotions via API | **pass** | `engine/medusa/seed/seed.py` + `worked_example.json`: INR region, body lotion ₹500 (cost ₹250 in metadata), P1 buyget automatic, P2 standard automatic ₹300 off order with rule `subtotal gte 1500`. Rerun is idempotent (product reused, RT- promotions recreated) |
| S3 | Worked-example GATE | **pass: matches brief §7** | 3 lotions: subtotal 1500, P1 −500, P2 −300, total 700, contribution 700 − 750 = **−50**. Evidence: `evidence/s3_worked_example.json`, sweep 1–6 units in `evidence/s3_quantity_sweep.json` |
| S4 | Single call vs across calls | **pass: no difference in final state** | One call with qty 3, three adds of 1, and add 1 then update qty to 3 all end at the same adjustments (P1 500, P2 300, total 700). Evidence: `evidence/s4_single_vs_across.json` |
| S5 | Sandcovery | pending | needs `SANDCOVERY_API_KEY` |
| S6 | BoxLite | pending | needs BoxLite access |
| S7 | Order completion | pending | |

## Open decision at the GATE
- With seed P1 `max_quantity: 1`, 6 lotions get P1 only once (paid 2200), which does not match the brief's known-good basket "6 lotions (P1 twice)". Probe with `max_quantity: 2`: 6 lotions get P1 −1000 and P2 −300, paid 1700 (matches intent). 3 lotions are unchanged (−50). Evidence: `evidence/probe_p1_max_quantity_2.json`.
