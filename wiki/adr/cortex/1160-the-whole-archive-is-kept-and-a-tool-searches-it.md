---
created: 2027-01-02T02:30:00Z
kind: adr
number: 1160
status: accepted
tags: [history, retrieval, provenance, benchmark]
title: The whole archive is kept, and a tool searches it
---
# ADR-1160: The whole archive is kept, and a tool searches it

## Status

accepted. Adds to ADR-1148, whose facts, check and silence stand. The tool `recall_history` still gives the few facts that apply to a task, or nothing; this decision is about a question somebody asks.

## Context

The owner set the bound on 2027-01-02: one year of archive, and every decision of it found again. The ledger of ADR-1148 cannot reach it. It keeps the sentences its rules recognise, so a decision told in other words is read and then dropped; and its recall is silent when it is not sure, which is right for an unasked reminder and wrong for a question.

`docs/ROADMAP.md` forbids a language model in the retrieval loop. An agent may still call a deterministic tool several times, which is how it reads code.

## Decision

1. **Nothing is chosen at reading time.** `ingest_history` keeps the whole text of every event of the archive, cleaned and redacted as before: each commit, merges included, each issue and pull request of the export with its discussion, each `.md`, `.rst` and `.adoc` document as it stands, dated by its last change. They go to `archive-<digest>.txt` beside the facts, as plain text: the redaction gate took the JSON form of some texts for a credential.
2. **`search_history` answers a question** with up to 15 events and, apart from them, 5 documents, closest first, and the next page on request. Without a query it lists every title of a period or of a path, in order. `source` opens one event whole, with the five events closest to it in meaning beside it: the same matter decided earlier, or later, is most often one of them. So no event is out of reach: an agent that does not find by words can read the table of contents.
3. **Words and meaning are asked, and taken in turn.** Words: SQLite FTS5 in memory, Porter stems, `bm25`. Meaning: the local embedding model Cortex already ships, on passages of 90 words with their title. Neither list is weighed against the other, so an event at rank *r* in either is at rank 2*r* at worst. Without the model the answer comes from the words alone and says so (`meaning`).
4. **The check of ADR-1148 runs on each event shown.** A quote that is not in its source is withheld and counted; a reverted commit and a document that no longer says it are shown with that status.
5. **Vectors stay beside the archive** (`archive-vectors.sqlite`, owner-only), under the digest of the model and the text: a second reading encodes what is new, and drops what is gone.
6. **The exam** is `benchmarks/history/year/PROTOCOL.md`, written before its eight repositories were read.

Bounds chosen, not measured: 90 words per passage, 60 passages by meaning, 15 events, 5 documents and 100 titles per page, 5 neighbours, 40 words per extract, 2 archives kept in memory, 256 texts per write.

## Measures

### One question, one call

346 decisions of five repositories, each asked in two forms (2027-01-02, script of the session, MiniLM-L6-v2, commits only). Share of the questions whose event is among the first *k*:

| form of the question | order | 5 | 15 | 60 |
|---|---|---|---|---|
| the author's words | words | 0.749 | 0.848 | 0.929 |
|  | meaning | 0.787 | 0.878 | 0.941 |
|  | fused (reciprocal rank) | 0.816 | 0.893 | 0.965 |
|  | **in turn** | 0.791 | **0.902** | 0.969 |
| other words | words | 0.338 | 0.462 | 0.672 |
|  | meaning | 0.558 | 0.710 | 0.874 |
|  | fused (reciprocal rank) | 0.486 | 0.634 | 0.837 |
|  | **in turn** | 0.525 | **0.687** | 0.857 |

- Modification: the meaning is asked beside the words.
- Reason: a question that avoids the author's words missed its event; "the checker" stood for `pytest`.
- Result: without the author's words, 69 % in the first fifteen instead of 46 %; with them, 90 % instead of 85 %.

The meaning alone is a little better without the author's words and worse with them; the turn is the best of the four with them and close to it without. Its worst case can also be stated. The small cross-encoder Cortex ships was tried on the first forty events: 30 questions were not finished in 100 s, on one core with other processes at work, so it was left out unmeasured.

### The exam

Trial, 2027-01-02, one year of five repositories, the plugin of this decision installed as a user installs it (own home, SQLite, embedding model), an agent with `search_history` and nothing else:

| repository | asked | the very event | same decision, by the judge | found |
|---|---|---|---|---|
| tmt | 25 | 25 | | 25 |
| charmcraft | 25 | 25 | | 25 |
| packit | 18 | 18 | | 18 |
| zarr-python | 25 | 25 | | 25 |
| datalad (also used for tuning) | 25 | 23 | 2 | 25 |
| **together** | **118** | **116** | **2** | **118** |

The same exam with the words alone, on other questions of the same year: 92 of 95 (tmt 25 of 25, charmcraft 25 of 25, packit 25 of 25, datalad 17 of 20). The three missed were all on datalad, two of them in words far from the author's. The commands of the five agents were read: none opened anything but the tool, its questions and a folder of its own.

First sitting, 2027-01-02, the eight repositories of the protocol, 25 decisions each. Readers listed 732 decisions, the reviewer struck out 39:

| repository | events read by the plugin | asked | the very event | same decision, by the judge | found |
|---|---|---|---|---|---|
| git-repo | 302 | 25 | 25 | | 25 |
| operator | 572 | 25 | 25 | | 25 |
| insights-core | 645 | 25 | 25 | | 25 |
| openstacksdk | 1,285 | 25 | 24 | 1 | 25 |
| neutron-lib | 366 | 25 | 25 | | 25 |
| ironic-python-agent | 180 | 25 | 24 | | 24 |
| exabgp | 1,152 | 25 | 25 | | 25 |
| improver | 189 | 25 | 25 | | 25 |
| **together** | | **200** | **198** | **1** | **199** |

The one missed: how the agent frees a disk held by old logical volumes. In November a commit chose `dmsetup remove_all`; in December another replaced it. The agent opened the second, answered with it, and did not see that there had been a first.

- Modification: an event that is opened shows the five closest to it in meaning, and the description of the tool says to read them.
- Reason: of nine decisions agents had missed so far, three stood first or second beside an event they had named, this one first.
- Result: the second sitting, on eight other repositories.

SECOND

## Consequences

Positive: an agent finds why something was decided, with the words and the source, without a model in the loop and without a network.

Negative: the archive is a second copy of the texts of the repository, in the user's own folder; `PRIVACY.md` names the files. The first reading takes time: most of it is the encoding, COST. To go back, remove the tool `search_history` and the files `archive*` of `methodology/history/<project>/`; the facts of ADR-1148 do not depend on them.
