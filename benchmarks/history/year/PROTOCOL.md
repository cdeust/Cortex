# A year of archive, every decision found: protocol

Written on 2027-01-02, before any of the eight repositories of the final exam was read.

## Question

Somebody gives Cortex one year of the archive of a repository. Months later a developer's
agent meets a matter that was decided in that year. Does it find the decision, with its
source? The goal is every decision: 100 %. The bound does not move. When it is missed, the
cause is repaired and the exam is sat again on repositories nobody has seen.

## The exam

1. **Archive.** A clone that holds one year, 2026-01-02 to 2027-01-02. The plugin is
   installed the way a user installs it, in a home of its own, and its tool `ingest_history`
   reads the clone.
2. **Draw** (`draw.py`). 60 events of the year at random, drawn by git alone: commits,
   merges, decision and incident documents.
3. **Reader** (`READER.md`). An agent reads the 60 events and nothing else, and lists every
   decision they state, each with a question in two forms: as a developer asks it, and
   without the author's words.
4. **Reviewer** (`REVIEWER.md`). Another agent, who sees neither the tool nor the archive,
   strikes out a question that is unclear or that `decision` does not answer. This is done
   before the exam; how many were struck out is reported.
5. **Paper** (`paper.py ask`). 25 decisions at random from what is left, half in each form.
6. **Candidate** (`CANDIDATE.md`). An agent that has the installed `search_history` and
   nothing else answers each question with at most six sources.
7. **Grade** (`paper.py grade`, `paper.py cases`, `JUDGE.md`). A decision is found when the
   answer names the event it was read in, or when a judge who reads the events the answer
   names finds the same decision in one of them. The judge sees the question, the decision
   and the events; not what the candidate said, nor that an event was missed.

Reader, reviewer, candidate and judge are separate agents. Each gets its instructions, its
input and nothing else; the commands each ran are read afterwards.

## What is reported

- **Primary: decisions found, of those asked**, over the eight repositories.
- The number that name the very event, and the number the judge settled.
- Every sitting, in order, the missed ones too. A later sitting does not erase an
  earlier one, and the repair made between two of them is named.
- The number struck out by the reviewer, and every decision not found, with its cause.
- With n asked and all found, the true share is above 1 - 3/n nineteen times in twenty
  (rule of three: Hanley and Lippman-Hand, JAMA 1983;249:1743). "100 %" is the share of
  the sample, never a proof about every decision of every repository.

## Repositories

- Tuning: certbot, dulwich, electrum, scikit-build-core, datalad, and Cortex.
- Trial, never used for tuning before they were sat: tmt, charmcraft, packit, zarr-python
  (drawn from `candidates.txt` with the seed "validation 1").
- First sitting: the eight frozen for the comparison of agents in `../PROTOCOL.md`:
  GerritCodeReview/git-repo, canonical/operator, RedHatInsights/insights-core,
  openstack/openstacksdk, openstack/neutron-lib, openstack/ironic-python-agent,
  Exa-Networks/exabgp, metoppv/improver. Their history will then have been read: they
  cannot serve that comparison any more.
- Second sitting: the next eight of `candidates.txt`, in the order drawn with the seed
  "validation 1", that hold at least 60 commits of the year: zephyrproject-rtos/west,
  containers/ramalama, litestar-org/litestar, googlefonts/ufo2ft, Qiskit/qiskit-ibm-runtime,
  reframe-hpc/reframe, mandiant/capa, vyperlang/vyper (google/turbinia holds 27 and
  progval/Limnoria 59). Written before any of them was read.
- Third sitting: the next eight of the same order, by the same rule: twisted/klein,
  ceph/teuthology, mne-tools/mne-bids, snakemake/snakemake, nipy/heudiconv, conan-io/conan,
  Unidata/MetPy, conda/constructor (pycqa/bandit holds 36 commits and
  googleapis/gapic-generator-python 49). Written before any of them was read.

## Repairs between two sittings

- After the first, 199 of 200: to the tool. An event that is opened shows the five closest
  to it in meaning, so that a decision that was replaced is seen beside its successor.
- After the second, 196 of 199: to the exam. The three missed asked for a value that
  routine updates had moved 25, 19 and 12 times in the year, and did not say when; each
  answer gave the last value, which is right, and not the one in the key. Such a question now
  names the month (`READER.md`), and the reviewer strikes out one that does not. Nothing
  was changed in the tool, the draw, the candidate's instructions, the limit of six sources
  or the judge's. The second sitting stands as it was graded.

## Limits

- A decision nobody wrote down is in no archive.
- The public repositories are read without their issues and pull requests, which git does not
  hold. With tickets, the exam is sat on Cortex alone.
- One agent, a large language model, searches, and the same family of model reads, reviews
  and judges. A smaller model may search less well.
