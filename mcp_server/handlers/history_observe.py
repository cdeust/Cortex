"""Ask the working tree about a fact, so that its check can run again.

source: ADR-1148"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from mcp_server.core.history_check import CheckResult, Observation, check_fact
from mcp_server.core.history_model import (
    COMMIT,
    DOCUMENT,
    HistoryEvent,
    HistoryFact,
    squash,
)
from mcp_server.handlers.history_reading import commit_event, document_event
from mcp_server.infrastructure import history_git as git


class HistoryChecker:
    """Runs the checks of one project against its files as they are now.

    ``events`` holds what git cannot open: the tickets of the ledger. Answers
    are kept for the life of the object, which is one request.
    """

    def __init__(self, root: Path, events: Mapping[str, HistoryEvent]) -> None:
        self.root = root
        self._events: dict[str, HistoryEvent | None] = dict(events)
        self._lines: dict[str, frozenset[str] | None] = {}
        self._reverts: dict[str, str] | None = None

    def _event(self, source: str) -> HistoryEvent | None:
        if source not in self._events:
            self._events[source] = self._open(source)
        return self._events[source]

    def _open(self, source: str) -> HistoryEvent | None:
        kind, _, ref = source.partition(":")
        try:
            if kind == COMMIT:
                return commit_event(git.read_message(self.root, ref))
            if kind == DOCUMENT:
                path, _, blob = ref.rpartition("@")
                return document_event(path, blob, "", git.read_blob(self.root, blob))
        except git.HistoryReadError:
            return None  # the check reports it: "does not open"
        return None

    def _file(self, path: str) -> frozenset[str] | None:
        if path not in self._lines:
            text = git.read_tree_file(self.root, path)
            self._lines[path] = (
                None if text is None else frozenset(map(squash, text.split("\n")))
            )
        return self._lines[path]

    def _replaced_by(self, source: str) -> str:
        kind, _, ref = source.partition(":")
        if kind != COMMIT:
            return ""
        if self._reverts is None:
            self._reverts = git.read_reverts(self.root, "HEAD")
        for prefix, later in self._reverts.items():
            if ref.startswith(prefix):
                return f"{COMMIT}:{later}"
        return ""

    def check(self, fact: HistoryFact) -> CheckResult:
        """The fact's check, run now."""
        wanted = {*fact.paths, *(anchor.path for anchor in fact.anchors)}
        lines = {path: self._file(path) for path in wanted}
        there = {path: found for path, found in lines.items() if found is not None}
        return check_fact(
            fact,
            Observation(
                event=self._event(fact.source),
                existing_paths=frozenset(there),
                file_lines=there,
                replaced_by=self._replaced_by(fact.source),
            ),
        )
