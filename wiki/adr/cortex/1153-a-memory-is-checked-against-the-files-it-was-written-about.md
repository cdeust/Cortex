---
created: 2027-01-01T13:00:00Z
kind: adr
number: 1153
status: proposed
tags: [validation, staleness, provenance, recall, seed-project]
title: A memory is checked against the files it was written about
---
# ADR-1153: A memory is checked against the files it was written about

## Status

proposed. Amends ADR-0265 (a path missing today made a memory stale), ADR-0231 (a path that exists made it `verified`) and ADR-0369 (the pass that looks again). Amended by ADR-1156: the reader is told of every file that went, and a path is looked for from its first segment that the project holds.

## Context

Cortex 4.24.0, installed as a plugin, was tried on 2027-01-01 on SQLite and on PostgreSQL. Seven defects share one cause: a memory kept no trace of the files it was written about, so the check could only ask whether a path exists today.

1. A file whose content had changed left the memory `verified`.
2. A memory that explains a removal was marked stale because the file is gone, and `recall` no longer returned it.
3. Nobody was told between two manual runs of `validate_memory`.
4. The tag `prov:verified` stayed on a memory graded `unverifiable`.
5. Run from another folder, `validate_memory` looked for every path there.
6. A path followed by a full stop was not read.
7. `seed_project` kept 20 documents, did not open the folders inside `docs/`, and said nothing about the rest.

How much this costs was measured on two real histories: each commit message that cites a path is taken as a memory written at that commit, and judged on the tree of today (`python -m benchmarks.cited_files.measure <clone>`).

## Decision

1. **State kept at the write.** `remember` records, for each path the memory cites, the root it was read under, whether it was there, and the SHA-256 of a regular file inside the project, up to 4 MiB (2.6 ms for a file of that size, measured). The table `memory_cited_files` is the same on both stores and goes with its memory. If it cannot be written, the memory is stored all the same and the failure is counted.
2. **Only a file that was there and has gone hides a memory.** A path that was never seen (short form, `HTTP/1.1`, a file already removed) hides nothing. Nor does a file whose removal or move the memory tells in the sentence that cites it: this serves the memories written before the removal. A file that changed hides nothing either.
3. **`verified` means the same bytes.** A file that changed, that was never recorded, that lies outside the project or whose project is not on this machine makes the memory `verifiable`, with its name in `changed_refs` or in the reason. The `prov:` tag follows the grade on both stores.
4. **The check runs at each use.** `recall` compares the files of the memories it returns and adds `cited_files` (`changed`, `gone`) where there is something to tell. The prompt hook writes it on the line of the memory: "changed since: config/settings.py". Nothing is hidden or written by this check.
5. **The root is the one of the write**, then the directory of the memory; `base_dir` still wins when it is given.
6. A path ends at a space, a quote or the punctuation that closes a sentence.
7. `seed_project` opens the folders inside the documentation folders, keeps 200 documents by default (`max_docs`), the root first and then the shallowest, and answers `docs_left_out`.

## Options not kept

- Run `validate_memory` with the consolidation every six hours. It writes `is_stale`, which takes a memory out of `recall` without a word: one memory in nine of the history below. In a first run, 13 of the 69 memories concerned cited a file that had only been renamed. Telling the reader at the time of use hides nothing.
- Hide a memory whose file changed: 368 memories of 618.
- Follow renames with git: the store does not know the repository of a memory, and a memory can be read where there is none.
- Recognise removals by words alone. On the 15 memories of these histories that tell a removal of their own commit, the words find 9; the recorded state handles all of them. The words are kept only for what the state cannot tell.

## Result

| | `cdeust/Cortex` | `cdeust/session-optimizer` |
| --- | --- | --- |
| Commit | 4443f350 | 83a8a5a4 |
| Memories that cite a path | 618 | 45 |
| Hidden by 4.24.0 | 266 (43 %) | 21 (47 %) |
| Hidden now | 70 (11 %) | 6 (13 %) |
| Told as changed when they are read | 368 (60 %) | 21 (47 %) |
| Tell a removal made by their commit | 11 | 4 |
| of which hidden by 4.24.0 | 6 | 3 |
| of which hidden now | 1, for two other files it cites | 0 |

The seven defects were played on the plugin started by its own launcher, the official 4.24.0 and this version, each on SQLite and on PostgreSQL 18.6. The two stores answer the same.

| # | 4.24.0 | This version |
| --- | --- | --- |
| 1 | `settings.py` changed from 30 to 9999: `verified` | `verifiable`, `changed_refs: config/settings.py` |
| 2 | the reason of a removal is stale and leaves `recall` | it stays, first answer to "why was scripts/gate.sh removed" |
| 3 | `recall` says nothing of the change | `cited_files: {changed: [config/settings.py]}` |
| 4 | graded `unverifiable`, tag `prov:verified` | graded `verifiable`, tag `prov:verifiable` |
| 5 | from another folder: stale, `unverifiable` | `verified` |
| 6 | "… built by config/settings.py.": no path read | read, `verified` |
| 7 | 20 documents of 31, the nested one not read | 31 of 31, `docs_left_out: 0` |

Limits: two repositories of one owner; a commit message is not a memory written by an agent, it only cites files as one does. A file is compared whole: a changed comment counts as a change. A memory written before this version has no recorded state, so it is never `verified` by its files again, and never hidden by them. The word rule reads English and French.

To go back: `assess_staleness` and `grade_provenance` take the statuses from `handlers/cited_files_check.py`; the table can stay, nothing else reads it.
