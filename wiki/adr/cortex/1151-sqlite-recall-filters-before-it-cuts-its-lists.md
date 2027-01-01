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

proposed. Amends ADR-1109, which left this difference between the stores as it was. Its pull request was opened as a draft at the owner's request (2027-01-01).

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

Mutation testing of the changed functions (ADR-1122) first failed on six files of eight, with 92 mutants alive in four of them: most tests went through the whole store, and no test reached a tie group still open at the 4,096 neighbours of the KNN. `test_sqlite_recall_contributions.py` and `test_auto_recall_prompt_words.py` ask the functions themselves; none is left but three that change nothing, registered with their reason. The code written after the measure below (the count of words in one statement, the old loop of the KNN restored) gives the same ids and scores on the 150 questions at 67,000 memories, in the project and in the whole store.

The `recall` tool with its reranker, the same 150 questions, intervals at 95 % by resampling the questions. The rows are in `benchmarks/results/two-stores/`.

| Store | Memories | Reciprocal rank | Right memory in the first 10 | Empty answers |
| --- | --- | --- | --- | --- |
| PostgreSQL | 7,137 and 67,000 (same ranks) | 0.878 | 144 | 2 |
| SQLite, main | 7,137 | 0.827 | 131 | 4 |
| SQLite, one word (ADR-1149) | 7,137 | 0.879 | 139 | 4 |
| SQLite, one word (ADR-1149) | 67,000 | 0.751 | 116 | 25 |
| SQLite, this decision | 7,137 and 67,000 (same ranks) | 0.854 | 144 | 2 |

- The size of the store no longer changes an answer: 150 ranks of 150 are the same at both sizes.
- SQLite − PostgreSQL, reciprocal rank: −0.023 [−0.045, −0.003]. In the first 10: 0.000 [−0.027, +0.027]. SQLite finds the same number of memories and ranks them a little lower: 119 first places against 125.
- On the small store this decision finds 5 more memories than ADR-1149 alone; its reciprocal rank is 0.024 lower, a difference that may be chance [−0.056, +0.006].
- Time of `recall_memories` alone with 67,000 memories, 40 questions, 95th percentile: in one project 0.35 s (0.42 s on main); with no project given 0.73 s (0.10 s on main, which filtered nothing). PostgreSQL in one project: 0.12 s.

## The default store

The rule written before the measure allows SQLite as the default: the lower bound is −0.045 and the limit was −0.05, the hook stays under 5 s and no write is lost (ADR-1149). It passes by little, and at the third version asked of the same questions. Nothing here shows a gain in quality from a change of default, and ADR-1114 already starts PostgreSQL for the user. The proposal is to keep PostgreSQL as the default and to count SQLite as an equal where PostgreSQL cannot run or is not wanted (native Windows, a sandbox without a network). The owner decides.

Seen on the way, not corrected here (ADR-1152 corrects it): on PostgreSQL, a recall with no project given takes 72 s in the middle and 76 s at most on this store of 67,000 long memories (10,000 characters in the middle): 5 questions, `recall_memories` alone, nothing else running. On one question its trigram list alone took 73 s and returned no row: `similarity()` between a short question and a long text stays under the 0.3 that `%` asks for, and every text is read to find that out. ADR-1109 measured 0.66 s in the middle on a store of 69,143 memories of daily use.

Limits: those of ADR-1149 (conversations, one machine, English). The copies that fill the store are blurred versions of the same conversations, not other people's work. The questions always name their project.

To go back: take the `rowid IN` conditions out of `_fts_pool`, `_vec_knn` and `_vec_scalar`.
