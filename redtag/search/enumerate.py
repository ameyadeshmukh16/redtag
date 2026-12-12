"""Bounded enumeration: every basket within the scenario bounds, in a deterministic order.

Order: by total units, then lexicographically by quantity vector over the sorted SKU list.
"""
from __future__ import annotations

from itertools import product
from typing import Iterator

from redtag.model.rules import Bounds, Scenario


def enumerate_baskets(skus: list[str], bounds: Bounds) -> Iterator[dict[str, int]]:
    skus = sorted(skus)
    per = range(bounds.max_units_per_sku + 1)
    vecs = [v for v in product(per, repeat=len(skus)) if 0 < sum(v) <= bounds.max_total_units]
    vecs.sort(key=lambda v: (sum(v), v))
    for v in vecs:
        yield {s: q for s, q in zip(skus, v) if q > 0}


def count_baskets(skus: list[str], bounds: Bounds) -> int:
    return sum(1 for _ in enumerate_baskets(skus, bounds))


def scenario_baskets(sc: Scenario) -> list[dict[str, int]]:
    return list(enumerate_baskets(sc.scope_skus(), sc.bounds))


def basket_key(items: dict[str, int]) -> str:
    return ",".join(f"{h}x{q}" for h, q in sorted(items.items()) if q > 0)
