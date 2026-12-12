# Idea Brief: RedTag (v3, FINAL, locked 2026-12-12; source of truth for build, deck and submission)

**Positioning:** RedTag is an independent promotion assurance layer. It systematically searches for harmful interactions in a promotion configuration, reproduces every finding on the target promotion engine, and produces reproducible evidence and a bounded verification report before release.

- **Hackathon implementation:** RedTag demonstrates engine-backed promotion assurance against Medusa v2 (exact version pinned in section 5.5 and in every report).
- **Product direction:** an engine-agnostic assurance layer; connecting to a retailer's own promotion platform requires an engine-specific adapter for that platform.

**Pitch line (product promise):** Your promotion engine does exactly what it is configured to do. RedTag finds the configurations that lose money, proves it on your engine, and tells you exactly what it checked. Demo narration and the submission always say "on Medusa v2", never imply that a retailer's own engine has been integrated.

**Demo line:** Found on the engine. Fixed without breaking intent. Re-checked within stated bounds.

**What changed from v1:** novelty narrowed; Medusa is the target engine; "certificate" replaced by a bounded verification report; economics split into three numbers; deterministic search is the core and the LLM is an assistant; buyer and release fit defined; self-scores removed; L1 is a strict vertical slice (review_1_triage.md).
**What changed from v2:** concurrency reframed as an in-flight redemption exposure test against the declared campaign policy; conformance score renamed to sampled model-to-engine agreement with disagreements listed; fixes require positive-intent regression; hackathon integration separated from product promise and Medusa version pinned; worked example becomes a verification gate (review_2_triage.md).

## 1. Hackathon context
- **Hackathon:** Agent Stack 48, AI Agents and Tools Hackathon (lablab.build), 48-hour online, worldwide.
- **Track:** Track 01, Specialized AI Agents. A thin MCP tool (L3) also lets other agents call a scan.
- **Judging (no weights published):** technical execution, innovation, practical utility, demonstrated functionality. Brief framing: Reason, Connect, Act, Prove.
- **Mandatory submission items:** title and description, working agent, track, technology tags, technical architecture, public GitHub repo, demo or application URL, recorded video, cover image and presentation.
- **Sponsor prizes targeted:** Sandcovery (parallel sandboxes for isolated and concurrent experiments), BoxLite (hosted demo). Not targeted: Human+Tech, Wellknown (unless the MCP tool is listed).
- **Timeline:** build window ends 13 Dec 21:30 IST; about 30 hours remain. Solo builder.

## 2. Problem and who it is for
- **Problem:** promotions are configured rule by rule, but money leaks through combinations: evaluation order, thresholds, stacking, usage limits, reversals. Platform simulators (for example commercetools Discount Simulator, Antavo promotion calculator, Oracle Retail what-if and conflict checks) evaluate the combinations a person chooses to test. The combinations nobody thought to test are found after launch.
- **Economic buyer:** head of digital commerce, retail technology, pricing, or revenue protection.
- **Operational user:** promotion QA, pricing operations, merchandising technology, or release engineering.
- **Trigger:** a new campaign, a change to promotion logic, a new channel or engine integration, a high-risk seasonal launch.
- **System owner:** the team that can provide a staging endpoint, a configuration export and test credentials.
- **Output:** findings with evidence and a bounded verification report that fits an existing pre-launch approval or CI gate.
- **Validation status:** no buyer interviews yet. Whether retailers would pay for independent assurance on top of their platform's simulator is the main open business question.

## 3. Solution in one paragraph
RedTag connects to the target engine's staging environment (a pinned Medusa v2 release for this build), imports the promotion configuration and a catalogue with declared costs, and runs semantic probes to learn how the engine actually evaluates rules. It then searches systematically for baskets and action sequences that minimise contribution: bounded enumeration plus constraint-guided search over the modelled subset, with the LLM adding attack hypotheses. Every candidate is executed on the engine, in isolated sandboxes, and only engine-confirmed results become findings, each with the raw request, response and adjustment lines. For each finding, the LLM drafts a candidate fix; a human approves it; RedTag applies it to the engine's configuration and replays both every earlier failing case and the merchant's known-good baskets, so a fix that blocks the exploit by breaking the promotion is caught. The scan ends with a bounded verification report stating exactly what was checked, how, and what was not.

## 4. The hero
**Engine-confirmed findings plus an honest bounded report.** Three things together, each visible in the demo:
1. A finding reproduced on the real engine, shown as the engine's own receipt (intended versus actual contribution).
2. A human-approved fix, then replay on the engine of every failing case (must now pass) and every known-good basket (must still get the intended promotion).
3. A report that states the pinned engine version, config hash, rule types covered, bounds, whether the search was exhaustive or heuristic, and the sampled model-to-engine agreement with every disagreement listed.

## 5. How it works

### 5.1 Core design (deterministic core, LLM at the edges)
| Stage | What happens | Who decides |
|---|---|---|
| Import | Read promotions and catalogue from the engine's admin API; map into RedTag's rule model; record config hash and engine version; load declared intent (known-good baskets, expected outcomes, campaign policy) | Deterministic |
| Probe | Small calibrated baskets reveal real semantics (threshold before or after buy-get, rounding, stacking, single call versus across calls) | Engine |
| Agreement | Sampled model-to-engine agreement: random, boundary-focused and adversarial baskets through both solver model and engine; count per generator and per rule class; every disagreement listed | Engine |
| Search | Bounded enumeration of SKU and quantity combinations; Z3 for the modelled subset (exhaustive within bounds); LLM proposes extra attack families | Deterministic and solver; LLM only suggests |
| Execute | Candidates run on the engine in isolated sandboxes; concurrency attacks fire in parallel | Engine |
| Assess | Contribution from the formula in 5.3; finding only if the engine confirms it | Deterministic |
| Fix | LLM drafts the smallest config change; human approves; applied via admin API. Without declared intent, it stays a "candidate change", never "validated fix" | Human |
| Regress | Failing cases and known-good baskets replayed on the engine. Results: "fixed" (exploit blocked, intent preserved), or "exploit blocked; business intent regression failed" | Engine |
| Report | Bounded verification report (section 5.4) | Deterministic |

### 5.2 Attack coverage matrix
| Class | Examples | This build |
|---|---|---|
| Order of operations | Threshold checked before or after item discounts; line versus basket discounts; rounding; priority | Implemented |
| Limits and concurrency | Usage and spend budgets, one-use limits, simultaneous redemptions, retries | Implemented as an in-flight redemption exposure test (see 7), not as a race-condition claim |
| Reversals | Partial returns, cancellations, free-gift recovery, refund versus declared policy | Partial (partial return and gift recovery, if Medusa's return flow allows it in time) |
| Eligibility and identity | New-customer rules, customer groups, household identity | Unsupported in this build |
| Scope and context | Channel or store mismatch, excluded SKUs, date and time-zone boundaries | Unsupported in this build |
| Cross-program | Loyalty, employee discounts, vendor-funded offers, store credit | Unsupported (Medusa has no native loyalty) |

### 5.3 Economics
Contribution per basket = amount paid − cost of goods (declared per SKU) − cost of free goods − declared reward liabilities.
Reported separately, never blended:
- **Confirmed loss per reproduced basket** (engine-confirmed).
- **Maximum exposure within tested limits** (for example, completed redemptions beyond a declared hard cap through in-flight carts).
- **Estimated campaign exposure under a stated demand model** (L3, labelled as an assumption).
All economics in the demo are synthetic and illustrative.

### 5.4 Bounded verification report (fields)
Engine and exact version tested; adapter version; promotion config hash; declared intent used; supported rule types and unsupported semantics; bounds searched (basket size, quantities, segments, channels, time windows, action-sequence depth); exhaustive or heuristic per class; replay status of every finding; fix status per finding (fixed, candidate change, or intent regression failed); sampled model-to-engine agreement (number of cases, how generated, classes covered, agreement rate, every disagreement listed, known untested semantics).
The exhaustive claim applies only to the solver model within stated bounds. Engine replay confirms discovered candidates; it does not prove the model is complete. A high agreement rate is sampled evidence, not proof of equivalence. Never shortened to "no exploit exists".

### 5.5 Stack
Python, FastAPI, Pydantic, z3-solver, Medusa v2 (Node, Postgres) as the target engine, pinned to the latest stable release at L0 (exact version recorded in STATUS.md and every report; campaign attribute budgets need v2.11.0 or later), Sandcovery Python SDK for isolated and parallel execution (fallback: one shared engine with a database reset, or BoxLite runtime), one frontier LLM via API, SQLite for findings and evidence, web UI, hosted on BoxLite Cloud.

### 5.6 Build layers (IST; each layer ends in a submittable demo)
| Layer | Target | Scope | Definition of done |
|---|---|---|---|
| L0 Spikes | Sat 17:30 | Medusa pinned and running; worked-example gate (section 7); Sandcovery create, exec and destroy; engine boot time in a sandbox; BoxLite hello-world deploy | Each spike passes or its fallback is chosen; worked example matches the live engine or is rewritten to match it |
| L1 Vertical slice | Sun 01:00 | Import with declared intent, probe, bounded enumeration, execute on Medusa, contribution, one finding (order of operations), human-approved fix, regression of failing and known-good baskets, report v0 (heuristic search, labelled), receipt UI, deployed demo URL | One finding confirmed on Medusa with evidence; fix passes both regressions; URL live |
| Rest | Sun 01:00 to 06:00 | Sleep | |
| L2 Depth | Sun 12:00 | Z3 for the modelled subset, sampled model-to-engine agreement, in-flight redemption exposure test with parallel sandboxes, coverage matrix in the report, LLM attack hypotheses | Report shows exhaustive-within-bounds for the modelled subset and the agreement section with disagreements; exposure test records full state sequence and classifies the outcome correctly, or concurrency moves to the limitations slide |
| L3 Breadth | Sun 16:00 | Reversals class, demand-model exposure, hand-seeded benchmark, thin MCP scan tool, GitHub Action on config change | Each item passes its own check or moves to the roadmap slide |
| Freeze | Sun 16:00 to 21:00 | Video, deck, form, final deploy | No new features |

## 6. Differentiation
- **Platform simulators** (commercetools, Antavo, Oracle Retail): evaluate chosen combinations inside one platform. RedTag searches for combinations nobody chose, sits outside the platform, and reports its coverage.
- **Promo-abuse detection** (fraud analytics, for example the patterns described by Stripe): detects abuse after it happens in production. RedTag works before release, on staging.
- **AI red-teaming for retail** (promptfoo, F5): attacks the shopping chatbot, not the promotion configuration.
- **Most Track 01 entries:** incident investigation, compliance review, research and support agents.
- **Claim we make:** automated adversarial discovery, execution on the target engine, reproducible evidence, bounded verification. **Claim we do not make:** that this is unique, or that nobody tests promotions before launch.

## 7. Worked example (synthetic, deliberately misconfigured)
Catalogue: body lotion ₹500 (declared cost ₹250). Promotions on Medusa: P1 buy 2 get 1 lotion (buy-get, automatic); P2 ₹300 off orders with subtotal of ₹1,500 or more, intended to apply after item discounts.
Basket: 3 lotions.

| | Intended | Engine response (expected if P2 reads subtotal before P1) |
|---|---|---|
| Subtotal | ₹1,500 | ₹1,500 |
| P1 adjustment | −₹500 | −₹500 |
| P2 adjustment | ₹0 (₹1,000 is below threshold) | −₹300 |
| Amount paid | ₹1,000 | ₹700 |
| Cost of goods | ₹750 | ₹750 |
| Contribution | +₹250 | −₹50 |

Known-good baskets declared with this config: 2 lotions (no promotion), 3 lotions (P1 only, contribution +₹250), 6 lotions (P1 twice, P2 eligible on intent). After any fix, all three must still return their intended adjustments.

**Verification gate (L0, before any build on top):** Medusa documents that buy-get promotions are computed before standard ones, and that each promotion's discount is calculated on the amount left after earlier promotions in the same computation. Whether a standard promotion's cart-total rule sees the pre-discount total is not confirmed by us. Pin the version, create these exact promotions through the API, run the three-lotion basket, and capture the cart response and adjustment lines. If the live numbers differ, the example is changed to match the observed output. The narrative is never adjusted to force the expected result. A second probe checks single-call versus across-call behaviour, since Medusa reflects earlier adjustments in the item amount across separate calls.

**In-flight redemption exposure example:** P3 "₹200 off, usage budget 100". Medusa documents that a promotion applied to a cart stays valid until the order completes, even if the budget is reached meanwhile. So completed redemptions above 100 can be expected platform behaviour, not a defect. RedTag records the full sequence (cart created, promotion applied, budget usage updated, order completed) and the final completed-order count, then classifies the outcome against the merchant's declared campaign policy:
- **Expected in-flight validity:** policy is a soft cap; overage is reported as exposure only.
- **Policy mismatch:** policy declares a hard cap but engine semantics are soft; reported as a configuration finding with the measured exposure.
- **Enforcement failure:** overage not explained by documented in-flight behaviour; only this would be called a defect, and only with evidence.
If the run cannot be classified reliably, concurrency leaves the hero demo and becomes a stated limitation.

## 8. Demo script (about 3 minutes; video limit not published)
| Time | Scene | Judge sees |
|---|---|---|
| 0:00-0:15 | Problem: promotions are checked one by one; leaks come from combinations | One-line framing, Medusa admin with promotions |
| 0:15-0:35 | Import and probe on Medusa v2 (version on screen) | Config hash, declared intent, learned semantics |
| 0:35-1:00 | Search and execute | Candidates generated, run on Medusa, most cleared |
| 1:00-1:25 | Finding | Engine's own receipt, intended versus actual contribution, formula |
| 1:25-1:45 | In-flight exposure | Parallel checkouts, state sequence, outcome classified against declared policy |
| 1:45-2:10 | Fix | LLM-drafted change, human approves, applied to Medusa, failing cases now pass, known-good baskets still get the promotion |
| 2:10-2:40 | Report | Bounds, exhaustive versus heuristic per class, sampled agreement with disagreements, unsupported classes |
| 2:40-3:00 | Benchmark and fit | Detected, missed, false positives, time and cost; where it sits in a release gate |

## 9. Evidence plan
Hand-seeded benchmark (labelled as such): about 20 promotion configurations with known misconfigurations across the implemented classes. Report: seeded defects and classes; detected and missed; false positives (a reported finding that the engine does not reproduce, or that matches the declared intent); percentage reproduced on the engine; time and compute cost per scan; regression result after fixes; bounds and unsupported cases. No claim of general detection performance.

## 10. Risks and open questions
1. **Medusa setup and API fit** (L0 spike): promotion creation, cart adjustments, order and return flows via API. Fallback: labelled reference engine.
2. **Sandbox boot time:** sponsored hours exclude snapshot starts; a cold Medusa boot per sandbox may be too slow. Fallback: one shared engine with database reset; sandboxes used as parallel clients and for isolated runners.
3. **Solver model coverage:** only the modelled subset is exhaustive; sampled agreement shows evidence of the gap, not its absence.
4. **Concurrency reproducibility and false positives:** outcomes vary; report the observed range over repeated runs, and never label documented in-flight behaviour as a vulnerability.
4b. **Fix safety:** a fix can block an exploit by breaking the promotion; positive-intent regression is mandatory before "fixed".
5. **Synthetic economics:** labelled throughout.
6. **Scope:** strict definitions of done; feature freeze Sun 16:00.
7. **Organiser questions:** video length limit; whether the demo URL must stay live after judging; field character limits.

## 11. Lock rules
- No new features, attack classes or architecture beyond this brief.
- Any claim in the deck, video or form must trace to a section here or to an engine-recorded result.
- If a build result contradicts this brief, the brief is updated to match the result, not the other way round.
