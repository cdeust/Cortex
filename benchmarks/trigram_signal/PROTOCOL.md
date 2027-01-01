# The trigram signal of PostgreSQL's recall: protocol

Written on 1 January 2027 before any result; the additions carry their time. The results are
in ADR-1152. The rows they come from are in `benchmarks/results/trigram-signal/`.

## Question

`recall_memories()` of PostgreSQL adds a fifth signal to the four that SQLite has: the
trigram similarity of the question and the memory. With no project given it took 72 s in the
middle on 67,000 long memories (ADR-1151). Does it find anything the four others miss?

## Arms

- `before`: version 4.24.0, with the signal.
- `without`: the same code without it.
- `tight`: the similarity is computed only on the memories another signal found. Measured
  with the tool only if `without` fails the rule.

## Data

LoCoMo, ten conversations, 5,882 turns, one memory a turn. The texts are short (the signal
compares sets of trigrams, so a short text is its best case). 1,536 questions of categories
1 to 4 that name the turns of their answer. Each is asked twice: as written, and misspelt, with
two neighbouring letters swapped in two words of five letters or more (seed 1152). Each
conversation is a project, and all memories have one age.

Then LongMemEval-S, the 150 questions and the base of `benchmarks/two_stores/PROTOCOL.md`:
long texts, one memory a session.

## Measures

- First stage: `recall_memories`, 30 rows, the weights of production; all 1,536 questions.
- The `recall` tool, reranker loaded: 300 of these questions drawn with seed 1152, then the
  150 of LongMemEval-S.

Reciprocal rank in the first 10, and right memory in the first 10. Intervals at 95 %:
questions resampled 10,000 times with seed 1152, paired differences.

## Rule of decision

The signal is removed if, for the tool and for the first stage, on both writings, and on
LongMemEval-S, the lower bound of (`without` − `before`) is above −0.02 for both numbers. If not,
`tight` is judged by the same rule. If that fails too, the signal stays and is bounded by the
size of the text. −0.02 is a choice, not a published value.

## Corrections made before the results that were kept

- 11:55. The function sets `pg_trgm.similarity_threshold` to 0.1, not 0.3. A long memory can
  therefore pass, so the control "LongMemEval returns no trigram row" was wrong; the
  LongMemEval-S measure above replaces it. A first run of `tight` had used 0.3 and was thrown
  away. The rule did not change.
- 12:15. The `recall` tool counts what it returns, so the second arm gained from the first.
  The order of the arms now alternates from one question to the next. The 169 rows of the run
  before that were thrown away without comparing the arms.
- 12:55. `without` fails the rule with the tool: reciprocal rank −0.0088 [−0.0300, +0.0118] on
  the questions as written. `tight` is judged next, and `without` is not judged again.
- 13:10, before any result of `tight` was read. The same version asked twice gave another rank
  to 3 questions of 34: each answer of the tool writes a count and a heat on the memories it
  returns. From here a trigger drops every update of `memories` during the measure, and the
  same version then gives the same answers. The 68 rows of the run before that were thrown
  away without comparing the arms. Each pair of question and text goes through the reranker
  once for both arms; eight questions answered with and without this gave the same lists.

## Limits known before the results

Conversations in English, not code. Two kinds of typing error only, and no identifier cut in
half, which is what trigrams are known for. One machine of 4 cores.

## To play it again

```bash
python -m benchmarks.trigram_signal.bench load --data locomo10.json --work WORK
python -m benchmarks.trigram_signal.bench first --data locomo10.json --work WORK --out first.csv
python -m benchmarks.trigram_signal.bench tool --data locomo10.json --work WORK --out tool.csv
python -m benchmarks.trigram_signal.intervals benchmarks/results/trigram-signal/2027-01-01-questions.csv
```

Set `DATABASE_URL` to an empty database named `bench_*`, and put the tree of 4.24.0 on
`PYTHONPATH` for `before`. The function belongs to the base, so load one base for each version.
