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

Both failures have one cause, read in `psycopg_pool` 3.3.4, the version `uv.lock` pins:

- `batch_pool` opens on first use, with one connection at least and two at most, and connects in a worker thread. The generator's first request came before that connection was ready, so `_getconn_unchecked` queued it and `_maybe_grow_pool` ordered a second connection. This happened in all 120 openings observed, idle or loaded.
- `_maybe_grow_pool` adds the second connection to `pool_size` at once; it joins `pool_available` only when it is ready. Read in between, the counters are 1 and 2: `assert 1 == 2`.
- While it is prepared, `register_vector` looks up types inside `conn.transaction()` (`psycopg/_typeinfo.py`, `TypeInfo._fetch`). Read in between, one connection is `idle in transaction`: `assert 1 == 0`. Each time, its process was not one the generator had used.

A connection given back is not part of the cause. `_putconn` hands it to a worker only when the pool has a `reset` callback, and Cortex sets none: it is available again before `connection()` exits.

## Decision

The test calls `store.batch_pool.wait()` before it starts the generator. The pool then holds a ready connection, the request never queues, and the pool does not grow. Both checks stay as they were, and are read once, at the yield.

Set aside: reading the counters until they agree. It leaves the transaction check as unstable as before, and it would accept a generator that gives its connection back after the yield.

## Consequences

Measured on 2027-01-01 on the source tree, with PostgreSQL 18.6, Python 3.12.13, and 4 cores under 8 busy loops. Four shards ran at once, each on its own database, one `pytest` process per run, both versions in turn:

| Test | Passed | `1 == 2` | `1 == 0` |
| --- | --- | --- | --- |
| before | 21 of 60 | 27 | 12 |
| after | 60 of 60 | 0 | 0 |

Fisher's exact test, two-sided: p < 0.0001.

The test still fails on a generator that holds something across the yield, 12 runs of 12 for each, under the same load:

| Generator changed to | Check that fails |
| --- | --- |
| yield inside `batch_pool.connection()` | counters, `0 == 1` |
| yield inside `batch_pool.connection()` and `conn.transaction()` | transaction, `1 == 0` |
| take the page's connection and never give it back | counters, `0 == 1` |
| keep the connection of the `max(id)` query for the whole pass | counters, `1 == 2` |
| read its pages in a transaction on a connection outside the pool | transaction, `1 == 0` |

The fourth one gives the same `1 == 2` as the false alarm did: until now a real defect of that kind could be taken for it.

If the pool gets a `reset` callback, a connection given back becomes available a moment later and the counters check must wait for it.

To go back: remove the call to `wait()`.
