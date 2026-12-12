"""Human approval (L1 step 9). Nothing is applied to the engine without a stored approval."""
from __future__ import annotations

from redtag.fix.draft import FixDraft
from redtag.store.db import Store, now


class ApprovalError(RuntimeError):
    pass


def save_draft(store: Store, scan_id: str, draft: FixDraft) -> str:
    return store.upsert_fix(scan_id, draft.finding_id, draft.model_dump(mode="json"))


def decide(store: Store, fix_id: str, decision: str, by: str, note: str = "") -> dict:
    if decision not in ("approve", "reject"):
        raise ApprovalError("decision must be 'approve' or 'reject'")
    if not by.strip():
        raise ApprovalError("an approver name is required")
    fix = store.get_fix(fix_id)
    if fix is None:
        raise ApprovalError(f"no fix {fix_id}")
    if fix["status"] != "drafted":
        raise ApprovalError(f"fix {fix_id} is {fix['status']}; only drafted fixes can be decided")
    fix["approval"] = {"decision": decision, "by": by.strip(), "at": now(), "note": note}
    fix["status"] = "approved" if decision == "approve" else "rejected"
    fix.pop("created_at", None)
    fix.pop("updated_at", None)
    store.upsert_fix(scan_of(store, fix_id), fix["finding_id"], fix)
    return store.get_fix(fix_id)


def scan_of(store: Store, fix_id: str) -> str:
    return store.db.execute("SELECT scan_id FROM fixes WHERE id=?", (fix_id,)).fetchone()["scan_id"]
