"""Semantic probes: small calibrated baskets that reveal how the engine actually evaluates rules.

Each probe returns a LearnedSemantic with the engine runs it used as evidence. Values:
  threshold_basis        pre_discount | post_item_discounts | untested
  single_vs_across_calls same | differs | untested
  rounding               exact | rounded(<n> dp) | differs | untested
"""
from __future__ import annotations

from typing import Callable

from pydantic import BaseModel, Field

from redtag.adapter.base import CartRun
from redtag.model.evaluate import TOTAL_ATTRS, evaluate
from redtag.model.rules import ApplicationMethod, Promotion, Rule, Scenario, Semantics, parse_product_ref, product_ref


class LearnedSemantic(BaseModel):
    name: str
    value: str
    description: str
    detail: dict = Field(default_factory=dict)
    runs: list[CartRun] = Field(default_factory=list, exclude=True)


def _threshold_pairs(sc: Scenario):
    """(buyget promotion, standard promotion with a cart-total rule) pairs."""
    bgs = [p for p in sc.promotions if p.type == "buyget" and p.status == "active"]
    sts = [p for p in sc.promotions if p.type == "standard" and p.status == "active"
           and any(r.attribute in TOTAL_ATTRS and r.operator in ("gte", "gt") for r in p.rules)]
    return [(b, s) for b in bgs for s in sts]


def probe_threshold_basis(adapter, sc: Scenario) -> LearnedSemantic:
    """Find a basket whose pre-discount total meets a cart-total threshold but whose post-buy-get total does not,
    then see whether the engine applies the threshold promotion."""
    prices = {c.handle: c.price for c in sc.catalogue}
    for bg, st in _threshold_pairs(sc):
        rule = next(r for r in st.rules if r.attribute in TOTAL_ATTRS)
        threshold = float(rule.values[0])
        tgt = [parse_product_ref(v) for r in bg.application_method.target_rules for v in r.values]
        tgt = [h for h in tgt if h in prices] or sc.scope_skus()
        sku = tgt[0]
        for q in range(1, sc.bounds.max_units_per_sku + 1):
            basket = {sku: q}
            m = evaluate([bg], basket, prices, Semantics())  # buy-get only, to get the post-item-discount total
            pre, post = m.subtotal, m.total
            if pre >= threshold > post:
                run = adapter.create_cart(basket)
                applied = st.code in run.receipt.promotions_applied
                value = "pre_discount" if applied else "post_item_discounts"
                return LearnedSemantic(
                    name="threshold_basis", value=value,
                    description=f"{st.code} rule `{rule.attribute} {rule.operator} {rule.values[0]}` "
                                f"{'applied' if applied else 'did not apply'} at pre-discount {pre:g} / "
                                f"post-buy-get {post:g} ({bg.code})",
                    detail={"basket": basket, "threshold": threshold, "pre_discount_total": pre,
                            "post_buyget_total": post, "standard_applied": applied, "buyget": bg.code,
                            "standard": st.code, "engine_total": run.receipt.total},
                    runs=[run],
                )
    return LearnedSemantic(name="threshold_basis", value="untested",
                           description="no buy-get + cart-total threshold pair with a separating basket in bounds")


def probe_single_vs_across(adapter, sc: Scenario) -> LearnedSemantic:
    """Same basket in one call vs one unit per call."""
    bg = next((p for p in sc.promotions if p.type == "buyget"), None)
    if bg:
        tgt = [parse_product_ref(v) for r in bg.application_method.target_rules for v in r.values]
        sku = next((h for h in tgt if h), sc.scope_skus()[0])
        q = (bg.application_method.buy_rules_min_quantity or 1) + (bg.application_method.apply_to_quantity or 1)
    else:
        sku, q = sc.scope_skus()[0], 2
    basket = {sku: min(q, sc.bounds.max_units_per_sku)}
    one = adapter.create_cart(basket)
    inc = adapter.create_cart_incremental(basket)
    a, b = one.receipt, inc.receipt
    same = (a.total == b.total and a.discount_by_code() == b.discount_by_code())
    return LearnedSemantic(
        name="single_vs_across_calls", value="same" if same else "differs",
        description=f"basket {basket}: one call total {a.total:g} {a.discount_by_code()}; "
                    f"{sum(basket.values())} separate calls total {b.total:g} {b.discount_by_code()}",
        detail={"basket": basket, "single": a.model_dump(), "incremental": b.model_dump()},
        runs=[one, inc],
    )


def probe_rounding(adapter, sc: Scenario, price: float = 333.33, pct: float = 10, qty: int = 3) -> LearnedSemantic:
    """Percentage discount on a non-round price, using a probe product + temporary probe promotion."""
    handle = adapter.ensure_probe_product("odd-price", price)
    promo = Promotion(
        code=adapter.managed_prefix + "PROBE-PCT", type="standard", is_automatic=True, status="active",
        application_method=ApplicationMethod(
            type="percentage", target_type="items", allocation="each", value=pct, max_quantity=100,
            target_rules=[Rule(attribute="items.product.id", operator="eq", values=[product_ref(handle)])]),
    )
    adapter.add_temp_promotion(promo)
    try:
        run = adapter.create_cart({handle: qty})
    finally:
        adapter.delete_promotion(promo.code)
    engine_disc = run.receipt.discount_by_code().get(promo.code, 0.0)
    exact = price * qty * pct / 100
    delta = round(engine_disc - exact, 9)
    if abs(delta) < 1e-9:
        value = "exact"
    else:
        value = "differs"
        for dp in (0, 1, 2, 3, 4):
            if abs(round(exact, dp) - engine_disc) < 1e-9 or abs(round(price * pct / 100, dp) * qty - engine_disc) < 1e-9:
                value = f"rounded({dp} dp)"
                break
    return LearnedSemantic(
        name="rounding", value=value,
        description=f"{pct:g}% off {qty} x {price:g}: exact {exact:.6f}, engine {engine_disc:.6f} (delta {delta:+.6f})",
        detail={"price": price, "pct": pct, "qty": qty, "exact": exact, "engine_discount": engine_disc,
                "delta": delta, "engine_total": run.receipt.total},
        runs=[run],
    )


PROBES: list[Callable] = [probe_threshold_basis, probe_single_vs_across, probe_rounding]


def run_probes(adapter, sc: Scenario) -> list[LearnedSemantic]:
    return [p(adapter, sc) for p in PROBES]


def learned_model_semantics(learned: list[LearnedSemantic]) -> Semantics:
    tb = next((s.value for s in learned if s.name == "threshold_basis"), "untested")
    return Semantics(threshold_basis=tb if tb in ("pre_discount", "post_item_discounts") else "pre_discount")
