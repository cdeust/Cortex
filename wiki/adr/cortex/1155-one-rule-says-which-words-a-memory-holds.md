---
created: 2027-01-01T19:00:00Z
kind: adr
number: 1155
status: proposed
tags: [recall, hooks, sqlite, postgresql, parity]
title: One rule says which words a memory holds
---
# ADR-1155: One rule says which words a memory holds

## Status

proposed. Amends ADR-1149 (how the closeness of a memory counts its words). Written at the owner's request (2027-01-01) from the notes that the review of pull request 1148 left for after its merge.

## Context

The prompt hook asks the store for the memories that hold a word of the prompt, then keeps those close enough to it (ADR-1149). Three faults were noted in that second step and around it.

1. **The closeness did not see what the search had seen.** It compared whole words of the text. SQLite's index also holds the parts of identifiers (`augment_content`) and ignores accents. So "what does the payment amount accept?" found the memory "normalizePaymentAmount rejects negative values", counted no word in common, and the hook said nothing.
2. **On SQLite the 50 candidates were chosen before the cold memories and the benchmark's own were dropped.** With 51 of those ranked first, the hook said nothing, whatever the project held. PostgreSQL drops them in the query.
3. **Three sentences were false**: ADR-1109 still said that SQLite cuts its lists before it filters (ADR-1151 changed that); the comment of the floor said "9 times less" where ADR-1149's table goes from 14 to 9; the 50 candidates cited ADR-1149, which does not mention them.

Each of the first two was reproduced on the code before (commit `1da45031`): the hook shows nothing in the three cases tried (identifier, 51 cold memories, 51 of the benchmark). It now shows the right memory in the three.

## Decision

1. `shared/lexical_query.py` `words_held` says which words of a prompt a text holds: whole words, without case or accents, and the parts of identifiers. It is what SQLite's word search finds in the same text, the owner's reference (ADR-1149), and a test compares the two. `core/prompt_relevance.py` uses it for both stores.
2. `infrastructure/sqlite_prompt_search.py` asks SQLite the two questions that `pg_prompt_search.py` asks PostgreSQL. Heat, benchmark, stale and project are conditions of the query, before its limit. The hook follows the same steps on both stores.
3. The parameter `directory_ancestors` of `search_fts` (ADR-1080) has no caller left and is removed from both stores.
4. The floor stays 0.5. The number of candidates stays 50: it is a choice, and the projects of the measure below are too small (48 memories in the middle) to tell it from another.
5. The three sentences are corrected.

## The version not kept

The first version asked each store which words it finds in each candidate, so that the second step could not differ from the first. On PostgreSQL this counts the other forms of a word ("router" for "routers"). The rule was written before the measure (`benchmarks/two_stores/PROTOCOL.md`); 150 questions of LongMemEval-S, intervals at 95 %:

| Hook | Right memory shown | Wrong project, something shown |
| --- | --- | --- |
| PostgreSQL, before | 98 | 45 |
| PostgreSQL, what the store finds | 107, +6 points [+2, +10] | 63, +12 points [+7, +17] |
| PostgreSQL, this decision | 98 | 45 |
| SQLite, before | 95 | 40 |
| SQLite, what the store finds | 95 | 40 |
| SQLite, this decision | 95 | 40 |

Two places of noise for one right memory, where the floor of ADR-1149 was set at about one for one, and two stores that answer less alike: the rule allowed it, the owner's reference does not. On the 50 questions kept apart, no floor from 0.4 to 0.6 made it better than the version before (at best 23 right minus wrong on PostgreSQL, against 26). Floors 0.5, 0.55 and 0.6 tied there over the two stores; the rule had not foreseen a tie, and the value in place was used.

So on PostgreSQL a memory that the search found by another form of a word can still be left out. That is the price of this choice, and it is the same on SQLite, which does not find it at all.

## Result

- This decision gives the same answer as before on the 200 questions, on both stores: these are conversations, which hold few identifiers. It shows no gain there and no loss. What it gains on code is shown by tests, not by a measure.
- The rows of "before" were asked again and are the same as those published for ADR-1149 (300 of 300).
- Time of the hook's search with 67,000 memories, 60 questions, 95th percentile, against the hook's limit of 5 s. The same memories are shown before and after in the four layouts. The rule reads each candidate for the parts of identifiers, about 2 ms for a text of 9,000 characters.

| Layout | PostgreSQL before | PostgreSQL now | SQLite before | SQLite now |
| --- | --- | --- | --- | --- |
| many projects | 0.24 s | 0.30 s | 1.41 s | 1.57 s |
| one project | 0.19 s | 0.35 s | 0.48 s | 0.59 s |

On Cortex installed as a plugin (`claude plugin install`, its own server and its own hook, 2027-01-01), on SQLite, the version before shows nothing for the identifier and for 51 cold memories followed by 51 of a benchmark; this one shows the right memory in both. On the plugin's own PostgreSQL the identifier stays silent before and after, for the reason given under Limits.

Tests: `tests_py/shared/test_lexical_query.py` (the rule against FTS5 itself), `tests_py/infrastructure/test_word_search_order.py`, `tests_py/infrastructure/test_sqlite_prompt_search.py`, `tests_py/hooks/test_auto_recall_prompt_words.py`.

Limits: accents of the Greek alphabet are ignored by `words_held` and not by SQLite. PostgreSQL's index does not hold the parts of identifiers, so a memory known only by them is not found there: `words_held` counts them once another word has found it. SQLite still leaves out stale memories that PostgreSQL shows with a mark.

To go back: compare the whole words of the text in `closest`, and call `search_fts` from the hook on SQLite.
