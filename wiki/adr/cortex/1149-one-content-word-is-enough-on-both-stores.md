---
created: 2026-12-31T23:05:00Z
kind: adr
number: 1149
status: proposed
tags: [recall, hooks, sqlite, postgresql, issue-706, issue-742]
title: One content word is enough on both stores
---
# ADR-1149: One content word is enough on both stores

## Status

proposed. The first version traded silence for noise; the silence floor below corrects that, and the measures pass the rules written before them (2027-01-01). Its pull request was opened as a draft at the owner's request (2027-01-01).

## Context

The two stores search words by opposite rules, each strict in one place. The prompt hook (`hooks/auto_recall.py`) asks PostgreSQL for a memory that holds every word of the first 200 characters of the prompt (`plainto_tsquery`) and SQLite for one that holds any of them (ADR-0485). The word signal of the `recall` tool asks PostgreSQL for any word (`pg_schema.py`, ADR-0537) and SQLite for every one (`expand_fts_query`), which issue #742 already names as a cause of the gap between the stores.

Seen on the plugin installed as a user installs it, 2026-12-31, one memory about the plugin marketplace and five wordings of one question about it: the hook showed the memory for 2 wordings on PostgreSQL and 5 on SQLite; the word signal of `recall` matched it for 2 of 5 on SQLite. One word that the memory lacks ("still", or "can you find out why") is enough to silence the strict rule, with no message. `recall` keeps its vectors, so it can still find the memory.

The owner chose SQLite's hook as the version to correct towards (2026-12-31).

## Decision

1. A memory matches when it holds one content word of the text: two characters or more, not in `shared/text.py` `STOPWORDS`. `shared/lexical_query.py` builds the query of both stores, so the rule stands in one place.
2. The hook on PostgreSQL uses it (`tsquery_any_word`). The hook on SQLite keeps the query it had (`fts5_any_word`).
3. The word signal of `recall` on SQLite uses it, an identifier also matching by its parts (`fts5_any_word_or_part`), as `expand_fts_query` did.
4. The hook then keeps only the memories close enough to the prompt, and says nothing when none is (`core/prompt_relevance.py`). Closeness is the share of the prompt's weight that the memory holds, each word weighing its squared BM25 idf in the project, discounted for a text longer than the others. Floor 0.5, and two words in common unless the prompt has only one. A word that no memory holds weighs as a word held once: nothing tells whether it is rare.
5. The hook searches by the rarest words first, as many as keep the memories read under 1,000. A common word is weighed but not searched.
6. The 64 English words that PostgreSQL drops and `STOPWORDS` does not hold are empty words in both stores. Kept, they were held by no row, so they looked like the rarest of all.
7. Entity lookup keeps `expand_fts_query`: an entity's name is one thing, and all of its words are wanted.

## First measure

The 15 coding tasks of `benchmarks/history` (statements of 2026-07 to 2026-12), asked of a store that `seed_project` had filled with the repository at 2026-06-30: 28 memories, whole files for the most part. What the prompt hook would have shown, with no model:

| Hook | Tasks it speaks on | Of the 45 places, README, CHANGELOG or CLAUDE.md |
| --- | --- | --- |
| PostgreSQL, 4.24.0 | 0 of 15 | none shown |
| PostgreSQL, this rule | 15 of 15 | 40 |
| SQLite, 4.24.0 | 15 of 15 | 35 |

So the strict rule never speaks on a real task, and the loose one always does, with the same general files. This explains why the installed product spoke after the start in 1 run of 30. Neither rule is the reference to keep. arXiv 2610.27524 reports the cost of memory that does not apply; the history module (ADR-1148) already needs a score above a floor and two words in common, and says nothing otherwise.

With the floor, chosen on other questions, the hook speaks on 0 of the 15 tasks on PostgreSQL and 1 of 15 on SQLite (one memory, which does not apply). That is the right answer for this store, which holds nothing about those tasks; it also says that a better rule alone will not make an agent succeed more often. What the store holds decides that (ADR-1148).

## How the floor was chosen

On 50 questions of LongMemEval-S kept apart from the results, each history a project of its own (48 memories in the middle). "Wrong project" asks a project the question of another one: anything shown is noise. Both counts are out of 50, with the hook of PostgreSQL:

| Floor | 0 | 0.2 | 0.3 | 0.4 | 0.5 |
| --- | --- | --- | --- | --- | --- |
| Right memory shown | 47 | 46 | 45 | 40 | 36 |
| Wrong project, something shown | 47 | 41 | 27 | 14 | 9 |

That table is of the formula before a word held by none was weighed as a word held once. The change was made because "find" and "fix" silenced a store of three memories; 0.5 was kept after it (37 right, 11 wrong). The floor is a choice between two costs, not an optimum: from 0.4 to 0.5 the difference between the two counts hardly moves.

## Result

150 other questions of LongMemEval-S, 7,137 memories, rules written first (2026-12-31, and 2027-01-01 for the floor), intervals at 95 % by resampling the questions (10,000 draws, seed 1148). "Before" is the main branch at `7ad6f4a1`.

| Hook | Right memory among the 3 shown | Wrong project, something shown |
| --- | --- | --- |
| PostgreSQL, before | 34 (23 %) | 3 (2 %) |
| PostgreSQL, one word is enough | 125 (83 %) | 150 (100 %) |
| PostgreSQL, with the floor | 98 (65 %) | 45 (30 %) |
| SQLite, before | 141 (94 %) | 150 (100 %) |
| SQLite, with the floor | 95 (63 %) | 40 (27 %) |

- PostgreSQL, the main comparison: +43 points of right memories [+35, +51], for +28 points of noise [+21, +35].
- SQLite: −31 points of right memories [−38, −23], for −73 points of noise [−80, −66]. This is a trade, not a gain: it holds only if noise costs an agent more than silence, which arXiv 2610.27524 reports and which was not measured here.
- The two stores now agree on 139 questions of 150.

Time of the hook's search with 67,000 memories, 60 questions, 95th percentile, against the hook's limit of 5 s:

| Layout | PostgreSQL before | PostgreSQL now | SQLite before | SQLite now |
| --- | --- | --- | --- | --- |
| many projects | 0.004 s | 0.20 s | 0.25 s | 1.05 s |
| one project | 0.014 s | 0.28 s | 0.33 s | 1.13 s |

Before the rarest words were searched first, PostgreSQL took 4.3 s on one project, too close to the limit. That change left all 300 answers of the table above the same.

Four sessions writing 60 memories each at the same time through `remember`: 240 of 240 kept on each store.

The `recall` tool on SQLite, 7,137 memories, same 150 questions (reciprocal rank, PostgreSQL 0.878): 0.827 before, 0.879 with this rule. SQLite − PostgreSQL goes from −0.051 [−0.092, −0.015] to +0.001 [−0.024, +0.025]. That did not hold on 67,000 memories, for a reason that ADR-1151 corrects.

Limits: conversations, not code; one machine of 4 cores; the questions are in English; the floor was not tried on a store that a person filled over months.

Known risks: more rows are ranked, so the hook is slower on a large store (measured above); PostgreSQL's `ts_rank_cd` does not weigh rare words as `bm25` does, so the order can differ.

Not covered: the subagent briefing (`agent_briefing_query.py`, `agent_briefing_sqlite.py`) still requires all of its keywords on both stores; it orders by heat, so the looser rule needs a ranking there first.

To go back: restore `plainto_tsquery` in the hook, drop the call to `closest`, and `expand_fts_query` in `sqlite_store_search.py`.
