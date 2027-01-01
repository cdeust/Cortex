"""Memory staleness detection — pure business logic.

source: ADR-0265"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from mcp_server.core.cited_files import (
    ABSENT,
    CHANGED,
    GONE,
    REMOVAL_TOLD,
    UNCOMPARED,
    UNREACHABLE,
    with_status,
)

# ── File reference extraction ─────────────────────────────────────────────

# What may follow a path: a separator, or the punctuation that ends a clause or a
# sentence. Looked at, not consumed, so the next path still finds its own start.
# source: ADR-1153 -- the seven defects seen on the installed plugin, point 6
_REF_END = r"(?=[.;!?\]}>]*(?:[\s\"'`:),]|$))"

# Matches Unix-style relative and absolute paths with a file extension
_PATH_RE = re.compile(
    r"(?:^|[\s\"'`(,])("
    r"(?:\.{0,2}/)?"  # optional leading ./ or ../
    r"(?:[\w@.-]+/)+"  # one or more path segments
    r"[\w@.-]+\.\w{1,10}"  # filename.ext
    r")" + _REF_END,
    re.MULTILINE,
)

# source: ADR-0265


_WIN_PATH_RE = re.compile(
    r"(?:^|[\s\"'`(,])("
    r"(?:[A-Za-z]:\\?)?"  # optional drive letter, consuming its backslash
    r"(?:[\w@.-]+\\)+"  # one or more backslash-separated segments
    r"[\w@.-]+\.\w{1,10}"  # filename.ext
    r")" + _REF_END,
    re.MULTILINE,
)

# Matches imports/requires that imply a local path
_IMPORT_PATH_RE = re.compile(
    r"""(?:import|from|require)\s+['"]([./][^'"]+)['"]""",
    re.MULTILINE,
)

# Common non-filesystem path patterns to exclude
_EXCLUDE_RE = re.compile(
    r"^https?://|^ftp://|^mailto:|localhost|\.(com|org|net|io|dev)$",
    re.IGNORECASE,
)


# source: ADR-0265


_MAX_PATH_CHARS = 256


def extract_file_references(content: str) -> list[str]:
    """Extract file path references from memory content.

    Returns deduplicated list of candidate file paths mentioned in content.
    Filters out URLs, hostnames, and other non-filesystem strings.

    Args:
        content: Raw memory content string.
    """
    refs: set[str] = set()

    for m in _PATH_RE.finditer(content):
        path = m.group(1).strip()
        if path and not _EXCLUDE_RE.search(path) and len(path) < _MAX_PATH_CHARS:
            refs.add(path)

    # source: ADR-0265

    for m in _WIN_PATH_RE.finditer(content):
        path = m.group(1).strip().replace("\\", "/")
        if path and not _EXCLUDE_RE.search(path) and len(path) < _MAX_PATH_CHARS:
            refs.add(path)

    for m in _IMPORT_PATH_RE.finditer(content):
        path = m.group(1).strip()
        if path and len(path) < _MAX_PATH_CHARS:
            refs.add(path)

    return sorted(refs)


# ── Staleness assessment ──────────────────────────────────────────────────


@dataclass
class StalenessReport:
    """Result of a staleness assessment for a single memory."""

    memory_id: int
    total_refs: int
    missing_refs: list[str]
    changed_refs: list[str]
    staleness_score: float  # 0.0 = fresh, 1.0 = every cited file has gone
    is_stale: bool  # True if score >= threshold
    reason: str


def compute_staleness_score(total_refs: int, gone_count: int) -> float:
    """Share of the cited files that were there at write time and have gone.

    A changed file does not count: 60 % of the memories of a real history cite
    one (ADR-1153), so counting it would hide most of them. It is reported,
    and lowers the provenance grade.
    """
    return gone_count / total_refs if total_refs else 0.0


# The first status found gives the reason, in this order.
_REASONS = (
    (GONE, "missing_files"),
    (CHANGED, "changed_files"),
    (ABSENT, "missing_not_known_to_have_existed"),
    (REMOVAL_TOLD, "missing_as_told"),
    (UNREACHABLE, "project_not_on_this_machine"),
    (UNCOMPARED, "not_compared"),
)


def _build_staleness_reason(statuses: Mapping[str, str]) -> str:
    """Build a human-readable staleness reason string.

    source: ADR-0265
    """
    for status, label in _REASONS:
        paths = with_status(statuses, status)
        if paths:
            return f"{label}: {', '.join(paths[:3])}"
    return "all_refs_valid"


def assess_staleness(
    memory_id: int,
    content: str,
    *,
    statuses: Mapping[str, str] | None = None,
    threshold: float = 0.5,
) -> StalenessReport:
    """Assess a memory from the status of each file it cites.

    precondition: ``statuses`` comes from ``core.cited_files.file_statuses``
        over the same references; None when the files were not looked at.
    postcondition: ``is_stale`` only on files recorded as present when the
        memory was written and gone since (ADR-1153).
    """
    refs = extract_file_references(content)
    seen = statuses or {}
    score = compute_staleness_score(len(refs), len(with_status(seen, GONE)))
    if not refs:
        reason = "no_refs"
    elif statuses is None:
        reason = "no_existence_data"
    else:
        reason = _build_staleness_reason(seen)
    return StalenessReport(
        memory_id=memory_id,
        total_refs=len(refs),
        missing_refs=with_status(seen, GONE, ABSENT, REMOVAL_TOLD),
        changed_refs=with_status(seen, CHANGED),
        staleness_score=round(score, 4),
        # source: ADR-0265
        is_stale=score > 0 and score >= threshold,
        reason=reason,
    )
