"""Ask a repository about a fact, so that its check can run again.

Pure: the repository is a ``Repository`` the caller passes. The one in use is
the module ``infrastructure.history_git``.

source: ADR-1148"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from mcp_server.core.history_check import CheckResult, Observation, check_fact
from mcp_server.core.history_events import CommitText, commit_event, document_event
from mcp_server.core.history_model import (
    COMMIT,
    DOCUMENT,
    HistoryEvent,
    HistoryFact,
    squash,
)


class Repository(Protocol):
    """The questions a check asks; ``root`` is the caller's own handle."""

    def list_commits(self, root: Any, rev: str) -> frozenset[str]: ...
    def read_message(self, root: Any, sha: str) -> CommitText: ...
    def read_blob(self, root: Any, blob: str) -> str: ...
    def read_reverts(self, root: Any, rev: str) -> dict[str, str]: ...
    def read_tree_file(self, root: Any, path: str) -> str | None: ...
    def removed_files(self, root: Any, sha: str) -> frozenset[str]: ...


class HistoryChecker:
    """Runs the checks of one project against its files as they are now.

    ``events`` holds what git cannot open: the tickets of the ledger. Answers
    are kept for the life of the object, which is one request.
    """

    def __init__(
        self, root: Any, events: Mapping[str, HistoryEvent], repository: Repository
    ) -> None:
        self.root = root
        self._git = repository
        self._events: dict[str, HistoryEvent | None] = dict(events)
        self._lines: dict[str, frozenset[str] | None] = {}
        self._reverts: dict[str, str] | None = None
        self._commits: frozenset[str] | None = None
        self._removals: dict[str, frozenset[str]] = {}

    def _event(self, source: str) -> HistoryEvent | None:
        if source not in self._events:
            self._events[source] = self._open(source)
        return self._events[source]

    def _open(self, source: str) -> HistoryEvent | None:
        kind, _, ref = source.partition(":")
        try:
            if kind == COMMIT and self._in_history(ref):
                return commit_event(self._git.read_message(self.root, ref))
            if kind == DOCUMENT:
                path, _, blob = ref.rpartition("@")
                return document_event(
                    path, blob, "", self._git.read_blob(self.root, blob)
                )
        except OSError:
            return None  # the check reports it: "does not open"
        return None

    def _in_history(self, sha: str) -> bool:
        """A commit an amend or a rebase replaced can still be opened for weeks."""
        if self._commits is None:
            self._commits = self._git.list_commits(self.root, "HEAD")
        return sha in self._commits

    def _today(self, source: str) -> HistoryEvent | None:
        """The document as the working tree has it; empty when it is gone."""
        kind, _, ref = source.partition(":")
        if kind != DOCUMENT:
            return None
        path, _, blob = ref.rpartition("@")
        text = self._git.read_tree_file(self.root, path)
        return document_event(path, blob, "", text or "")

    def _file(self, path: str) -> frozenset[str] | None:
        if path not in self._lines:
            text = self._git.read_tree_file(self.root, path)
            self._lines[path] = (
                None if text is None else frozenset(map(squash, text.split("\n")))
            )
        return self._lines[path]

    def _replaced_by(self, source: str) -> str:
        if not source.startswith(f"{COMMIT}:"):
            return ""
        if self._reverts is None:
            self._reverts = self._git.read_reverts(self.root, "HEAD")
        for prefix, later in self._reverts.items():
            if source.startswith(f"{COMMIT}:{prefix}"):
                return f"{COMMIT}:{later}"
        return ""

    def _removed(self, fact: HistoryFact) -> frozenset[str]:
        """What the source removed. A commit that left a line in a file is about
        that line; a ticket removes nothing itself."""
        kind, _, sha = fact.source.partition(":")
        if kind != COMMIT or fact.anchors or self._event(fact.source) is None:
            return frozenset()
        if sha not in self._removals:
            self._removals[sha] = self._git.removed_files(self.root, sha)
        return self._removals[sha]

    def check(self, fact: HistoryFact) -> CheckResult:
        """The fact's check, run now."""
        wanted = {*fact.paths, *(anchor.path for anchor in fact.anchors)}
        lines = {path: self._file(path) for path in wanted}
        there = {path: found for path, found in lines.items() if found is not None}
        return check_fact(
            fact,
            Observation(
                event=self._event(fact.source),
                today=self._today(fact.source),
                existing_paths=frozenset(there),
                file_lines=there,
                removed_paths=self._removed(fact),
                replaced_by=self._replaced_by(fact.source),
            ),
        )
