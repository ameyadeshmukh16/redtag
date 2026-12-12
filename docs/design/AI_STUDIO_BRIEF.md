# RedTag: UI design brief

Paste this whole file into Google AI Studio and attach the JSON files from `fixtures/`.
Every number in those files is real output from our working app, which runs against a live Medusa v2.23.2 store.

---

## Prompt to paste first

> You are designing the user interface for RedTag, a working product. The back end is finished and must not change.
> Design a single-page web app that is visually striking, easy to grasp in 10 seconds, and enjoyable to watch.
> Use only the data fields in the attached JSON fixtures. Do not invent metrics, charts, scores or features.
> Follow the wording rules and technical constraints in this brief exactly.
> Build it as plain HTML, CSS and JavaScript with no build step. Show every screen state from the fixtures.
> Include a mock mode that plays the whole story from the fixtures, so it can be reviewed without the back end.

---

## 1. What RedTag is

Shops run promotions such as "Buy 2, get 1 free" and "₹300 off orders of ₹1,500+". Each one looks fine on its own. Together they can quietly sell some baskets at a loss.

RedTag works in four steps:

1. Its agent builds every basket a customer could make within stated limits.
2. It rings each basket up as a real cart on the shop's live Medusa store and reads the price Medusa charges.
3. It shows the shop owner any basket that sells at a loss, and why.
4. Its AI suggests a configuration fix. A person approves it. RedTag then applies the fix on Medusa and rings up every basket again. **The store engine decides whether the fix worked, not the AI.**

**The demo case, using real numbers:**
- One product, body lotion: ₹500 each, costs the shop ₹250.
- A customer buys 3 lotions. The shop meant them to pay ₹1,000 (one lotion free).
- Medusa charges ₹700: the ₹300 order offer also applied. It checked the total *before* the free lotion came off.
- The shop loses ₹50 on that order.
- The AI suggests raising that offer's threshold to ₹2,000. Medusa re-tests all 6 baskets and none sell at a loss any more.

**Audience:**
- Hackathon judges watching a 3-minute recorded demo.
- Shop owners and promotion managers. They are not engineers.

**The feeling to aim for:** "I can see my store being tested live, I can see the exact order that leaks, and I trust the fix because the store itself proved it."

## 2. The one moment that must land

The leaking basket. Two till receipts side by side, "What you meant ₹1,000" and "What Medusa charged ₹700", with the extra discount line highlighted. If a viewer remembers one screen, it should be this one.

## 3. The story: five steps on one page

Show progress through the five steps clearly, for example with a stepper. Later steps unlock as the story moves on. Each step gets one big idea; details are hidden until someone asks for them.

| Step | Title (yours to improve) | Main content | Fixture |
|---|---|---|---|
| 1 | Your offers | The product and the 2 promotions as attractive cards. One plain sentence on what the shop *meant* (`scenario.intent_note`). | `state_1_before_scan.json` |
| 2 | Test every basket, live | Button "Test every basket on Medusa". While running: an agent activity feed (plain sentences) and one tile per basket that fills in as each result arrives. A finished tile is green if fine, red with a loss tag if leaking. Ends with a tally such as "1 of 6 baskets sell at a loss". | `job_scan_events.json` (live), `state_3_leak_found.json` (finished) |
| 3 | The leak | Headline `explain.headline`, impact `explain.impact`, the two receipts, and the "why" sentence `explain.why`. A "Show evidence" area (collapsed) holds the replay proof and the margin maths. | `state_3_leak_found.json` |
| 4 | AI suggests, Medusa proves | Button "Ask RedTag's AI for a fix", plus 2 ready-made changes as secondary buttons. While the AI thinks (up to 60 s): a lively "thinking" state. Then an **AI suggestion card**: the change in plain words, the AI's explanation, and the model's own prediction labelled *not engine evidence*. Below it a name field, **Approve & prove it on Medusa** and Reject. After approval: a live checklist as Medusa re-tests. | `job_ai_draft_events.json`, `state_4_ai_fix_awaiting_approval.json`, `job_apply_events.json` |
| 5 | Verdict | A big result banner, a "Checked" list, a "Not covered in this scan" list, and the buttons "Open the full report", "Start over" and "Expert view". | `state_5a/5b/5c_*.json` |

### The three verdicts (all must be designed)

| Fix `status` | Banner headline (exact meaning; wording can be refined within the rules) | Tone |
|---|---|---|
| `fixed` | "No leaks left within the tested limits." | success |
| `exploit_blocked_intent_regression_failed` | "Exploit blocked; business intent regression failed." Sub-line: the change stops the leak but takes away a discount the shop meant to give; Medusa was put back the way it was. | warning/failure |
| `not_fixed` | "That change did not stop the leak." Sub-line: Medusa still sells the basket at a loss; the change was rolled back. | failure |

If there are no findings at all after a scan, show "No leaks found within the tested limits." and skip steps 3 and 4.

Also design these states:
- The engine is offline or read-only (`engine.online` is `false`): the app shows the last recorded run, action buttons are disabled, and a calm banner explains why.
- An error while a job is running, for example the free AI model fails: show a friendly message and a "try again" option.

## 4. Data contract (do not rename fields)

The app gets everything from `GET /api/story`. Long-running actions are jobs: POST starts the job, then poll `GET /api/jobs/{job_id}?after={n}` every 600 ms until `status` is not `running`.

| Action | Request | Then |
|---|---|---|
| Load page | `GET /api/story` | render |
| Test every basket | `POST /api/scans` → `{job_id}` | poll; events `import`, `probe`, `baseline`, `search`, `basket` (one per basket), `finding`, `done`; then reload story |
| Ask the AI | `POST /api/findings/{finding.id}/fixes` body `{"mode":"llm"}` → `{job_id}` | poll; on `done`, reload story |
| Ready-made change | `POST /api/findings/{finding.id}/fixes` body `{"mode":"manual","changeset":{...}}` | returns `{fix}` right away |
| Approve or reject | `POST /api/fixes/{fix.id}/decision` body `{"decision":"approve"|"reject","by":"<name>"}` | name is required |
| Prove on Medusa | `POST /api/fixes/{fix.id}/apply` → `{job_id}` | poll; events `apply`, `regress_failing`, `regress_known_good`, `regress_bounds`, `done`; reload story |
| Start over | `POST /api/engine/reset` → `{job_id}` | poll; then show the step 1/2 state again |
| Full report | link `/api/scans/{scan.id}/report.html` | new tab |
| Expert view | link `#/expert` (and `#/scan/{id}`, `#/finding/{id}`, `#/fix/{id}`, `#/run/{id}`) | existing pages, keep the links |

Working out where the story is:

- no `scan` → step 2 ready
- `scan.findings` empty → verdict "no leaks found"
- the latest fix for the finding (the last item in `scan.fixes`) has no `regression` → step 4
- it has a `regression` → step 5

### Key fields

**`scenario`**
- `catalogue[]`: `title`, `handle`, `price`, `cost`
- `promotions[]`: `code`, `type` (`buyget` or `standard`), `title` (plain), `detail` (plain)
- `intent_note` (plain sentence)
- `known_good[]`: example orders with expected discounts
- `bounds`: `max_units_per_sku`, `max_total_units`
- `not_checked[]`
- `synthetic` (true, so show a small "synthetic demo data" note)

**`scan.baskets[]`**
- `items` (`{handle: qty}`)
- `status`: `finding_candidate` = leaks; `cleared` = as intended; `differs_above_floor` = differs from intent but no loss; `unmodelled`
- `engine_paid`, `intended_paid`, `engine_contribution` (negative = loss), `discounts` (`{promotion code: amount}`)

**`scan.findings[0]`**
- `basket`
- `explain.headline`, `explain.impact`, `explain.why`
- `engine_receipt.adjustments[]` (`code`, `amount`), `engine_receipt.total`, `engine_receipt.subtotal`
- `intended_receipt.discounts`, `intended_receipt.total`
- `engine_contribution.contribution`, `intended_contribution.contribution`
- `unexpected_promotions[]`: highlight these receipt lines
- `confirmed_loss`, `shortfall_vs_intent`
- `reproduced` (true = replayed with the same result)
- `run_ids`, `engine_version`

**`scan.fixes[]`**
- `source` (`llm` or `manual`)
- `changeset.changes[]` and `changeset.explanation`
- `llm.served_models[]`, the free model that answered (small credit line)
- `prediction.finding_blocked`, `prediction.known_good_preserved`, `prediction.label`
- `status`, `approval.by`
- `regression.failing[]` (`before_total`, `after_total`, `pass`)
- `regression.known_good[]` (`name`, `passed`)
- `regression.bounds` (`baskets`, `cleared`, `below_floor[]`, `gives_less_than_intended[]`)
- `rolled_back`, `warnings[]`

**`engine`**
- `online`, `version` (show "Live on Medusa v2.23.2")

**Plain wording for a change** (`changeset.changes[]`, `op` field):
- `update_promotion_rule` with `new_values` → "Raise the “{promotion title}” threshold to ₹{value}"
- `set_promotion_status` inactive → "Switch off “{title}”"
- `update_promotion_rule` with `new_attribute` → "Make “{title}” check {new} instead of {old}"

**Money format:** Indian grouping with the rupee sign: `₹1,000`, `₹1,00,000`. Negative values use a true minus sign: `−₹50`.

## 5. Wording rules (strict)

1. **Never use these words anywhere:** certified, guaranteed, no exploit exists, race condition, unique.
2. Do not claim the store is "safe", "secure" or "leak-proof". Always scope the result: "within the tested limits".
3. Three money figures exist, and they must **never be added together or shown as one total**:
   - confirmed loss per reproduced basket (`confirmed_loss`)
   - the shortfall against intent (`shortfall_vs_intent`)
   - campaign exposure (not in this demo)
4. Label the AI honestly:
   - The AI *suggests*.
   - The model's prediction is "not engine evidence".
   - Medusa's re-test is the proof.
   - Nothing changes on the store until a person approves.
5. Keep the "Not covered in this scan" list visible on the verdict screen.
6. Every number on screen comes from a fixture or API field. **No made-up statistics**: no "98% accuracy", no "₹2.3L saved", no trend charts.
7. Phrases you may use: "confirmed on Medusa v2.23.2", "within the tested limits", "replayed with the same result", "candidate change", "exploit blocked; business intent regression failed", "not covered in this scan".

## 6. Design direction

The look is up to you. These are prompts, not rules.

**Avoid**
- A generic SaaS dashboard: sidebar, KPI tiles, data tables.
- Stock "AI" purple gradients with sparkles.
- Walls of text.

**Retail ideas we like**
- Price tags.
- Till receipts with a torn edge.
- A checkout scanner "beep" moment as each basket is rung up.
- A red tag on the leaking basket. The product is called RedTag, after the red clearance tag.

**Make the agent feel alive**
- A typing or streaming activity feed.
- Basket tiles that flip or scan in one by one.
- A receipt that "prints".
- A checklist that ticks off as Medusa re-tests.
- A satisfying success state.

**Constraints**
- Calm, confident and trustworthy. This is about money.
- Motion should explain what is happening, not decorate.
- Respect `prefers-reduced-motion`.
- Must look great at **1280×720**, the size the demo video is recorded at. It must also work on a laptop screen and stay usable on mobile.
- Readable contrast (WCAG AA). Large type for the key numbers.
- Brand red around `#d7263d` is a suggestion; you may refine it.

## 7. Technical constraints (needed so we can plug it into the working back end)

- **Plain HTML, CSS and JavaScript. No build step, no npm, no React compile.** CDN-hosted web fonts are fine. A small CDN animation library is acceptable if you really need one.
- Deliver as **`story.html`** (or `index.html`) **plus `story.css` and `story.js`**, or a single self-contained HTML file.
- Put all network calls in one small data module, for example `const api = { story(), startScan(), pollJob(id, after), draftFix(findingId, body), decide(fixId, decision, by), apply(fixId), reset() }`. Add `MOCK = true`, which serves the attached fixtures and replays the job events with realistic timing:
  - scan ≈ 5 s
  - AI ≈ 8 s
  - re-test ≈ 4 s
- Drive rendering from the data: one `render(story, live)` function, so any fixture state can be shown by loading that JSON.
- Escape all text from the data before putting it in HTML.
- Keep the URLs `/api/...` relative. The app is served from the same origin as the API, under `/static/`.

## 8. Fixtures attached

| File | What it is |
|---|---|
| `state_1_before_scan.json` | Story before any scan (`scan` is `null`) |
| `job_scan_events.json` | The full event stream of a real scan, including one `basket` event per basket, in arrival order |
| `state_3_leak_found.json` | Scan finished, 1 leaking basket found, no fix yet |
| `job_ai_draft_events.json` | The AI drafting job |
| `state_4_ai_fix_awaiting_approval.json` | A real AI suggestion (raise threshold to ₹2,000), waiting for approval |
| `job_apply_events.json` | The re-test job events after approval |
| `state_5a_verdict_fixed.json` | Verdict: fixed |
| `state_5b_verdict_intent_regression_failed.json` | Verdict: exploit blocked, intent regression failed (switching the ₹300 offer off) |
| `state_5c_verdict_not_fixed.json` | Verdict: not fixed (a change that does not help) |

In states 5b and 5c, the latest fix is the one that failed. Earlier attempts may also appear in `scan.fixes`; always use the last one.

## 9. Done when

- [ ] Mock mode plays the whole story end to end: offers → live test → leak → AI suggestion → approve → live re-test → verdict.
- [ ] Each fixture state can be shown on its own.
- [ ] All three verdicts, the offline state and an error state are designed.
- [ ] The leak receipts are the visual high point.
- [ ] None of the banned words appear, and money figures are never summed.
- [ ] It looks great at 1280×720.
- [ ] Plain HTML/CSS/JS, with network calls isolated in one module.
