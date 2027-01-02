---
created: 2026-12-31T18:00:00Z
kind: adr
number: 1148
status: accepted
tags: [history, provenance, retrieval, benchmark]
title: The history of a repository becomes sourced facts, checked before use
---
# ADR-1148: The history of a repository becomes sourced facts, checked before use

## Status

accepted. New module. It changes one rule outside itself: the redaction gate (ADR-1110) writes `password: [REDACTED]` where it wrote `password=[REDACTED]`, so that only the value is masked; what it finds is the same. ADR-0231 (provenance grading) stands: this adds a check of the content behind a reference.

## Context

The owner asked that every commit, pull request, issue, incident and document of a company become a decision, a pitfall or a reason, with its source and a check run again before use, so that coding agents succeed more often than without memory. `seed_project` and `backfill_memories` read the present state of a tree and past sessions, not the history. `provenance` (ADR-0231) verifies that a reference exists, not that it says what the memory says.

Three papers fixed the design before any code. None compares a memory with plain `git log`.

- arXiv 2609.23570: injected records help when they are few and short; more of them does not.
- arXiv 2610.27524: agents follow a memory that does not apply; silence is the safe default.
- arXiv 2610.29823 and 2611.17316: what saves effort is where to look and what to run; reported gains are of the order of a few points, so a comparison needs paired tasks and an interval.

## Decision

1. **A fact is one of three kinds** (`decision`, `pitfall`, `reason`) and carries the exact words it rests on (`quote`) and, when the author wrote one, the exact words of its reason (`why`). Words that are not in the source refuse the fact, whoever wrote it. A reason nobody wrote is "reason unknown". What the cleaning takes out of a sentence leaves a sign: `[…]` for an e-mail address or a hidden comment, `[REDACTED]` for the value of a credential; every other character stays.
2. **Two readers.** Rules (no model) read every event. An agent, `scripts/history_distill.py`, reads better and is optional: it runs on the user's own `claude` command, before any recall, and its facts pass the same refusal. An event an agent read speaks through that agent only.
3. **The check runs at each recall**, on the working tree: the source opens, a source commit is still reachable from HEAD, a document still says it in the working tree, the quoted words are in it, no later commit reverted it, a file it is about exists, a line it wrote is still there. `holds` and `source_only` are shown. `changed` (the line it wrote was rewritten) is shown with the words "may be outdated", because such a fact is still true four times in five (measured below). `dropped` (the document no longer says it), `gone`, `superseded` and `broken` are withheld and counted. A fact whose own commit removed the files it is about is not `gone`: it `holds` while they are absent, and comes with the warning once one of them is back.
4. **Recall is deterministic and local**: TF-IDF closeness and file names, no model, no network. Under a closeness of 0.15, or with one shared word only, the answer is silence. A source gives one fact per answer. For a file that is opened the bound is 0.08, and words are weighed among all the facts of the ledger.
5. **Facts live in their own files**, `methodology/history/<project>/`, not in the memory store: consolidation rewrites the text of a memory, and an ordinary recall would show a fact unchecked. A file whose content does not match the digest in its name is refused by name. Deleting the folder removes these facts and nothing else: the memories of Cortex and their database (SQLite or PostgreSQL) are not touched, and a ticket export, a facts file or the hook's state (`hook-cooldowns/history_context.json`) stay where they are (`PRIVACY.md`). A team shares the two files a ledger is built from, the agent's facts and the ticket export: `ingest_history` rebuilds the ledger from them on each workstation, without a model.
6. **Two ways to an agent**: the tool `recall_history`, and the hook `history_context`, which adds the facts that apply to a prompt and those about a file the agent opens.
7. **Nothing later than a given date is read** when `before` is set: commits, documents at that commit, tickets neither created nor updated later. This is what makes the measure below possible.
8. **The measure** (`benchmarks/history/PROTOCOL.md`): the last six months of a repository are hidden; the memory is judged on the bugs and decisions it announced, on its false announcements, and on the coding tasks an agent solves with and without it. Cortex serves for tuning; the result comes from repositories frozen before the first run.

Bounds chosen, not measured: 100 records per ledger file, 3 facts per prompt, 5 candidates checked per fact asked, 8 files and 3 anchors per fact, 4 companions per file, 20 sessions kept in the hook's state. One fact per opened file is measured below. For the comparison of agents: 80 % power, 4 runs at once (the plan's owner also uses it), 60 turns and 0.5 USD at most per run, 1 800 s before a run counts as hung, 900 s for the broad judgement and 540 s for the tests of the task; the linter comes from the CI pin of the parent tree when its lock file has none. A patch is solved *broadly* when the tests of the fix pass, no test of the parent tree that touches the same files breaks, and no gate the real commit passes is broken.

## Measures

Machine: 4 cores, 15 GB, Linux container, 2026-12-31. Repository: this one, cut at 2026-06-30 (742 non-merge commits, 51 pull requests, 17 issues, 20 documents).

- Rules read the cut history in 6.4 s and the full one (3 849 events, 5 053 facts) in 90 s, with other processes at work.
- An agent (two model sizes) read the 830 events for 6.15 and 0.70 USD: 577 facts with 3 refused, 732 facts with 20 refused.
- Threshold (`benchmarks/history/calibrate_closeness.py`; 337 facts older than 2026-05-15, 193 later commits): at 0.15, half of the commits get an answer and the first fact is about a file the commit changed 26 % of the time, against 2.5 % for a fact drawn at random.

| closeness | answered | first fact on a changed file |
|---|---|---|
| 0.00 | 1.00 | 0.20 |
| 0.10 | 0.96 | 0.21 |
| 0.15 | 0.52 | 0.26 |
| 0.20 | 0.24 | 0.28 |
| 0.25 | 0.10 | 0.25 |

- Reasons of a removal (2026-12-31). Before the last sentence of point 3, the check withheld the reason of every file a commit had removed, because the file is gone. Seen on a case another session reported: only commit `ebd1f6c` of `cdeust/session-optimizer` says why `scripts/gate.sh` was removed. The rules had read the fact and the check hid it; it is now the first answer to the question asked in English and in French. On the 577 facts of this repository, 3 of the 129 `gone` ones were hidden wrongly and are now shown, and 2 others now carry the warning. A removal told by a ticket alone is still `gone`. `git log -- scripts/gate.sh` finds the same commit.
- The check, run again on the tree of 2026-12-31: of the 577 facts read at 2026-06-30, 258 still pass, 190 are about lines rewritten since and 129 about files that are gone. Without the check an agent would be given all of them.

The six months after the cut, hidden from the reader (`benchmarks/history/announce_files.py` and `run_announce.py`):

- Files: the 20 code files repaired most before the cut were all repaired again. They are touched by 41 % of the 209 hidden repairs, against 12 % for 20 files at random. The 20 most changed files do nearly as well (39 %): the list is worth its reasons and sources, not its accuracy.
- Mechanism, by a model that judges blind and must quote both texts: 7 of 60 hidden repairs and 2 of 25 hidden decisions were announced; with the facts of another event, 1 of 144. Of 380 facts shown, 14 state the mechanism, 212 are about the same area and 154 about something else. Exact announcement is rare, and most facts shown are not announcements.

What an agent is shown, measured on the past only (`benchmarks/history/replay.py`, `run_shown.py`, `still_true.py`; 2026-12-31):

- 57 facts whose line was rewritten were read again against the present code: 37 hold, 9 do not, 11 cannot be told. That is 80 % true [67, 89] of the 46 that can be told, so they are shown with a warning.
- 146 repairs older than the cut were replayed, each with only what came before it. When the file is opened, the first rule showed the cause of none. The new one shows it for 5 of 79 where it was chosen, then for 2 of 67 [0.8, 10.2 %] on the rest, in 36 facts. Two against none is within chance.
- Only 16 of the 146 repairs have an earlier fact that states their cause. No ranking can go above that.

The coding tasks, first results on this repository, before Cortex was installed (`benchmarks/history/agents/`; runs in `benchmarks/results/history/`). A small model, 15 tasks from after the cut stated as a short ticket, 2 runs per arm, the endpoint fixed before the first run. Cortex was not installed for these runs: no plugin, no memory database, no `recall`. The arm "this memory" is the hook of this decision alone, run from the source tree. It says nothing about Cortex as its users run it:

| arm | tests of the fix pass | solved broadly | runs shown a fact |
|---|---|---|---|
| no memory | 11 of 30 | 3 of 30 | 0 |
| `git log` and tickets | 12 of 30 | 8 of 30 | 0 |
| this memory | 11 of 30 | 7 of 30 | 12 |
| facts of another subject | 10 of 30 | 5 of 30 | 12 |

- **This memory against `git log`: -0.033 [-0.167, +0.100]. No gain is shown.** With 15 tasks only a difference near 0.21 would have been seen, so an effect is not excluded either.
- Against no memory: 0.000 [-0.133, +0.133] on the tests, +0.133 [-0.033, +0.333] broadly. Most of the broad difference is the linter: without it, 8 against 7.
- No fact shown changed the code in any of the 55 runs of this arm (30 short, 25 with the longer first statement). One reader found 1 fact of 13 to the point, 4 near it, 8 beside it.
- Of the 44 patches that pass the tests of the fix, 21 are not solved broadly: 20 break a gate of the repository (size bounds, format, linter), 8 of those also break an older test, and 1 breaks only an older test. The memory held no fact on the size bounds and two on the linter.
- The installed Cortex was not one of these arms. It was compared afterwards, below.

The installed Cortex (2027-01-01; PROTOCOL.md, points 19 and 20; runs in `benchmarks/results/history/2026-12-31-installed-cortex.csv`). The release 4.24.0, installed as a plugin, managed PostgreSQL, embedding model and reranker loaded, store filled by `seed_project` with the tree at the cut (28 memories). Same 15 tasks, same small model, 2 runs each:

| arm | tests of the fix pass | solved broadly |
|---|---|---|
| no memory | 11 of 30 | 3 of 30 |
| `git log` and tickets | 12 of 30 | 8 of 30 |
| the same, plus the installed Cortex | 10 of 30 | 8 of 30 |

- **Installed Cortex against `git log`, the primary comparison: 0.000 [-0.133, +0.133]. A null result.** Only a difference near 0.19 would have been seen. On the tests alone: -0.067 [-0.167, 0.000].
- Against no memory: +0.167 [0.000, +0.367] broadly, but this arm also has `git log`, and `git log` alone gives the same +0.167. Without the linter: +0.033 [-0.067, +0.133].
- Two runs of the first repeat ended in a technical failure and count as not solved; other work of this session was running beside them. That repeat was played again with nothing else running: 7 of 30 broadly, -0.033 [-0.133, +0.067] against `git log`. Null as well; the disturbance hid no gain.
- Why: the memory was silent. In the 45 runs the agent called no tool of Cortex. In the 30 of the comparison, after the start of the session Cortex showed something once. ADR-1149 has the cause for the prompt hook: it asks for every word of the prompt.
- To see a gain of 4 points 8 times in 10 takes about 300 tasks with 4 runs per arm, from the interval arXiv 2609.23570 reports for 111 tasks and 4 runs. More runs of this version are not worth their cost: a memory that does not speak cannot help.
- Not tested: a store filled by every tool (`codebase_analyze`, `ingest_codebase`, imported conversations). None of them reads the history of git. arXiv 2609.23570 measured memories that were filled, and 11 pairs of 12 did not beat no memory.

**Result for the decision:** the hook stays undeclared, and no gain in coding tasks may be claimed for this memory. The final comparison on the frozen repositories is not started on this version: it would spend the runs to confirm an absence.

These numbers come from the repository used for tuning. They are not the result the protocol asks for.

### Many repositories (2027-01-02)

Question: does the list of files the memory says break most announce the repairs of the next six months, outside the repository used for tuning? The rule was written before any of these repositories was measured: cut at 2026-06-30, primary comparison against the 20 most changed files, paired by repository. The repositories are the 124 of `screened.json` that failed the screen and have 1,000 commits or more at the cut; the 8 that passed it stay unread. No model, no judge (`benchmarks/history/many.py`, rows in `benchmarks/results/history/2027-01-02-many-repositories.csv`), computed in 2 min 13 s on a computer with 8 cores, clones present.

| files listed | memory | most changed | at random | memory minus most changed | memory minus random |
|---|---|---|---|---|---|
| 10 | 0.440 | 0.431 | 0.167 | +0.009 [-0.016, +0.035] | +0.273 [+0.227, +0.321] |
| **20** | 0.547 | 0.570 | 0.275 | **-0.023 [-0.049, +0.001]** | +0.272 [+0.223, +0.320] |
| 50 | 0.680 | 0.765 | 0.499 | -0.085 [-0.128, -0.047] | +0.180 [+0.119, +0.241] |

Share of the hidden repairs that touch a listed file, mean over the 96 repositories that have one (2,477 repairs); the 95 % interval draws the repositories again.

- **Against the most changed files, the primary comparison: -0.023 [-0.049, +0.001]; better in 24 repositories, worse in 25, equal in 47. No gain is shown**, and with 50 files the list does worse: a repository often has fewer than 50 repaired files, so that list is shorter. Counting the commits that touch a file announces as much as reading why it was repaired.
- Against files at random, 20 files: +0.272 [+0.223, +0.320]. The list does say where the next repairs fall.
- So the memory may be presented for what it says of a file (what broke, why, with its source), not as a better forecast of where the next fault is.
- On the tree of today, of the 108,398 facts read at the cut: 36,079 hold, 31,548 rest on their source only, 1,595 are about a rewritten line, and 39,176 (36 %) are withheld: their file is gone, or they were reverted or dropped.

### Citations (2027-01-02)

The goal is that every citation is valid. The reader and the checker clean a source with the same code, so a fault of that code was invisible to both. `benchmarks/history/citations.py` shares none of it: it reads the source with git alone and looks for the words.

- Modification. Before: 21 citations of 103,416 (120 repositories) were not the words of the source. Three causes: an e-mail address or a hidden comment removed from the middle of a sentence with no sign, a package version (`xsdk@xsdk-0.2.0`) taken for an address, and the redaction gate rewriting `password: …` as `password=[REDACTED]`. The sign, the rule for a version, and a gate that masks the value only correct them.
- Reason. A reader who opens the source must find the words, or see that some are missing.
- Result. **0 wrong of 108,398 citations, 124 repositories; 25 carry a sign.** Tickets are not in this count: git has none.
- The same day, a ledger file cut at the end of a line was found to be read as a shorter ledger, without a word. Point 5 has the correction.

The hook (`mcp_server/hooks/history_context.py`), seven runs each on this repository, 577 facts, four other processes at work: 0.09 s in the median without a ledger, 0.34 s for a prompt, 0.15 s for an opened file that has nothing to say; 0.37 s at most. It is written but not declared in the plugin: it would run on every prompt and every opened file of every user, and no measure says yet that it helps an agent. The comparison of agents decides.

## Consequences

Positive: an agent is told what broke before, in the author's words, and an outdated fact is withheld instead of repeated.

Negative: the check opens git at each recall. A reason that only exists in a conversation stays unknown. Tickets must be exported first (`scripts/export_history_tickets.py`), and a ticket edited since is seen only after a new export. The check proves that the source says the words, not that the claim follows from them: only a reader can judge that. A decision record marked "superseded" is not detected, only a reverted commit is. To go back, remove the two tools, the hook and `methodology/history/`.
