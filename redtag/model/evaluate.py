"""Reference evaluator for the modelled subset of promotion rules.

Used for (a) the *intended* receipt under the merchant's declared semantics and (b) the solver-side
model under semantics learned by probes. It never reports money as engine fact: engine numbers always
come from the adapter.

Modelled subset:
  * buyget: buy_rules / target_rules on items.product.id (eq / in), buy_rules_min_quantity,
    apply_to_quantity, max_quantity, percentage or fixed per free unit
  * standard, target items: percentage or fixed, allocation each (per line: min(left on line,
    unit price x max_quantity), max_quantity defaulting to 1, as in Medusa's
    calculateAdjustmentAmountFromPromotion) or across (proportional to what is left on each line)
  * standard, target order: fixed or percentage, spread across lines in proportion to what is left
  * cart rules: subtotal / item_subtotal / item_total / total with gte/gt/lte/lt/eq;
    currency_code eq/in
Application order: buy-get first, then standard promotions either item-level then order-level
(semantics.standard_order = items_then_order, the documented reading) or all by value, highest first
(value_desc, what Medusa 2.23 computeActions does; learned by the standard_order probe).
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from redtag.model.rules import Promotion, Rule, Semantics, parse_product_ref

__all__ = ["Semantics", "Unsupported", "ModelReceipt", "evaluate", "TOTAL_ATTRS"]

TOTAL_ATTRS = {"subtotal", "item_subtotal", "item_total", "total"}


class Unsupported(Exception):
    """The basket touches semantics outside the modelled subset."""


class ModelReceipt(BaseModel):
    items: dict[str, int]
    subtotal: float
    discounts: dict[str, float] = Field(description="Discount per promotion code")
    total: float
    free_units: dict[str, float] = Field(default_factory=dict, description="Units given free by buy-get, per SKU")
    applied: list[str]


def _products_in(rules: list[Rule]) -> set[str] | None:
    """Catalogue handles selected by product-id rules; None means 'all items' (no product rule)."""
    sel: set[str] | None = None
    for r in rules:
        if not r.attribute.endswith("product.id"):
            raise Unsupported(f"item rule attribute {r.attribute!r}")
        if r.operator not in ("eq", "in"):
            raise Unsupported(f"item rule operator {r.operator!r}")
        hs = {parse_product_ref(v) or v for v in r.values}
        sel = hs if sel is None else sel & hs
    return sel


def _cmp(op: str, a: float, b: float) -> bool:
    return {"gte": a >= b, "gt": a > b, "lte": a <= b, "lt": a < b, "eq": abs(a - b) < 1e-9, "ne": abs(a - b) >= 1e-9}[op]


def _cart_rules_ok(p: Promotion, basis_total: float, currency: str) -> bool:
    for r in p.rules:
        if r.attribute in TOTAL_ATTRS:
            if r.operator not in ("gte", "gt", "lte", "lt", "eq", "ne"):
                raise Unsupported(f"operator {r.operator} on {r.attribute}")
            if not _cmp(r.operator, basis_total, float(r.values[0])):
                return False
        elif r.attribute == "currency_code":
            if currency.lower() not in {v.lower() for v in r.values}:
                return False
        else:
            raise Unsupported(f"cart rule attribute {r.attribute!r}")
    return True


def buyget_sequence(active: list[Promotion], semantics: Semantics) -> list[Promotion]:
    bgs = [p for p in active if p.type == "buyget"]
    if semantics.standard_order == "value_desc":  # Medusa sortByBuyGetType: value, buy min qty, apply-to qty, desc
        return sorted(bgs, key=lambda p: (-p.application_method.value, -(p.application_method.buy_rules_min_quantity or 0),
                                          -(p.application_method.apply_to_quantity or 0), p.code))
    return sorted(bgs, key=lambda p: p.code)


def standard_sequence(active: list[Promotion], semantics: Semantics) -> list[Promotion]:
    sts = [p for p in active if p.type == "standard" and p.application_method.target_type in ("items", "order")]
    if semantics.standard_order == "value_desc":  # Medusa: all standard promotions by value, highest first
        return sorted(sts, key=lambda p: (-p.application_method.value, p.code))
    return sorted(sts, key=lambda p: (p.application_method.target_type != "items", p.code))


def evaluate(
    promotions: list[Promotion],
    items: dict[str, int],
    prices: dict[str, float],
    semantics: Semantics,
    currency: str = "inr",
) -> ModelReceipt:
    items = {h: q for h, q in items.items() if q > 0}
    line_left = {h: prices[h] * q for h, q in items.items()}  # remaining amount per line
    subtotal = sum(line_left.values())
    discounts: dict[str, float] = {}
    free_units: dict[str, float] = {}
    active = sorted((p for p in promotions if p.status == "active" and p.is_automatic), key=lambda p: p.code)

    def item_discount_total() -> float:
        return subtotal - sum(line_left.values())

    def basis() -> float:
        return subtotal if semantics.threshold_basis == "pre_discount" else subtotal - item_discount_total()

    # 1. buy-get
    for p in buyget_sequence(active, semantics):
        am = p.application_method
        if am.target_type != "items":
            raise Unsupported("buyget with non-item target")
        if not _cart_rules_ok(p, basis(), currency):
            continue
        buy_set = _products_in(am.buy_rules) or set(items)
        tgt_set = _products_in(am.target_rules) or set(items)
        # unit pool, most expensive first (Medusa reserves buy items from highest price)
        units = sorted(((prices[h], h) for h, q in items.items() for _ in range(q)), reverse=True)
        used = [False] * len(units)
        buy_min, get_n = am.buy_rules_min_quantity or 1, am.apply_to_quantity or 1
        cap = am.max_quantity if am.max_quantity is not None else 10**9
        given = 0
        amount = 0.0
        while given < cap:
            buy_idx = [i for i, (_, h) in enumerate(units) if not used[i] and h in buy_set][:buy_min]
            if len(buy_idx) < buy_min:
                break
            for i in buy_idx:
                used[i] = True
            tgt_idx = [i for i, (_, h) in enumerate(units) if not used[i] and h in tgt_set][: min(get_n, cap - given)]
            if not tgt_idx:
                for i in buy_idx:
                    used[i] = False
                break
            for i in tgt_idx:
                used[i] = True
                price, h = units[i]
                d = price * am.value / 100 if am.type == "percentage" else min(am.value, price)
                d = min(d, line_left[h])
                line_left[h] -= d
                amount += d
                free_units[h] = free_units.get(h, 0) + d / price
                given += 1
        if amount > 0:
            discounts[p.code] = discounts.get(p.code, 0) + amount

    # 2. standard promotions, in the order the semantics say
    for p in standard_sequence(active, semantics):
        am = p.application_method
        if not _cart_rules_ok(p, basis(), currency):
            continue
        tgt = set(items) if am.target_type == "order" else (_products_in(am.target_rules) or set(items))
        tgt = sorted(tgt & set(items))
        amount = 0.0
        if am.target_type == "order" or am.allocation == "across":
            # spread over the target lines in proportion to what is left on each (Medusa 'across')
            left = sum(line_left[h] for h in tgt)
            if left <= 0:
                continue
            total = min(am.value, left) if am.type == "fixed" else left * am.value / 100
            for h in tgt:
                d = total * line_left[h] / left
                line_left[h] -= d
                amount += d
        elif am.allocation in (None, "each"):
            mq = am.max_quantity if am.max_quantity is not None else 1  # Medusa: max_quantity defaults to 1
            for h in tgt:
                applicable = min(line_left[h], prices[h] * mq)
                if applicable <= 0:
                    continue
                d = applicable * am.value / 100 if am.type == "percentage" else min(am.value * min(items[h], mq), applicable)
                line_left[h] -= d
                amount += d
        else:
            raise Unsupported(f"item discount allocation {am.allocation}")
        if amount > 0:
            discounts[p.code] = discounts.get(p.code, 0) + amount

    for p in active:
        if p.type not in ("buyget", "standard") or p.application_method.target_type == "shipping_methods":
            raise Unsupported(f"promotion {p.code} type/target not modelled")

    total = sum(line_left.values())
    return ModelReceipt(
        items=items,
        subtotal=round(subtotal, 6),
        discounts={k: round(v, 6) for k, v in discounts.items()},
        total=round(total, 6),
        free_units={k: round(v, 6) for k, v in free_units.items()},
        applied=sorted(discounts),
    )
