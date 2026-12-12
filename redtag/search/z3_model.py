"""Z3 model of the modelled subset (L2 step 1).

Encodes, for symbolic basket quantities within the scenario bounds, the same receipt the reference
evaluator (`redtag.model.evaluate`) computes, in exact rational arithmetic, under semantics learned by
probes. Two queries:

  min_contribution   the basket with the lowest contribution within bounds (ties: fewest units)
  below_floor        is there ANY basket within bounds whose contribution is below the margin floor?
                     unsat = none exists in the model within bounds (the basis of the
                     "exhaustive within the modelled subset and stated bounds" claim)

The model never reports money as fact. A witness basket is only a candidate until Medusa returns
the same receipt for it (see `redtag.scan`).

Modelled subset (anything else raises Unsupported, and the scan says so):
  * buy-get on items: buy and target the same single SKU, or a buy set disjoint from a single
    target SKU; percentage or fixed per free unit; buy_rules_min_quantity, apply_to_quantity,
    max_quantity
  * standard on items: fixed (allocation each) or percentage; product-id target rules
  * standard on order: fixed or percentage
  * cart rules: subtotal / item_subtotal / item_total / total with gte/gt/lte/lt/eq/ne; currency_code
  * application order buy-get -> standard item -> order (codes sorted inside each stage)
  * rounding: exact only (as probed on Medusa 2.23.2)
"""
from __future__ import annotations

import time
from fractions import Fraction
from typing import Literal

import z3
from pydantic import BaseModel, Field

from redtag.model.evaluate import TOTAL_ATTRS, Unsupported
from redtag.model.rules import Promotion, Rule, Scenario, Semantics, parse_product_ref

SOLVER = f"z3 {z3.get_version_string()}"


def _q(v) -> z3.ArithRef:
    """Exact rational constant (prices like 333.33 stay exact)."""
    f = Fraction(str(v))
    return z3.RealVal(f"{f.numerator}/{f.denominator}")


def _min(a, b):
    return z3.If(a <= b, a, b)


def _max(a, b):
    return z3.If(a >= b, a, b)


def _cmp(op: str, a, b):
    return {"gte": a >= b, "gt": a > b, "lte": a <= b, "lt": a < b, "eq": a == b, "ne": a != b}[op]


def _num(v) -> float:
    """z3 rational -> float (6 dp, like the evaluator)."""
    if z3.is_rational_value(v):
        return round(v.numerator_as_long() / v.denominator_as_long(), 6)
    if z3.is_int_value(v):
        return float(v.as_long())
    raise ValueError(f"not a number: {v}")


class Encoding:
    """Symbolic receipt for one promotion configuration over basket quantity variables."""

    def __init__(self, promotions: list[Promotion], prices: dict[str, float], costs: dict[str, float],
                 skus: list[str], semantics: Semantics, *, currency: str = "inr",
                 liabilities: dict[str, float] | None = None, rounding: str = "exact",
                 max_units_per_sku: int = 6, qty: dict[str, z3.ArithRef] | None = None):
        if rounding != "exact":
            raise Unsupported(f"rounding semantics {rounding!r} are not modelled (exact only)")
        self.skus = sorted(skus)
        self.q = qty or {h: z3.Int(f"q[{h}]") for h in self.skus}
        self.prices, self.semantics, self.currency = prices, semantics, currency
        self.max_units = max_units_per_sku
        liabilities = liabilities or {}

        q = {h: z3.ToReal(v) for h, v in self.q.items()}
        line = {h: _q(prices[h]) * q[h] for h in self.skus}       # amount left per line
        touched = {h: False for h in self.skus}                   # line reduced by an earlier item promotion
        self.subtotal = z3.Sum([line[h] for h in self.skus])
        self.discounts: dict[str, z3.ArithRef] = {}
        self.applied: dict[str, z3.BoolRef] = {}

        active = sorted((p for p in promotions if p.status == "active" and p.is_automatic), key=lambda p: p.code)
        for p in active:
            if p.type not in ("buyget", "standard") or p.application_method.target_type == "shipping_methods":
                raise Unsupported(f"promotion {p.code} type/target not modelled")

        def basis(left_total):
            return self.subtotal if semantics.threshold_basis == "pre_discount" else left_total

        def record(p: Promotion, cond, amount):
            d = z3.If(cond, amount, _q(0))
            self.discounts[p.code] = self.discounts.get(p.code, _q(0)) + d
            self.applied[p.code] = z3.Or(self.applied.get(p.code, z3.BoolVal(False)), z3.And(cond, amount > 0))
            return d

        # 1. buy-get
        for p in (p for p in active if p.type == "buyget"):
            am = p.application_method
            if am.target_type != "items":
                raise Unsupported("buyget with non-item target")
            cond = self._rules(p, basis(z3.Sum(list(line.values()))))
            buy = self._products(am.buy_rules)
            tgt = self._products(am.target_rules)
            if len(tgt) != 1:
                raise Unsupported(f"{p.code}: buy-get target must be a single SKU in the model")
            (h,) = tgt
            bm, gn = am.buy_rules_min_quantity or 1, am.apply_to_quantity or 1
            if buy == tgt:
                k = bm + gn
                full, rem = self.q[h] / k, self.q[h] % k
                free = full * gn + _max(rem - bm, z3.IntVal(0))
            elif not (buy & tgt):
                qb = z3.Sum([self.q[b] for b in sorted(buy)]) if buy else z3.IntVal(0)
                free = _min((qb / bm) * gn, self.q[h])
            else:
                raise Unsupported(f"{p.code}: overlapping buy and target sets")
            if am.max_quantity is not None:
                free = _min(free, z3.IntVal(am.max_quantity))
            price = _q(prices[h])
            per_unit = price * _q(am.value) / 100 if am.type == "percentage" else _min(_q(am.value), price)
            amount = _min(z3.ToReal(free) * per_unit, line[h])
            d = record(p, cond, amount)
            line[h] = line[h] - d
            touched[h] = True

        # 2. standard, item-level
        for p in (p for p in active if p.type == "standard" and p.application_method.target_type == "items"):
            am = p.application_method
            cond = self._rules(p, basis(z3.Sum(list(line.values()))))
            amounts = {}
            for h in sorted(self._products(am.target_rules)):
                mq = am.max_quantity
                capped = q[h] if mq is None or mq >= self.max_units else _min(q[h], _q(mq))
                if am.type == "percentage":
                    if mq is None or mq >= self.max_units:
                        amounts[h] = line[h] * _q(am.value) / 100
                    elif not touched[h]:
                        amounts[h] = _q(prices[h]) * capped * _q(am.value) / 100
                    else:
                        raise Unsupported(f"{p.code}: capped percentage on a line already discounted")
                elif am.allocation in (None, "each"):
                    amounts[h] = _min(_q(am.value) * capped, line[h])
                else:
                    raise Unsupported(f"fixed item discount allocation {am.allocation}")
            total = z3.Sum(list(amounts.values())) if amounts else _q(0)
            record(p, cond, total)
            for h, a in amounts.items():
                line[h] = line[h] - z3.If(cond, a, _q(0))
                touched[h] = True

        # 3. standard, order-level (only the remaining total matters from here on)
        left = z3.Sum(list(line.values()))
        for p in (p for p in active if p.type == "standard" and p.application_method.target_type == "order"):
            am = p.application_method
            cond = self._rules(p, basis(left))
            amount = _min(_q(am.value), left) if am.type == "fixed" else left * _q(am.value) / 100
            left = left - record(p, cond, amount)

        self.total = left
        self.cost = z3.Sum([_q(costs[h]) * q[h] for h in self.skus])
        self.liability = z3.Sum([z3.If(self.applied[c], _q(liabilities.get(c, 0)), _q(0)) for c in self.applied]
                                or [_q(0)])
        self.contribution = self.total - self.cost - self.liability

    # ------------------------------------------------------------------ helpers
    def _products(self, rules: list[Rule]) -> set[str]:
        sel: set[str] | None = None
        for r in rules:
            if not r.attribute.endswith("product.id"):
                raise Unsupported(f"item rule attribute {r.attribute!r}")
            if r.operator not in ("eq", "in"):
                raise Unsupported(f"item rule operator {r.operator!r}")
            hs = {parse_product_ref(v) or v for v in r.values}
            sel = hs if sel is None else sel & hs
        return set(self.skus) if sel is None else sel & set(self.skus)

    def _rules(self, p: Promotion, basis_total) -> z3.BoolRef:
        conds = []
        for r in p.rules:
            if r.attribute in TOTAL_ATTRS:
                if r.operator not in ("gte", "gt", "lte", "lt", "eq", "ne"):
                    raise Unsupported(f"operator {r.operator} on {r.attribute}")
                conds.append(_cmp(r.operator, basis_total, _q(r.values[0])))
            elif r.attribute == "currency_code":
                conds.append(z3.BoolVal(self.currency.lower() in {v.lower() for v in r.values}))
            else:
                raise Unsupported(f"cart rule attribute {r.attribute!r}")
        return z3.And(conds) if conds else z3.BoolVal(True)

    def bounds(self, max_units_per_sku: int, max_total_units: int) -> list[z3.BoolRef]:
        n = z3.Sum(list(self.q.values()))
        return [*(z3.And(v >= 0, v <= max_units_per_sku) for v in self.q.values()), n >= 1, n <= max_total_units]

    def read(self, m: z3.ModelRef) -> dict:
        ev = lambda e: _num(m.eval(e, model_completion=True))  # noqa: E731
        items = {h: m.eval(v, model_completion=True).as_long() for h, v in self.q.items()}
        discounts = {c: ev(d) for c, d in self.discounts.items()}
        return {
            "basket": {h: n for h, n in items.items() if n > 0},
            "subtotal": ev(self.subtotal),
            "discounts": {c: v for c, v in discounts.items() if v > 0},
            "total": ev(self.total),
            "contribution": ev(self.contribution),
            "applied": sorted(c for c, a in self.applied.items() if z3.is_true(m.eval(a, model_completion=True))),
        }


# --------------------------------------------------------------------------- queries
class Z3Result(BaseModel):
    query: Literal["min_contribution", "below_floor"]
    status: Literal["sat", "unsat", "unknown", "unsupported"]
    solver: str = SOLVER
    witness: dict | None = Field(default=None, description="Model receipt of the witness basket (candidate only)")
    floor: float | None = None
    semantics: dict = Field(default_factory=dict)
    bounds: dict = Field(default_factory=dict)
    skus: list[str] = Field(default_factory=list)
    promotions: list[str] = Field(default_factory=list)
    reason: str = ""
    duration_s: float = 0.0


def encode(sc: Scenario, promotions: list[Promotion] | None, semantics: Semantics, rounding: str = "exact",
           prices: dict[str, float] | None = None) -> Encoding:
    promotions = sc.promotions if promotions is None else promotions
    key_of = {p.code: (p.key or p.code) for p in sc.promotions}
    liab = {p.code: sc.declared_intent.reward_liabilities.get(key_of.get(p.code, p.code), 0.0) for p in promotions}
    return Encoding(promotions, prices or {c.handle: c.price for c in sc.catalogue},
                    {c.handle: c.cost for c in sc.catalogue}, sc.scope_skus(), semantics,
                    currency=sc.region.currency_code, liabilities=liab, rounding=rounding,
                    max_units_per_sku=sc.bounds.max_units_per_sku)


def _run(query, sc, promotions, semantics, rounding, prices, build) -> Z3Result:
    t0 = time.monotonic()
    promotions = sc.promotions if promotions is None else promotions
    base = dict(query=query, semantics={"threshold_basis": semantics.threshold_basis, "rounding": rounding},
                bounds=sc.bounds.model_dump(), skus=sc.scope_skus(),
                promotions=sorted(p.code for p in promotions if p.status == "active" and p.is_automatic),
                floor=sc.declared_intent.margin_floor)
    try:
        enc = encode(sc, promotions, semantics, rounding, prices)
    except Unsupported as e:
        return Z3Result(status="unsupported", reason=str(e), duration_s=round(time.monotonic() - t0, 3), **base)
    solver = build(enc)
    res = solver.check()
    out = Z3Result(status=str(res) if str(res) in ("sat", "unsat") else "unknown",
                   duration_s=0.0, **base)
    if res == z3.sat:
        out.witness = enc.read(solver.model())
    elif res == z3.unknown:
        out.reason = solver.reason_unknown()
    out.duration_s = round(time.monotonic() - t0, 3)
    return out


def min_contribution(sc: Scenario, promotions: list[Promotion] | None = None, semantics: Semantics | None = None,
                     rounding: str = "exact", prices: dict[str, float] | None = None) -> Z3Result:
    """Lowest-contribution basket within bounds (ties broken by fewest units)."""
    def build(enc: Encoding):
        o = z3.Optimize()
        o.add(*enc.bounds(sc.bounds.max_units_per_sku, sc.bounds.max_total_units))
        o.minimize(enc.contribution)
        o.minimize(z3.Sum(list(enc.q.values())))
        return o
    return _run("min_contribution", sc, promotions, semantics or Semantics(), rounding, prices, build)


def below_floor(sc: Scenario, promotions: list[Promotion] | None = None, semantics: Semantics | None = None,
                rounding: str = "exact", prices: dict[str, float] | None = None) -> Z3Result:
    """Is there a basket within bounds whose contribution is below the margin floor? unsat = none in the model."""
    floor = sc.declared_intent.margin_floor

    def build(enc: Encoding):
        s = z3.Solver()
        s.add(*enc.bounds(sc.bounds.max_units_per_sku, sc.bounds.max_total_units))
        s.add(enc.contribution < _q(floor))
        return s
    return _run("below_floor", sc, promotions, semantics or Semantics(), rounding, prices, build)


def evaluate_basket(sc: Scenario, items: dict[str, int], promotions: list[Promotion] | None = None,
                    semantics: Semantics | None = None, rounding: str = "exact") -> dict:
    """The Z3 encoding evaluated at one concrete basket (used to test the encoding against the evaluator)."""
    enc = encode(sc, promotions, semantics or Semantics(), rounding)
    s = z3.Solver()
    s.add(*(enc.q[h] == items.get(h, 0) for h in enc.skus))
    assert s.check() == z3.sat
    return enc.read(s.model())
