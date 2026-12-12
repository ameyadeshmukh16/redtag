"""Reference evaluator for the modelled subset of promotion rules.

Used for (a) the *intended* receipt under the merchant's declared semantics and (b) the solver-side
model under semantics learned by probes. It never reports money as engine fact: engine numbers always
come from the adapter.

Modelled subset:
  * buyget: buy_rules / target_rules on items.product.id (eq / in), buy_rules_min_quantity,
    apply_to_quantity, max_quantity, percentage or fixed per free unit
  * standard, target items: percentage, or fixed with allocation each (target_rules on product id)
  * standard, target order: fixed or percentage
  * cart rules: subtotal / item_subtotal / item_total / total with gte/gt/lte/lt/eq;
    currency_code eq/in
Application order (Medusa-documented): buyget first, then standard item, then order-level.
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
    for p in (p for p in active if p.type == "buyget"):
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

    # 2. standard item-level
    for p in (p for p in active if p.type == "standard" and p.application_method.target_type == "items"):
        am = p.application_method
        if not _cart_rules_ok(p, basis(), currency):
            continue
        tgt = _products_in(am.target_rules) or set(items)
        amount = 0.0
        for h in sorted(tgt & set(items)):
            if am.type == "percentage":
                q = min(items[h], am.max_quantity or items[h])
                d = (line_left[h] / items[h]) * q * am.value / 100
            elif am.allocation in (None, "each"):
                q = min(items[h], am.max_quantity or items[h])
                d = min(am.value * q, line_left[h])
            else:
                raise Unsupported(f"fixed item discount allocation {am.allocation}")
            line_left[h] -= d
            amount += d
        if amount > 0:
            discounts[p.code] = discounts.get(p.code, 0) + amount

    # 3. standard order-level
    for p in (p for p in active if p.type == "standard" and p.application_method.target_type == "order"):
        am = p.application_method
        if not _cart_rules_ok(p, basis(), currency):
            continue
        left = sum(line_left.values())
        d = min(am.value, left) if am.type == "fixed" else left * am.value / 100
        if d <= 0:
            continue
        # spread proportionally over lines so later promotions see the reduced amounts
        for h in line_left:
            line_left[h] -= d * (line_left[h] / left) if left else 0
        discounts[p.code] = discounts.get(p.code, 0) + d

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
