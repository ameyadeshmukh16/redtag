"""Plain-language titles and explanations for the story UI. Deterministic (no LLM): built from the
scenario and engine-reported numbers only."""
from __future__ import annotations

from redtag.model.evaluate import TOTAL_ATTRS
from redtag.model.rules import Promotion, Scenario, parse_product_ref


def _rupees(v: float) -> str:
    return f"₹{v:,.0f}" if float(v).is_integer() else f"₹{v:,.2f}"


def _names(sc: Scenario, rules) -> str:
    titles = {c.handle: c.title.lower() for c in sc.catalogue}
    hs = [parse_product_ref(v) or v for r in rules for v in r.values]
    return ", ".join(titles.get(h, h) for h in hs) or "any item"


def promo_title(sc: Scenario, p: Promotion) -> str:
    am = p.application_method
    if p.type == "buyget":
        get = "free" if am.type == "percentage" and am.value == 100 else (
            f"{am.value:g}% off" if am.type == "percentage" else f"{_rupees(am.value)} off")
        item = _names(sc, am.target_rules)
        return f"Buy {am.buy_rules_min_quantity}, get {am.apply_to_quantity} {get}" + (f" ({item})" if item else "")
    amount = _rupees(am.value) if am.type == "fixed" else f"{am.value:g}%"
    thr = next((r for r in p.rules if r.attribute in TOTAL_ATTRS and r.operator in ("gte", "gt")), None)
    target = "orders" if am.target_type == "order" else _names(sc, am.target_rules)
    return f"{amount} off {target}" + (f" of {_rupees(float(thr.values[0]))}+" if thr else "")


def promo_detail(sc: Scenario, p: Promotion) -> str:
    am = p.application_method
    if p.type == "buyget":
        cap = f" Up to {am.max_quantity} free per order." if am.max_quantity else ""
        return f"Every {am.buy_rules_min_quantity} bought unlocks {am.apply_to_quantity} free.{cap}"
    thr = next((r for r in p.rules if r.attribute in TOTAL_ATTRS), None)
    return f"Applies when the order total ({thr.attribute}) is {_rupees(float(thr.values[0]))} or more." if thr else ""


def intent_plain(sc: Scenario) -> str:
    """The declared intent in one plain sentence (from the declared semantics and promotion titles)."""
    parts = []
    for p in sc.promotions:
        thr = next((r for r in p.rules if r.attribute in TOTAL_ATTRS), None)
        if thr and sc.declared_intent.semantics.threshold_basis == "post_item_discounts":
            parts.append(f"“{promo_title(sc, p)}” should only count what the customer actually spends after free items "
                         f"and item discounts")
        else:
            parts.append(f"“{promo_title(sc, p)}” works as written")
    return "; ".join(parts) + "."


def explain_finding(sc: Scenario, f: dict) -> dict:
    """Headline + one 'why' sentence for a finding, from engine numbers."""
    by_code = {p.code: p for p in sc.promotions}
    eng = f["engine_receipt"]
    intended = f.get("intended_receipt") or {}
    loss = f.get("confirmed_loss") or 0
    paid, should = eng["total"], intended.get("total")
    headline = (f"Customer should pay {_rupees(should)}. Medusa charged {_rupees(paid)}."
                if should is not None else f"Medusa charged {_rupees(paid)}.")
    impact = (f"You lose {_rupees(loss)} on every order like this." if loss > 0
              else f"You earn {_rupees(-f['engine_contribution']['contribution'])} less than intended.")
    why = "Medusa applied a promotion your intent says should not apply."
    for code in f.get("unexpected_promotions") or []:
        p = by_code.get(code)
        thr = p and next((r for r in p.rules if r.attribute in TOTAL_ATTRS), None)
        if p and thr:
            item_disc = sum(a["amount"] for a in eng["adjustments"]
                            if by_code.get(a["code"]) and by_code[a["code"]].application_method.target_type == "items")
            after = eng["subtotal"] - item_disc
            why = (f"The “{promo_title(sc, p)}” offer checks the basket total before the free item is taken off: "
                   f"Medusa sees {_rupees(eng['subtotal'])}, but after the free item the customer is only spending "
                   f"{_rupees(after)}, below the {_rupees(float(thr.values[0]))} you intended.")
            break
    return {"headline": headline, "impact": impact, "why": why}
