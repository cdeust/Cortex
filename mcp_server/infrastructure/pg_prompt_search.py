"""The memories of a project that hold a word of a prompt, and how rare each word is.

source: ADR-1149"""

from __future__ import annotations

from typing import Any

from mcp_server.infrastructure.pg_scope_clause import pg_scope_predicate
from mcp_server.shared.lexical_query import tsquery_any_word

# source: ADR-1080 -- the project predicate, one text-array param, its
# directory_context normalized as project_ancestors is (issue #692).
_SCOPE = pg_scope_predicate("m.")
_VISIBLE = f"""
    NOT m.is_benchmark AND m.superseded_by_id IS NULL AND {_SCOPE}
"""
# source: ADR-1106 -- exact ties go to the newer memory.
_CANDIDATES_SQL = f"""
SELECT m.id, m.content, effective_heat(m, NOW()) AS heat, m.domain, m.agent_context,
       m.is_protected, m.created_at, m.source_attribution, m.is_stale
FROM memories m JOIN current_memories cm ON cm.id = m.id,
     to_tsquery('english', %s) q
WHERE m.content_tsv @@ q AND effective_heat(m, NOW()) >= %s AND {_VISIBLE}
ORDER BY ts_rank_cd(m.content_tsv, q) DESC, effective_heat(m, NOW()) DESC,
         m.created_at DESC, m.id DESC
LIMIT %s
"""  # noqa: S608 — _VISIBLE is a fixed in-code fragment; values are bound parameters (docs/ASSURANCE-CASE.md §5)
_COUNT_SQL = f"""
SELECT COUNT(*) AS n FROM memories m JOIN current_memories cm ON cm.id = m.id
WHERE {_VISIBLE}
"""  # noqa: S608 — as above


def count_words(
    conn: Any, words: list[str], ancestors: list[str]
) -> tuple[dict[str, int], int]:
    """Each word to the number of memories of the project that hold it, and how many
    memories the project has.

    precondition: every word matches ``\\w+`` and is lowercase.
    """
    total = conn.execute(_COUNT_SQL, (ancestors,)).fetchone()["n"]
    held = {}
    for word in words:
        held[word] = conn.execute(
            f"{_COUNT_SQL} AND m.content_tsv @@ to_tsquery('english', %s)",
            (ancestors, word),
        ).fetchone()["n"]
    return held, total


def memories_holding(
    conn: Any, words: list[str], ancestors: list[str], min_heat: float, limit: int
) -> list[dict]:
    """At most ``limit`` memories of the project that hold one of ``words``.

    precondition: as ``count_words``, and at least one word.
    """
    any_word = tsquery_any_word(" ".join(words))
    return conn.execute(
        _CANDIDATES_SQL, (any_word, min_heat, ancestors, limit)
    ).fetchall()
