"""The files announced are living source files, repaired at least twice."""

from __future__ import annotations

from mcp_server.core.history_model import COMMIT, ISSUE, HistoryEvent
from mcp_server.core.history_repairs import is_code, repairs

_FIX = "fix: close the pool"


def _event(ref: str, title: str, *paths: str, kind: str = COMMIT) -> HistoryEvent:
    return HistoryEvent(kind, ref, f"2026-01-0{ref}T00:00:00Z", title, "", paths)


def _listed(*events: HistoryEvent, alive: tuple = ("a.py", "b.py", "tests/a.py")):
    return [
        (found.path, [event.ref for event in found.events])
        for found in repairs(events, frozenset(alive))
    ]


def test_most_repaired_first_with_its_repairs_newest_first():
    events = [
        _event("1", _FIX, "a.py", "b.py"),
        _event("2", 'Revert "change the pool"', "a.py", "b.py"),
        _event("3", _FIX, "b.py"),
    ]
    assert _listed(*events) == [("b.py", ["3", "2", "1"]), ("a.py", ["2", "1"])]
    assert _listed(*reversed(events)) == _listed(*events)


def test_equal_counts_are_listed_by_name():
    events = [_event(str(n), _FIX, "b.py", "a.py") for n in (1, 2)]
    assert [path for path, _refs in _listed(*events)] == ["a.py", "b.py"]


def test_one_repair_is_an_accident_and_a_feature_is_none():
    assert _listed(_event("1", _FIX, "a.py"), _event("2", "add x", "a.py")) == []


def test_other_work_between_two_repairs_hides_neither():
    fixes = [_event(ref, _FIX, "a.py") for ref in ("3", "1")]
    between = _event("2", "add x", "a.py")
    assert _listed(fixes[0], between, fixes[1]) == [("a.py", ["3", "1"])]


def test_a_ticket_a_dead_file_and_a_test_are_not_counted():
    twice = [_event(str(n), _FIX, "gone.py", "tests/a.py") for n in (1, 2)]
    tickets = [_event(str(n), _FIX, "a.py", kind=ISSUE) for n in (3, 4)]
    assert _listed(*twice, *tickets) == []


def test_a_bug_lives_in_code():
    assert all(is_code(path) for path in ("a.py", "web/app.ts", "scripts/setup.sh"))
    texts = ("tests/a.py", "README.md", "docs/x.rst", "a.json", "uv.lock", "a/.env")
    assert not any(is_code(path) for path in texts)
