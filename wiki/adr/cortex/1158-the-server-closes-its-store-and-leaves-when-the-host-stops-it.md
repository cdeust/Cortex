---
created: 2027-01-01T20:20:00Z
kind: adr
number: 1158
status: proposed
tags: [server, lifecycle, postgresql, signals]
title: The server closes its store and leaves when the host stops it
---
# ADR-1158: The server closes its store and leaves when the host stops it

## Status

proposed. Does for the server what ADR-1150 did for the hooks.

## Context

A host stops an MCP server in one of two ways. Both were measured on 2027-01-01.

- **It closes the input**, or dies. The server then ended with its PostgreSQL pools open. Python collects a pool while it exits, and `psycopg_pool` waits there up to 5 s for each of its threads (`ConnectionPool.__del__`). Installed as a plugin, the server took 20.3 s to leave after one `recall`, and 0.3 s when no tool had been called.
- **It sends signals.** Claude Code 2.1.358 sends SIGINT, SIGTERM 0.1 s later, and kills the process 0.4 s after that, with the input still open (recorded with a server that only logs its signals). `_shutdown` raised `SystemExit`, then Python waited for the thread that reads the input. Nothing can stop that thread. After one signal the server never left (still there after 40 s on source, after 8 s as a plugin). After the two, it depends on Python: under 3.12 the host killed it every time; under 3.13, which the plugin runs here, the second signal broke the wait with a traceback and the process left after 0.4 to 0.5 s, just before the kill.

## Decision

1. `main` closes every shared store when the loop ends, whatever ended it.
2. While the server serves, a stop signal no longer raises an exception: it wakes the loop (`server/stop_signals.py`). The server waits for the tool calls that run in a thread, closes its clients and its store, and the process leaves from there with `os._exit(0)`. It does not end the loop first, because to end it is to wait for the thread that reads the input.
3. A second signal changes nothing, so it does not cut the closing that the first began. An error of the server goes on as before.

## Options not kept

- `close(timeout=0)` in `PgMemoryStore.close`: the wait is not in `close`, which takes less than 10 ms, but in its absence.
- Closing the input from the signal handler: a thread that is already blocked in `read` stays blocked.

## Result

Cortex installed as a plugin (`claude plugin install`, its own server and its own PostgreSQL, Python 3.13), one `recall` or more before the stop:

| | SQLite before | SQLite now | PostgreSQL before | PostgreSQL now |
| --- | --- | --- | --- | --- |
| input closed | 0.3 s | 0.3 s | **20.3 s** | **0.3 s** |
| SIGINT then SIGTERM | 0.4 s | 0.1 s | 0.4 s | 0.1 s |

**What does not change.** A write under way at the signal is kept if it ends within the 0.5 s of Claude Code. Python waits for it, before as now. Stops as Claude Code makes them, during a write, on PostgreSQL: under Python 3.12, 19 writes of 20 kept before and 19 of 20 now; under 3.13, 21 of 24 before and 24 of 24 now (Fisher, two-sided: p = 0.23). This change is not shown to make a memory safer; it frees the process and its connections.

### A newer `anyio` (2027-01-02)

- **Modification.** Point 2 above. The first version let the signal raise `SystemExit`, waited for `anyio.run` to return, then left.
- **Reason.** It was written and tested with `anyio` 4.16.0. The main branch took 4.17.0 the next morning (#1155), and the pipeline of this change, which tests the two together, failed on `test_main_stop.py`. Since 4.17.0 a cancelled task waits for its thread (`run_sync_in_worker_thread`: "Native task cancellation bypasses the shielded cancel scope"), so `anyio.run` no longer returns while the input is open. Reproduced from source, Python 3.12: 16 stops of 16 never ended.
- **Result.** From source, SQLite, SIGINT then SIGTERM 0.1 s later: 16 servers of 16 had left when the second signal was due, with 4.17.0 and with 4.16.0. Stopped 8 to 57 ms after a `remember` was sent, without a kill: 12 writes of 12 kept, the file intact, the process gone after 0.1 to 1.1 s. Installed again as a plugin with this version and 4.17.0, it gives the times of the table: 0.3 s and 0.1 s on both stores. The writes of Claude Code's kill, above, were not played again.

## Limits

- After the store is closed, Python still unloads its libraries when the input is closed: 1 to 4 s here, by the load of the machine.
- Not tried on Windows or macOS.
- `os._exit` skips the functions registered with `atexit`. The server has one, which removes its mark of use in the plugin data; `launcher_gc.in_use` already removes the mark of a process that is gone. A kill skipped it too.

Tests: `tests_py/test_main_stop.py` stops a real server both ways; `tests_py/server/test_stop_signals.py`; `tests_py/test_main.py`.

To go back: revert the commit; no stored data changes shape.
