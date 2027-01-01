# Cortex 4.24.0 as installed: what was seen

Read on 2027-01-01. The official release, tag `v4.24.0`, installed as a plugin with its managed PostgreSQL 18.6 and pgvector 0.8.7, on Linux, Python 3.13. Another session of the owner reported most of these points; each was run again here before being written down. A point that holds on one store only says so.

## Confirmed

| # | What happens | How it was seen |
| --- | --- | --- |
| 1 | `validate_memory` says a fact is still good when the file it cites exists, whatever the file now says. | A memory says the TTL of `config/settings.py` is 30. The file is changed to 9999. The memory stays `verified`, `fresh`. `core/staleness.py` can take the changed paths (`changed_paths`); no caller passes them. |
| 2 | A memory that explains why a file was removed is marked stale because the file is missing, and `recall` no longer returns it. | "`scripts/gate.sh` was removed because…" comes first in `recall`, also once the file is gone. After `validate_memory` it is not returned at all. Same on SQLite and PostgreSQL. |
| 3 | No check runs on its own. | `core/memory_staleness_pass.py` is imported by a script and by tests only. `consolidate` leaves a memory whose file is gone as it was. |
| 4 | The tag `prov:verified` stays after the memory is graded `unverifiable`. | Read in the row after the grade. |
| 5 | `validate_memory` run from another folder on a domain, without `base_dir`, marks as stale memories whose files exist. | The same memory is `verified` with `base_dir`. |
| 6 | A path followed by a full stop is not seen as a path. | A sentence that ends with "config/settings.py." gives `unverifiable`; reworded with the path in its middle, it gives `verified`. |
| 7 | `seed_project` keeps 20 documents at most and does not open the folders inside `docs/`. | 30 notes: 20 kept. The nested one: not read. |
| 8 | The hook after Read, Edit and Write often ends past its limit of 5 s. | 4 runs of 9. Corrected on this branch: ADR-1150. |
| 9 | On PostgreSQL the prompt hook shows nothing for a real task; on SQLite it always shows something, mostly README and CHANGELOG. | 0 and 15 of 15 tasks: ADR-1149. |

Points 1 to 7 are corrected on this branch by ADR-1153, which gives what the same runs answer before and after, on both stores. Point 9 is corrected by ADR-1149.

## Not confirmed here

- That 30 of 37 memories imported from conversations are `unverifiable`: the import needs transcripts this machine does not have. That they all carry one source, `backfill:<project>`, is what `handlers/backfill_memories.py` writes.

## What this branch's own module did

The history module of ADR-1148 had point 2 as well: it withheld the reason of a removal because the file was gone. Corrected on 2026-12-31; its case is `scripts/gate.sh` in `cdeust/session-optimizer`.
