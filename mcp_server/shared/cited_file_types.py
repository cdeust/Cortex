"""The state of a file a memory cites, as one look at the disk gives it.

source: ADR-1153"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Seen:
    """One look at a cited path; ``digest`` is empty when it was not taken."""

    present: bool
    digest: str = ""


@dataclass(frozen=True)
class CitedFile:
    """A cited path as it was when the memory was written."""

    root: str
    seen: Seen
