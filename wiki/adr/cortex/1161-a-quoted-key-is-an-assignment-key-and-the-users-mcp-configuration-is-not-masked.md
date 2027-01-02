---
created: 2027-01-02T12:00:00Z
kind: adr
number: 1161
status: accepted
tags: [security, privacy, secrets, redaction, json]
title: A quoted key is an assignment key, and the user's MCP configuration is not masked
---
# ADR-1161: A quoted key is an assignment key, and the user's MCP configuration is not masked

## Status

accepted

## Context

The second pass of the redaction gate (ADR-1110, Decision 3) masks the value after `password`, `token`, `secret` and a few other keys (ADR-1157). Its rule wants `:` or `=` right after the key. In JSON and in Python literals a quote closes the key first, so the rule never matched there, for any key. The review of https://github.com/cdeust/Cortex/pull/1156 noted it.

JSON is how most credentials reach a memory: a tool output, a request body, a configuration file that was read. A tool output is often JSON that holds JSON in one of its strings, where each quote is written with a backslash before it. There the gitleaks rule `generic-api-key` does not match either, so even a random password of 32 characters was stored as it was.

Widening the rule touches a second place. `mcp-connections.json` is the user's list of MCP servers, and its `env` block is where a server's credentials go. `ensure_pipeline_connection` adds Cortex's own `codebase` entry to it and writes the whole file back, through the gate since ADR-1110. That was already wrong: a GitHub token in the entry of another server came back as `[REDACTED:github-pat]`, and that server lost its login. With a rule that reads JSON keys, a short password and a reference such as `${MY_TOKEN}` would have been lost too.

## Decision

1. **Two patterns join the rule**, for the same keys: key and value in quotes, and the same with a backslash before each quote. Only the value is replaced; the quotes and the separator stay, so JSON stays JSON. The value has four characters or more, ends at its own quote on the same line, may hold a space, and is not a marker the first pass left.
2. **The value must be quoted.** In a literal a credential is a string. Without this condition the rule also matches `true`, `null`, a number or a variable, and breaks the JSON that holds it: the manifest of a Cortex backup has the field `secret` with the value `true`.
3. **`mcp-connections.json` is written back as the user wrote it**, by `gated_files.write_user_config`, the one writer that skips the gate. The credential was in that file before Cortex opened it, and writing it back puts it nowhere new. `tests_py/architecture/test_user_config_writes.py` lists the modules that may call it and fails for any other.

Set aside:

- **Leaving `${NAME}` alone in the new patterns** in place of point 3. It keeps the references and still destroys a credential written in full, which is the fault that exists today.
- **Not adding the `codebase` entry when the file holds a credential.** The code graph would stay off, without a word, for the users who have another MCP server with a login.
- **Parsing the text as JSON.** A memory is rarely one JSON document: it is a sentence, a log or a cut output that holds a piece of one.

## Consequences

Measured on 2027-01-02 on the tree of https://github.com/cdeust/Cortex/pull/1156 (`167dd4e3`). Each text was read as the gate reads it. A match is counted once per distinct line.

| Text | Size | New matches, value quoted (chosen) | If any value was accepted |
| --- | --- | --- | --- |
| tracked files | 4,863 files, 31 MB | 12 | 17 |
| every version of every file in the history | 16,411 blobs, 531 MB | 12 | 17 |
| commit messages | 2,076 | 0 | 0 |
| installed Python packages of `uv.lock` | 25,152 files, 290 MB | 3 | 38 |

All 15 lines were read, and none holds a credential. Eight build the fake keys of this repository's own tests, two are `${NAME}` references of a test, one is the permission `id-token` with the value `write`, one is the version of an npm package named `password`, and the packages add a placeholder, a help text and an example value. The new patterns change 13 texts of the history; the three that are JSON documents still parse.

What it catches. Random passwords, 2,000 per cell, written under the key `password` by `json.dumps` and passed through the whole gate; the share still readable, before and after:

| Value | In JSON | In JSON held in a JSON string |
| --- | --- | --- |
| 8 letters and digits | 100 % → 0 % | 100 % → 0 % |
| 12 letters and digits | 70.9 % → 0 % | 100 % → 0 % |
| 16 letters and digits | 12.8 % → 0 % | 100 % → 0 % |
| 32 letters and digits | 1.5 % → 0 % | 100 % → 0 % |
| 16 printable characters | 99.2 % → 0 % | 100 % → 0 % |
| 32 printable characters | 99.8 % → 0 % | 100 % → 0 % |
| four words | 100 % → 0 % | 100 % → 0 % |

None of the 28,000 texts stopped being JSON.

On the installed product. The plugin was installed with the Claude Code command line from a checkout of each version, on an isolated home with its own PostgreSQL. Its server was asked to remember a text with the key `secret` in JSON and the key `password` in JSON held in a JSON string; its SessionStart hook then ran on a home whose `mcp-connections.json` held another server with three variables. Every file of the database and of Cortex's state was then searched, `mcp-connections.json` apart:

| Installed from | The two values | The `env` block of the other server |
| --- | --- | --- |
| `167dd4e3` | both in the table file and the write-ahead log; `recall` returns them | the GitHub token is replaced by a marker |
| this change | neither in the database nor in Cortex's state | as written |

Tests: `tests_py/shared/test_redaction_quoted_keys.py` for the two patterns, `tests_py/infrastructure/test_pipeline_discovery_user_config.py` for the three paths that write the configuration back, all failing before the change, and four new texts in `tests_py/shared/test_redaction_linear_time.py`.

Limits:

- A key joined to a word before it by `_`, such as `client_secret` or `access_token`, is not a key of this rule in quotes either (ADR-1157).
- A value with a backslash before its quotes after a key without quotes, a shell command held in JSON, is not matched. Nor is JSON nested three levels deep, a key in Markdown bold or code, an XML element, or a command-line option.
- A backup holds `mcp-connections.json` as it is, so it can hold the credentials the user wrote there, as it could before.
- A credential that an earlier version already masked in `mcp-connections.json` cannot be recovered: the user has to write it again.
- Rows written before this change are not rewritten (ADR-1110).

To go back: remove `_RE_QUOTED_KV_SECRET` and `_RE_ESCAPED_KV_SECRET` from `redact_shapes`. Point 3 stands without them.
