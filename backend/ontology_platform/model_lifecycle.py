"""The transaction boundary for changes to versioned model declarations."""

from __future__ import annotations

from typing import Any

from .schema import dialect_of

__all__ = ["require_editable_model"]


def require_editable_model(
    conn: Any,
    ontology_id: int,
    *,
    error_type: type[ValueError] = ValueError,
    message: str = "当前本体版本不可修改模型声明，请派生新版本。",
) -> dict[str, Any]:
    """Lock the version before checking whether its declarations can change.

    Publication acquires the same row. Keeping the lock through the caller's
    transaction prevents a write checked on a draft from landing after publication.
    Retired versions remain frozen because existing decisions still cite them.
    Runtime observations and global access policies do not use this guard.
    """
    conn.execute("update ontology set status = status where id = ?", (ontology_id,))
    # MySQL's default REPEATABLE READ can already have a snapshot from looking up
    # a workflow/knowledge entry. A locking read sees the row's current status
    # after waiting for publication, rather than that earlier draft snapshot.
    locking = "" if dialect_of(conn) == "sqlite" else " for update"
    ontology = conn.execute(f"select * from ontology where id = ?{locking}", (ontology_id,)).fetchone()
    if ontology is None:
        raise error_type(f"本体不存在: {ontology_id}")
    if ontology["status"] not in {"draft", "reviewing"}:
        raise error_type(message)
    return dict(ontology)
