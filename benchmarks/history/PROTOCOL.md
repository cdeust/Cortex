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
   passing, and does not stop the others from being run;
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
git repository of one commit that holds the parent tree.

### How a patch is judged

- Narrow: every `fail_to_pass` and every `pass_to_pass` test passes.
- Broad: the narrow judgement, and every wider check of the task passes too. The wider
  checks are fast, run offline, and belong to the parent tree: its other tests that import
  a changed file, its tests of the architecture, and its own linter, formatter and gates.
  One counts for a task only if it passes on the parent tree and on the true fix.

The checks of a task are the same for every arm. A task is resolved when its patch passes
the broad judgement (change 11). Type checkers are left out: they are slow, and one of them
downloads its engine.

"Source" is any file that is not a test, a document, a changelog, a lock file or a CI file.
The true fix (`fix.patch`) holds the source files only, and is what step 3 applies: a commit
whose tests need its documents is dropped by step 3.

### Dependencies

One environment per repository, resolved as of the cut date (`uv --exclude-newer`), so that
no package released later is present. A task that needs a newer dependency fails step 3 and
is counted there. Cortex is the exception: its environment comes from the lock file of its
last commit. The package under test is present as metadata only, never as code: the code that
runs is the tree's.

The linter, the formatter and the gates of the parent tree are installed too, at the version
that tree pins, and are on the `PATH` of every arm as they are on the judge's (change 12).
Where the tree gives a range, the newest version of the parent's date is taken.
`recipes.json` says for each repository which tools, where the version is written, and the
command of each check.

### Which tasks are kept

The commits that pass points 1 and 2 are put in a random order (seed 1148), and validated in
that order until 10 tasks are valid or none is left. Cortex keeps up to 16, drawn month by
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

### Short statement

The runs use this text (change 7), of the same task and the same tests. Where the text above
was already written it is kept, unused; it is no longer written (change 17):

1. a ticket of 90 words at most, as a user files it: the symptom, how to see it, the
   behaviour expected, and the new names the tests call. No list of edge cases, no reason,
   no warning about what would fail;
2. the demands of the tests that this ticket leaves out are listed. Each is looked for in
   the parent tree, then in the history before the cut;
3. a demand found in neither place is added to the ticket, in one line, and nothing else
   is. What the tree or the history can teach is never added: finding it is the task.

A task whose added line would be an accident of the fix, such as the number of a source line,
is dropped.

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
| `cortex` | `git`, plus the installed product (point 19 of the changes; Cortex only) |

Same model, same statement, same limits, same tools apart from the memory. The tree an agent
sees never holds the fix, its tests or a later commit.

## Comparison and statistics

- Primary: resolved rate by the broad judgement, `history` minus `git`, paired by task, on
  all the tasks of the frozen repositories.
- Secondary: the same difference by the narrow judgement.
- Secondary: `history` minus `irrelevant` (is it the content, or only having more text),
  `git` minus `none`, and for every arm the cost, the turns and the time of a task.
- Secondary, fixed in advance: the same difference on the tasks the memory reaches. A task is
  reached when the hook of the `history` arm shows at least one fact, for the statement or
  for a file the true fix changes (`benchmarks/history/tasks/stratum.py`). It is computed
  from the ledger at the cut, before the first frozen run, by a program that reads no
  result. The number of tasks reached is reported. The primary comparison stays on all
  tasks, and a difference seen only among the tasks reached does not change its verdict.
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

All on 31 December 2026, before any seal and any run on a frozen repository. The criteria and
their bounds did not change. Points 1 to 4 date from before any task of a frozen repository
was mined.

1. After a look at the tasks of Cortex: points 6 and 7 of the task definition were added
   (3 new names at most, 16 000 characters of tests at most).
2. A clause was added to point 4: the tests that judge must also pass when they are called by
   name, as the driver calls them.
3. Second list of candidates. Of the 99 repositories of the first list, 11 passed criteria 1
   to 8 and 5 passed criterion 9 too, three of them from one organisation. That is fewer than
   the 6 needed, so 62 more were listed, again from memory and before any was cloned; they
   are the second part of `candidates.txt`.
4. The licence check ignores line breaks. The first list was screened again: no verdict
   changed. Four repositories are refused because their root holds no licence file, or one
   the program does not recognise.
5. The number of tasks per repository was lowered from 10 to 7 before the mining, for fear
   of the cost of the statements, and put back to 10 when two repositories were done and had
   cost half of what was feared. The drawn order is the same, so the first 7 tasks are too.
6. Of the 161 repositories of both lists, 16 passed criteria 1 to 8 and 8 of these passed
   criterion 9. Three belong to one organisation; the draw left `openstack/openstacksdk`
   out, so 7 are kept (6 at least and 8 at most were wanted). `screened.json` holds what
   was measured for each repository and the first criterion it failed. Two suites were
   stopped by the clock on a machine that ran other jobs: on a quiet one
   `facebook/Ax` and `quantumlib/Cirq` might have passed.
7. The statement given to the agents is the short one. On Cortex, with the first text, a
   small model solved 21 of 22 runs in the arm without memory and 22 of 22 in each other
   arm: at that ceiling no arm can show anything. The first text said nearly all that the
   tests check. The rule for the added line comes from the 16 tasks of Cortex: with the
   ticket alone, 10 of them demand something written nowhere and cannot be judged.
8. What those 16 tasks also showed, and what the result must be read with: of the 45 demands
   the short tickets leave out, 25 can be learned from the parent tree, 20 from nowhere, and
   none from the history before the cut. One reader sorted them, who knew the fixes. If the
   frozen tasks are alike, the history can help an agent find its way, not tell it something
   the tree does not say.
9. The tasks the memory reaches are a secondary comparison, added for that reason.
10. A test file that could not be collected on the parent tree stopped the whole run there,
    so sound tests of the other files were listed in `fail_to_pass`. They are now run. Which
    solutions pass does not change, since both lists must pass; the lists do, and a commit
    refused because one file could not be collected in the environment may become a task.
11. A patch is judged broadly, and the primary comparison uses that judgement; the narrow
    one, which was the only one, becomes secondary. Decided before any run with the short
    statement. Reason: by the narrow judgement the first runs on Cortex were at their
    ceiling (change 7), and a patch that passes the tests of the fix may still break what a
    reviewer would refuse.
12. Every arm gets the tools the parent tree demands, at the version it pins, the same as
    the judge. Reason: 28 of the 63 patches judged broadly when this was decided, and 40 of
    90 at the last count, broke the rules of a linter that their environment did not hold, in
    every arm. That measured the bench, not the agent.
13. Cortex keeps 16 tasks, not the 20 first planned, for the cost of the statements.
14. The tests of `canonical/operator` run with `--rootdir=.`: without it they had other names
    when called one by one, and 7 candidates were dropped by point 4 for that. Its mining is
    done again from the same drawn order, before the seal.
15. Cortex only, for tuning: harder tasks, from the commits after the cut that fail nothing but
    the size bounds (at most 15 files and 800 lines instead of 5 and 200). 108 commits are
    opened; 72 were tried in a random order, 14 are valid, the first 12 were taken, and 11 have
    a short statement that can be judged (the twelfth is judged by the numbers of source
    lines). The bounds of the frozen tasks stay at 5 files and 200 lines.
16. How often a history could have helped, on those 28 tasks of Cortex. A commit before the cut
    repaired one of the files the fix changes, for a related cause: 7 of 28 (3 of the first 16,
    4 of the 12 harder). For 2 more it repaired another file. One reader judged what is
    related, who knew the fixes. It is a frequency, not a selection: no task is chosen by it.
    Of the 36 demands that the 11 harder statements leave out, 22 can be learned from the
    parent tree, 14 from nowhere, and again none from the history.
17. The first, longer statement is no longer written for the frozen tasks: no run uses it. A
    frozen candidate is judged on its short statement, which must pass the checks by program
    and must not reveal the cause or the fix; the list of the demands it leaves out replaces
    the third check. The 11 candidates refused for their longer statement are tried again. The
    rule on which tasks are kept is the same, the first 10 valid ones in the drawn order, so
    one that becomes valid takes the place of the last one kept. Decided before any seal and
    any frozen run.
18. The comparison on the frozen tasks waits. On Cortex, 15 tasks with the short statement gave
    no gain (ADR-1148), and no fact shown changed the code. Simulated before any seal (model:
    task difficulty logit-normal, paired by task, bootstrap over tasks, 2 000 experiments per
    case), 70 tasks played twice would see a gain of 20 points on the 40 % of tasks where the
    memory speaks only 30 to 45 times in a hundred; 60 tasks where it speaks, played 4 times,
    would see 10 points there 72 to 88 times in a hundred. So when a version of the memory
    earns that comparison, its primary endpoint will be the tasks where the memory speaks,
    chosen by program before any run, and its claim will say so; a sample of the others will
    check that it does no harm. No frozen task has been played.
19. 2026-12-31, before any scored run of it: a fifth arm, `cortex`, on Cortex only. The brief
    asked for the installed product and no arm had it: `history` is a hook the plugin does not
    declare. `cortex` is `git` plus the plugin as released (v4.24.0), with the hooks, MCP
    server, tools and skills its manifest declares, its own PostgreSQL with pgvector, its
    embedding model and its reranker. `agents/cortex_install.sh` installs it once as a user
    does and fills it by `seed_project` on the tree at the cut; nothing else is stored.
    - Primary: `cortex` minus `git`, broad judgement, the 15 tasks with the short statement,
      2 repeats, the same bootstrap over tasks. Secondary: the narrow judgement; `cortex`
      minus `none`; turns; cost; the tasks where Cortex put something in front of the agent
      after the start of the session (at the start it always does), and those where the
      agent called one of its tools. None of the secondary ones decides anything.
    - Same model, limits, prompt, judge and rule for technical failures as the other arms. No
      threshold, arm, task or version changes after the first scored run.
    - A run counts only if, just before it, the real embedding model and the reranker load and
      every memory has a vector, and if the server is connected, says at the start that it is
      ready on PostgreSQL with semantic search, and never says that it went on without a
      model. Otherwise it is a technical failure: played again once, then counted as not
      solved. Every run starts from the same store and none sees what another wrote.
    - A hook of the product that refuses a call, or that runs out of its own time, is recorded
      and is not a failure: a user gets the same. The first try-out took a refusal for one;
      corrected before any scored run. The try-outs, 4 runs, used a task outside the 15.
    - What differs from a user's machine: Cortex's processes have a loopback and no network;
      they run as the ordinary user who installed it, since PostgreSQL refuses root, while the
      client is root as in every arm; they do not get the variables of the project's own tests,
      one of which selects another store; the agent cannot read the plugin's source, which
      is later than the cut and holds the fixes; sub-agents are off and no session is kept on
      disk, as in every arm, so the plugin's agent and what it draws from past sessions
      are out.
    - Limits: the 30 runs of `git` and of `none` are those of 2026-12-31, not played again side
      by side. The release is of 2026-11-11: its tools and their descriptions are later than
      the cut, its memories are not. The memories were stored minutes before the runs, not in
      June. With 15 tasks only a large difference can be seen.
20. 2026-12-31, after 17 of the 30 runs of point 19 and before the last 13, no comparison made:
    the author ran test suites on the same machine during the first repeat (22:49 to 23:07
    UTC). Two runs, `cortex-70e3f328` and `cortex-36b6164b`, found the product's server not yet
    connected twice in a row while those suites ran, and are counted as not solved. Hooks were
    also cancelled, 0 to 6 per run, but this goes on when nothing else runs.
    - The primary result stays that of point 19, with the two failures as they are.
    - The first repeat, all 15 tasks, is played again once with nothing else running, whatever
      the result of the 30, and is given beside it: the primary difference with this repeat in
      place of the first. It decides nothing alone; if the two differ in sign, neither is
      given as a finding.
