"""Mark the memories a hook is about to show whose cited files changed since.

source: ADR-1153"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from mcp_server.core.cited_files import changed_since
from mcp_server.infrastructure.cited_files import cited_files_on, look_at

if TYPE_CHECKING:
    from mcp_server.infrastructure.db_types import StoreConnection


def mark_changed_files(conn: StoreConnection, memories: list[dict[str, Any]]) -> None:
    """Set ``cited_files`` on each memory that has something to tell.

    raises what the store raises: a store the server has not upgraded yet has
    no ``memory_cited_files`` table, and the caller decides to go on without."""
    recorded = cited_files_on(conn, [memory["id"] for memory in memories])
    for memory in memories:
        files = recorded.get(memory["id"])
        found = files and changed_since(memory["content"], files, look_at)
        if found:
            memory["cited_files"] = found
