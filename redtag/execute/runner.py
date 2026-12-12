"""Execute baskets on the engine. One interface; local thread pool now, Sandcovery runner in L2.

Every run is stored with request, full response, adjustment lines, timestamps, engine version and
config hash (handoff L1 step 5).
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable

from pydantic import BaseModel

from redtag.adapter.base import CartRun, EngineAdapter
from redtag.search.enumerate import basket_key
from redtag.store.db import Store


class RunResult(BaseModel):
    run_id: int | None
    items: dict[str, int]
    run: CartRun | None = None
    error: str | None = None


class Runner(ABC):
    name: str

    @abstractmethod
    def run(self, baskets: list[dict[str, int]], *, config_hash: str | None = None,
            progress: Callable[[int, int], None] | None = None) -> list[RunResult]: ...


class LocalRunner(Runner):
    name = "local"

    def __init__(self, adapter: EngineAdapter, store: Store | None = None, scan_id: str | None = None,
                 kind: str = "enumeration", source: str = "enumeration", workers: int | None = None):
        self.adapter, self.store, self.scan_id = adapter, store, scan_id
        self.kind, self.source = kind, source
        self.workers = workers or int(os.environ.get("REDTAG_WORKERS", "4"))

    def _one(self, items: dict[str, int], config_hash: str | None) -> RunResult:
        try:
            run = self.adapter.create_cart(items, config_hash=config_hash)
        except Exception as e:  # recorded, never silently dropped
            return RunResult(run_id=None, items=items, error=f"{type(e).__name__}: {e}"[:1000])
        rid = None
        if self.store and self.scan_id:
            rid = self.store.add_run(self.scan_id, self.kind, run, label=basket_key(items), source=self.source)
        return RunResult(run_id=rid, items=items, run=run)

    def run(self, baskets, *, config_hash=None, progress=None):
        # warm adapter caches (auth, region, catalogue) before threads share it
        for warm in ("region_id", "products", "get_version"):
            if hasattr(self.adapter, warm):
                getattr(self.adapter, warm)()
        out: list[RunResult | None] = [None] * len(baskets)
        with ThreadPoolExecutor(max_workers=self.workers) as ex:
            futs = {ex.submit(self._one, b, config_hash): i for i, b in enumerate(baskets)}
            for done, f in enumerate(as_completed(futs), 1):
                out[futs[f]] = f.result()
                if progress:
                    progress(done, len(baskets))
        return [r for r in out if r is not None]  # input order preserved


def make_runner(adapter: EngineAdapter, store: Store | None = None, scan_id: str | None = None, **kw) -> Runner:
    """REDTAG_RUNNER=local (default). The Sandcovery runner lands in L2 behind this same interface."""
    return LocalRunner(adapter, store, scan_id, **kw)
