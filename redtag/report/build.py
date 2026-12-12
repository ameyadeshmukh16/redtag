"""Bounded verification report v0 (JSON + HTML). Fields per handoff section 6 / brief section 5.4.

Vocabulary rules: never "certified", "guaranteed", "no exploit exists", "race condition" or "unique".
Search is labelled heuristic unless Z3 returned unsat for 'contribution below floor' on that configuration
(then: exhaustive within the modelled subset and stated bounds).
Money is three separate numbers, never summed.

Usage: python -m redtag.report [scan_id|latest]
"""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

from redtag.model.rules import Scenario
from redtag.search.solve import EXHAUSTIVE, exhaustive_in_model
from redtag.store.db import Store, now

REPORT_VERSION = "0.1"
ROOT = Path(__file__).resolve().parents[2]
BANNED = ("certified", "guaranteed", "no exploit exists", "race condition", "unique")

SUPPORTED_RULE_TYPES = [
    "buyget: buy/target rules on items.product.id (eq, in); buy_rules_min_quantity, apply_to_quantity, max_quantity; percentage or fixed per free unit",
    "standard, target items: percentage or fixed, allocation each or across (product-id target rules)",
    "standard, target order: fixed or percentage",
    "cart rules: subtotal, item_subtotal, item_total, total (gte, gt, lte, lt, eq); currency_code",
    "automatic promotions only",
    "solver model (Z3): a narrower subset, listed under solver.modelled_subset; anything else is reported as outside the model",
]
UNSUPPORTED_SEMANTICS = [
    "promotion codes entered by the customer (non-automatic promotions)",
    "shipping-method promotions",
    "tax-inclusive promotions (is_tax_inclusive)",
    "customer, customer-group, region, channel and date rules",
    "campaign spend budgets and per-customer limits (the in-flight test covers a promotion usage limit only)",
    "returns, cancellations and refunds",
    "multiple currencies in one scan",
]
COVERAGE = [  # brief section 5.2: (class, status in this build, examples, why / plan)
    ("Order of operations", "implemented",
     "threshold checked before or after item discounts; line versus basket discounts; rounding; priority", ""),
    ("Limits and concurrency", "partial",
     "usage and spend budgets, one-use limits, simultaneous redemptions, retries",
     "in-flight redemption exposure test of a promotion usage limit (python -m redtag.execute.inflight); "
     "spend budgets, per-customer limits and retries are not covered"),
    ("Reversals", "unsupported", "partial returns, cancellations, free-gift recovery, refund versus declared policy",
     "not built in this build; partial return and gift recovery are on the roadmap"),
    ("Eligibility and identity", "unsupported", "new-customer rules, customer groups, household identity",
     "unsupported in this build"),
    ("Scope and context", "unsupported", "channel or store mismatch, excluded SKUs, date and time-zone boundaries",
     "unsupported in this build"),
    ("Cross-program", "unsupported", "loyalty, employee discounts, vendor-funded offers, store credit",
     "unsupported in this build (Medusa has no native loyalty)"),
]

# Order of operations, broken into the brief's checks: (check, probe that settles it, how the search covers it)
OOO_CHECKS = [
    ("threshold checked before or after item discounts", "threshold_basis"),
    ("line versus basket discounts (application order)", "standard_order"),
    ("rounding", "rounding"),
    ("priority between promotions (Medusa: buy-get first, then by application value)", "standard_order"),
    ("same basket in one call versus several calls", "single_vs_across_calls"),
]


def coverage_matrix(semantics: list[dict], search: dict, z_scan: dict | None, agreement: dict | None,
                    findings: list[dict], ooo_label: str, inflight: dict | None = None,
                    hypotheses: dict | None = None) -> list[dict]:
    learned = {x["name"]: x for x in semantics}
    checks = []
    for check, probe in OOO_CHECKS:
        x = learned.get(probe)
        tested = bool(x) and x["value"] not in ("untested", "differs")
        checks.append({"check": check, "probe": probe, "value": x["value"] if x else "not run",
                       "run_ids": x["run_ids"] if x else [], "status": "tested" if tested else "not settled"})
    methods = [f"bounded enumeration ({search.get('candidates')} baskets on the engine)"]
    if z_scan and z_scan.get("modelled"):
        methods.append(f"Z3 model ({z_scan.get('solver')})")
    elif z_scan:
        methods.append(f"Z3 not applicable: {z_scan.get('unsupported_reason')}")
    if agreement and agreement.get("status") == "run":
        methods.append(f"sampled agreement {agreement['agree']}/{agreement['distinct_cases']}")
    if hypotheses and hypotheses.get("status") == "run":
        methods.append(f"LLM attack ideas ({hypotheses['families']} families, {hypotheses['distinct_baskets_run']} "
                       f"baskets run)")
    rows = []
    for cls, status, examples, why in COVERAGE:
        if cls == "Order of operations":
            settled = all(c["status"] == "tested" for c in checks)
            n = sum(1 for f in findings if f["class"] == "order_of_operations")
            rows.append({"class": cls, "status": status if settled else "partial", "examples": examples,
                         "this_scan": f"run: {'; '.join(methods)}", "label": ooo_label,
                         "findings": n, "checks": checks,
                         "note": "" if settled else "one or more checks were not settled by a probe in this scan"})
        elif cls == "Limits and concurrency" and inflight:
            s = inflight["setup"]
            rows.append({"class": cls, "status": status, "examples": examples,
                         "this_scan": f"run: in-flight redemption exposure test, {s['runs']} runs x {s['carts_per_run']} "
                                      f"carts, {s['parallel_clients']} parallel clients",
                         "label": inflight["label"], "findings": 0, "checks": [], "note": why})
        else:
            rows.append({"class": cls, "status": status, "examples": examples, "this_scan": "not covered in this scan",
                         "label": "not covered", "findings": 0, "checks": [], "note": why})
    return rows


Z3_SUBSET = [
    "buy-get with a single target SKU (buy set equal to it, or disjoint from it)",
    "standard item discounts: fixed (allocation each) or percentage",
    "standard order discounts: fixed or percentage",
    "cart-total rules (subtotal, item_subtotal, item_total, total) and currency rules",
    "threshold basis and standard-promotion order as learned by the probes; exact rounding only",
]


def _class_row(name: str, z: dict | None, config_hash: str | None, candidates, version: str, floor: float) -> dict:
    """Search label for one configuration. 'exhaustive' only from a Z3 unsat on below-floor (handoff L2 step 2)."""
    enum = f"bounded enumeration executed all {candidates} baskets within the stated bounds on Medusa v{version}"
    if not z:
        return {"class": name, "method": "bounded enumeration", "label": "heuristic", "config_hash": config_hash,
                "note": enum + "; the solver model was not run for this configuration"}
    bf, rp = z.get("below_floor") or {}, z.get("min_replay") or {}
    if exhaustive_in_model(z):
        note = (f"Z3 ({z.get('solver')}) returned unsat for 'contribution below the margin floor ({floor:g})' over "
                f"every basket within the stated bounds, under learned semantics {z.get('semantics')}")
    elif not z.get("modelled"):
        note = f"the configuration is outside the modelled subset ({z.get('unsupported_reason')}); {enum}"
    elif bf.get("status") == "sat":
        w = (z.get("below_floor_replay") or {})
        note = (f"Z3 found a basket below the margin floor in the model ({w.get('basket_key')}); "
                f"engine replay {'agrees' if w.get('agrees') else 'disagrees'}; {enum}")
    elif z.get("agrees") is False:
        note = f"Z3 returned unsat, but the engine disagreed with the model on {rp.get('basket_key')}; no claim made; {enum}"
    else:
        note = f"Z3 status {bf.get('status')}; {enum}"
    return {"class": name, "method": "bounded enumeration + Z3 model", "label": z.get("claim", "heuristic"),
            "config_hash": config_hash, "note": note}


def _agreement(ag: dict | None, version: str) -> dict:
    if not ag:
        return {"status": "not covered in this scan", "note": "this scan predates sampled agreement"}
    if ag.get("status") != "run":
        return {"status": ag.get("status", "not covered in this scan"), "note": ag.get("reason", "")}
    note = (f"sampled agreement between the Z3 model ({ag['model']}, semantics {ag['semantics']}) and Medusa "
            f"v{version}: {ag['agree']} of {ag['distinct_cases']} distinct sampled baskets agree "
            f"(same total, same discount per promotion), out of {ag['space']} baskets within the bounds. "
            f"Sampled evidence, not a proof that model and engine match outside the sample.")
    return {"status": "run", "note": note, **{k: ag[k] for k in (
        "model", "semantics", "space", "seed", "n_per_generator", "generators", "by_combination",
        "distinct_cases", "agree", "errors", "rate", "disagreements", "enumeration_check", "baskets")}}


_RANK = {"fixed": 0, "candidate_change": 1, "exploit_blocked_intent_regression_failed": 2, "not_fixed": 3}


def _best_fix_by_finding(fixes: list[dict]) -> dict[str, tuple[dict, int]]:
    """Best engine-verified outcome per finding (fixed > candidate change > intent failed > not fixed),
    ties broken by the fewest warnings, then the latest; with the number of applied attempts."""
    applied = [f for f in fixes if f.get("applied_at")]
    out: dict[str, tuple[dict, int]] = {}
    for fid in {f["finding_id"] for f in applied}:
        mine = [f for f in applied if f["finding_id"] == fid]
        best = sorted(mine, key=lambda f: (_RANK.get(f["status"], 9), len(f.get("warnings") or []),
                                           f["applied_at"]))[0]
        out[fid] = (best, len(mine))
    return out


def build_report(store: Store, scan_id: str, sc: Scenario) -> dict:
    scan = store.get_scan(scan_id)
    if scan is None:
        raise KeyError(scan_id)
    s = scan["summary"] or {}
    eng = s.get("engine", {})
    version = eng.get("version", scan["engine_version"])
    findings = store.list_findings(scan_id)
    fixes = store.list_fixes(scan_id)
    best = _best_fix_by_finding(fixes)
    semantics = store.list_semantics(scan_id)
    counts = s.get("assessment_counts", {})
    search = s.get("search", {})

    f_rows = []
    for f in findings:
        fx, attempts = best.get(f["id"], (None, 0))
        f_rows.append({
            "id": f["id"],
            "basket": f["basket"],
            "class": f["class"],
            "replay_status": (f"confirmed on Medusa v{version} (reproduced on replay)" if f["reproduced"]
                              else "not reproduced on replay"),
            "run_ids": f["run_ids"],
            "engine": {"subtotal": f["engine_receipt"]["subtotal"], "paid": f["engine_receipt"]["total"],
                       "discounts": f["engine_receipt"] and {a["code"]: a["amount"] for a in f["engine_receipt"]["adjustments"]},
                       "contribution": f["engine_contribution"]["contribution"],
                       "contribution_breakdown": f["engine_contribution"]},
            "intended": {"paid": (f.get("intended_receipt") or {}).get("total"),
                         "discounts": (f.get("intended_receipt") or {}).get("discounts"),
                         "contribution": (f.get("intended_contribution") or {}).get("contribution"),
                         "contribution_breakdown": f.get("intended_contribution")},
            "promotions_applied_against_intent": f.get("unexpected_promotions", []),
            "promotions_missing_vs_intent": f.get("missing_promotions", []),
            "confirmed_loss": f["confirmed_loss"],
            "shortfall_vs_intent": f["shortfall_vs_intent"],
            "fix_status": fx["status"] if fx else "no fix applied",
            "fix_id": fx["id"] if fx else None,
            "fix_attempts": attempts,
            "fix_warnings": (fx.get("warnings") or []) if fx else [],
        })

    fix_rows = []
    llm_cost, llm_models = 0.0, set()
    for fx in fixes:
        llm = fx.get("llm") or {}
        llm_cost += float(llm.get("cost_usd") or 0)
        llm_models |= set(llm.get("served_models") or [])
        reg = fx.get("regression") or {}
        fix_rows.append({
            "id": fx["id"],
            "finding_id": fx["finding_id"],
            "source": fx.get("source"),
            "llm_models": llm.get("served_models"),
            "changes": fx["changeset"]["changes"],
            "explanation": fx["changeset"].get("explanation", ""),
            "prediction": fx.get("prediction"),
            "approval": fx.get("approval"),
            "status": fx["status"],
            "status_text": {
                "fixed": "fixed: exploit blocked, intent preserved (replayed on the engine)",
                "candidate_change": "candidate change: no declared intent to regress against",
                "exploit_blocked_intent_regression_failed": "exploit blocked; business intent regression failed",
                "not_fixed": "not fixed: the loss still reproduces on the engine",
            }.get(fx["status"], fx["status"]),
            "rolled_back": fx.get("rolled_back"),
            "config_hash_after": fx.get("config_hash_after"),
            "regression": {
                "failing": [{"items": x["items"], "before_paid": x["before_total"], "after_paid": x["after_total"],
                             "after_contribution": x["after_contribution"], "pass": x["pass"]}
                            for x in reg.get("failing", [])],
                "known_good": [{"name": x["name"], "expected": x["expected"], "observed": x["observed"],
                                "pass": x["passed"]} for x in reg.get("known_good", [])],
                "bounds": {k: v for k, v in (reg.get("bounds") or {}).items()},
                "duration_s": reg.get("duration_s"),
            } if reg else None,
            "warnings": fx.get("warnings", []),
        })

    hy_llm = (s.get("hypotheses") or {}).get("llm") or {}
    llm_cost += float(hy_llm.get("cost_usd") or 0)
    llm_models |= set(hy_llm.get("served_models") or [])
    reproduced = [f for f in findings if f["reproduced"]]
    z_scan = s.get("z3")
    inflight = s.get("inflight")
    claim_fix = next((fx for fx, _ in best.values()
                      if fx["status"] in ("fixed", "candidate_change") and not fx.get("rolled_back")
                      and exhaustive_in_model((fx.get("regression") or {}).get("z3"))), None)
    classes = [_class_row("Order of operations (config as scanned)", z_scan, scan["config_hash"],
                          search.get("candidates"), version, sc.declared_intent.margin_floor)]
    for fx, _ in best.values():
        z = (fx.get("regression") or {}).get("z3")
        if z:
            classes.append(_class_row(f"Order of operations (after fix {fx['id']}, {fx['status']}"
                                      f"{', rolled back' if fx.get('rolled_back') else ''})", z,
                                      fx.get("config_hash_after"), search.get("candidates"), version,
                                      sc.declared_intent.margin_floor))
    scan_exhaustive = exhaustive_in_model(z_scan)
    if claim_fix:
        ooo_this_scan = f"{EXHAUSTIVE} after fix {claim_fix['id']} (heuristic before it)"
    elif scan_exhaustive:
        ooo_this_scan = EXHAUSTIVE
    else:
        ooo_this_scan = "heuristic"
    if claim_fix or scan_exhaustive:
        where = f"after fix {claim_fix['id']}" if claim_fix else "for the configuration as scanned"
        search_claim = (f"Order of operations is {EXHAUSTIVE} {where}: Z3 returned unsat for 'contribution below the "
                        f"margin floor' over every basket within the stated bounds. The claim is about the model of the "
                        f"listed rule types under the learned semantics; it says nothing about rules, SKUs, bounds or "
                        f"classes outside it.")
    else:
        search_claim = "The search in this scan is heuristic. It covers only the stated bounds, rule types and SKUs."
    witness_claims = []
    for label, z in [("scanned config", z_scan)] + [(f"after fix {fx['id']}", (fx.get("regression") or {}).get("z3"))
                                                    for fx, _ in best.values()]:
        rp = (z or {}).get("min_replay")
        if rp:
            witness_claims.append(
                f"Model check ({label}): the solver's minimum-contribution basket ({rp['basket_key']}) was replayed on "
                f"Medusa v{version}; the engine {'returned the same receipt' if rp['agrees'] else 'DISAGREED with the model'}.")
    report = {
        "report_version": REPORT_VERSION,
        "generated_at": now(),
        "title": f"RedTag bounded verification report: {sc.scenario}",
        "synthetic_data": sc.synthetic,
        "scan": {"id": scan_id, "started_at": scan["started_at"], "finished_at": scan["finished_at"],
                 "status": scan["status"]},
        "engine": {"name": eng.get("engine", "medusa"), "version": version, "version_source": eng.get("source"),
                   "adapter_version": scan["adapter_version"]},
        "config_hash": scan["config_hash"],
        "declared_config_hash": s.get("declared_config_hash"),
        "engine_matches_declared_config": scan["config_hash"] == s.get("declared_config_hash"),
        "declared_intent": {"intent_hash": scan["intent_hash"], "note": sc.declared_intent.note,
                            "semantics": sc.declared_intent.semantics.model_dump(),
                            "margin_floor": sc.declared_intent.margin_floor,
                            "known_good_baskets": [b.model_dump() for b in sc.declared_intent.known_good_baskets],
                            "campaign_policy": sc.campaign_policy.model_dump(),
                            "known_good_baseline_before_fix": s.get("known_good_baseline", [])},
        "learned_semantics": [{"name": x["name"], "value": x["value"], "evidence": x["detail"].get("description"),
                               "run_ids": x["run_ids"]} for x in semantics],
        "supported_rule_types": SUPPORTED_RULE_TYPES,
        "unsupported_semantics": UNSUPPORTED_SEMANTICS,
        "bounds": {**(scan["bounds"] or {}), "skus": search.get("skus"),
                   "segments": "not varied", "channels": "default sales channel only",
                   "time_windows": "not varied", "action_sequence_depth": 1},
        "search": {
            "classes": classes,
            "candidates": search.get("candidates"),
            "assessment_counts": counts,
        },
        "solver": {"scan": z_scan, "after_fix": {fx["id"]: (fx.get("regression") or {}).get("z3")
                                                  for fx, _ in best.values()},
                   "modelled_subset": Z3_SUBSET},
        "findings": f_rows,
        "fixes": fix_rows,
        "money": {
            "note": "three separate numbers; never summed. All economics are synthetic and illustrative.",
            "confirmed_loss_per_reproduced_basket": [
                {"finding_id": f["id"], "basket": f["basket"], "confirmed_loss": f["confirmed_loss"],
                 "shortfall_vs_intent": f["shortfall_vs_intent"]} for f in reproduced],
            "maximum_exposure_within_tested_limits": (
                {"value": inflight["max_exposure_within_tested_limits"],
                 "basis": f"discount on completed orders beyond the usage budget of {inflight['declared_policy']['usage_budget']}, "
                          f"highest of {inflight['setup']['runs']} in-flight runs ({inflight['setup']['carts_per_run']} carts each)"}
                if inflight else "not measured in this scan (run python -m redtag.execute.inflight)"),
            "estimated_campaign_exposure": "not estimated in this scan (demand model planned for L3)",
        },
        "sampled_agreement": _agreement(s.get("agreement"), version),
        "coverage_matrix": coverage_matrix(semantics, search, z_scan, s.get("agreement"), findings, ooo_this_scan,
                                           inflight, s.get("hypotheses")),
        "llm_attack_ideas": s.get("hypotheses") or {"status": "not covered in this scan",
                                                    "reason": "run python -m redtag.search.hypotheses"},
        "inflight": {k: v for k, v in inflight.items() if k != "per_cart"} if inflight else
                    {"status": "not covered in this scan"},
        "not_covered_classes": [c for c, *_ in COVERAGE if c != "Order of operations"
                                and not (c == "Limits and concurrency" and inflight)],
        "claims": [
            "Findings are engine-confirmed: every number in a receipt is copied from the engine's response.",
            search_claim,
            *witness_claims,
            *([f"In-flight redemption exposure test ({inflight['setup']['runs']} runs, {inflight['setup']['carts_per_run']} "
               f"carts each, usage budget {inflight['declared_policy']['usage_budget']}): {inflight['label']}. It measures "
               f"promotion application and order completion on this engine for these runs only."] if inflight else []),
            "Classes and semantics marked not covered or unsupported were not checked.",
            "The LLM drafted fix suggestions and attack ideas only; fix status and every finding come from replay "
            "on the engine.",
        ],
        "run": {"scan_duration_s": s.get("duration_s"),
                "fix_regression_duration_s": round(sum((f.get("regression") or {}).get("duration_s") or 0 for f in fixes), 2),
                "runner": s.get("runner"), "engine_runs": len(store.list_runs(scan_id)),
                "llm_cost_usd": round(llm_cost, 6), "llm_models_served": sorted(llm_models)},
    }
    return report


# ---------------------------------------------------------------- HTML
def _e(v) -> str:
    return html.escape("" if v is None else str(v))


def _money(v) -> str:
    if v is None:
        return "–"
    if isinstance(v, (int, float)):
        s = f"₹{abs(v):,.2f}"
        s = s[:-3] if s.endswith(".00") else s
        return ("−" + s) if v < 0 else s
    return _e(v)


def _kv(d: dict | None) -> str:
    if not d:
        return "none"
    return ", ".join(f"{_e(k)} {_money(v)}" for k, v in d.items())


def render_html(r: dict) -> str:
    css = """
    :root{--ink:#1d2330;--mute:#5b6474;--line:#e3e6ec;--bg:#fafbfc;--ok:#1f7a4d;--bad:#b42318;--warn:#a15c07;--accent:#2f5bd3}
    *{box-sizing:border-box}body{margin:0;font:15px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--ink);background:var(--bg)}
    main{max-width:1080px;margin:0 auto;padding:32px 24px 64px}h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 10px;padding-top:8px;border-top:1px solid var(--line)}
    .mute{color:var(--mute)}.pill{display:inline-block;padding:1px 9px;border-radius:999px;font-size:12px;font-weight:600;border:1px solid currentColor}
    .ok{color:var(--ok)}.bad{color:var(--bad)}.warn{color:var(--warn)}table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line);margin:8px 0}
    th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line);vertical-align:top;font-size:14px}th{background:#f3f5f8;font-weight:600}
    code{font:12.5px ui-monospace,Consolas,monospace;background:#f0f2f5;padding:1px 5px;border-radius:4px;word-break:break-all}
    .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px}.card{background:#fff;border:1px solid var(--line);border-radius:8px;padding:12px 14px}
    .card b{display:block;font-size:20px}.banner{background:#fff7e6;border:1px solid #f2d39b;border-radius:8px;padding:8px 12px;margin:12px 0}
    .receipt{display:grid;grid-template-columns:1fr 1fr;gap:10px}.receipt .card h4{margin:0 0 6px}
    """
    p = []
    a = p.append
    a(f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
      f"<title>{_e(r['title'])}</title><style>{css}</style></head><body><main>")
    a(f"<h1>{_e(r['title'])}</h1><div class='mute'>Scan <code>{_e(r['scan']['id'])}</code> · generated {_e(r['generated_at'])} · report v{_e(r['report_version'])}</div>")
    if r["synthetic_data"]:
        a("<div class='banner'>Synthetic data. Catalogue, costs and promotions are illustrative; every engine number below is copied from the engine's own response.</div>")
    eng = r["engine"]
    a("<div class='grid'>")
    a(f"<div class='card'><span class='mute'>Engine</span><b>Medusa v{_e(eng['version'])}</b><span class='mute'>adapter {_e(eng['adapter_version'])}</span></div>")
    a(f"<div class='card'><span class='mute'>Findings confirmed on engine</span><b>{sum(1 for f in r['findings'] if f['replay_status'].startswith('confirmed'))}</b>"
      f"<span class='mute'>{_e(r['search']['candidates'])} baskets executed</span></div>")
    fx = [f["fix_status"] for f in r["findings"]]
    a(f"<div class='card'><span class='mute'>Fix status</span><b>{_e(', '.join(fx) or 'none')}</b></div>")
    a(f"<div class='card'><span class='mute'>Run</span><b>{_e(r['run']['scan_duration_s'])} s</b><span class='mute'>LLM cost ${_e(r['run']['llm_cost_usd'])}</span></div>")
    a("</div>")

    a("<h2>What was checked</h2><table>")
    a(f"<tr><th>Config hash</th><td><code>{_e(r['config_hash'])}</code> "
      f"{'<span class=\"pill ok\">matches declared config</span>' if r['engine_matches_declared_config'] else '<span class=\"pill warn\">engine differs from declared config</span>'}</td></tr>")
    a(f"<tr><th>Declared intent</th><td>{_e(r['declared_intent']['note'])}<br><span class='mute'>intent hash <code>{_e(r['declared_intent']['intent_hash'])}</code> · margin floor {_money(r['declared_intent']['margin_floor'])} · "
      f"{len(r['declared_intent']['known_good_baskets'])} known-good baskets</span></td></tr>")
    b = r["bounds"]
    a(f"<tr><th>Bounds</th><td>SKUs {_e(', '.join(b.get('skus') or []))}; up to {_e(b.get('max_units_per_sku'))} units per SKU, "
      f"{_e(b.get('max_total_units'))} units per basket; segments {_e(b['segments'])}; channels {_e(b['channels'])}; "
      f"time windows {_e(b['time_windows'])}; action-sequence depth {_e(b['action_sequence_depth'])}</td></tr>")
    for c in r["search"]["classes"]:
        pill = "ok" if c["label"] == EXHAUSTIVE else "warn"
        a(f"<tr><th>Search: {_e(c['class'])}</th><td><span class='pill {pill}'>{_e(c['label'])}</span> {_e(c['method'])}: {_e(c['note'])}"
          f"{('<br><span class=mute>config hash <code>' + _e(c['config_hash']) + '</code></span>') if c.get('config_hash') else ''}</td></tr>")
    cnt = r["search"]["assessment_counts"]
    a(f"<tr><th>Outcome per basket</th><td>{_e(cnt.get('cleared'))} cleared · {_e(cnt.get('finding_candidate'))} finding · "
      f"{_e(cnt.get('differs_above_floor'))} differ above floor · {_e(cnt.get('unmodelled'))} unmodelled · {_e(cnt.get('error'))} errors</td></tr>")
    a("</table>")

    a("<h2>Learned engine semantics (probes)</h2><table><tr><th>Semantic</th><th>Value</th><th>Evidence</th></tr>")
    for s in r["learned_semantics"]:
        a(f"<tr><td>{_e(s['name'])}</td><td><code>{_e(s['value'])}</code></td><td>{_e(s['evidence'])} <span class='mute'>(runs {_e(s['run_ids'])})</span></td></tr>")
    a("</table>")

    a("<h2>Findings</h2>")
    if not r["findings"]:
        a("<p>No findings within the stated bounds. This is not a statement about baskets, rules or classes outside them.</p>")
    for f in r["findings"]:
        a(f"<h3>{_e(f['id'])} · basket {_e(_kv(f['basket']).replace('₹', ''))} · {_e(f['class'])}</h3>")
        a(f"<p><span class='pill ok'>{_e(f['replay_status'])}</span> · applied against intent: <code>{_e(', '.join(f['promotions_applied_against_intent']) or 'none')}</code></p>")
        a("<div class='receipt'>")
        for side, title in (("intended", "Intended (declared intent)"), ("engine", f"Engine receipt (Medusa v{eng['version']})")):
            d = f[side]
            cb = d.get("contribution_breakdown") or {}
            a(f"<div class='card'><h4>{_e(title)}</h4><table>"
              f"<tr><td>Discounts</td><td>{_kv(d.get('discounts'))}</td></tr>"
              f"<tr><td>Amount paid</td><td>{_money(d.get('paid'))}</td></tr>"
              f"<tr><td>Cost of goods</td><td>{_money(cb.get('cost_of_goods'))}</td></tr>"
              f"<tr><td>Cost of free goods</td><td>{_money(cb.get('cost_of_free_goods'))}</td></tr>"
              f"<tr><td>Reward liabilities</td><td>{_money(cb.get('reward_liabilities'))}</td></tr>"
              f"<tr><th>Contribution</th><th class='{'bad' if (d.get('contribution') or 0) < 0 else 'ok'}'>{_money(d.get('contribution'))}</th></tr>"
              "</table></div>")
        a("</div>")
        a(f"<p class='mute'>Contribution = amount paid − cost of goods − cost of free goods − declared reward liabilities. "
          f"Confirmed loss {_money(f['confirmed_loss'])}; shortfall vs intent {_money(f['shortfall_vs_intent'])} (separate numbers). "
          f"Best fix result: <b>{_e(f['fix_status'])}</b> ({_e(f['fix_id'])}, {_e(f['fix_attempts'])} attempt(s) replayed on the engine).</p>")

    a("<h2>Fixes</h2>")
    if not r["fixes"]:
        a("<p>No fixes drafted.</p>")
    for x in r["fixes"]:
        cls = {"fixed": "ok", "exploit_blocked_intent_regression_failed": "bad", "not_fixed": "bad"}.get(x["status"], "warn")
        a(f"<h3>{_e(x['id'])} <span class='pill {cls}'>{_e(x['status_text'])}</span></h3>")
        a(f"<p>Source: {_e(x['source'])}{(' (' + _e(', '.join(x['llm_models'])) + ')') if x.get('llm_models') else ''} · "
          f"approved by {_e((x.get('approval') or {}).get('by'))} at {_e((x.get('approval') or {}).get('at'))}"
          f"{' · rolled back to baseline' if x.get('rolled_back') else ''}</p>")
        a(f"<p><code>{_e(json.dumps(x['changes']))}</code></p>")
        if x.get("explanation"):
            a(f"<p class='mute'>{_e(x['explanation'])}</p>")
        pr = x.get("prediction")
        if pr:
            a(f"<p class='mute'>{_e(pr.get('label'))}: blocks finding = {_e(pr.get('finding_blocked'))}, keeps known-good = {_e(pr.get('known_good_preserved'))}</p>")
        rg = x.get("regression")
        if rg:
            a("<table><tr><th>Replay on engine</th><th>Detail</th><th>Result</th></tr>")
            for y in rg["failing"]:
                a(f"<tr><td>Failing basket {_e(_kv(y['items']).replace('₹', ''))}</td><td>paid {_money(y['before_paid'])} → {_money(y['after_paid'])}; contribution {_money(y['after_contribution'])}</td>"
                  f"<td class='{'ok' if y['pass'] else 'bad'}'>{'pass' if y['pass'] else 'fail'}</td></tr>")
            for y in rg["known_good"]:
                a(f"<tr><td>Known-good: {_e(y['name'])}</td><td>expected {_kv(y['expected'])}; observed {_kv(y['observed'])}</td>"
                  f"<td class='{'ok' if y['pass'] else 'bad'}'>{'pass' if y['pass'] else 'fail'}</td></tr>")
            bd = rg["bounds"]
            a(f"<tr><td>All baskets within bounds</td><td>{_e(bd.get('baskets'))} baskets: {_e(bd.get('cleared'))} cleared, "
              f"{len(bd.get('below_floor') or [])} below floor, {len(bd.get('gives_less_than_intended') or [])} give less than intended</td>"
              f"<td class='{'ok' if not bd.get('below_floor') else 'bad'}'>{'pass' if not bd.get('below_floor') else 'fail'}</td></tr></table>")
        for w in x.get("warnings", []):
            a(f"<p class='warn'>Warning: {_e(w)}</p>")

    m = r["money"]
    a("<h2>Money (three separate numbers)</h2><table>")
    a("<tr><th>Confirmed loss per reproduced basket</th><td>" + ("; ".join(
        f"{_e(_kv(x['basket']).replace('₹', ''))}: {_money(x['confirmed_loss'])} (shortfall vs intent {_money(x['shortfall_vs_intent'])})"
        for x in m["confirmed_loss_per_reproduced_basket"]) or "none") + "</td></tr>")
    mx = m["maximum_exposure_within_tested_limits"]
    a(f"<tr><th>Maximum exposure within tested limits</th><td>"
      + (f"{_money(mx['value'])} <span class='mute'>({_e(mx['basis'])})</span>" if isinstance(mx, dict) else _e(mx))
      + "</td></tr>")
    a(f"<tr><th>Estimated campaign exposure</th><td>{_e(m['estimated_campaign_exposure'])}</td></tr></table>")
    a(f"<p class='mute'>{_e(m['note'])}</p>")

    hy = r["llm_attack_ideas"]
    a("<h2>LLM attack ideas</h2>")
    if hy.get("status") != "run":
        a(f"<p>{_e(hy.get('status'))}. {_e(hy.get('reason', ''))}</p>")
    else:
        a(f"<p>{_e(hy['families'])} attack families from {_e(', '.join(hy['llm']['served_models']))} became "
          f"{_e(hy['candidates'])} candidates ({_e(hy['distinct_baskets_run'])} distinct baskets), every one run on Medusa "
          f"v{_e(eng['version'])}: {_e(hy['below_floor'])} below the margin floor, {len(hy['new_findings'])} new finding(s), "
          f"{_e(hy['rejected'])} rejected before running. Source tag in the evidence: <code>{_e(hy['source_tag'])}</code>. "
          f"{_e(hy['note'])}</p>")
        a("<table><tr><th>Family (LLM)</th><th>Rationale (LLM)</th><th>Candidates run on the engine</th></tr>")
        for h in hy["hypotheses"]:
            cands = "<br>".join(
                f"{_e(c['basket_key'])} <span class='mute'>({_e(c['origin'])}, run {_e(c.get('run_id'))})</span>: "
                f"paid {_money(c.get('engine_paid'))}, contribution {_money(c.get('engine_contribution'))} "
                f"<span class='{'bad' if c.get('status') == 'finding_candidate' else 'ok'}'>{_e(c.get('status'))}</span>"
                f"{' (already a finding)' if c.get('already_a_finding') else ''}"
                f"{(' → ' + _e(c['finding_id'])) if c.get('finding_id') else ''}" for c in h["candidates"])
            rej = "".join(f"<br><span class='mute'>rejected: {_e(x['reason'])}</span>" for x in h["rejected"])
            a(f"<tr><td>{_e(h['family'])}</td><td class='mute'>{_e(h['rationale'])}</td><td>{cands or '–'}{rej}</td></tr>")
        a("</table>")

    fl = r["inflight"]
    a("<h2>In-flight redemption exposure test</h2>")
    if fl.get("status") == "not covered in this scan":
        a("<p>Not covered in this scan.</p>")
    else:
        dp, su = fl["declared_policy"], fl["setup"]
        a(f"<p>A test code promotion ({_money(su['discount'])} off) with a usage budget of {_e(dp['usage_budget'])} "
          f"(declared cap: {_e(dp['cap_type'])}) was entered in {_e(su['carts_per_run'])} carts by "
          f"{_e(su['parallel_clients'])} parallel clients before any checkout, then every cart checked out at once. "
          f"Result: <b>{_e(fl['label'])}</b>. Scope: {_e(fl['scope'])}.</p>")
        a("<table><tr><th>Run</th><th>Carts showing the discount</th><th>Orders completed</th>"
          "<th>Orders with the discount</th><th>Medusa usage counter</th><th>Shown, then refused at checkout</th>"
          "<th>Shown, then charged the full price</th><th>Result</th></tr>")
        for i, x in enumerate(fl["runs"], 1):
            cls = "ok" if x["status"] == "expected_in_flight_validity" else "bad"
            a(f"<tr><td>{i}</td><td>{x['applied_in_carts']}</td><td>{x['completed_orders']}</td>"
              f"<td>{x['completed_with_code']}</td><td>{_e(x['engine_used_counter'])}</td>"
              f"<td>{x.get('shown_then_refused_at_checkout', '–')}</td><td>{x.get('shown_then_completed_at_higher_price', '–')}</td>"
              f"<td class='{cls}'>{_e(x['label'])}</td></tr>")
        a("</table>")
        paid_more = (fl["range"].get("shown_then_completed_at_higher_price") or [0, 0])[1]
        if paid_more:
            a(f"<p class='warn'>Observation (customer side, not part of the classification): in each run some carts showed "
              f"the discount, then completed at the full price after the budget ran out (up to {paid_more} per run). The "
              f"merchant gave no discount beyond the budget, but those customers paid more than their cart showed.</p>")
        for e in sorted({re.sub(r"cart_[A-Z0-9]+", "cart_…", e) for x in fl["runs"] for e in x.get("distinct_errors", [])})[:2]:
            a(f"<p class='mute'>Engine response at checkout: <code>{_e(e)}</code></p>")

    ag = r["sampled_agreement"]
    a("<h2>Sampled model-to-engine agreement</h2>")
    if ag["status"] != "run":
        a(f"<p>{_e(ag['status'])}. {_e(ag['note'])}</p>")
    else:
        a(f"<p>{_e(ag['note'])}</p><table><tr><th>Generator</th><th>Baskets</th><th>Agree</th><th>Rate</th></tr>")
        for g, v in ag["generators"].items():
            a(f"<tr><td>{_e(g)}</td><td>{_e(v['cases'])}</td><td>{_e(v['agree'])}</td><td>{_e(v['rate'])}</td></tr>")
        ec = ag.get("enumeration_check")
        if ec:
            a(f"<tr><td>every enumeration run of this scan</td><td>{_e(ec['cases'])}</td><td>{_e(ec['agree'])}</td><td>{_e(ec['rate'])}</td></tr>")
        a("</table><table><tr><th>Promotions applied (model)</th><th>Baskets</th><th>Agree</th></tr>")
        for c, v in ag["by_combination"].items():
            a(f"<tr><td>{_e(c)}</td><td>{_e(v['cases'])}</td><td>{_e(v['agree'])}</td></tr>")
        a("</table>")
        dis = ag["disagreements"] + ((ag.get("enumeration_check") or {}).get("disagreements") or [])
        if dis:
            a("<table><tr><th>Disagreement</th><th>Model</th><th>Engine</th></tr>")
            for d in dis:
                a(f"<tr><td>{_e(d['basket_key'])} <span class='mute'>(run {_e(d['run_id'])})</span></td>"
                  f"<td>{_money(d['model']['total'])}; {_kv(d['model']['discounts'])}</td>"
                  f"<td class='bad'>{_money(d['engine']['total'])}; {_kv(d['engine']['discounts'])}</td></tr>")
            a("</table>")
        else:
            a("<p class='ok'>No disagreements in the sample.</p>")

    a("<h2>Coverage matrix</h2><table><tr><th>Class</th><th>This build</th><th>This scan</th><th>Search label</th>"
      "<th>Findings</th><th>Examples</th></tr>")
    for c in r["coverage_matrix"]:
        st_cls = {"implemented": "ok", "partial": "warn"}.get(c["status"], "mute")
        a(f"<tr><td><b>{_e(c['class'])}</b></td><td><span class='pill {st_cls}'>{_e(c['status'])}</span></td>"
          f"<td>{_e(c['this_scan'])}{('<br><span class=mute>' + _e(c['note']) + '</span>') if c.get('note') else ''}</td>"
          f"<td>{_e(c['label'])}</td><td>{_e(c['findings'])}</td><td class='mute'>{_e(c['examples'])}</td></tr>")
    a("</table>")
    ooo = next((c for c in r["coverage_matrix"] if c["checks"]), None)
    if ooo:
        a("<table><tr><th>Order of operations: check</th><th>Probe</th><th>Learned value</th><th>Status</th></tr>")
        for k in ooo["checks"]:
            a(f"<tr><td>{_e(k['check'])}</td><td><code>{_e(k['probe'])}</code> <span class='mute'>(runs {_e(k['run_ids'])})</span></td>"
              f"<td><code>{_e(k['value'])}</code></td><td class='{'ok' if k['status'] == 'tested' else 'warn'}'>{_e(k['status'])}</td></tr>")
        a("</table>")

    a("<h2>Supported rule types and unsupported semantics</h2><div class='grid'><div class='card'><h4>Modelled</h4><ul>"
      + "".join(f"<li>{_e(x)}</li>" for x in r["supported_rule_types"]) + "</ul></div><div class='card'><h4>Not covered in this scan</h4><ul>"
      + "".join(f"<li>{_e(x)}</li>" for x in r["unsupported_semantics"]) + "</ul></div></div>")

    a("<h2>What this report claims</h2><ul>" + "".join(f"<li>{_e(c)}</li>" for c in r["claims"]) + "</ul>")
    rn = r["run"]
    a(f"<p class='mute'>Run: scan {_e(rn['scan_duration_s'])} s, fix regressions {_e(rn['fix_regression_duration_s'])} s, "
      f"{_e(rn['engine_runs'])} engine runs, runner {_e(rn['runner'])}, LLM cost ${_e(rn['llm_cost_usd'])} "
      f"({_e(', '.join(rn['llm_models_served']) or 'no LLM calls')}).</p>")
    a("</main></body></html>")
    return "".join(p)


def banned_words_in(text: str) -> list[str]:
    low = text.lower()
    return [w for w in BANNED if w in low]


def write_report(store: Store, scan_id: str, sc: Scenario, out_dir: Path | None = None) -> tuple[Path, Path]:
    r = build_report(store, scan_id, sc)
    js, ht = json.dumps(r, indent=2, default=str), render_html(r)
    bad = banned_words_in(js) + banned_words_in(ht)
    if bad:
        raise ValueError(f"report contains banned vocabulary: {sorted(set(bad))}")
    out = out_dir or ROOT / "reports"
    out.mkdir(parents=True, exist_ok=True)
    jp, hp = out / f"{scan_id}.json", out / f"{scan_id}.html"
    jp.write_text(js, encoding="utf-8")
    hp.write_text(ht, encoding="utf-8")
    return jp, hp


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    st = Store()
    arg = sys.argv[1] if len(sys.argv) > 1 else "latest"
    scan_id = st.list_scans(1)[0]["id"] if arg == "latest" else arg
    sc_path = ROOT / "engine" / "medusa" / "seed" / f"{st.get_scan(scan_id)['scenario']}.json"
    jp, hp = write_report(st, scan_id, Scenario.load(sc_path))
    print(jp)
    print(hp)


if __name__ == "__main__":
    main()
