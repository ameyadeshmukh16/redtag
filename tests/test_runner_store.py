from redtag.adapter.base import CartRun, EngineCall, Receipt, utcnow
from redtag.execute.runner import LocalRunner
from redtag.store.db import Store


class FakeAdapter:
    """Deterministic stand-in for an engine (no money logic: it just echoes a fixed receipt)."""

    def create_cart(self, items, config_hash=None):
        if items.get("boom"):
            raise RuntimeError("engine said no")
        t = utcnow()
        rec = Receipt(cart_id="c1", currency_code="inr", items=items, subtotal=100, discount_total=0, total=100,
                      promotions_applied=[], adjustments=[])
        call = EngineCall(method="POST", path="/store/carts", request={"items": items}, status=200,
                          response={"cart": {"id": "c1"}}, started_at=t, finished_at=t)
        return CartRun(cart_id="c1", items=items, calls=[call], receipt=rec, engine_version="9.9.9",
                       config_hash=config_hash, started_at=t, finished_at=t)


def test_runner_stores_evidence_and_records_errors():
    st = Store(":memory:")
    sid = st.create_scan("t", engine="fake", engine_version="9.9.9", config_hash="h")
    seen = []
    res = LocalRunner(FakeAdapter(), st, sid, workers=3).run(
        [{"a": 1}, {"boom": 1}, {"a": 2}], config_hash="h", progress=lambda d, n: seen.append((d, n)))
    assert [r.items for r in res] == [{"a": 1}, {"boom": 1}, {"a": 2}]  # order preserved
    assert res[1].error and res[1].run_id is None
    runs = st.list_runs(sid, with_calls=True)
    assert len(runs) == 2 and runs[0]["config_hash"] == "h" and runs[0]["engine_version"] == "9.9.9"
    assert runs[0]["calls"][0]["request"] == {"items": runs[0]["basket"]}
    assert seen[-1] == (3, 3)
