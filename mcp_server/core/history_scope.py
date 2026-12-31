"""Which files a fact is about, and which lines tie it to them.

source: ADR-1148"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence

from mcp_server.core.history_model import Anchor, HistoryFact, squash
from mcp_server.core.history_text import is_clean

_TEST = re.compile(r"(?:^|/)(?:tests?|tests_\w+|testing|spec)/|(?:^|/)test_|_test\.")
# Shorter stems ("db", "api") are ordinary words. source: ADR-1148
_MIN_STEM = 4
# Files every release touches say nothing about where a fact applies (ADR-1148).
_NOISE = re.compile(
    r"(?:^|/)(?:CHANGELOG|CHANGES|HISTORY|NEWS|README)[^/]*$|"
    r"\.(?:lock|svg|png|jpg|gif|ico|snap)$|(?:^|/)(?:package-lock|server|manifest)\.json$",
    re.IGNORECASE,
)
_IDENTIFIER = re.compile(r"[A-Za-z_]\w{3,}")
# source: ADR-1148 — a commit that changes more source files than this says
# nothing precise about any of them, unless its words name the file
_MAX_PATHS = 8
# source: ADR-1148 — one line in each of three files is enough to see a rewrite
_MAX_ANCHORS = 3
# source: ADR-1148 — a line with fewer identifiers (`return x`) is anywhere
_MIN_IDENTIFIERS = 2


def is_noise(path: str) -> bool:
    """A file every release touches."""
    return bool(_NOISE.search(path))


def is_test(path: str) -> bool:
    return bool(_TEST.search(path))


def _named(path: str, text: str) -> bool:
    name = path.rpartition("/")[2]
    stem = name.rsplit(".", 1)[0]
    return name in text or (
        len(stem) >= _MIN_STEM
        and re.search(rf"\b{re.escape(stem)}\b", text) is not None
    )


def scope_paths(fact: HistoryFact, alive: frozenset[str]) -> tuple[str, ...]:
    """The files the fact's own words name, else the source files it changed.

    Files that are gone are kept only when none is left, so that the check can
    say the fact is about code that no longer exists.
    """
    text = f"{fact.claim} {fact.quote} {fact.why}"
    useful = [p for p in fact.paths if not is_noise(p)]
    named = [p for p in useful if _named(p, text)]
    code = [p for p in useful if not is_test(p)] or useful
    chosen = named or (code if len(code) <= _MAX_PATHS else [])
    living = [p for p in chosen if p in alive]
    return tuple((living or chosen)[:_MAX_PATHS])


def _strength(line: str) -> int:
    return len(set(_IDENTIFIER.findall(line)))


def pick_anchors(
    written: Mapping[str, Sequence[str]],
    current: Mapping[str, Sequence[str]],
    common: Collection[str] = (),
) -> tuple[Anchor, ...]:
    """The most telling line per file, written by the source and still there once.

    ``common`` holds the lines found in several files: they tie a fact to nothing.
    A line with an address or a secret in it is never one.
    """
    anchors = []
    for path, lines in written.items():
        now = list(current.get(path, ()))
        kept = {
            line
            for line in map(squash, lines)
            if _strength(line) >= _MIN_IDENTIFIERS
            and now.count(line) == 1
            and line not in common
        }
        best_first = sorted(kept, key=lambda line: (-_strength(line), len(line), line))
        best = next(filter(is_clean, best_first), None)
        if best:
            anchors.append(Anchor(path, best))
    return tuple(anchors[:_MAX_ANCHORS])
