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

accepted. Amends ADR-0756: its record of `PENDING_REGISTRY` no longer describes the code, and neither does the sentence that an absent `server.json`, or one without a name, skips the check. The other checks of `server.json` in ADR-0756 stand. Amends ADR-0755: an absent `manifest.json`, or one without a version, is a failure now. Amends ADR-0714 and ADR-0753: the list `PENDING_PINS` is gone, and the pin of another plugin is a notice in no case.

## Context

`scripts/marketplace_pins_registry.py` compares the version of this repository with the one that the public MCP registry serves. It held a list, `PENDING_REGISTRY`. A name in that list turned every difference into a notice: a registry that is ahead of the repository, and a release that was made and never reached the registry. A person had to take the name out again. The entry of this server was written on 10 August 2026 for one release and was still there on 25 December 2026. The review of pull request 664 of ai-architect-mcp-codebase, which has the same scripts, found it.

More faults were in the same gate.

- It sent the token of GitHub to the registry, with the headers that it sends to GitHub.
- It read the first page of every version of every server with a like name. The latest version of this server would soon have been on the second page. The answer was then "not comparable", which passes.
- An answer in a form that nobody knew passed too, and so did no answer: a notice, on a green run.
- Whether the version of a plugin is the latest release, and whether its commit is on the default branch, were asked apart. The latest version beside the commit of an older one passed both, and people would have installed the older one.
- GitHub answers 403 past a limit, as it does for a permission that is missing. The gate took the first for the second.

## Decision

1. There is no list. The gate reads facts, and a table has the answer for each combination of them.

   | The registry serves | The gate |
   | --- | --- |
   | the same version | says nothing |
   | an older one, or none, and the tag of this version is not there | gives a notice |
   | an older one, or none, and the tag is there | asks the registry again, and fails unless it has this version now |
   | a newer one | fails, always |
   | another one of the same rank (only the build differs), or a text that is no semantic version | fails |
   | nothing, because it does not answer | fails: nobody knows what it serves |
   | an answer in another form | fails: every later run would get the same answer and check nothing |
   | anything, with a certificate that does not hold | fails: a person has to see it |

   So a difference is never a success, but for the older version before the tag. The gate is red for the minutes between the push of a tag and the end of its release, and says to run it again after that. It does not ask whether a release run goes on: a run that goes on is no evidence that it will reach the registry.

2. A tag is absent when GitHub answers with a list that does not have it. When GitHub does not say whether the tag is there, the gate fails: this is asked only once the registry is known to be behind, so a difference was seen and nothing excuses it. The tags of the local clone are not read for this: `actions/checkout` fetches none.

3. A plugin of another repository follows the same rule. It passes once GitHub said that everything the marketplace gives of it is right.

   | The marketplace gives | GitHub has to say |
   | --- | --- |
   | a version | that it is the latest release |
   | a commit (`sha`) | that it is on the default branch, and that the tag of the version names it |
   | a `ref` beside a commit | that it is at that commit, or is a branch that has it |
   | a `ref` without a commit | that it is at the tag of the version |

   Claude Code installs the commit when the marketplace gives one, and else the `ref`, so such a plugin installs the version that it announces. One that gives a version alone says nowhere which commit it means, and only its version is judged. One that gives a `ref` alone, or nothing, announces no version, so there is nothing to compare and GitHub is not asked. This marketplace pins `hypermnesia-mcp-viz` and `zetetic-team-subagents` with a version, a `ref` and a commit.

4. A silence is not a refusal. A 429, a 5xx, a connection that is cut, and a 403 of GitHub whose words, `retry-after` or `x-ratelimit-remaining: 0` tell of a limit are silences. Any other 403, a 401 and an answer in another form are refusals. Both fail, and a silence ends with the words `REGISTRY_UNANSWERED` or `PIN_UNANSWERED`: the same command can pass later. `scripts/ci_no_answer.py` tells them apart. The gate does not wait for the end of a limit.

5. The tables are `scripts/decisions/registry_version.tsv` and `scripts/decisions/no_answer.tsv`. The programs `rattle/registry_version` and `rattle/no_answer` of ai-architect-mcp-codebase print them, and their proofs are made there (its ADR-0064). This repository has no proof job, so it holds a copy of the tables and of their readers, `scripts/ci_decisions.py` and `scripts/ci_no_answer.py`, byte for byte. The job `canonical-drift` of that repository compares them every week, with the other files of the gate. Nobody edits a table or a reader here: a change is made and proved there, then copied.

6. The token goes to `api.github.com` alone. The registry is asked for the latest version of the full name of the server.

7. The gate fails when it has nothing to compare: no `server.json`, no name in it, or no version for this repository in `.claude-plugin/marketplace.json`. ADR-0756 let the first two pass, for a repository that does not publish to the registry. The two repositories that have the gate do. Without this, the gate said "All marketplace pins current." and had asked nothing.

8. The gate fails too when `server.json` or `manifest.json` is not there, holds no JSON object, or has no version. ADR-0755 let that pass because this repository had no `manifest.json` and ai-architect-mcp-codebase had both files. Both repositories have both files on 25 December 2026, and each ships them: the registry reads one, and the `.mcpb` bundle holds the other. A repository that takes the gate and has no such file leaves its line out of `ROOT_VERSION_MANIFESTS`, and says why there.

9. A fault of a file has a name, never a Python traceback. The `repository` of `server.json` may be absent, but the schema of the registry wants an object with a `url` and a `source`, so plain text there is `SERVER_JSON_REPOSITORY_INVALID`. A pin that is no text is `PIN_NOT_TEXT`. The numbers of a version are read as `Decimal`, because `int` stops at a text of more than 4300 digits, so each version is compared.

## Consequences

Positive: no person has to remember an exception, before a release or after it. A registry that is ahead, or that a release did not reach, fails in the first run that sees it. A plugin that would install another version than it announces fails too.

Negative: the gate needs the registry and GitHub, and is red when one of them does not answer. It is red between a tag and the end of its release. The registry answers from a cache (its header `x-registry-cache` said `HIT` or `STALE` for most questions of a test on 25 December 2026), so a run in the minutes after a release can still see the older version. The second question of point 1 makes that rarer.

No workflow of this repository runs the gate since pull request 786 (22 October 2026). It is run by hand at the end of a release, as `docs/agent-guidance.md` says.

`scripts/ci_decisions.py` has the line length of the repository that it comes from, so ruff leaves it out here (`pyproject.toml`).

To go back, restore the scripts of the gate in both repositories, and delete the tables and their readers here.
