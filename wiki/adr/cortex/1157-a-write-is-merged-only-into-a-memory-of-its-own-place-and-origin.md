---
created: 2027-01-01T20:10:00Z
kind: adr
number: 1157
status: proposed
tags: [remember, merge, sqlite, postgresql, scope, tags]
title: A write is merged only into a memory of its own place and origin
---
# ADR-1157: A write is merged only into a memory of its own place and origin

## Status

proposed. Amends ADR-0438 (what `try_curation` looks at). ADR-1159 then changes what an apparent contradiction does: a link, not a supersession. Uses the identity that issue #707 gave to exact duplicates.

## Context

`remember` compares a write with its three nearest memories. Very close: merged into the older one. Very close and contradictory: the older one is superseded. Close: linked. Two faults, both reproduced on a throwaway store on 2027-01-01.

1. **SQLite never merges, links or supersedes.** `try_curation` reads the vector in the row of each candidate. PostgreSQL keeps it there. SQLite keeps it in another table, `memories_vec`, and its `memories` table has no such column: every candidate was skipped, without a word.
2. **PostgreSQL merges too much and forgets tags.** The three nearest memories were taken from the whole store. A write of `/p/two` was merged into a memory of `/p/one`: its text then belonged to the other project and was not found from its own. The tags of a merged write were dropped.

Giving SQLite the rule of PostgreSQL would have brought it fault 2. The rule is corrected first, then shared.

## Decision

1. A write is merged into, linked to, or supersedes only a **live memory of the same place and the same origin**: same domain, directory, agent, source, write class, capture origin, global flag and team flag. It is the identity of an exact duplicate (`memory_exact_sql._SCOPE`), now read by both lookups from one function. A row keeps one value of each, so any other merge hides the write or changes who said it.
2. Each store offers `find_close_memories`: the nearest rows of that scope, nearest first, with their vector. The scope is filtered in the query, so memories of other projects do not take the three places. Stale, superseded, benchmark and replica rows are left out.
3. A merge keeps the tags of both.

## Options not kept

- A vector column in the `memories` table of SQLite: every vector stored twice, and a migration, for a value that one join gives.
- The old nearest-three search, filtered afterwards: three neighbours of other projects would hide the right one.
- Same place only, any origin: a note written by a person would be joined to a text captured by a hook, and keep one of the two authors.

## Result

Five chosen writes, before and after: on PostgreSQL the write of the other project was merged and two tags were lost; now it is a memory of its own and no tag is lost. On SQLite five separate memories; now one merge, one link and one supersession, as on PostgreSQL.

600 real commit messages of three repositories, in order of date, written through `remember`:

| | stored | merged | linked | superseded | merged into another project | writes whose tag was lost |
| --- | --- | --- | --- | --- | --- | --- |
| PostgreSQL before | 556 | 39 | 331 | 0 | 7 | 39 |
| PostgreSQL now | 563 | 32 | 322 | 0 | 0 | 0 |
| SQLite before | 595 | 0 | 0 | 0 | 0 | 0 |
| SQLite now | 558 | 34 | 319 | 3 | 0 | 0 |

Five writes are exact duplicates, answered without a change on every line; their own tag is not added, before as now (issue #707). Every text written is still in a memory. Median time of a write: 73 then 72 ms on PostgreSQL, 66 then 68 ms on SQLite.

On a store of 30,000 memories the lookup returns the three nearest of the scope 60 times of 60 on each store (compared with a full computation), for a project that holds half of the memories, 20 of them, or none. Median 18 to 31 ms on PostgreSQL, 14 to 30 ms on SQLite. The former search of PostgreSQL took 2 ms there and this one 25 ms (20 writes): it reads every row of the scope instead of an approximate index, so its time grows with the store. SQLite has always read every vector.

The two stores differ on 8 writes of 600. The cause is not this rule: PostgreSQL moves the vector of a write away from its neighbours before it stores it (pattern separation), and SQLite does not, for the same missing column. 98 of the 563 stored vectors are moved.

## Limits

- **The contradiction test is a list of words** ("not", "removed", "never"…) present in one text and not in the other (`curation.detect_contradictions`, unchanged). It was idle on SQLite and would now run there. Over 6,070 commit messages of three repositories it fires 5 times, and a reading of the five finds no contradiction. With this decision alone, the older memory is then hidden from `recall`. ADR-1159 keeps both visible.
- A merged memory keeps its first date, and the entities of the added text are not linked to it.
- The write gate and pattern separation still read the vector in the row, so on SQLite novelty by vector is a constant and no vector is moved. Older than this change, not corrected here.
- What PostgreSQL merged across projects before this version stays merged.

Tests: `tests_py/infrastructure/test_find_close_memories.py`, `tests_py/handlers/test_remember_supersession_readpath.py`, both on the two stores.

To go back: revert the commit; no stored data changes shape.
