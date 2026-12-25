---
created: 2026-12-25T03:00:00Z
kind: adr
number: 1147
status: accepted
tags: [release, marketplace-pins, mcp-registry, ci, amends-adr-0756]
title: The registry check takes its answer from a proved table, and no list excuses a version
---
# ADR-1147: The registry check takes its answer from a proved table, and no list excuses a version

## Status

accepted. Amends ADR-0756: its record of `PENDING_REGISTRY` no longer describes the code. The checks of `server.json` in ADR-0756 stand.

## Context

`scripts/marketplace_pins_registry.py` compares the version of this repository with the one that the public MCP registry serves. It held a list, `PENDING_REGISTRY`. A name in that list turned every difference into a notice: a registry that is ahead of the repository, and a release that was made and never reached the registry. A person had to take the name out again. The entry of this server was written on 10 August 2026 for one release and was still there on 25 December 2026. The review of pull request 664 of ai-architect-mcp-codebase, which has the same scripts, found it.

Three more faults were in the same file.

- It sent the token of GitHub to the registry, with the headers that it sends to GitHub.
- It read the first page of every version of every server with a like name. The latest version of this server would soon have been on the second page. The answer was then "not comparable", which passes.
- An answer in a form that nobody knew passed too.

## Decision

1. There is no list. The gate reads facts, and a table has the answer for each combination of them.

   | The registry serves | The gate |
   | --- | --- |
   | the same version | says nothing |
   | an older one, or none, and the tag of this version is not there | gives a notice |
   | an older one, or none, and a run of `release.yml` that the push of the tag started is queued or in progress | gives a notice: it waits |
   | an older one, or none, and no such run | fails |
   | a newer one | fails, always |
   | another text of the same rank, where only the build differs | fails |
   | another text, and one of the two is no semantic version | fails |

2. What cannot be read has a name of its own, and is never taken for one of these cases.

   - The registry does not answer: a notice. No difference was seen, and the next run asks again.
   - The registry answers in another form: a failure. Every later run would get the same answer and check nothing.
   - GitHub does not say whether the tag is there, or whether its run goes on: a failure. This is asked only once the registry is known to be behind, so a difference was seen and nothing excuses it.

3. A tag is absent when GitHub answers with a list that does not have it. A run goes on when GitHub gives it a status of one that has not ended. Neither is guessed from an error or from a word that nobody knows. The tags of the local clone are not read for this: `actions/checkout` fetches none.

4. The registry can get the new version between the two questions. When no run goes on, it is asked a second time before the gate fails.

5. The table is `scripts/decisions/registry_version.tsv`. The program `rattle/registry_version` of ai-architect-mcp-codebase prints it, and its proof is made there. This repository has no proof job, so it holds a copy of the table and of its reader, `scripts/ci_decisions.py`, byte for byte. The job `canonical-drift` of that repository compares them every week, with the other files of the gate. Nobody edits the table or its reader here: a change is made and proved there, then copied.

6. The token goes to `api.github.com` alone. The registry is asked for the latest version of the full name of the server.

## Consequences

Positive: no person has to remember an exception, before a release or after it. A registry that is ahead, or that a release did not reach, fails in the first run that sees it.

Negative: the gate needs GitHub when the registry is behind, and it is red when GitHub does not answer then. A workflow that runs it needs the permission `actions: read`. The first moments after the push of a tag, before GitHub has made its run, look like a release that never came. The registry answers from a cache (its header `x-registry-cache` said `HIT` or `STALE` for most questions of a test on 25 December 2026), so a run in the minutes after a release can still see the older version. The second question of point 4 makes that rarer.

No workflow of this repository runs the gate since pull request 786 (22 October 2026). It is run by hand at the end of a release, as `docs/agent-guidance.md` says.

`scripts/ci_decisions.py` has the line length of the repository that it comes from, so ruff leaves it out here (`pyproject.toml`).

To go back, restore the scripts of the gate in both repositories, and delete the table and its reader here.
