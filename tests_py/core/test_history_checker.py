"""What a fact's check asks a repository, and what each answer means for the fact.

The repository is held in memory: it answers for one clone and at one revision,
and counts its answers, since each costs a git process in the real one.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace

import pytest

from mcp_server.core.history_check import CheckResult
from mcp_server.core.history_checker import HistoryChecker
from mcp_server.core.history_model import (
    DECISION,
    ISSUE,
    PITFALL,
    Anchor,
    HistoryEvent,
    HistoryFact,
)

_CLONE = "the clone"
_FIX, _OTHER, _REVERT = "a1" * 20, "b2" * 20, "c3" * 20
_WORDS = "The upload was lost because the server closes idle connections."
_LINE = "return retry_upload(connection)"
# A path may hold the two signs a document's source is written with.
_RECORD = "docs/adr/keep: at@home.md"
_KEPT = "# Store\n\n## Decision\n\nSQLite stays the default store.\n"


@dataclass
class _Commit:
    sha: str
    message: str
    date: str = "2026-01-05T10:00:00Z"
    paths: tuple[str, ...] = ("src/client.py",)


@dataclass
class _Repository:
    """``history``: what HEAD reaches; ``objects``: every commit still stored."""

    history: tuple[str, ...] = (_FIX, _OTHER)
    objects: tuple[str, ...] = (_FIX, _OTHER)
    blobs: dict[str, str] = field(default_factory=lambda: {"b10b": _KEPT})
    reverts: dict[str, str] = field(default_factory=dict)
    tree: dict[str, str] = field(
        default_factory=lambda: {
            "src/client.py": f"def upload(connection):\n    {_LINE}\n",
            _RECORD: _KEPT,
        }
    )
    removals: dict[str, set[str]] = field(default_factory=dict)
    asked: Counter[str] = field(default_factory=Counter)

    def _answer(self, question: str, root: str, rev: str = "HEAD") -> None:
        assert (root, rev) == (_CLONE, "HEAD")
        self.asked[question] += 1

    def list_commits(self, root: str, rev: str) -> frozenset[str]:
        self._answer("commits", root, rev)
        return frozenset(self.history)

    def read_message(self, root: str, sha: str) -> _Commit:
        self._answer(f"message {sha}", root)
        if sha not in self.objects:
            raise OSError("bad object")
        return _Commit(sha, f"fix: retry the upload\n\n{_WORDS}\n")

    def read_blob(self, root: str, blob: str) -> str:
        self._answer(f"blob {blob}", root)
        if blob not in self.blobs:
            raise OSError("bad object")
        return self.blobs[blob]

    def read_reverts(self, root: str, rev: str) -> dict[str, str]:
        self._answer("reverts", root, rev)
        return self.reverts

    def removed_files(self, root: str, sha: str) -> frozenset[str]:
        self._answer(f"removed {sha}", root)
        return frozenset(self.removals.get(sha, ()))

    def read_tree_file(self, root: str, path: str) -> str | None:
        self._answer(f"file {path}", root)
        return self.tree.get(path)


_PITFALL = HistoryFact(
    PITFALL, "retry the upload", _WORDS, f"commit:{_FIX}", "",
    paths=("src/client.py",), anchors=(Anchor("src/client.py", _LINE),),
)  # fmt: skip
_DECISION = HistoryFact(
    DECISION, "Store", "SQLite stays the default store.", f"doc:{_RECORD}@b10b", "",
    paths=(_RECORD,),
)  # fmt: skip
_TICKET = HistoryEvent(ISSUE, "4", "", "Upload lost", _WORDS)
_REPORTED = HistoryFact(PITFALL, "retry", _WORDS, "issue:4", "")


def _check(fact: HistoryFact, **answers) -> CheckResult:
    checker = HistoryChecker(_CLONE, {"issue:4": _TICKET}, _Repository(**answers))
    return checker.check(fact)


@pytest.mark.parametrize(
    ("fact", "status", "detail"),
    [
        (_PITFALL, "holds", f"still in src/client.py: {_LINE}"),
        (_DECISION, "holds", f"still in {_RECORD}"),
        (_REPORTED, "source_only", "quote found in issue:4"),
    ],
)
def test_a_commit_a_document_and_a_ticket_open(fact, status, detail):
    assert _check(fact) == CheckResult(status, detail)


def _not_open(source: str) -> CheckResult:
    return CheckResult("broken", f"{source} does not open")


def test_a_source_that_does_not_open_is_broken_not_an_error():
    commit, document = _PITFALL.source, _DECISION.source
    # An amended commit is still stored for weeks, but HEAD no longer reaches it.
    assert _check(_PITFALL, history=(_OTHER,)) == _not_open(commit)
    # A partial clone knows commits and blobs whose content it does not hold.
    assert _check(_PITFALL, objects=()) == _not_open(commit)
    assert _check(_DECISION, blobs={}) == _not_open(document)
    lost = HistoryFact(PITFALL, "retry", _WORDS, "issue:5", "")
    assert _check(lost) == _not_open("issue:5")


def test_a_revert_names_the_commit_it_drops_in_full_or_shortened():
    dropped = CheckResult("superseded", f"replaced by commit:{_REVERT}")
    assert _check(_PITFALL, reverts={_FIX[:7]: _REVERT}) == dropped
    assert _check(_PITFALL, reverts={_OTHER: "", _FIX: _REVERT}) == dropped
    assert _check(_PITFALL, reverts={_OTHER: _REVERT}).status == "holds"


@pytest.mark.parametrize(
    ("tree", "status"),
    [
        ({"src/client.py": f"if True:\n\t{_LINE}  \n"}, "holds"),
        ({"src/client.py": "return send(connection)\n"}, "changed"),
        ({"src/client.py": ""}, "changed"),
        ({"src/other.py": _LINE}, "gone"),
    ],
)
def test_the_line_is_looked_for_in_the_file_as_it_is_now(tree, status):
    assert _check(_PITFALL, tree=tree).status == status


_REMOVAL = replace(_PITFALL, paths=("gate.sh",), anchors=())
_GONE_BY_FIX = {_FIX: {"gate.sh"}}


@pytest.mark.parametrize(
    ("answers", "status"),
    [
        ({"removals": _GONE_BY_FIX}, "holds"),
        ({"removals": _GONE_BY_FIX, "tree": {"gate.sh": "exit 0\n"}}, "changed"),
        ({"removals": {_OTHER: {"gate.sh"}}}, "gone"),
        ({"removals": _GONE_BY_FIX, "history": (_OTHER,)}, "broken"),
    ],
)
def test_the_reason_of_a_removal_is_used_while_the_file_is_absent(answers, status):
    assert _check(_REMOVAL, **answers).status == status


def test_only_a_commit_that_left_no_line_is_asked_what_it_removed():
    git = _Repository(removals={_FIX: {"src/client.py"}}, history=(_FIX,))
    checker = HistoryChecker(_CLONE, {"issue:4": _TICKET}, git)
    assert checker.check(_PITFALL).status == "holds"
    assert checker.check(replace(_REPORTED, paths=("gate.sh",))).status == "gone"
    lost = replace(_REMOVAL, source=f"commit:{_OTHER}")
    assert checker.check(lost).status == "broken"
    assert not [question for question in git.asked if question.startswith("removed")]


def test_a_line_may_stand_in_a_file_the_fact_does_not_list():
    assert _check(replace(_PITFALL, paths=())).status == "holds"


@pytest.mark.parametrize(
    ("tree", "status"),
    [
        ({_RECORD: "# Store\n\nPostgreSQL is the default store.\n"}, "dropped"),
        ({_RECORD: ""}, "dropped"),
        ({}, "gone"),
    ],
)
def test_a_document_is_read_again_in_the_tree(tree, status):
    assert _check(_DECISION, tree=tree).status == status


@pytest.mark.parametrize("said", ["SQLite stays the default store.", "XXXX"])
def test_a_document_that_is_gone_says_nothing_any_more(said):
    """A fact that lists no file has only the words of the document to stand on;
    a template's placeholder is a word like another."""
    fact = replace(_DECISION, quote=said, paths=())
    blobs = {"b10b": f"# Store\n\n{said}\n"}
    assert _check(fact, blobs=blobs, tree={_RECORD: blobs["b10b"]}).status == "holds"
    dropped = CheckResult("dropped", f"no longer said in {_RECORD}")
    assert _check(fact, blobs=blobs, tree={}) == dropped


def test_one_request_asks_git_each_question_once():
    git = _Repository()
    checker = HistoryChecker(_CLONE, {"issue:4": _TICKET}, git)
    other = HistoryFact(
        PITFALL, "again", _WORDS, f"commit:{_OTHER}", "", paths=("src/client.py",)
    )
    asked = (_PITFALL, other, _REPORTED)
    first = [checker.check(fact) for fact in asked]
    assert [checker.check(fact) for fact in asked] == first
    assert set(git.asked.values()) == {1}
    assert {"commits", "reverts", "file src/client.py"} <= set(git.asked)


def test_no_git_question_is_asked_for_a_ticket():
    git = _Repository()
    HistoryChecker(_CLONE, {"issue:4": _TICKET}, git).check(_REPORTED)
    assert not git.asked
