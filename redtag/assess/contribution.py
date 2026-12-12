"""Contribution per basket (brief section 5.3):

    contribution = amount paid - cost of goods - cost of free goods - declared reward liabilities

* amount paid comes from a receipt (engine receipt for findings; model receipt for intent)
* cost of goods: declared cost x units the customer paid for
* cost of free goods: declared cost x units given free by buy-get (from buy-get discount / unit price)
* reward liabilities: declared per promotion key, counted once per applied promotion
"""
from __future__ import annotations

from pydantic import BaseModel

from redtag.adapter.base import Receipt
from redtag.model.evaluate import ModelReceipt
from redtag.model.rules import Scenario

FORMULA = "paid - cost of goods - cost of free goods - declared reward liabilities"


class Contribution(BaseModel):
    paid: float
    cost_of_goods: float
    cost_of_free_goods: float
    reward_liabilities: float
    contribution: float
    free_units: dict[str, float]
    formula: str = FORMULA


def _contribution(sc: Scenario, paid: float, items: dict[str, int], free_units: dict[str, float],
                  applied_codes: list[str]) -> Contribution:
    cog = cofg = 0.0
    for h, q in items.items():
        cost = sc.item(h).cost
        free = min(free_units.get(h, 0.0), q)
        cog += (q - free) * cost
        cofg += free * cost
    key_of = {p.code: (p.key or p.code) for p in sc.promotions}
    liab = sum(sc.declared_intent.reward_liabilities.get(key_of.get(c, c), 0.0) for c in applied_codes)
    r = lambda x: round(x, 6)  # noqa: E731
    return Contribution(paid=r(paid), cost_of_goods=r(cog), cost_of_free_goods=r(cofg), reward_liabilities=r(liab),
                        contribution=r(paid - cog - cofg - liab), free_units={k: r(v) for k, v in free_units.items()})


def engine_contribution(sc: Scenario, receipt: Receipt) -> Contribution:
    """Contribution from the engine's own receipt."""
    buyget = {p.code for p in sc.promotions if p.type == "buyget"}
    free: dict[str, float] = {}
    for a in receipt.adjustments:
        if a.code in buyget and a.item:
            free[a.item] = free.get(a.item, 0.0) + a.amount / sc.item(a.item).price
    return _contribution(sc, receipt.total, receipt.items, free, receipt.promotions_applied)


def model_contribution(sc: Scenario, m: ModelReceipt) -> Contribution:
    """Contribution from a model (intended or learned-semantics) receipt."""
    return _contribution(sc, m.total, m.items, m.free_units, m.applied)
