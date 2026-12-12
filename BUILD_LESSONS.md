# BUILD_LESSONS

Append during the build. Entry format:

```
### <YYYY-MM-DD HH:MM IST> | <layer>
- What broke / took longer:
- Root cause:
- Fix:
- Time lost:
- Reuse next hackathon:
```

## Entries

### 2026-12-12 | L0
- What broke / took longer: nothing yet. Repo bootstrapped; Docker daemon was not running at start.
- Root cause: n/a
- Fix: n/a
- Time lost: 0
- Reuse next hackathon: check that the Docker daemon is up before the build window opens.

### 2026-12-12 evening | L0 S1
- What broke / took longer: `create-medusa-app` blocks on an interactive "install storefront?" prompt even with flags; with stdin closed it exits with ExitPromptError.
- Root cause: no CLI flag answers the storefront prompt.
- Fix: pipe a delayed `N` into stdin. The template is a turbo monorepo (`apps/backend`) and loads demo seed data. `REDIS_URL` is in the generated `.env` but Redis is optional, so we commented it out.
- Time lost: ~10 min
- Reuse next hackathon: `(sleep 20; printf 'N\n') | npx create-medusa-app@X app --version X --db-url ... --no-browser`.

### 2026-12-12 evening | L0 S2–S4
- What broke / took longer: nothing. Admin API shapes from the docs worked first time (regions, products with `manage_inventory: false`, promotions with `rules` on `subtotal`).
- Finding: Medusa docs state that a cart-total rule "doesn't reflect discounts from other promotions applied in the same computation". The live engine agrees: P2's subtotal rule sees ₹1,500 before the P1 buy-get discount.
- Gotcha: buy-get `max_quantity` caps how many times the get-item is discounted. With 1, 6 lotions get P1 once.
- Reuse next hackathon: confirm totals semantics on the live engine before writing a demo narrative around them.

### 2026-12-12 evening | L0 S5, S7, LLM
- S5: Sandcovery is quick to create (~6 s), but each exec costs ~2 s, so it is too slow to run one exec per basket. Batch work per sandbox. A sandbox cannot reach localhost, so the engine must be public before sandboxes can drive it.
- S7: Medusa's demo seed only covers Europe. INR checkout needed our own stock location, fulfillment set, service zone and shipping option. With a zero-price shipping option, shipping stays out of the contribution numbers.
- LLM: switched the default to OpenRouter free models (cost control). The client is provider-agnostic (`openrouter`, `openai`, `anthropic`) and always validates JSON with Pydantic, with retries, because free models do not reliably support `response_format`.
- Reuse next hackathon: list free models live from `GET https://openrouter.ai/api/v1/models` rather than hardcoding, because the free model list changes often.

### 2026-12-12 evening | L0 S6
- What broke / took longer: `pip install boxlite` fails on Windows because only Linux and macOS wheels exist. `copy_in` produced a file of the right size, but it was all null bytes, and uvicorn crashed with "source code string cannot contain null bytes". `copy_in` also refuses `/tmp` targets.
- Root cause: platform wheels; an SDK file-transfer bug in 0.16.4 (not investigated further).
- Fix: run the SDK inside a `python:3.12-slim` Docker container with the repo mounted. Write files with `echo <base64> | base64 -d > file` through `exec`.
- Time lost: ~10 min
- Reuse next hackathon: check PyPI wheel platforms before planning to use a sponsor SDK on Windows. Verify file transfer by reading the file back.
- Also: the OpenRouter free primary model is often busy, and requests silently fall back (`openrouter/free` served `recursive/flint-v1.1:free`). Always record the model that actually served each call.

### 2026-12-12 night | L1 steps 1–7
- Finding: on Medusa 2.23.2, all four cart-total rule attributes (`subtotal`, `item_subtotal`, `item_total`, `total`) evaluate before buy-get discounts. "Use a post-discount attribute" is therefore not a fix on this engine. Fix candidates have to change the threshold or the promotion set, and positive-intent regression decides which one survives.
- Gotcha: Medusa rejects `allocation: each` item promotions without `max_quantity` (400 invalid_data). The evaluator now applies `max_quantity` to percentage item discounts as well.
- Gotcha: the SQLite serializer must recurse into lists of Pydantic models. A plain `json.dumps(default=str)` stored them as reprs. The unit test caught it.
- Design: the config hash maps product ids to `{product:handle}`, so the declared scenario and the live export hash identically. Comparing them detects engine drift before a scan.
- Reuse next hackathon: write the reference evaluator early and test it against recorded engine receipts. It serves intent, probes, regression dry-runs and the future Z3 model.

### 2026-12-12 night | L1 step 8
- What broke: the first live fix draft failed with "no JSON object in reply". OpenRouter free routing served a reasoning model (`nemotron-3-nano-omni-…-reasoning:free`), which spent all 1,500 max_tokens on hidden reasoning (finish_reason=length, empty content).
- Fix: default `max_tokens` is now 4000; OpenRouter gets `reasoning: {effort: low, exclude: true}`; empty content raises a retryable `EmptyReply` instead of a JSON parse error.
- Observation: two free models proposed different thresholds (2000, 2500). Both pass the 3 declared known-good baskets, but 2500 over-restricts an undeclared basket (4 lotions). Known-good baskets alone are a thin net, so re-check every basket in bounds after a fix.
- Time lost: ~10 min
- Reuse next hackathon: log `finish_reason` and reasoning token counts for every LLM call. Free routing changes the model under you.

### 2026-12-12 night | L1 steps 9–10
- Worked first time on the live engine. All four fix outcomes appeared naturally: fixed, fixed with warning, intent regression failed, and not fixed.
- Design choices: (1) every regression starts from the scan's baseline config, verified by hash, so fixes are compared like-for-like. (2) Failed fixes roll back automatically, so the engine never stays in a half-fixed state. (3) A full-bounds re-check after the fix catches over-restriction outside the declared known-good baskets (the 2500 threshold on 4 lotions).
- A free LLM proposed the "switch to `total`" fix that the probes had already shown cannot work. The engine replay said not_fixed. This is good demo material: the LLM suggests, the engine decides.
- Reuse next hackathon: show the model-side prediction next to the approve button, so the human sees "predicted not to block" before approving.

### 2026-12-12 late night | UI revamp (guided story)
- Problem: the first UI was a generic table dashboard. Correct, but a first-time viewer could not tell what it did or where the AI was.
- Fix: one guided screen with five steps, plain language from deterministic templates (no LLM in the explanations, so no invented numbers), till-receipt comparison, a red price tag on the leaking basket, a visible agent feed, and the AI fix shown as a card with an approve button. Evidence sits behind "Show evidence" and the Expert view.
- Small backend support made it possible: a per-basket progress event during the scan, so tiles fill in live with real engine results.
- Time lost: none, but about 1.5 h spent that L2 did not get.
- Reuse next hackathon: build the story screen first and the expert tables second. Judges watch a 3-minute video; the story screen is the demo.

### 2026-12-12 night | Step 13: deploy fully hosted on BoxLite
- Worked first time and took 3 minutes end to end. `npm ci` for Medusa took about 20 s on the box.
- Choices that avoided known traps: (1) boxes `git clone` the public repo at a pinned commit, which sidesteps the `copy_in` null-byte bug from S6. (2) Long setup steps run detached with a log and a DONE marker, polled with short execs. (3) The admin dashboard is disabled through an env flag so Medusa fits in the 2 GB pay-as-you-go limit.
- BoxLite Secrets (host proxy injects the Authorization header) kept the OpenRouter key out of the box entirely. `SSL_CERT_FILE` points httpx at the system CA store for the proxy.
- Tunnel URLs persist after the SDK client exits, so the public URL is stable for the life of the box.
- Cost check before deploying: the S6 hello box had `auto_stop=0` and ran for 4.6 h (≈ $0.30). Reuse next hackathon: never leave spike boxes on `auto_stop=0`.

### 2026-12-13 early | AI draft reliability on free models
- Problem: "Ask the AI" sometimes failed. A benchmark on the real prompt showed why: the configured first model (gemma free) was rate-limited upstream every time, and OpenRouter's `openrouter/free` catch-all then landed on reasoning models (nemotron lightning / super-vl, flint) that spend the whole token budget and return nothing.
- Fix: muse-ember-1.1 first (valid 2/2, ~5.5 s), no catch-all router. The client walks the model list itself, one model per request, and skips at once on 429, provider errors, timeouts or empty replies, within a 120 s budget. Each fix draft records every attempt. Live: 8/8 locally, 3/3 hosted, 5–9 s.
- Second bug found while redeploying: `pkill` is not in slim Docker images, so the "restart" left the old server running and the health check passed against it. Now processes are stopped through /proc, and the start check requires the new PID to be alive.
- Reuse next hackathon: benchmark free models on the real prompt before choosing one (`python -m redtag.llm.bench`), and never trust a health check to prove a restart happened.

### 2026-12-13 | L2 steps 1–3: Z3 model, exhaustive claim, sampled agreement
- Z3 worked first time on the worked example (0.03 s), because the encoding was tested against the reference evaluator on every basket in bounds and against a brute-force optimum before it touched the engine.
- The agreement check paid for itself at once. On a two-product scenario, model and Medusa agreed on only 16 of 29 sampled baskets. Every disagreement had the same shape: Medusa 2.23 applies standard promotions by application value, highest first (`sortByBuyGetType` in `@medusajs/promotion`), not item-level before order-level as the docs suggest. A percentage `each` discount is also capped at unit price × max_quantity, which defaults to 1.
- Fix: a new probe (`standard_order`) learns the order from the engine, and the evaluator and Z3 follow it. Agreement is now 29/29 sampled and 45/45 enumerated. The worked example is unaffected, because it has one standard promotion.
- Spreading a fixed order discount over several lines is non-linear for Z3. It still solves at these bounds, and an `unknown` result is reported as no claim.
- Reuse next hackathon: read the engine's own source in node_modules when the model and the engine disagree; it settled the question in minutes. Build the agreement check before trusting any solver claim.

### 2026-12-13 | L2 step 4: in-flight redemption exposure test
- Medusa 2.23 has a promotion `limit` (code promotions only; automatic ones are rejected) and enforces it at checkout under a row lock: 3 runs x 130 parallel carts always gave exactly 100 orders with the code and a counter of 100.
- Surprise worth reporting: carts beyond the budget split 12 / 18 between "refused at checkout" and "completed at full price without the code" (the cart showed ₹450, the order charged ₹500). The merchant is protected; the customer is not told. It is reported as an observation, outside the approved classification.
- A smoke run (5 carts, budget 3) before the 390-cart run caught nothing, but it cost 10 s and checked the whole S7 checkout path first.
- Reuse next hackathon: separate "cart shows" from "order carries" in every promotion test; they differ exactly at the limit.

## Retrospective (fill at the end)
- What we would do differently:
- Registry concepts used:
- Candidate new registry concepts:
