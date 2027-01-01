"""Bounded file staleness re-validation pass (fleet-watch #110).

It pages non-stale, file-referencing memories, re-checks whether the files
they were written about are still there, and marks ``is_stale`` via the same
pure assessment
(``core.staleness.assess_staleness``) and store method (``mark_memory_stale``)
the tool uses.

Deliberately **mark-only**: it never de-stales (rehabilitates) a memory. The
active-forgetting circuit (``consolidation/forgetting.py``, Rac1) also writes
``is_stale`` for non-file reasons; auto-rehabilitation here could fight it, so
de-staling stays with the explicit, human-invoked ``validate_memory`` tool.
Run by hand only (``scripts/memory_staleness_revalidate.py``): a stale memory
leaves ``recall``, and one memory in nine of a real history would go that way
unseen. ``recall`` compares the cited files itself and tells the reader
(ADR-1153).

source: ADR-0369"""

from __future__ import annotations

import logging
from typing import Any, Callable, Protocol

from mcp_server.core.staleness import assess_staleness, extract_file_references

logger = logging.getLogger(__name__)

# source: ADR-0369
DEFAULT_STALENESS_SCAN_LIMIT = 5000
# source: ADR-0369
_PAGE = 1000

# The status of each cited file, by memory id.
StatusesFn = Callable[[list[dict[str, Any]]], dict[int, dict[str, str]]]


class _StaleStore(Protocol):
    def get_all_memories_for_validation(
        self, limit: int, *, after_id: int, include_stale: bool, heads_only: bool
    ) -> list[dict[str, Any]]: ...

    def mark_memory_stale(self, memory_id: int, stale: bool = True) -> None: ...


def _mark_if_gone(
    store: _StaleStore,
    mem: dict,
    statuses: dict[str, str],
    threshold: float,
) -> bool:
    """Mark one memory stale if the files it was written about have gone.

    Skips memories with no file refs (their staleness, if any, is not
    file-derived) and already-stale rows (idempotent). Returns True if it
    marked the memory stale this call.
    """
    content = mem.get("content", "")
    refs = extract_file_references(content)
    if not refs or mem.get("is_stale"):
        return False
    report = assess_staleness(
        mem["id"], content, statuses=statuses, threshold=threshold
    )
    if report.is_stale:
        store.mark_memory_stale(report.memory_id, True)
        return True
    return False


def revalidate_staleness(
    store: _StaleStore,
    statuses_of: StatusesFn,
    *,
    limit: int = DEFAULT_STALENESS_SCAN_LIMIT,
    threshold: float = 0.5,
) -> dict[str, int]:
    """Page non-stale memories; set is_stale where the cited files have gone."""
    counts = {"scanned": 0, "marked_stale": 0}
    after_id = 0
    while counts["scanned"] < limit:
        page = store.get_all_memories_for_validation(
            limit=min(_PAGE, limit - counts["scanned"]),
            after_id=after_id,
            include_stale=False,
            # heads_only=False (ADR-1100): the staleness sweep grades the
            # physical rows, like every consolidation pass.
            heads_only=False,
        )
        if not page:
            break
        statuses = statuses_of(page)
        for mem in page:
            after_id = max(after_id, int(mem["id"]))
            counts["scanned"] += 1
            if _mark_if_gone(store, mem, statuses[mem["id"]], threshold):
                counts["marked_stale"] += 1
        if len(page) < _PAGE:
            break
    logger.info("staleness revalidation: %s", counts)
    return counts
