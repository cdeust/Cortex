---
created: 2027-01-01T15:01:17Z
kind: adr
number: 1154
status: accepted
tags: [tests, postgresql, flaky]
title: The decay boundary test fills the pool before it reads it
---
# ADR-1154: The decay boundary test fills the pool before it reads it

## Status

accepted

## Context

`test_decay_releases_transaction_and_pool_before_yield` proves that between two pages `iter_memories_for_decay` holds neither a transaction nor a pooled connection. On a loaded machine it failed on correct code, in either of its two checks.

Both failures come from a connection that a pool is still opening, read in the versions `uv.lock` pins, `psycopg_pool` 3.3.4 and `psycopg` 3.3.5:

- A pool opens on first use and connects in worker threads. A first request that finds no connection ready is queued by `_getconn_unchecked`, and `_maybe_grow_pool` orders one more connection. The batch pool, which the generator uses, then goes from 1 to 2; the interactive pool, which the inserts use, from 2 to 3.
- `_maybe_grow_pool` adds the new connection to `pool_size` at once; it joins `pool_available` only when it is ready. Read in between, the batch pool's counters are 1 and 2: `assert 1 == 2`.
- While a connection of either pool is prepared, `register_vector` looks up types inside `conn.transaction()` (`TypeInfo._fetch`, in `psycopg`). Read in between, it is `idle in transaction`: `assert 1 == 0`.

A connection given back is not part of the cause. `_putconn` hands it to a worker only when the pool has a `reset` callback, and Cortex sets none: it is available again before `connection()` exits.

## Decision

The test calls `wait()` on the interactive pool and on the batch pool before it uses either. Each then holds its minimum of ready connections, no request queues, and no pool grows. Both checks stay, the counters for both pools, and a third reads the store's main connection. Each is read once, at the yield.

Set aside: reading the counters until they agree. It leaves the transaction check as unstable as before, and it would accept a generator that gives its connection back after the yield.

Two sessions worked on this test at the same time. Pull request 1150 waited for the batch pool only, which left the connections of the interactive pool able to fail the transaction check, as its review noted. Pull request 1151 waited for both, and its version is the one kept.

## Consequences

Measured on 2027-01-01 on the source tree, with PostgreSQL 18.6, Python 3.12.13, and 4 cores under busy loops. In the first two rows, four shards ran at once, each on its own database, one `pytest` process per run. In the third, a script opened a store, did what the test does, and read both checks; four copies ran at once. In the last, every connection of a pool after its first was held 0.5 s in a transaction while it was prepared, so the result does not depend on chance.

| Runs that pass | Before | Batch pool only | Both pools |
| --- | --- | --- | --- |
| 8 busy loops | 21 of 60 | 60 of 60 | 60 of 60 |
| 24 busy loops | not run | not run | 60 of 60 |
| 24 busy loops, by script | not run | 198 of 200 | 200 of 200 |
| slowed connections | 0 of 10 | 0 of 10 | 10 of 10 |

Of the 39 failures before, 27 were `1 == 2` and 12 were `1 == 0`. Two scripts also counted how often the pools grew. The batch pool grew in 120 openings of 120 without `wait()` and in none of 120 with it, half of each idle and half under 8 loops. The interactive pool grew in 400 of 400 when the batch pool alone was waited for, and in none of 400 when both were, half of each under 8 loops and half under 24.

The test still fails on a generator that holds something across the yield, 12 runs of 12 for each, under 8 loops:

| Generator changed to | Check that fails |
| --- | --- |
| yield inside `batch_pool.connection()` | counters, `0 == 1` |
| yield inside `batch_pool.connection()` and `conn.transaction()` | transaction, `1 == 0` |
| take the page's connection and never give it back | counters, `0 == 1` |
| keep the connection of the `max(id)` query for the whole pass | counters, `1 == 2` |
| read its pages in a transaction on a connection outside the pool | transaction, `1 == 0` |

The fourth one gives the same `1 == 2` as the false alarm did: until now a real defect of that kind could be taken for it.

Pull request 1151 measured the same on its side: under 8 loops, 34 failures of 60 before and none of 60 after; with a random delay of up to 0.5 s on each connection, 39 of 40 before, 39 of 40 with the batch pool alone, none of 40 with both.

These two checks left out two connections that the generator could hold: one of the interactive pool, whose counters were not read, and the store's main connection, `store._conn`, which runs the transaction query and is left out of it. The test now reads the counters of both pools and the transaction status of `store._conn`. Same day and environment, idle:

| Generator changed to | Two checks | Now | Check that fails |
| --- | --- | --- | --- |
| yield inside `interactive_pool.connection()` | accepted, 30 of 30 | refused, 30 of 30 | counters, `1 == 2` |
| yield inside `store._conn.transaction()` | accepted, 30 of 30 | refused, 30 of 30 | status, `INTRANS == IDLE` |

Two limits. `wait()` needs a minimum of one connection: with `CORTEX_MEMORY_POOL_BATCH_MIN=0` or `CORTEX_MEMORY_POOL_INTERACTIVE_MIN=0` it returns at once, and the pool grows as before. If a pool gets a `reset` callback, a connection given back becomes available a moment later, and the counters check must wait for it.

To go back: remove the calls to `wait()`.
