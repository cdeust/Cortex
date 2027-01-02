---
created: 2027-01-01T20:50:00Z
kind: adr
number: 1159
status: proposed
tags: [remember, contradiction, supersession, link, recall]
title: Two close notes that seem to disagree both stay visible
---
# ADR-1159: Two close notes that seem to disagree both stay visible

## Status

proposed. Decided by the owner on 2027-01-01 ("Garder les deux"). Amends ADR-0438 and ADR-1162 (what `try_curation` does with an apparent contradiction). `supersedes_id` is unchanged.

## Context

When a write is very close to a memory, `remember` merges the two. Before that it asks `curation.detect_contradictions`. On a yes, the older memory was superseded: kept in the store, but no longer shown by `recall` (commit 97a45cd8, 2026-06).

The test is a list of words ("not", "removed", "never"…) present in one text and not in the other. It does not read what the word is about.

- Over 6,070 commit messages of three repositories it fires 5 times on pairs that would be merged. A reading of the five finds no contradiction. The reading is by one reader, and five cases are few.
- It also misses real changes: over 12 pairs of notes where a value changes ("twice a week", then "three times a week") it fires 0 times (`benchmarks/supersession_gate/guard_atomic_upperbound.py`).

So a true note could disappear from `recall` on the strength of one word, and nobody was told. ADR-1162 would have spread this to SQLite, where the rule was idle.

## Decision

An apparent contradiction is **linked**, not superseded. The older note is not touched. The new one is a memory of its own, with the tags of a link: `link-derived` and `derived-src:<id of the older note>`. `recall` can show both, and the reader sees that they belong together.

A replacement is made only when the caller asks for it, with `supersedes_id`.

## Options not kept

- Superseding, as before: it hides a memory, and every firing that was read was a mistake.
- Merging the two: one text would then state both, with no sign of which is later.
- A better detector: it needs a set of real contradictions to be measured against. There is none yet.

## Result

On Cortex installed as a plugin, a note and then the same note with "is not full" for "is full", through the plugin's own server:

| | second note | `recall` shows the older | `recall` shows the newer |
| --- | --- | --- | --- |
| PostgreSQL before | superseded | **no** | yes |
| PostgreSQL now | stored, linked | yes | yes |
| SQLite before | stored, no link (rule idle) | yes | yes |
| SQLite now | stored, linked | yes | yes |
| both, with `supersedes_id`, before and now | superseded | no | yes |

600 real commit messages written again through `remember`, compared with ADR-1162 alone: on SQLite the 3 superseded memories become 3 links (322 instead of 319), and no other write changes. On PostgreSQL nothing changes: the rule did not fire there.

## Limits

- After a real change of mind that is not declared with `supersedes_id`, both notes are shown. The dates and the link tell which is later; nothing says that the older is out of date.
- The answer of `remember` says `stored`, as for any link. The link is in the tags of the memory.
- A memory superseded by the old rule stays superseded: the store does not record whether a replacement was asked for or guessed.

Tests: `tests_py/handlers/test_remember_supersession_readpath.py` (both stores, through the tool) and `tests_py/handlers/test_remember.py`.

To go back: revert the commit; no stored data changes shape.
