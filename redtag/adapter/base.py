"""EngineAdapter: the only way RedTag talks to a promotion engine.

The engine is the source of truth for money: every amount in a Receipt is copied from the
engine's own response, never computed by RedTag.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field

from redtag.model.rules import EngineConfig, Promotion


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class EngineVersion(BaseModel):
    engine: str
    version: str
    source: str = Field(description="Where the version string came from")


class Adjustment(BaseModel):
    code: str | None
    promotion_id: str | None = None
    item: str | None = Field(default=None, description="Catalogue handle of the line item")
    amount: float


class Receipt(BaseModel):
    """The engine's own totals for one cart (engine-reported numbers only)."""

    cart_id: str
    currency_code: str
    items: dict[str, int]
    subtotal: float
    item_subtotal: float | None = None
    discount_total: float
    total: float
    promotions_applied: list[str]
    adjustments: list[Adjustment]

    def discount_by_code(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for a in self.adjustments:
            out[a.code or "?"] = round(out.get(a.code or "?", 0.0) + a.amount, 6)
        return out


class EngineCall(BaseModel):
    method: str
    path: str
    request: Any = None
    status: int
    response: Any = None
    started_at: str
    finished_at: str


class CartRun(BaseModel):
    """Evidence for one basket executed on the engine."""

    cart_id: str
    items: dict[str, int]
    calls: list[EngineCall]
    receipt: Receipt
    engine_version: str
    config_hash: str | None = None
    started_at: str
    finished_at: str


class ConfigSnapshot(BaseModel):
    taken_at: str
    config_hash: str
    promotions: list[Promotion]
    raw: list[dict] = Field(default_factory=list)


class ChangeResult(BaseModel):
    change: dict
    calls: list[EngineCall]
    config_hash_before: str
    config_hash_after: str


class EngineAdapter(ABC):
    name: str
    adapter_version: str

    @abstractmethod
    def get_version(self) -> EngineVersion: ...

    @abstractmethod
    def export_config(self) -> EngineConfig: ...

    @abstractmethod
    def create_cart(self, items: dict[str, int]) -> CartRun: ...

    @abstractmethod
    def get_cart_totals(self, cart_id: str) -> Receipt: ...

    @abstractmethod
    def apply_config_change(self, change: BaseModel) -> ChangeResult: ...

    @abstractmethod
    def snapshot(self) -> ConfigSnapshot: ...

    @abstractmethod
    def restore(self, snapshot: ConfigSnapshot) -> str:
        """Restore promotions to the snapshot. Returns the resulting config hash."""

    @abstractmethod
    def load_promotions(self, promotions: list[Promotion]) -> str:
        """Replace managed promotions with these. Returns the resulting config hash."""
