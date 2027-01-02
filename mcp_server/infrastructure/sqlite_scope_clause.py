"""SQLite WHERE-clause fragments: project scoping, and what a recall may return.

One place both ``get_hot_memories`` (sqlite_store_queries.py) and the prompt hook's
search (sqlite_prompt_search.py) build the predicate from, so the SQL text and the bind
order can't drift between the two call sites (issue #604 follow-up: the
predicate must run inside the query, before ORDER BY/LIMIT, not on the
already-truncated result set).
"""

from __future__ import annotations

from typing import Any

from mcp_server.infrastructure.pg_scope_clause import normalized_directory_column


def directory_scope_clause(
    directory_ancestors: list[str] | None,
    column_prefix: str = "",
) -> tuple[str, tuple[str, ...]]:
    """SQL fragment (leading " AND ...", or "") plus its bound params.

    Precondition: directory_ancestors is None (caller wants no project
    restriction at all -- every other get_hot_memories caller),
    an empty list (caller resolved no project root -- global memories
    only), or project_scope.project_ancestors(project_root)'s output.
    column_prefix is a table alias plus "." (e.g. "m.") for queries that
    join and would otherwise have an ambiguous column name; "" when the
    query has one table in scope.
    Postcondition: None yields ("", ()) -- unchanged query, backward
    compatible with every existing caller. An empty list yields a clause
    matching only is_global rows. A non-empty list yields a clause
    matching is_global rows or any row whose normalized directory_context
    (pg_scope_clause.normalized_directory_column, issue #692) is in the list.
    """
    if directory_ancestors is None:
        return "", ()
    if not directory_ancestors:
        return f"AND {column_prefix}is_global = 1 ", ()
    placeholders = ",".join("?" for _ in directory_ancestors)
    clause = (
        f"AND ({column_prefix}is_global = 1 OR "
        f"{normalized_directory_column(column_prefix)} IN ({placeholders})) "
    )
    return clause, tuple(directory_ancestors)


# The filters of a recall: lowest heat, domain, directory.
RecallFilters = tuple[float, str | None, str | None]


def recall_conditions(
    filters: RecallFilters, column_prefix: str = ""
) -> tuple[list[str], list[Any]]:
    """What a row of ``current_memories`` must hold for a recall to return it.

    source: ADR-0616"""
    (min_heat, domain, directory), a = filters, column_prefix
    conds = [f"{a}heat_base >= ?", f"NOT {a}is_stale"]
    params: list[Any] = [min_heat]
    if domain:
        conds.append(f"({a}domain = ? OR {a}is_global = 1)")
        params.append(domain)
    if directory:
        conds.append(f"({a}directory_context = ? OR {a}is_global = 1)")
        params.append(directory)
    return conds, params


def eligible_ids(filters: RecallFilters) -> tuple[str, tuple[Any, ...]]:
    """A subquery of the ids that a recall may return, and its bound values.

    source: ADR-1151"""
    conds, params = recall_conditions(filters)
    where = " AND ".join(conds)
    return f"SELECT id FROM current_memories WHERE {where}", tuple(params)  # noqa: S608 — conditions are in-code literals; values are bound parameters (docs/ASSURANCE-CASE.md §5)
