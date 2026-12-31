# Coding tasks from hidden months: protocol

Written on 31 December 2026, before any candidate repository was cloned or looked at.
A later change is added at the end, dated, with its reason. Nothing above that section is
rewritten once the frozen list exists.

## Question

Does the history memory (facts distilled from a repository's past, each with its source)
help a coding agent solve real tasks of the months the memory has not seen?

Tuning happens on Cortex only. The frozen repositories are the final test. They are played
once, with the settings the tuning ended on.

## The cut

`2026-06-30T00:00:00Z`. The cut commit is the last one before that instant on the
first-parent line of the default branch. A memory, and the history an agent can read, hold
only what is reachable from the cut commit.

## What a task is

A non-merge commit dated after the cut that:

1. changes at least one Python source file that existed at the cut, and adds or changes at
   least one pytest module;
2. changes at most 5 source files and 200 lines of source, added plus removed. The mean
   fix of SWE-bench edits 1.7 files and 32.8 lines (Jimenez et al. 2024,
   arXiv:2310.06770v3, table 1); 5 and 200 leave room above that mean and drop the
   features and sweeps that a ticket of one page cannot specify. The two numbers are a
   choice;
3. is judged by its own tests. The fix's test files are put on the parent tree: at least
   one test does not pass there, and passes once the source patch is applied
   (`fail_to_pass`). The tests of the same files that pass on both sides are
   `pass_to_pass`. A test that cannot be collected on the parent tree counts as not
   passing;
4. gives the same outcome for every test in three runs on each side. Otherwise it is flaky
   and dropped. The same tests, called by name, pass once more on the fixed tree;
5. finishes one run of its test files in 180 seconds at most;
6. has tests that call at most 3 names the fix creates (functions, classes, constants,
   methods, parameters). With more, the ticket becomes the specification of an interface:
   what is judged is then the transcription of a list. The number is a choice;
7. changes its tests by a patch of 16 000 characters at most (about 4 000 tokens). The
   writer and the checker of the statement read all of it; what they had not read, the
   statement could not promise. The number is a choice.

Tests run without network (`unshare -n`, loopback down), with an empty home directory, in a
git repository of one commit that holds the parent tree. A task is resolved when every
`fail_to_pass` and every `pass_to_pass` test passes.

"Source" is any file that is not a test, a document, a changelog, a lock file or a CI file.
The true fix (`fix.patch`) holds the source files only, and is what step 3 applies: a commit
whose tests need its documents is dropped by step 3.

### Dependencies

One environment per repository, resolved as of the cut date (`uv --exclude-newer`), so that
no package released later is present. A task that needs a newer dependency fails step 3 and
is counted there. Cortex is the exception: its environment comes from the lock file of its
last commit. The package under test is present as metadata only, never as code: the code that
runs is the tree's.

### Which tasks are kept

The commits that pass points 1 and 2 are put in a random order (seed 1148), and validated in
that order until 7 tasks are valid or none is left: 7 tasks for 8 repositories is what the
budget for the statements pays (10 dollars in all). Cortex keeps up to 16, drawn month by
month so that the months are covered. Commits that begin by the same ticket or pull
request number give one task at most.

### Statement

What a maintainer would write in the ticket: the symptom, how to see it, the expected
behaviour, and the public names the tests call. Never the cause, the file, or the fix.

- Cortex: the text of the linked issue when it passes the three checks below.
- Otherwise a model writes it from the patch, the tests and the message.

Three checks, and a statement that fails twice drops the task:

1. by program: it names no changed source file, neither path nor file name nor module; it
   repeats no run of 8 words of the commit message; it names every name the fix creates and
   the tests use. A module may be named only when the tests import a new name from it;
2. by a second call that reads the statement and the patch: it does not reveal the cause or
   the fix;
3. by the same call, which also reads the tests: what the tests demand can be deduced from
   the statement and the existing code.

The text is frozen before any agent runs. Every arm receives the same text.

## Frozen repositories: criteria

Applied by program (`benchmarks/history/tasks/screen.py`) to the candidate list
(`benchmarks/history/candidates.txt`, 99 repositories in the first list), in this order. The first criterion that fails is the reason that is counted.

| # | Criterion | Bound | Reason |
|---|---|---|---|
| 1 | Public on GitHub, clone over https | clone succeeds | anyone can rebuild the test |
| 2 | Permissive licence, read in the licence file | MIT, BSD, Apache-2.0, ISC, or a dual licence that offers one of them | the trees and texts are copied and handed to agents |
| 3 | Not owned by the user | owner is not that of Cortex | the test must be new to the tuning |
| 4 | Age | first commit at least 4 years before the cut | a memory needs a past |
| 5 | Size of the past | at least 1 000 non-merge commits before the cut | same |
| 6 | Messages explain | over the last 1 000 non-merge commits before the cut, bots left out, the median body is at least 100 characters, trailers left out | 100 characters is about one sentence that can hold a reason; below that there is nothing to remember. A choice |
| 7 | Not among the most famous | its PyPI name is not in the 1 000 most downloaded packages of the last list published before the cut (github.com/hugovk/top-pypi-packages, commit `7fb92a71`, 1 June 2026), and it is not one of the 18 repositories of SWE-bench (12) and its development split (6) | a model may know those by heart |
| 8 | Active after the cut | at least 15 commits pass points 1 and 2 of the task definition | fewer cannot give 5 valid tasks if two in three are lost |
| 9 | Suite runs offline from a plain checkout | dependencies install from PyPI as of the cut date without a compiler for the package itself; the suite of the cut commit runs with `unshare -n` in 10 minutes at most on 4 cores; at least 95 % of the tests that are not skipped pass | tasks must be judged without a database, a GPU or a network |

At most 2 repositories of one GitHub organisation, so that one house style does not decide.

Those that pass are put in a random order (seed 1148). The first 8 that give at least 3
valid tasks each are kept. If fewer than 6 pass, more candidates are listed, and the new
list and its date are written at the end of this file.

### Limits of the criteria

- The candidate list comes from what the author of this file knew of repositories with
  careful commit messages. It is not a sample of GitHub. The result speaks for Python
  libraries and tools whose authors explain their commits, which is where a history memory
  has something to read.
- The download list measures installation by machines, not what a model has read. A model
  may still know a kept repository, and may have seen commits made after the cut if its
  training goes past June 2026. Every arm uses the same model, so this moves all arms
  together; it can hide a difference by pushing every arm up.
- The issues of these repositories cannot be read from here: GitHub access covers one
  repository. Their memory reads commits and in-tree documents only, and their statements
  are all written by a model. On Cortex the memory also reads tickets.

### Hidden part

The tasks of a frozen repository stay in its `hidden/` folder. Whoever tunes the memory
receives only counts, dates and SHA-256 sums, in `benchmarks/history/frozen.json`. The
sums are written before the first agent runs. The public part, `history.git`, is checked to
hold one ref, no unreachable object, and no commit dated after the cut.

## Arms

| Arm | The agent receives |
|---|---|
| `none` | the parent tree in one commit, no history |
| `git` | the history up to the cut, then one commit that brings the tree to the parent tree |
| `history` | `git`, plus the history memory read on the same history |
| `irrelevant` | `git`, plus a memory of the same format filled with facts that belong to other tasks |

Same model, same statement, same limits, same tools apart from the memory. The tree an agent
sees never holds the fix, its tests or a later commit.

## Comparison and statistics

- Primary: resolved rate, `history` minus `git`, paired by task, on the frozen repositories.
- Secondary: `history` minus `irrelevant` (is it the content, or only having more text),
  `git` minus `none`, and for every arm the cost, the turns and the time of a task.
- Interval: percentile bootstrap at 95 %, resampling tasks, 10 000 resamples, seed 1148.
  With several runs per task, the task's value is the mean of its runs. A second interval
  resamples repositories, then tasks inside them, because tasks of one repository are not
  independent. Both are reported.
- The memory is said to help only if the primary interval lies above zero. If it contains
  zero the result is "no difference shown", with the interval.
- A task whose agent run fails for a technical reason (refused call, exhausted quota) is run
  again. A task an agent does not finish within the limits is not resolved.
- Played once. No change to the memory, the prompts, the limits or the task list after the
  first frozen run. A defect found later is reported next to the result, not repaired and
  replayed.

What this size can show: if the two arms disagree on a share `d` of `n` tasks, the standard
error of the difference is about `sqrt(d / n)`. With 40 tasks and 20 % of disagreement that
is 7 points, so only a difference of about 14 points or more leaves zero outside the
interval. A smaller effect needs more tasks, or several runs per task.

## Changes after the first version

All on 31 December 2026, before any task of a frozen repository was mined. The criteria and
their bounds did not change.

1. After a look at the tasks of Cortex: points 6 and 7 of the task definition were added
   (3 new names at most, 16 000 characters of tests at most), and the number of tasks per
   repository went from 10 to 7, for the cost of the statements.
2. A clause was added to point 4: the tests that judge must also pass when they are called by
   name, as the driver calls them.
3. Second list of candidates. Of the 99 repositories of the first list, 11 passed criteria 1
   to 8 and 5 passed criterion 9 too, three of them from one organisation. That is fewer than
   the 6 needed, so 62 more were listed, again from memory and before any was cloned; they
   are the second part of `candidates.txt`.
4. The licence check ignores line breaks. The first list was screened again: no verdict
   changed. Four repositories are refused because their root holds no licence file, or one
   the program does not recognise.
