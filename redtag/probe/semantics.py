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
from redtag.model.rules import (ApplicationMethod, Promotion, Rule, Scenario, Semantics, model_semantics,
                                parse_product_ref, product_ref)
from redtag.search.enumerate import scenario_baskets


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
        for basket in scenario_baskets(sc):  # smallest baskets first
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


def probe_standard_order(adapter, sc: Scenario, price: float = 333.33, qty: int = 3) -> LearnedSemantic:
    """Which standard promotion is applied first: an item-level percentage (value 10) or an order-level fixed
    amount (value 100)? Two temporary probe promotions on the probe product, one cart.

      items_then_order: 10% of 999.99 = 99.999, then 100 off      -> total 799.991
      value_desc:       100 off first, then 10% of 899.99 = 89.999 -> total 809.991
    """
    handle = adapter.ensure_probe_product("odd-price", price)
    pct = Promotion(
        code=adapter.managed_prefix + "PROBE-ORD-PCT", type="standard", is_automatic=True, status="active",
        application_method=ApplicationMethod(
            type="percentage", target_type="items", allocation="each", value=10, max_quantity=100,
            target_rules=[Rule(attribute="items.product.id", operator="eq", values=[product_ref(handle)])]))
    fixed = Promotion(
        code=adapter.managed_prefix + "PROBE-ORD-FIX", type="standard", is_automatic=True, status="active",
        application_method=ApplicationMethod(type="fixed", target_type="order", value=100,
                                             currency_code=sc.region.currency_code))
    adapter.add_temp_promotion(pct)
    adapter.add_temp_promotion(fixed)
    try:
        # only the probe product: scenario promotions target scenario products, so they do not interfere
        run = adapter.create_cart({handle: qty})
    finally:
        adapter.delete_promotion(pct.code)
        adapter.delete_promotion(fixed.code)
    d = run.receipt.discount_by_code()
    sub = price * qty
    expect = {"items_then_order": (sub * 0.10, 100.0), "value_desc": ((sub - 100) * 0.10, 100.0)}
    got = (d.get(pct.code, 0.0), d.get(fixed.code, 0.0))
    value = next((k for k, (p, f) in expect.items() if abs(got[0] - p) < 1e-6 and abs(got[1] - f) < 1e-6), "differs")
    if set(d) - {pct.code, fixed.code}:
        value = "untested"  # another promotion applied to the probe cart, so the result cannot be read cleanly
    return LearnedSemantic(
        name="standard_order", value=value,
        description=f"10% item promotion + 100 order promotion on {qty} x {price:g}: engine gave "
                    f"{got[0]:.3f} + {got[1]:.3f} (items first would give {expect['items_then_order'][0]:.3f}; "
                    f"highest value first {expect['value_desc'][0]:.3f})",
        detail={"price": price, "qty": qty, "percentage_discount": got[0], "fixed_discount": got[1],
                "engine_total": run.receipt.total, "unexpected_codes": sorted(set(d) - {pct.code, fixed.code})},
        runs=[run],
    )


PROBES: list[Callable] = [probe_threshold_basis, probe_single_vs_across, probe_rounding, probe_standard_order]


def run_probes(adapter, sc: Scenario) -> list[LearnedSemantic]:
    return [p(adapter, sc) for p in PROBES]


def learned_model_semantics(learned: list[LearnedSemantic]) -> Semantics:
    return model_semantics({s.name: s.value for s in learned})
