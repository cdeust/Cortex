---
created: 2027-01-01T19:20:00Z
kind: adr
number: 1156
status: proposed
tags: [recall, citations, staleness, postgresql, performance]
title: A memory never stays silent about a file it lost
---
# ADR-1156: A memory never stays silent about a file it lost

## Status

proposed. Amends ADR-1153 (what the reader is told) and ADR-0555 (the query of the heat floor). Written from the notes that the two reviews of pull request 1149 left for after its merge.

## Context

ADR-1153 compares the files a memory cites with their state at the write. The reviews named six faults. Each was reproduced on commit `1da45031`, on a throwaway store, before any change.

| # | Fault | Seen |
| --- | --- | --- |
| 1 | `scripts/memory_staleness_revalidate.py` stops on its first page | `TypeError: … missing 1 required keyword-only argument: 'base_dir'`, dry run included |
| 2 | a loss is not told when the sentence says "moved" or "replaced" of something else | "We moved the loop into src/net.py", file deleted since: `recall` says nothing |
| 3 | a deleted file is taken for another of the same name | `docs/adr/README.md` deleted, a `README.md` at the root: told as changed, not gone |
| 4 | the second page of a long memory (`content_offset`) says nothing | page 1: changed, page 2: nothing |
| 5 | a write merged into an older memory records none of the files it cites | the file deleted afterwards is never told |
| 6 | `reheat_deliberate` builds each row from JSON once per column it reads | 3.6 s for 3,000 memories |

## Decision

1. The script gives `base_dir=""`: each memory is read in its own project. A test runs the command itself, with and without `--apply`.
2. `recall` and the prompt hook name a file that was there at the write and is not any more, whatever the words of the sentence. The words keep their other use: they prevent `validate_memory` from marking the memory stale.
3. A cited path is looked for from its first segment that the project holds, and nowhere else.
4. The files are compared on the whole text, before the page is cut.
5. A merged write records the files it adds. A file the memory already cited keeps its first state, since the older text was written about that one.
6. `OFFSET 0` keeps PostgreSQL from copying the JSON row into each column.

## Options not kept

- For 2, a longer list of words or a reading of the sentence. The recorded state answers the question; the words only guess it.
- For 3, a column with the path that was found at the write. It would change the table on both stores for one case that the rule above already settles.
- For 6, a direct call of `effective_heat_of` with the twelve columns. It would write the decay factor a second time.

## Result

The six cases, played again, are told or run. Query of point 6, 3,000 memories on PostgreSQL 18.6, two runs each: 3.7 and 3.6 s before, 0.4 and 0.3 s now, the same memories and the same heats (largest difference 5e-6, the time between the two runs).

Cases 1 to 5 were also played on Cortex installed as a plugin (`claude plugin install`, its own server, 2027-01-01), the version before and this one, on SQLite and on the plugin's own PostgreSQL. Cases 1 to 4 fail before and hold now on both stores. Case 5 fails before and holds now on PostgreSQL. It cannot arise on SQLite, where a write is never merged: `try_curation` compares the vector of each candidate's row, and the table `memories` of SQLite has none. That difference between the stores is older than this decision and is not corrected here.

The figures of ADR-1153 do not move: its measure compares trees of git and uses neither the lookup of point 3 nor the message of point 2.

Consequence of point 2: a memory that announced a removal ("we delete config/settings.py next week") now says that the file is gone. It is true, and the memory is still not hidden.

Limits: if the whole first folder of a path is gone (`docs/` itself), a file of the same name at the root can still be taken for it. So can it for a short path whose first folder was never at the root (`adr/README.md` for `docs/adr/README.md`). A memory merged before this version has no state for the files the merge added.

Tests: `tests_py/scripts/test_memory_staleness_revalidate_script.py`, `tests_py/core/test_cited_files.py`, `tests_py/infrastructure/test_cited_files_store.py`, `tests_py/handlers/test_cited_files_check.py`.

To go back: revert the commit; no stored data changes shape.
