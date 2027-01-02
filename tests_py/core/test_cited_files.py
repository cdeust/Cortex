"""What a cited file has become, and what the reader is told (ADR-1153)."""

from __future__ import annotations

import pytest

from mcp_server.core.cited_files import (
    ABSENT,
    CHANGED,
    GONE,
    REMOVAL_TOLD,
    SAME,
    UNCOMPARED,
    UNREACHABLE,
    changed_since,
    file_statuses,
    tells_removal,
    with_status,
)
from mcp_server.shared.cited_file_types import CitedFile, Seen

_TEXT = "The TTL of src/a.py is 30 s."
_THERE, _MISSING = Seen(True, "d1"), Seen(False)


def _one(past: Seen | None, now: Seen | None, text: str = _TEXT) -> str:
    recorded = {"src/a.py": CitedFile("/repo", past)} if past else {}
    return file_statuses(text, ["src/a.py"], recorded, lambda _p, _r: now)["src/a.py"]


@pytest.mark.parametrize(
    ("past", "now", "status"),
    [
        (_THERE, _THERE, SAME),
        (_THERE, Seen(True, "d2"), CHANGED),
        (_THERE, _MISSING, GONE),
        (_THERE, None, UNREACHABLE),
        (_MISSING, _MISSING, ABSENT),
        (_MISSING, _THERE, UNCOMPARED),
        (None, _MISSING, ABSENT),
        (None, _THERE, UNCOMPARED),
        (None, None, UNREACHABLE),
        (Seen(True), _THERE, UNCOMPARED),
        (_THERE, Seen(True), UNCOMPARED),
    ],
)
def test_the_status_compares_the_file_with_the_one_of_the_write(past, now, status):
    assert _one(past, now) == status


def test_a_removal_the_memory_tells_is_not_a_loss():
    text = "scripts run daily. We removed src/a.py because it leaked."
    assert _one(_THERE, _MISSING, text) == REMOVAL_TOLD
    assert _one(_THERE, _THERE, text) == SAME


@pytest.mark.parametrize(
    ("text", "told"),
    [
        ("src/a.py was deleted in March.", True),
        ("On a supprimé src/a.py hier.", True),
        ("src/a.py n'existe plus.", True),
        ("Moved src/a.py to src/b.py", True),
        ("src/a.py no longer runs", True),
        ("We removed the old cache. src/a.py holds the new one.", False),
        ("- removed the cache\n- src/a.py holds the new one", False),
        ("The movie list is in src/a.py", False),
        ("Nothing here was removed", False),
        ("src/a.py calls src/remove_user.py", False),
        ("We removed src\\a.py", True),
    ],
)
def test_a_removal_is_told_in_the_sentence_that_cites_the_file(text, told):
    assert tells_removal(text, "src/a.py") is told


@pytest.mark.parametrize(
    ("base_dir", "recorded", "expected"),
    [("/asked", True, "/asked"), ("", True, "/write"), ("", False, "/memory")],
)
def test_the_root_is_the_asked_one_then_the_write_one(base_dir, recorded, expected):
    roots = []

    def look(_path, root):
        roots.append(root)
        return _THERE

    past = {"src/a.py": CitedFile("/write", _THERE)} if recorded else {}
    file_statuses(
        _TEXT, ["src/a.py"], past, look, base_dir=base_dir, default_root="/memory"
    )
    assert roots == [expected]


def test_no_root_known_gives_the_look_an_empty_one():
    roots = []
    file_statuses(_TEXT, ["src/a.py"], {}, lambda _path, root: roots.append(root))
    assert roots == [""]


def test_with_status_sorts_and_keeps_only_the_wanted():
    statuses = {"b": GONE, "a": GONE, "c": SAME, "d": ABSENT}
    assert with_status(statuses, GONE) == ["a", "b"]
    assert with_status(statuses, GONE, ABSENT) == ["a", "b", "d"]


def test_the_reader_is_told_what_changed_and_what_went_and_nothing_else():
    now = {"a.py": _THERE, "b.py": Seen(True, "d2"), "c.py": _MISSING, "d.py": None}
    recorded = {path: CitedFile("/repo", _THERE) for path in now}
    text = "a.py b.py c.py d.py"
    found = changed_since(
        text, recorded, lambda path, root: now[path] if root == "/repo" else None
    )
    assert found == {"changed": ["b.py"], "gone": ["c.py"]}
    assert changed_since(text, {"a.py": recorded["a.py"]}, lambda *_: _THERE) == {}


@pytest.mark.parametrize(
    ("then", "told"), [(_THERE, {"gone": ["src/a.py"]}), (_MISSING, {})]
)
def test_a_removal_word_hides_no_loss_from_the_reader(then, told):
    """Only the state of the write says whether there was something to lose."""
    recorded = {"src/a.py": CitedFile("/repo", then)}
    text = "We moved the loop into src/a.py."
    assert changed_since(text, recorded, lambda *_: _MISSING) == told
