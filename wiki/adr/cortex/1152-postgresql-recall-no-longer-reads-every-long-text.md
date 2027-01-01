---
created: 2027-01-01T14:00:00Z
kind: adr
number: 1152
status: proposed
tags: [recall, postgresql, trigram, pg_trgm, effective-heat, toast, performance, architect-os]
title: PostgreSQL recall no longer reads every long text
---
# ADR-1152: PostgreSQL recall no longer reads every long text

## Status

proposed. Changes which memories the trigram signal of `recall_memories()` reads, and how `effective_heat()` (ADR-0537) receives a memory, not what it computes. Amends ADR-1106 and ADR-1109, whose order of ties and `WITH TIES` stay on the four other pools.

## Context

On PostgreSQL, a recall with no project given took 72 s in the middle and 76 s at most on 67,000 long memories (10,000 characters in the middle; ADR-1151). Architect OS asks without a project, so it could not use this store.

Two causes, found one after the other. Both read every text from disk.

**The trigram signal.** The index on the trigrams only says which texts hold 10 % of the trigrams of the question. Nearly every long text does. PostgreSQL then reads each of them in full to compute `similarity(memory, question)`. That value is at most the trigrams of the question divided by those of the memory, so for a short question and a long text it stays under the 0.1 asked for. On one question, this list took 73 s and returned no row.

**The heat of a memory.** With the first cause removed, the same questions still took 6.9 s. `effective_heat(m, now())` received the row. PostgreSQL hands a row to a PL/pgSQL function complete: its text, its vector and its word list are brought from disk for a computation that uses twelve short columns. On 67,000 memories, sorting by heat read 1.08 million blocks.

## Decision

1. The trigram signal scores the memories that the vector, full-text, heat or recency signal found. It no longer adds any. Its weight, its floor of 0.1 and the arguments of `recall_memories()` do not change, so sessions of both versions can use the same store. The version started last puts its own function in the store: a session of 4.24.0 opened after the update brings back the slow one, until the next start of the new version.

2. The computation of the heat moves, unchanged, to `effective_heat_of()`, which takes the twelve columns. `effective_heat(m, …)` keeps its name and its arguments and becomes one SQL expression that calls it. PostgreSQL puts that expression in the query and reads only these columns. Every caller gains without a change: `recall`, the prompt hook, the session start and the briefing of subagents.

3. The extension `pg_trgm` and the index `idx_memories_content_trgm` stay: the file hook searches a path in the texts with them (`infrastructure/file_memory_priming.py`).

## How it was judged

The rule was written before the measure (`benchmarks/trigram_signal/PROTOCOL.md`): a version is kept if neither the reciprocal rank nor the share of right memories in the first 10 can have lost more than 0.02 (lower bound of the 95 % interval), in the first stage and in the `recall` tool, on questions as written and misspelt, on short memories and on long ones. Removing the signal was judged first, then this version.

Difference with version 4.24.0, and its 95 % interval (paired bootstrap, 10,000 draws):

| Data | Measure | Questions | Without the signal: reciprocal rank | Without: in the first 10 | This version: reciprocal rank | This version: in the first 10 |
|---|---|---|---|---|---|---|
| LoCoMo, as written | first stage | 1,536 | +0.0036 [−0.0052, +0.0127] | +0.0280 [+0.0156, +0.0404] | +0.0005 [−0.0001, +0.0014] | 0.0000 [−0.0020, +0.0020] |
| LoCoMo, misspelt | first stage | 1,536 | −0.0065 [−0.0159, +0.0030] | +0.0169 [+0.0033, +0.0312] | +0.0001 [−0.0004, +0.0009] | 0.0000 [0, 0] |
| LoCoMo, as written | `recall` tool | 300 | **−0.0088 [−0.0300, +0.0118]** | **−0.0033 [−0.0300, +0.0233]** | −0.0004 [−0.0021, +0.0012] | −0.0033 [−0.0100, 0.0000] |
| LoCoMo, misspelt | `recall` tool | 300 | +0.0022 [−0.0150, +0.0191] | +0.0033 [−0.0167, +0.0233] | −0.0011 [−0.0027, 0.0000] | 0.0000 [0, 0] |
| LongMemEval-S, as written | `recall` tool | 150 | not run | not run | 0.0000 [0, 0] | 0.0000 [0, 0] |

The ranks of each question are in `benchmarks/results/trigram-signal/2027-01-01-questions.csv`, and `python -m benchmarks.trigram_signal.intervals` computes this table from them. For this version the `recall` tool was measured with the store frozen: `recall` writes on the memories it returns, so that without this the same version gave another rank for 3 questions of 34. The old and new lists are not always the same: on LoCoMo the first ten memories are identical for 88 % of the questions.

Removing the signal is refused by the rule: with the tool, on the questions as written, the loss in reciprocal rank could reach 0.030. Its first stage finds more right memories than today's, so the question stays open. It is not asked again here, because a rule that is asked until it says yes is no rule.

## Options not kept

- Remove the signal, as SQLite, which never had it. Refused by the rule, as said above.
- Skip the long texts. A length above which the signal says nothing would be one more number to justify.
- `word_similarity`, which compares the question with the closest part of the text. It reads the texts too.
- Ask for a project. Architect OS has none to give.
- Give `effective_heat()` a row without its long columns in each query: the same gain, to repeat in the twelve queries that call it and in every one to come.

## Result

Time of `recall_memories` alone with no project given, 67,000 memories, nothing else running: 3.5 s in the middle and 6.3 s at most on 20 questions, against 72 s and 76 s on 5 questions before. In one project: 0.06 s in the middle and 0.07 s at most, on 20 questions. What is left without a project is the ranking of the full-text list and the comparison of the few hundred memories found. With both causes corrected, this version is slower than removing the signal (2.0 s in the middle, 5 questions): that is the price of the rule.

`effective_heat()` gives the same value as before on each of the 67,000 memories, in 0.44 s for all of them against 1.37 s.

With the real plugins, on a store made by version 4.24.0: the new version opens it and replaces the function in place; a session of 4.24.0 left open keeps recalling; a session of 4.24.0 opened afterwards recalls too, with its own slow function; both versions running together recall. Behind the contract of Architect OS, its own schemas executed as they are, `remember` and `recall` pass on PostgreSQL as on SQLite, with no project given.

The session start gains too: the statement that ADR-1107 replaced, which sorted every row with its text on disk, no longer spills with this version. Its test therefore creates a heat function that takes the whole row, as it was then, to keep its premise, and now checks that only the three narrow columns are sorted.

What is lost: a memory that looks like the question, shares no word with it, and that neither its meaning, its heat nor its date brings up, is no longer found.

Limits: conversations in English, not code; one kind of typing error; no word cut in half and no identifier written in part, which is where trigrams are known to help. One machine of 4 cores. SQLite still has four signals and PostgreSQL five.

To go back: take the `ngram` pool and the threshold from version 4.24.0, and the body of `effective_heat()`.
