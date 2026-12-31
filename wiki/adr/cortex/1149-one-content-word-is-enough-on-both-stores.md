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

proposed. Not measured yet: it is accepted or dropped on the measurement below, and is not to be merged before.

## Context

The two stores search words by opposite rules, each strict in one place. The prompt hook (`hooks/auto_recall.py`) asks PostgreSQL for a memory that holds every word of the first 200 characters of the prompt (`plainto_tsquery`) and SQLite for one that holds any of them (ADR-0485). The word signal of the `recall` tool asks PostgreSQL for any word (`pg_schema.py`, ADR-0537) and SQLite for every one (`expand_fts_query`), which issue #742 already names as a cause of the gap between the stores.

Seen on the plugin installed as a user installs it, 2026-12-31, one memory about the plugin marketplace and five wordings of one question about it: the hook showed the memory for 2 wordings on PostgreSQL and 5 on SQLite; the word signal of `recall` matched it for 2 of 5 on SQLite. One word that the memory lacks ("still", or "can you find out why") is enough to silence the strict rule, with no message. `recall` keeps its vectors, so it can still find the memory.

The owner chose SQLite's hook as the version to correct towards (2026-12-31).

## Decision

1. A memory matches when it holds one content word of the text: two characters or more, not in `shared/text.py` `STOPWORDS`. `shared/lexical_query.py` builds the query of both stores, so the rule stands in one place.
2. The hook on PostgreSQL uses it (`tsquery_any_word`). The hook on SQLite keeps the query it had (`fts5_any_word`).
3. The word signal of `recall` on SQLite uses it, an identifier also matching by its parts (`fts5_any_word_or_part`), as `expand_fts_query` did.
4. Entity lookup keeps `expand_fts_query`: an entity's name is one thing, and all of its words are wanted.

## Consequences

To be measured before acceptance, by rules written first: memories found and shown, prompts asked in the wrong project that still show something, and the hook's time with 67,000 memories against its 5 s limit, on 150 questions of LongMemEval-S, before and after, on both stores.

Known risks: more rows are ranked, so the hook is slower on a large store; PostgreSQL's `ts_rank_cd` does not weigh rare words as `bm25` does, so the order can differ.

Not covered: the subagent briefing (`agent_briefing_query.py`, `agent_briefing_sqlite.py`) still requires all of its keywords on both stores; it orders by heat, so the looser rule needs a ranking there first.

To go back: restore `plainto_tsquery` in the hook and `expand_fts_query` in `sqlite_store_search.py`.
