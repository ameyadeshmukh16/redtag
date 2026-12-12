"""RedTag rule model: catalogue (with declared costs), promotions, declared intent, policy, bounds.

Engine-neutral. Product references inside promotion rules use the placeholder
"{product:<handle>}" so a configuration hashes the same regardless of engine-assigned ids.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PRODUCT_REF_PREFIX = "{product:"


def product_ref(handle: str) -> str:
    return f"{PRODUCT_REF_PREFIX}{handle}}}"


def parse_product_ref(value: str) -> str | None:
    if isinstance(value, str) and value.startswith(PRODUCT_REF_PREFIX) and value.endswith("}"):
        return value[len(PRODUCT_REF_PREFIX):-1]
    return None


def num(v: Any) -> int | float | None:
    """Normalise numbers so 300, 300.0 and "300" hash identically."""
    if v is None:
        return None
    f = float(v)
    return int(f) if f.is_integer() else round(f, 6)


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode()).hexdigest()


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- catalogue
class CatalogueItem(_Strict):
    handle: str
    title: str
    sku: str
    price: float = Field(ge=0, description="Unit price in region currency, major units")
    cost: float = Field(ge=0, description="Declared cost of goods per unit (merchant input)")


class Region(_Strict):
    name: str
    currency_code: str
    countries: list[str]


# --------------------------------------------------------------------------- promotions
Operator = Literal["gte", "lte", "gt", "lt", "eq", "ne", "in"]


class Rule(_Strict):
    attribute: str
    operator: Operator
    values: list[str]

    @field_validator("values", mode="before")
    @classmethod
    def _values(cls, v):
        if isinstance(v, (str, int, float)):
            v = [v]
        return sorted(str(x) for x in v)

    def key(self) -> tuple:
        return (self.attribute, self.operator, tuple(self.values))


class ApplicationMethod(_Strict):
    type: Literal["fixed", "percentage"]
    target_type: Literal["items", "order", "shipping_methods"]
    value: float
    allocation: Literal["each", "across", "once"] | None = None
    currency_code: str | None = None
    max_quantity: int | None = None
    buy_rules_min_quantity: int | None = None
    apply_to_quantity: int | None = None
    buy_rules: list[Rule] = Field(default_factory=list)
    target_rules: list[Rule] = Field(default_factory=list)

    @field_validator("buy_rules", "target_rules")
    @classmethod
    def _sort_rules(cls, v: list[Rule]):
        return sorted(v, key=Rule.key)


class Promotion(_Strict):
    key: str | None = Field(default=None, description="Scenario-local alias, e.g. P1. Not part of the hash.")
    code: str
    type: Literal["standard", "buyget"]
    is_automatic: bool = False
    status: Literal["active", "inactive", "draft"] = "active"
    application_method: ApplicationMethod
    rules: list[Rule] = Field(default_factory=list)

    @field_validator("rules")
    @classmethod
    def _sort_rules(cls, v: list[Rule]):
        return sorted(v, key=Rule.key)

    def canonical(self) -> dict:
        d = self.model_dump(exclude={"key"}, mode="json")
        am = d["application_method"]
        for k in ("value", "max_quantity", "buy_rules_min_quantity", "apply_to_quantity"):
            am[k] = num(am.get(k))
        return d


# --------------------------------------------------------------------------- intent, policy, bounds
class KnownGoodBasket(_Strict):
    name: str
    items: dict[str, int]
    expected_promotions: list[str] = Field(description="Promotion keys (or codes) that must apply")
    expected_adjustments: dict[str, float] | None = Field(
        default=None, description="Expected discount per promotion key, major units"
    )


class Semantics(_Strict):
    """How cart-total rules are evaluated. Declared by the merchant (intent) or learned by probes (engine)."""

    threshold_basis: Literal["pre_discount", "post_item_discounts"] = Field(
        default="pre_discount", description="Which basket total a cart-total rule compares against"
    )
    standard_order: Literal["items_then_order", "value_desc"] = Field(
        default="items_then_order",
        description="Order of standard promotions after buy-get: item-level then order-level (documented), or "
                    "all standard promotions by application value, highest first (Medusa 2.23 computeActions)",
    )


def model_semantics(learned: dict[str, str]) -> Semantics:
    """Probe values -> model semantics. Untested values fall back to the documented behaviour."""
    tb = learned.get("threshold_basis")
    so = learned.get("standard_order")
    return Semantics(threshold_basis=tb if tb in ("pre_discount", "post_item_discounts") else "pre_discount",
                     standard_order=so if so in ("items_then_order", "value_desc") else "items_then_order")


class DeclaredIntent(_Strict):
    note: str = ""
    semantics: Semantics = Field(default_factory=lambda: Semantics(threshold_basis="post_item_discounts"))
    known_good_baskets: list[KnownGoodBasket] = Field(default_factory=list)
    margin_floor: float = 0.0
    reward_liabilities: dict[str, float] = Field(
        default_factory=dict, description="Declared liability per promotion key per application (e.g. points)"
    )


class CampaignPolicy(_Strict):
    cap_type: Literal["none", "soft", "hard"] = "none"
    usage_budget: int | None = None


class Bounds(_Strict):
    max_units_per_sku: int = Field(default=6, ge=1)
    max_total_units: int = Field(default=20, ge=1)
    skus: list[str] | None = Field(default=None, description="Catalogue handles in scope; default all")


# --------------------------------------------------------------------------- scenario
class Scenario(_Strict):
    scenario: str
    synthetic: bool = True
    region: Region
    catalogue: list[CatalogueItem]
    promotions: list[Promotion]
    declared_intent: DeclaredIntent = Field(default_factory=DeclaredIntent)
    campaign_policy: CampaignPolicy = Field(default_factory=CampaignPolicy)
    bounds: Bounds = Field(default_factory=Bounds)

    @model_validator(mode="after")
    def _check_refs(self):
        handles = {c.handle for c in self.catalogue}
        keys = {p.key for p in self.promotions if p.key} | {p.code for p in self.promotions}
        for p in self.promotions:
            for r in [*p.rules, *p.application_method.buy_rules, *p.application_method.target_rules]:
                for v in r.values:
                    h = parse_product_ref(v)
                    if h is not None and h not in handles:
                        raise ValueError(f"promotion {p.code} references unknown product {h!r}")
        for b in self.declared_intent.known_good_baskets:
            unknown = set(b.items) - handles
            if unknown:
                raise ValueError(f"basket {b.name} uses unknown SKUs {sorted(unknown)}")
            bad = set(b.expected_promotions) - keys
            if bad:
                raise ValueError(f"basket {b.name} expects unknown promotions {sorted(bad)}")
        return self

    @classmethod
    def load(cls, path: str | Path) -> "Scenario":
        return cls.model_validate_json(Path(path).read_text(encoding="utf-8"))

    def item(self, handle: str) -> CatalogueItem:
        for c in self.catalogue:
            if c.handle == handle:
                return c
        raise KeyError(handle)

    def promotion(self, key_or_code: str) -> Promotion:
        for p in self.promotions:
            if key_or_code in (p.key, p.code):
                return p
        raise KeyError(key_or_code)

    def scope_skus(self) -> list[str]:
        return sorted(self.bounds.skus or [c.handle for c in self.catalogue])

    def engine_config(self) -> "EngineConfig":
        """The configuration this scenario declares, in the same normal form as an engine export."""
        return EngineConfig(
            currency_code=self.region.currency_code,
            catalogue=[CatalogueEntry(handle=c.handle, sku=c.sku, price=c.price) for c in self.catalogue],
            promotions=self.promotions,
        )

    def intent_hash(self) -> str:
        return sha256(
            {
                "intent": self.declared_intent.model_dump(mode="json"),
                "policy": self.campaign_policy.model_dump(mode="json"),
                "costs": {c.handle: num(c.cost) for c in sorted(self.catalogue, key=lambda c: c.handle)},
            }
        )


# --------------------------------------------------------------------------- engine config (normalised export)
class CatalogueEntry(_Strict):
    handle: str
    sku: str | None = None
    price: float


class EngineConfig(_Strict):
    """Normalised promotion configuration as read from (or declared for) an engine."""

    currency_code: str
    catalogue: list[CatalogueEntry]
    promotions: list[Promotion]

    def canonical(self) -> dict:
        return {
            "currency_code": self.currency_code.lower(),
            "catalogue": [
                {"handle": c.handle, "sku": c.sku, "price": num(c.price)}
                for c in sorted(self.catalogue, key=lambda c: c.handle)
            ],
            "promotions": [p.canonical() for p in sorted(self.promotions, key=lambda p: p.code)],
        }

    def config_hash(self) -> str:
        return sha256(self.canonical())


# --------------------------------------------------------------------------- config changes (fix drafts)
RuleScope = Literal["rules", "buy_rules", "target_rules"]


class UpdatePromotionRule(_Strict):
    op: Literal["update_promotion_rule"] = "update_promotion_rule"
    promotion: str = Field(description="Promotion code")
    scope: RuleScope = "rules"
    attribute: str = Field(description="Attribute of the existing rule to change")
    new_attribute: str | None = None
    new_operator: Operator | None = None
    new_values: list[str] | None = None


class AddPromotionRule(_Strict):
    op: Literal["add_promotion_rule"] = "add_promotion_rule"
    promotion: str
    scope: RuleScope = "rules"
    rule: Rule


class RemovePromotionRule(_Strict):
    op: Literal["remove_promotion_rule"] = "remove_promotion_rule"
    promotion: str
    scope: RuleScope = "rules"
    attribute: str


AppMethodField = Literal["value", "max_quantity", "buy_rules_min_quantity", "apply_to_quantity", "allocation"]


class UpdateApplicationMethod(_Strict):
    op: Literal["update_application_method"] = "update_application_method"
    promotion: str
    fields: dict[AppMethodField, Any]


class SetPromotionStatus(_Strict):
    op: Literal["set_promotion_status"] = "set_promotion_status"
    promotion: str
    status: Literal["active", "inactive", "draft"]


ConfigChange = Annotated[
    Union[UpdatePromotionRule, AddPromotionRule, RemovePromotionRule, UpdateApplicationMethod, SetPromotionStatus],
    Field(discriminator="op"),
]


class ChangeSet(_Strict):
    """A proposed fix: one or more config changes plus a plain-language explanation."""

    changes: list[ConfigChange] = Field(min_length=1)
    explanation: str = ""


def apply_change_to_config(cfg: EngineConfig, change: BaseModel) -> EngineConfig:
    """Apply a ConfigChange to a normalised config in memory (used for dry-run / model side)."""
    data = cfg.model_dump()
    promos = data["promotions"]
    target = next((p for p in promos if p["code"] == change.promotion), None)
    if target is None:
        raise KeyError(f"no promotion with code {change.promotion!r}")
    am = target["application_method"]
    rules = target["rules"] if getattr(change, "scope", "rules") == "rules" else am[change.scope]
    if isinstance(change, UpdatePromotionRule):
        r = next((r for r in rules if r["attribute"] == change.attribute), None)
        if r is None:
            raise KeyError(f"{change.promotion} has no {change.scope} rule on {change.attribute!r}")
        if change.new_attribute:
            r["attribute"] = change.new_attribute
        if change.new_operator:
            r["operator"] = change.new_operator
        if change.new_values is not None:
            r["values"] = change.new_values
    elif isinstance(change, AddPromotionRule):
        rules.append(change.rule.model_dump())
    elif isinstance(change, RemovePromotionRule):
        before = len(rules)
        rules[:] = [r for r in rules if r["attribute"] != change.attribute]
        if len(rules) == before:
            raise KeyError(f"{change.promotion} has no {change.scope} rule on {change.attribute!r}")
    elif isinstance(change, UpdateApplicationMethod):
        am.update(change.fields)
    elif isinstance(change, SetPromotionStatus):
        target["status"] = change.status
    else:
        raise TypeError(type(change))
    return EngineConfig.model_validate(data)
