"""What ``pg_prompt_search`` asks of PostgreSQL, asked of SQLite.

The same two questions, the same answers in the same shape, so the prompt hook has
one way to choose what it shows, whatever the store.

source: ADR-1149 ; ADR-1155"""

from __future__ import annotations

from typing import Any

from mcp_server.infrastructure.sqlite_scope_clause import directory_scope_clause
from mcp_server.shared.lexical_query import fts5_any_word


def _visible(ancestors: list[str]) -> tuple[str, tuple[str, ...]]:
    """What a memory must be for the hook to show it, and the bound values."""
    scope, params = directory_scope_clause(ancestors, column_prefix="m.")
    return f"NOT m.is_stale AND NOT m.is_benchmark {scope}", params


def count_words(
    conn: Any, words: list[str], ancestors: list[str]
) -> tuple[dict[str, int], int]:
    """Each word to the number of memories of the project that hold it, and how many
    memories the project has.

    precondition: every word matches ``\\w+`` and is lowercase.
    """
    visible, params = _visible(ancestors)
    total = conn.execute(
        f"SELECT COUNT(*) AS n FROM current_memories m WHERE {visible}",  # noqa: S608 — visible is in-code literals; values are bound parameters (docs/ASSURANCE-CASE.md §5)
        params,
    ).fetchone()["n"]
    holding = f"""SELECT COUNT(*) AS n FROM memories_fts
        JOIN current_memories m ON m.id = memories_fts.rowid
        WHERE memories_fts MATCH ? AND {visible}"""  # noqa: S608 — as above
    held = {}
    for word in words:
        row = conn.execute(holding, (fts5_any_word(word), *params)).fetchone()
        held[word] = row["n"]
    return held, total


def memories_holding(
    conn: Any, words: list[str], ancestors: list[str], min_heat: float, limit: int
) -> list[dict]:
    """At most ``limit`` memories of the project that hold one of ``words``.

    The limit is spent on memories that the hook may show, and on no other (ADR-1155).
    precondition: as ``count_words``, and at least one word.
    """
    visible, params = _visible(ancestors)
    return conn.execute(
        f"""SELECT m.id, m.content, m.heat_base AS heat, m.domain, m.agent_context,
            m.is_protected, m.created_at, m.source_attribution, m.is_stale
        FROM memories_fts JOIN current_memories m ON m.id = memories_fts.rowid
        WHERE memories_fts MATCH ? AND m.heat_base >= ? AND {visible}
        ORDER BY memories_fts.rank, m.created_at DESC, m.id DESC LIMIT ?""",  # noqa: S608 — as count_words; exact ties go to the newer memory (ADR-1106)
        (fts5_any_word(" ".join(words)), min_heat, *params, limit),
    ).fetchall()
