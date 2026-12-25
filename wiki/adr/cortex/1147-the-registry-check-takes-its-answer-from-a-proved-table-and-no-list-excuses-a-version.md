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

accepted. Amends ADR-0756: its record of `PENDING_REGISTRY` no longer describes the code, and neither does the sentence that an absent `server.json`, or one without a name, skips the check. The other checks of `server.json` in ADR-0756 stand. Amends ADR-0755 too: an absent `manifest.json`, or one without a version, is a failure now.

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
   | an older one, or none, and a run of `release.yml` that the push of the tag started goes on | gives a notice: it waits |
   | an older one, or none, and no such run | asks the registry again, and fails unless it has this version now |
   | a newer one | fails, always |
   | another text of the same rank, where only the build differs | fails |
   | another text, and one of the two is no semantic version | fails |

2. What cannot be read has a name of its own, and is never taken for one of these cases.

   - The registry does not answer: a notice. No difference was seen, and the next run asks again.
   - The registry answers in another form: a failure. Every later run would get the same answer and check nothing.
   - GitHub does not say whether the tag is there, or whether its run goes on: a failure. This is asked only once the registry is known to be behind, so a difference was seen and nothing excuses it.

3. A tag is absent when GitHub answers with a list that does not have it. A run goes on when GitHub says that it is `requested`, `queued`, `pending` or `in_progress`: each of these goes on by itself. A run that is `waiting` stands before a protection rule of its environment, such as an approval. A person has to act first, and a notice would hide that, so it does not count. Neither the tag nor the run is guessed from an error or from a word that nobody knows. The tags of the local clone are not read for this: `actions/checkout` fetches none.

4. The release can end, and the registry can get the new version, between the questions. So when no run goes on, the registry is asked a second time, and the table has the answer for that too. Only the same version passes then. An older version, none, a newer one, another one of the same rank and one that nobody can compare all fail, each with what the registry serves now. An answer in another form fails, and so does no answer: the difference was seen at the first question, and the release is over.

5. The table is `scripts/decisions/registry_version.tsv`. The program `rattle/registry_version` of ai-architect-mcp-codebase prints it, and its proof is made there. This repository has no proof job, so it holds a copy of the table and of its reader, `scripts/ci_decisions.py`, byte for byte. The job `canonical-drift` of that repository compares them every week, with the other files of the gate. Nobody edits the table or its reader here: a change is made and proved there, then copied.

6. The token goes to `api.github.com` alone. The registry is asked for the latest version of the full name of the server.

7. The gate fails when it has nothing to compare: no `server.json`, no name in it, or no version for this repository in `.claude-plugin/marketplace.json`. ADR-0756 let the first two pass, for a repository that does not publish to the registry. The two repositories that have the gate do. Without this, the gate said "All marketplace pins current." and had asked nothing.

8. The gate fails too when `server.json` or `manifest.json` is not there, holds no JSON object, or has no version. ADR-0755 let that pass because this repository had no `manifest.json` and ai-architect-mcp-codebase had both files. Both repositories have both files on 25 December 2026, and each ships them: the registry reads one, and the `.mcpb` bundle holds the other. A repository that takes the gate and has no such file leaves its line out of `ROOT_VERSION_MANIFESTS`, and says why there.

9. A fault of a file has a name, never a Python traceback. The `repository` of `server.json` may be absent, but the schema of the registry wants an object with a `url` and a `source`, so plain text there is `SERVER_JSON_REPOSITORY_INVALID`. A pin that is no text is `PIN_NOT_TEXT`. The numbers of a version are read as `Decimal`, because `int` stops at a text of more than 4300 digits, so each version is compared.

## Consequences

Positive: no person has to remember an exception, before a release or after it. A registry that is ahead, or that a release did not reach, fails in the first run that sees it.

Negative: the gate needs GitHub when the registry is behind, and it is red when GitHub does not answer then. A workflow that runs it needs the permission `actions: read`. The first moments after the push of a tag, before GitHub has made its run, look like a release that never came. The registry answers from a cache (its header `x-registry-cache` said `HIT` or `STALE` for most questions of a test on 25 December 2026), so a run in the minutes after a release can still see the older version. The second question of point 4 makes that rarer.

No workflow of this repository runs the gate since pull request 786 (22 October 2026). It is run by hand at the end of a release, as `docs/agent-guidance.md` says.

`scripts/ci_decisions.py` has the line length of the repository that it comes from, so ruff leaves it out here (`pyproject.toml`).

To go back, restore the scripts of the gate in both repositories, and delete the table and its reader here.
