"""Semver parsing + local git-tag helpers for the marketplace pin gate.

source: ADR-0758"""

from __future__ import annotations

import re
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

# Bare sibling import (not a package-relative one): this file is loaded
# both as a plain script-directory module (`python3 scripts/check_...py`,
# where Python puts scripts/ on sys.path[0] automatically) and, in tests,
# via `importlib.util.spec_from_file_location` from a different cwd — same
# idiom as craftsmanship_rules.py's sibling-import bootstrap.
_scripts_dir = str(Path(__file__).resolve().parent)
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)
from marketplace_pins_http import API_TIMEOUT_S  # noqa: E402


# source: https://semver.org/spec/v2.0.0.html, the regular expression that its last
# question suggests, without the group of the build
_IDENTIFIER = r"(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)"
SEMANTIC_VERSION = re.compile(
    r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    rf"(?:-({_IDENTIFIER}(?:\.{_IDENTIFIER})*))?"
    r"(?:\+[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*)?",
    re.ASCII,
)


# `int` stops at a text of more than 4300 digits, and a version may have such a number.
# A Decimal reads each one, exactly, and is equal to the same whole number.
# source: https://docs.python.org/3/library/stdtypes.html#int-max-str-digits
whole_number = Decimal


def _precedence(version: str) -> tuple | None:
    """What orders this version; None when it is no semantic version.

    source: https://semver.org/spec/v2.0.0.html, items 10 (a build has no part in it)
    and 11 (a pre-release comes before its release, a number before a word, and a
    shorter list before a longer one that begins with it)"""
    if not (found := SEMANTIC_VERSION.fullmatch(version)):
        return None
    *numbers, before = found.groups()
    identifiers = before.split(".") if before else []
    return (
        tuple(whole_number(number) for number in numbers),
        not identifiers,
        tuple(
            (0, whole_number(i), "") if i.isdigit() else (1, 0, i) for i in identifiers
        ),
    )


def compare_versions(one: str, other: str) -> int | None:
    """1 when `one` comes after `other`, -1 before, 0 at the same rank; None when one
    of the two is no semantic version."""
    ranks = _precedence(one), _precedence(other)
    if None in ranks:
        return None
    return (ranks[0] > ranks[1]) - (ranks[0] < ranks[1])


def parse_semver(tag: str) -> tuple[Decimal, ...] | None:
    """'v2.34.0' / '2.34.0' -> (2, 34, 0); None when not semver."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag.strip())
    return tuple(whole_number(g) for g in m.groups()) if m else None


def local_semver_tags(
    root: Path, run=subprocess.run
) -> list[tuple[tuple[Decimal, ...], str]]:
    """Every (parsed_version, raw_tag) pair in this repo; [] on no tags/not a repo."""
    proc = run(
        ["git", "-C", str(root), "tag", "--list"],
        capture_output=True,
        text=True,
        timeout=API_TIMEOUT_S,
    )
    if proc.returncode != 0:
        return []
    return [(v, t) for t in proc.stdout.split() if (v := parse_semver(t))]


def latest_local_tag(root: Path, run=subprocess.run) -> str | None:
    """Highest semver tag in this repo, or None (no tags / not a repo)."""
    parsed = local_semver_tags(root, run)
    return max(parsed)[1] if parsed else None


def tags_between(root: Path, pin: tuple, latest: tuple, run=subprocess.run) -> int:
    parsed = local_semver_tags(root, run)
    return sum(1 for v, _ in parsed if pin < v <= latest)
