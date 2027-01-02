---
created: 2027-01-02T01:26:00Z
kind: adr
number: 1157
status: accepted
tags: [security, privacy, secrets, redaction]
title: The word secret alone is an assignment key of the redaction gate
---
# ADR-1157: The word secret alone is an assignment key of the redaction gate

## Status

accepted

## Context

The second pass of the redaction gate (ADR-1110, Decision 3) masks the value after `password`, `token` and a few other keys with `_RE_KV_SECRET` in `mcp_server/shared/redaction.py`. Its key list held `secret[_\-]?key?`. In that pattern the separator and the `y` are optional, the `ke` is not: it matches `secretke` and `secret_key`, never `secret`. ADR-0663, which describes the rule, names `SECRET_KEY` among the keys and says nothing of `secret`, so the gap was not written down as a choice.

With the word `secret`, a colon and the quoted value `Hunter2Hunter2`, `redact_text` returned its input; the same value after `password` or `token` was masked. The first pass does not close the gap: the gitleaks rule `generic-api-key` knows the word `secret`, but it wants ten characters or more of `[\w.=-]` and an entropy above 3.5 bits per character, which a password chosen by a person rarely has.

Adding the word can also mask ordinary text, so what it would newly mask was measured before the rule was changed.

## Decision

The alternative becomes `secret(?:[_\-]?key)?`: `secret`, `secretkey`, `secret_key` and `secret-key` are keys. `secretke` no longer is; it occurs nowhere in the texts measured below. The value keeps the rule of the other keys: four characters or more, no quote, no space, and not a marker the first pass left.

Set aside:

- **A list of values to let through** (`none`, `null`, `str`, `os.environ[`). The other keys have none, and ADR-1110 keeps this pass stricter than gitleaks on purpose. A list for `secret` alone would give one rule two policies; a list for every key changes what `password` and `token` mask, which is another decision and needs its own measurement.
- **Masking only a value that holds a digit or a symbol.** It would let through most of the false matches below, and also every password made of letters. Of random passwords of 8 letters and digits, (52/62)^8 = 24 % have no digit.

The reason is the cost of each error. A false match loses the text from the separator to the next space or quote; the key stays readable, and so does the rest of the line. A miss writes a credential into the store, its index and its embedding, and ADR-1110 rewrites no row afterwards.

## Consequences

Measured on 2027-01-02 on the source tree at `0e440c0f`, Python 3.12.3, Linux x86_64. Each text was read as the gate reads it, one file, one blob or one commit message at a time. A match is counted once per distinct line.

What the new alternative adds, next to what the keys already accepted match in the same texts:

| Text | Size | `secret` (new) | `token` | `password` |
| --- | --- | --- | --- | --- |
| tracked files | 4,854 files, 31 MB | 13 | 54 | 28 |
| every version of every file in the history of `main` | 16,366 blobs, 529 MB | 19 | 81 | 43 |
| commit messages of `main` | 2,074 | 0 | 2 | 1 |
| installed Python packages of `uv.lock` | 25,152 files, 290 MB | 14 | 804 | 78 |

The first row can be read again with this command, which prints the 17 matches of its 13 distinct lines:

```bash
git grep -hPi '\bsecret\s*[:=]\s*(["'\'']?)(?!\[REDACTED)[^\s"'\'']{4,}\1' 0e440c0f
```

All 19 lines of the history were read. None holds a credential: every one is a false match. Seventeen are code, two are prose:

| After the word `secret` | What it is | Lines |
| --- | --- | --- |
| `: str,` · `: str)` · `: string;` · `: bool` | type annotation | 9 |
| ` = secret` · `: secret}` · ` = elsewhere` · `=True,` | a variable or an argument passed on | 5 |
| ` = text[start:end]` · ` = quote(...)` · ` = _outside_tree(tmp_path)` | expression | 3 |
| `: treat as compromised` · `: [list any]` | prose | 2 |

The two cases that were feared, `: none` and ` = os.environ["API"]`, occur in none of these lines. Both are masked now, as they already were after `password`. The second keeps the name of the variable: only `os.environ[` is replaced. In the packages, two of the 14 lines hold an example value, `my-secret`.

So the new key makes fewer false matches than `token` or `password` in each text, and of the same kinds.

What it catches. Random passwords, 2,000 per row, written after `secret` and a colon and passed through the whole gate; the share still readable:

| Value | Before | After |
| --- | --- | --- |
| 8 letters and digits | 100 % | 0 % |
| 12 letters and digits | 71.2 % | 0 % |
| 16 letters and digits | 13.8 % | 0 % |
| 32 letters and digits | 1.2 % | 0 % |
| 8 characters, `!@#%&*` included | 100 % | 0 % |
| 16 characters, `!@#%&*` included | 80.5 % | 0 % |
| 32 characters, `!@#%&*` included | 94.1 % | 0 % |

On the installed product. The plugin was installed with the Claude Code command line from a checkout of each version, on an isolated home with its own PostgreSQL, and its server was asked to remember one sentence that holds the same kind of value after `secret` and after `password`. Every file of that home was then searched:

| Installed from | Value after `secret` | Value after `password` |
| --- | --- | --- |
| `0e440c0f` | in the table file and the write-ahead log; `recall` returns it | nowhere |
| this change | nowhere | nowhere |

The copies of this repository's own tests and documents that the plugin ships are left out of the count.

`tests_py/shared/test_redaction_engine.py` holds the failing case: 9 of its 15 key and form pairs failed before the change, the 6 of `secret_key` and `secretkey` passed. It also pins that `secrets: inherit`, `secretary: Alice` and a value of two characters stay as they are. `tests_py/shared/test_redaction_linear_time.py` passes: the alternative adds no repetition. Six hand-made mutants of the alternative, the old pattern among them, all fail the first file; no function changed, so the mutation gate (ADR-1122) has nothing to run.

Limits, the same for every key of this rule and not changed here:

- A key joined to a word before it by `_` or by case is not a key: `client_secret`, `db_password` and `access_token` are left to gitleaks. `client-secret` is a key.
- The space after `:` may be a line break, so the first word of the next line is taken for a value when a line ends with the key and a colon. No line of this history does that with `secret`.
- The mirror of this wiki in `docs/adr` is written through the gate, so a page that quotes an assignment is masked in it. Of the 947 other pages, 5 quote one that a key already in the rule matches, and the new key adds none. This page names the key and the value apart for that reason.
- A key in quotes, as in JSON, was not a key of this rule. ADR-1161 adds it.
- Rows written before this change are not rewritten (ADR-1110).

To go back: restore `secret[_\-]?key?` and remove the two tests.
