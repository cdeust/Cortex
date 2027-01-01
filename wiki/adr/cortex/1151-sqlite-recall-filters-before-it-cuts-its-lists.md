---
created: 2027-01-01T03:00:00Z
kind: adr
number: 1151
status: proposed
tags: [recall, sqlite, parity, issue-708, issue-742]
title: SQLite recall filters before it cuts its lists
---
# ADR-1151: SQLite recall filters before it cuts its lists

## Status

proposed. Amends ADR-1109, which left this difference between the stores as it was. No pull request is open for it: that is the owner's decision.

## Context

`recall_memories` keeps, for each signal, the best `max_results * 10` rows, then fuses them. PostgreSQL takes those rows among the memories that the caller may receive (`eligible` in `pg_schema.py`: heat, not stale, not superseded, domain or global, directory). SQLite took the vector list and the word list from the whole store and dropped the other projects afterwards. ADR-1109 wrote it down without changing it, and issue #742 names it as a cause of the gap between the stores.

Measured 2027-01-01 (`benchmarks/two_stores/PROTOCOL.md`): 150 questions of LongMemEval-S, each in its own project, asked of the `recall` tool with its reranker. The store of 7,137 memories was then filled up to 67,000 with copies put in other projects. PostgreSQL gave the same rank for every question. SQLite lost 23 answers of 139, returned nothing for 25 questions, and 4.3 memories on average where PostgreSQL returns 9.9: the other projects had filled its lists.

## Decision

1. The vector list and the word list of SQLite are cut among the rows that the recall may return. `sqlite_scope_clause.py` holds the conditions once (`recall_conditions`); the heat and recency signals, which already applied them, read them from there.
2. The vector search passes the eligible ids to sqlite-vec (`embedding MATCH ? AND k = ? AND rowid IN (...)`). That needs `sqlite3_vtab_in`, in SQLite since 3.38.0. Before that version every distance is read with `vec_distance_l2`, as ADR-1109 already does past 4,096 rows; the distances are the same.
3. The word search writes `+rowid IN (...)`. Without the `+`, SQLite runs the word search once for each eligible id: stopped after 12 s with 67,000 memories in one project, against 0.09 s with it.
4. A tie group past the list (ADR-1109) is counted among the same rows.

## Options not kept

- A longer list before the filter: it moves the size at which the fault appears, and has a number to choose.
- One vector table for each project (sqlite-vec partition key): a migration of every store, and global memories would have to be read apart.

## Result

`tests_py/infrastructure/test_sqlite_recall_project_first.py` fails on the code before. The naive reference of ADR-1109 (60 random stores, 5 recalls each), with the new rule in it, gives the same ids and the same scores bit for bit.

The 150 questions are being asked again at both sizes, by the rule in `PROTOCOL.md`. Until that result is written here, nothing says that SQLite is now level with PostgreSQL on a large store.

To go back: take the `rowid IN` conditions out of `_fts_pool`, `_vec_knn` and `_vec_scalar`.
