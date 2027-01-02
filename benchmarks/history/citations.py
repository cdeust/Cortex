"""Look for the words of every fact in its raw source, without Cortex's own check.

The reader and the checker of a fact clean a source with the same code: a fault of that
code is invisible to both. Here the source is read by git alone. A quote is right when

- the raw text holds it word for word, or
- it holds one word with an "@", or a comment, at the place of each "[…]", and one word
  at the place of each "[REDACTED…]": what the reader takes out, and says so.

Spaces and line ends are not compared. Tickets are not read: git has none.

    python -m benchmarks.history.citations <repository> [<before>]

source: ADR-1148 ; "Citations"."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import unicodedata
from collections.abc import Iterable
from pathlib import Path

from mcp_server.core.history_model import COMMIT, HistoryFact
from mcp_server.handlers.history_reading import facts_by_rule, read_history
from mcp_server.infrastructure import history_git as git

WRONG, EXACT, MARKED = "wrong", "exact", "marked"
_MARK = re.compile(r"(\[…\]|\[REDACTED[^\]]*\])")
_ADDRESS_OR_COMMENT = r"(?:\S*@\S*?|(?:\s*<!--.*?-->)+)"
_ONE_WORD = r"\S+?"


def flat(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def stands(words: str, text: str) -> str:
    """How ``words`` stand in ``text``; both are flat."""
    if words in text:
        return EXACT
    parts = _MARK.split(words)
    if len(parts) == 1:
        return WRONG
    shape = "".join(
        re.escape(part)
        if place % 2 == 0
        else (_ADDRESS_OR_COMMENT if part == "[…]" else _ONE_WORD)
        for place, part in enumerate(parts)
    )
    return MARKED if re.search(shape, text) else WRONG


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    done.check_returncode()
    return done.stdout.decode("utf-8", "replace")


def messages(root: Path, rev: str) -> dict[str, str]:
    """The raw message of every commit, flat."""
    log = _git(root, "log", "-z", "--format=%H%n%B", rev)
    pairs = (entry.partition("\n") for entry in log.split("\0") if entry.strip())
    return {sha.strip(): flat(text) for sha, _, text in pairs}


def judge(root: Path, rev: str, facts: Iterable[HistoryFact]) -> dict[str, list[str]]:
    """The sources of the facts, by the worse of their two quotes."""
    said, found = messages(root, rev), {WRONG: [], MARKED: [], EXACT: []}
    for fact in facts:
        kind, _, ref = fact.source.partition(":")
        if kind == COMMIT:
            text = said.get(ref, "")
        else:
            text = flat(_git(root, "cat-file", "blob", ref.rpartition("@")[2]))
        both = {stands(flat(words), text) for words in (fact.quote, fact.why)}
        worst = next(verdict for verdict in found if verdict in both)
        found[worst].append(fact.source)
    return found


def main() -> None:
    root, before = Path(sys.argv[1]).resolve(), sys.argv[2:]
    rev = git.last_commit_before(root, *before) if before else "HEAD"
    found = judge(root, rev, facts_by_rule(read_history(root, rev)))
    counts = {verdict: len(sources) for verdict, sources in found.items()}
    print(json.dumps({**counts, "wrong_sources": found[WRONG]}, indent=1))


if __name__ == "__main__":
    from mcp_server.hooks.wiring import wire_composition_root  # noqa: PLC0415 — source: issue #560

    wire_composition_root()
    main()
