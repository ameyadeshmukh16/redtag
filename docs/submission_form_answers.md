# RedTag: submission form answers (Agent Stack 48, Track 01)

Field limits assumed from the standard lablab form (not found in the repo): short description up to 255 characters,
long description at least 100 words. Check each field's counter on the form.

## Project title
RedTag: promotion assurance, proven on the engine

## Short description
RedTag finds promotion combinations that lose money, proves each one on a real Medusa v2 engine, has AI draft a fix a human approves, re-checks it on the engine, and states exactly what it checked.

## Long description
Promotions are configured rule by rule, but money leaks through combinations: evaluation order, thresholds, stacking and usage limits. Platform simulators test the combinations a person chooses. RedTag searches for the ones nobody chose.

RedTag is an independent promotion assurance agent, demonstrated on Medusa v2.23.2. It reads the promotion configuration through the admin API and runs probes to learn how the engine actually behaves (threshold basis, order of promotions, rounding). It then searches for loss-making baskets with bounded enumeration and a Z3 model of the promotion stage, and an LLM adds attack ideas. Every candidate runs in a real Medusa cart. Only engine-confirmed results become findings, each with the engine's own receipt and the contribution formula.

For each finding, the LLM drafts a fix. A human approves or rejects it. RedTag applies it to Medusa and runs a regression on the engine: the failing basket must pass, known-good baskets must keep their intended promotion, every basket within bounds is swept, and Z3 re-checks the fixed configuration. A failed regression rolls the fix back.

The scan ends with a bounded verification report: pinned engine version, config hash, bounds, a coverage matrix, sampled model-to-engine agreement with every disagreement listed, and an in-flight test of usage limits under concurrent checkouts. A result is called "exhaustive within the modelled subset and stated bounds" only when Z3 finds no loss and Medusa agrees. Otherwise it is labelled heuristic.

Measured: on the worked example, the 3-lotion basket loses ₹50 on Medusa; after the approved fix the Z3 search finds no loss within bounds and Medusa agrees; model-to-engine agreement 29/29 sampled baskets on the two-product scenario. The LLM only suggests; Medusa is the only source of truth for money. All data is synthetic.

## Track
Track 01: Specialized AI Agents

## Technology tags
Medusa, Z3, OpenRouter, BoxLite, Python, FastAPI, Pydantic, Docker, PostgreSQL

## Category tags
AI Agents, E-commerce, Retail, Verification, Testing

## Technical architecture (if a separate field)
Two BoxLite boxes: one runs Postgres and Medusa v2.23.2, the other runs RedTag (FastAPI, Pydantic, SQLite, vanilla JS UI), which drives Medusa over its REST API. Pipeline: probe engine semantics, search (bounded enumeration plus Z3 model plus LLM attack ideas), replay every candidate on Medusa, assess contribution, AI-drafted fix with human approval, apply and regress on the engine with rollback, bounded verification report (HTML and JSON). The OpenRouter key is a BoxLite Secret injected by the host proxy and never enters the box. Diagram in the README.

## Public GitHub repo
https://github.com/ameyadeshmukh16/redtag

## Demo / application URL
https://8080-d-555850507448616c56376c4a.proxy.boxlite.ai

## Demo application platform
BoxLite

## Video, slides, cover image
From Ameya.
