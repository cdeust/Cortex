---
created: 2027-01-01T00:40:00Z
kind: adr
number: 1150
status: accepted
tags: [hooks, postgresql, issue-398]
title: The file priming hook closes its store before it exits
---
# ADR-1150: The file priming hook closes its store before it exits

## Status

accepted

## Context

`hooks/preemptive_context.py` runs after each Read, Edit and Write, with a limit of 5 s. In 30 runs of a coding agent with the plugin 4.24.0 installed ([one row per run](https://github.com/cdeust/Cortex/blob/6dfdaeef/benchmarks/results/history/2026-12-31-installed-cortex.csv), `replay` = 0), Claude Code cancelled it 71 times, each time at 5.01 s and after the hook had printed that its work was done.

The hook opens the shared store and never closes it. The pool of connections is then collected while Python shuts down, and waits up to 5 s for each of its threads. The message is in the hook's output: "couldn't stop thread 'pool-1-worker-2' within 5.0 seconds". ADR-0479 and issue #398 closed the same hole in eight other hooks with `close_shared_store_on_exit`; this one was missed.

Measured on 2027-01-01 on the official release v4.24.0, installed with its managed PostgreSQL, one Read per run, both versions in turn:

| Version | Runs | 5 s or more | Longest |
| --- | --- | --- | --- |
| 4.24.0 as released | 9 | 4 (20.5 to 20.9 s) | 20.9 s |
| 4.24.0 with this change | 49 | 0 | 1.1 s |

Fisher's exact test, two-sided: p = 0.0003.

## Decision

The entry point of the hook runs inside `close_shared_store_on_exit`, as the other hooks do.

## Consequences

The agent no longer waits for a hook that has finished. No memory was lost by the defect: the boost was written before the wait. Whether it changed what the agents solved is not known, and nothing here says so.

`auto_recall` and `agent_briefing` open the database another way; 20 and 8 runs of each showed no such wait.

To go back: call `main()` directly again.
