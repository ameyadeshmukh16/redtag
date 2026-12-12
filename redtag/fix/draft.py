"""Fix drafting (L1 step 8). The LLM suggests the smallest config change; it decides nothing.

Pipeline: build prompt -> LLM returns ChangeSet JSON -> Pydantic validation -> structural check
(promotions exist, change applies to the config) -> dry-run prediction with the reference model under
the *learned* engine semantics (labelled as a model prediction, not engine evidence) -> stored as a
draft awaiting human approval. Engine replay (step 10) is what decides whether a fix is valid.
"""
from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel, Field

from redtag.assess.contribution import model_contribution
from redtag.llm.client import LLMClient, LLMUnavailable
from redtag.model.evaluate import Unsupported, evaluate
from redtag.model.rules import ChangeSet, EngineConfig, Scenario, Semantics, apply_change_to_config

SYSTEM = """You are a promotion-configuration assistant inside RedTag, a pre-release assurance tool.
A deterministic scan has found a basket where the promotion engine's real behaviour loses money against
the merchant's declared intent. Propose the SMALLEST configuration change that blocks the loss while
keeping every known-good basket's intended promotions. Use only the allowed change operations.
Respect the learned engine semantics: they were measured on the live engine and override documentation
or your assumptions. Your proposal is a suggestion only; it will be replayed on the engine before anyone
calls it a fix. Write the explanation in plain language for a merchandising manager (2-4 sentences)."""

OPS_HELP = """Allowed operations (field "op"):
- update_promotion_rule: {promotion, scope: rules|buy_rules|target_rules, attribute, new_attribute?, new_operator?, new_values?}
- add_promotion_rule: {promotion, scope, rule: {attribute, operator, values}}
- remove_promotion_rule: {promotion, scope, attribute}
- update_application_method: {promotion, fields: {value|max_quantity|buy_rules_min_quantity|apply_to_quantity|allocation: ...}}
- set_promotion_status: {promotion, status: active|inactive|draft}
"promotion" is the promotion CODE. Rule values are strings. Product references look like "{product:<handle>}"."""


class Prediction(BaseModel):
    label: str = "model prediction under learned engine semantics (not engine evidence)"
    semantics: Semantics
    baskets: list[dict] = Field(default_factory=list)
    finding_blocked: bool | None = None
    known_good_preserved: bool | None = None
    note: str = ""


class FixDraft(BaseModel):
    finding_id: str
    changeset: ChangeSet
    status: str = "drafted"  # drafted -> approved | rejected -> applied -> fixed | candidate_change | exploit_blocked_intent_regression_failed
    source: str = "llm"
    llm: dict = Field(default_factory=dict)
    prompt_sha256: str = ""
    prediction: Prediction | None = None
    validation_errors: list[str] = Field(default_factory=list)


def build_prompt(sc: Scenario, finding: dict, config: EngineConfig, semantics: dict[str, str]) -> str:
    key_of = {p.code: p.key for p in sc.promotions}
    promos = [{"key": key_of.get(p.code), **p.canonical()} for p in config.promotions]
    catalogue = [{"handle": c.handle, "price": c.price, "declared_cost": c.cost} for c in sc.catalogue]
    eng, intended = finding["engine_receipt"], finding.get("intended_receipt") or {}
    learned = dict(semantics)
    if learned.get("threshold_basis") == "pre_discount":
        learned["threshold_basis_meaning"] = (
            "cart-total rules (subtotal, item_subtotal, item_total, total) are compared against the basket "
            "total BEFORE buy-get/item discounts on this engine; changing the attribute does not change this")
    ctx = {
        "engine": f"Medusa v{finding.get('engine_version')}",
        "currency": sc.region.currency_code,
        "catalogue": catalogue,
        "promotions": promos,
        "declared_intent": sc.declared_intent.note,
        "known_good_baskets": [b.model_dump() for b in sc.declared_intent.known_good_baskets],
        "bounds": sc.bounds.model_dump(),
        "learned_engine_semantics": learned,
        "finding": {
            "basket": finding["basket"],
            "engine_receipt": {"subtotal": eng["subtotal"], "total_paid": eng["total"],
                               "discounts": {a["code"]: a["amount"] for a in eng["adjustments"]}},
            "intended_receipt": {"total_paid": intended.get("total"), "discounts": intended.get("discounts")},
            "engine_contribution": finding["engine_contribution"]["contribution"],
            "intended_contribution": (finding.get("intended_contribution") or {}).get("contribution"),
            "promotions_applied_against_intent": finding.get("unexpected_promotions"),
            "promotions_missing_vs_intent": finding.get("missing_promotions"),
        },
    }
    return f"{OPS_HELP}\n\nContext (JSON):\n{json.dumps(ctx, indent=1)}\n\nReturn a ChangeSet."


def validate_changeset(sc: Scenario, config: EngineConfig, cs: ChangeSet) -> tuple[EngineConfig | None, list[str]]:
    errors: list[str] = []
    codes = {p.code for p in config.promotions}
    cfg = config
    for ch in cs.changes:
        if ch.promotion not in codes:
            errors.append(f"unknown promotion code {ch.promotion!r}")
            continue
        try:
            cfg = apply_change_to_config(cfg, ch)
        except (KeyError, ValueError, TypeError) as e:
            errors.append(f"{ch.op} on {ch.promotion}: {e}")
    return (None if errors else cfg), errors


def predict(sc: Scenario, new_config: EngineConfig, finding: dict, semantics: Semantics) -> Prediction:
    prices = {c.handle: c.price for c in sc.catalogue}
    key_of = {p.code: (p.key or p.code) for p in sc.promotions}
    pred = Prediction(semantics=semantics)
    try:
        m = evaluate(new_config.promotions, finding["basket"], prices, semantics, sc.region.currency_code)
        c = model_contribution(sc, m)
        blocked = c.contribution >= sc.declared_intent.margin_floor
        pred.baskets.append({"kind": "finding", "items": finding["basket"], "predicted_total": m.total,
                             "predicted_discounts": m.discounts, "predicted_contribution": c.contribution,
                             "pass": blocked})
        pred.finding_blocked = blocked
        ok_all = True
        for b in sc.declared_intent.known_good_baskets:
            m = evaluate(new_config.promotions, b.items, prices, semantics, sc.region.currency_code)
            got = {key_of.get(k, k): v for k, v in m.discounts.items()}
            exp = b.expected_adjustments if b.expected_adjustments is not None else None
            ok = (got == exp) if exp is not None else (set(got) == set(b.expected_promotions))
            ok_all &= ok
            pred.baskets.append({"kind": "known_good", "name": b.name, "items": b.items,
                                 "predicted_discounts": got, "expected": exp, "pass": ok})
        pred.known_good_preserved = ok_all
    except Unsupported as e:
        pred.note = f"not predictable in the modelled subset: {e}"
    return pred


def draft_fix(sc: Scenario, finding: dict, config: EngineConfig, semantics: dict[str, str],
              llm: LLMClient | None = None) -> FixDraft:
    llm = llm or LLMClient.from_env()
    prompt = build_prompt(sc, finding, config, semantics)
    n_before, a_before = len(llm.calls), len(llm.attempts)
    cs = llm.complete_json(SYSTEM, prompt, ChangeSet)  # raises LLMUnavailable on failure
    new_cfg, errors = validate_changeset(sc, config, cs)
    learned = Semantics(threshold_basis=semantics.get("threshold_basis")
                        if semantics.get("threshold_basis") in ("pre_discount", "post_item_discounts")
                        else "pre_discount")
    calls = [c.__dict__ for c in llm.calls[n_before:]]
    return FixDraft(
        finding_id=finding["id"],
        changeset=cs,
        status="drafted" if not errors else "invalid",
        source="llm",
        llm={"provider": llm.provider, "requested_model": llm.model, "calls": calls,
             "served_models": sorted({c["model"] for c in calls}),
             "attempts": llm.attempts[a_before:],
             "cost_usd": sum((c.get("cost_usd") or 0) for c in calls)},
        prompt_sha256=hashlib.sha256((SYSTEM + prompt).encode()).hexdigest(),
        prediction=predict(sc, new_cfg, finding, learned) if new_cfg else None,
        validation_errors=errors,
    )


def manual_fix(sc: Scenario, finding: dict, config: EngineConfig, semantics: dict[str, str],
               changeset: ChangeSet) -> FixDraft:
    """A human-entered change goes through the same validation and prediction (source = 'human')."""
    new_cfg, errors = validate_changeset(sc, config, changeset)
    learned = Semantics(threshold_basis=semantics.get("threshold_basis", "pre_discount")
                        if semantics.get("threshold_basis") in ("pre_discount", "post_item_discounts") else "pre_discount")
    return FixDraft(finding_id=finding["id"], changeset=changeset, status="drafted" if not errors else "invalid",
                    source="human", prediction=predict(sc, new_cfg, finding, learned) if new_cfg else None,
                    validation_errors=errors)


__all__ = ["FixDraft", "Prediction", "draft_fix", "manual_fix", "build_prompt", "validate_changeset", "predict",
           "LLMUnavailable"]
