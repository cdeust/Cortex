# The two stores on the same questions: protocol

Written on 31 December 2026 before any result; the additions carry their date. The results
are in ADR-1149. The rows they come from are in `benchmarks/results/two-stores/`.

## Questions

1. Does one rule for both stores, "one content word is enough", then a silence floor, make
   the prompt hook show the right memory more often?
2. Should SQLite become the plugin's default store? ADR-1114 and issue #742 say no:
   PostgreSQL that the plugin manages, and SQLite only where it cannot run.

## Data

LongMemEval-S, the file pinned in `benchmarks/lib/dataset_pins.py`. 200 questions drawn with
seed 1148: 150 for the result, 50 kept apart for every choice. The history of each question
is a project of its own, one memory a session, all in one store. Both stores get the same
vectors, computed once with the product's model.

## Measures

| Measure | What is compared | Main number |
| --- | --- | --- |
| A. The `recall` tool, reranker loaded | PostgreSQL, SQLite, SQLite with the rule | reciprocal rank in the first 10, SQLite with the rule − PostgreSQL |
| B. The prompt hook | each store, before and after | right memory among the 3 shown, after − before, on PostgreSQL |
| C. Noise: the question of another project | as B | share of prompts where anything is shown |
| D. Time of the hook at 67,000 memories | as B | 95th percentile against the hook's 5 s |
| E. Four sessions that write at the same time | both stores | memories lost, 0 expected |

Intervals at 95 %: questions resampled 10,000 times with seed 1148, paired differences.
A keeps the age of the memories, as the repository's own bench does. B and C set them all to
the same heat, so that only the word search is measured. "Before" is main at `7ad6f4a1`.

## Rules of decision

- The rule is proposed only if the lower bound of B is above 0 and D holds. C is reported in
  every case.
- SQLite is recommended as the default only if the lower bound of A is above −0.05, D holds
  and E loses nothing. −0.05 is a choice, not a published value.
- Added 2027-01-01, before the 150 questions were asked of the floor: B judges the version
  with the floor. Its value was chosen on the 50 questions kept apart.
- Added 2027-01-01, after A on 7,137 memories and before A on 67,000: D is about the hook
  alone, and issue #742 names a cut of the vector list on SQLite that comes before the
  project filter. So A is asked again with the store filled up to 67,000 memories by copies
  put in other projects, their vectors blurred with the same seeded noise. The lower bound
  must be above −0.05 there too. Time is reported; the tool has no 5 s limit.
- Added 2027-01-01, after A on 67,000 memories failed (−0.127) and before its correction was
  written: SQLite filters the project before it cuts its two lists, as PostgreSQL does
  (ADR-1151). The correction has no number to choose. The same rule judges it, at both
  sizes, on the same 150 questions. This is a second look at them, and it is reported as
  one: the first answer stays in the table.
- Added 2027-01-01, before any measure of it: the closeness of a memory counts the words
  that the store itself finds in it (ADR-1155), no longer the whole words of its text. The
  floor stays 0.5 if, on the 50 questions kept apart, right memories shown minus prompts of
  another project where something is shown is not lower than with the version before, on
  each store; otherwise the floor of 0.4, 0.45, 0.5, 0.55, 0.6 with the best sum of that
  difference over the two stores is taken. Then B and C are asked again of the 150 questions,
  a further look at them. The version is proposed only if the lower bound of B, after minus
  before, is above -0.05 on each store, and D holds. C is reported in every case.
- Added 2027-01-01, after that measure and before the next: on PostgreSQL, whose search
  matches stems, the version above shows 9 more right memories of 150 and 18 more where
  nothing should be shown; on SQLite nothing changes. On the 50 questions kept apart the
  difference was already lower than before (22 against 26 on PostgreSQL), at every floor of
  the list. So another version is written: both stores count what SQLite finds, whole words
  and parts of identifiers, by one function. The floor stays 0.5. It is judged by the same
  rule on the same questions, and the version above stays in the table.

## Limits known before the results

Conversations, not code. One machine of 4 cores. Shared vectors, so a difference between the
stores in how a vector is computed is not seen. Whole sessions, not chunks: these numbers do
not compare with those of the README.

## To play it again

```bash
python -m benchmarks.two_stores.bench embed --data longmemeval_s.json --work WORK
python -m benchmarks.two_stores.bench load --data longmemeval_s.json --work WORK --store sqlite
python -m benchmarks.two_stores.bench recall --data longmemeval_s.json --work WORK --store sqlite --out rows.csv
python -m benchmarks.two_stores.intervals benchmarks/results/two-stores/2027-01-01-questions.csv
```

For the hook, load a store of its own with `--equal-heat`, then ask with `hook`. For
PostgreSQL, set `DATABASE_URL` to an empty database named `bench_*`. Put another tree on
`PYTHONPATH` to measure another version.

To fill a store up to 67,000 memories, run `grow.py` on a copy of a loaded store. For E, run
`writers.py` on an empty one.

These programs were written for the repository after the runs, from the scripts that made
them. Played again from here on 2027-01-01, they gave the same results:

- `bench.py recall`, SQLite with ADR-1151, 7,137 memories: 150 rows of 150.
- `bench.py hook`, with the floor, tuning questions: 50 rows of 50 on each store.
- `grow.py`: the same copies on both stores.
- `writers.py`: 240 asked, 240 said kept, 240 in the store, on each store.

Not played again from here: `bench.py recall` on PostgreSQL, and both stores at 67,000.
