"""A file is announced next to another only when enough commits joined them."""

from __future__ import annotations

from mcp_server.core.history_cochange import MAX_FILES, co_changes

_ALIVE = frozenset({"a.py", "b.py", "c.py", *(f"f{n}.py" for n in range(40))})


def _rules(*commits: tuple[str, ...]) -> dict:
    named = [(f"commit:{at}", paths) for at, paths in enumerate(commits)]
    return {
        path: [(r.other, r.count, r.total, r.last_source) for r in rules]
        for path, rules in co_changes(named, _ALIVE).items()
    }


def test_three_joint_commits_make_a_rule_and_name_the_latest():
    joined = [("a.py", "b.py")] * 3
    assert _rules(("a.py",), *joined) == {
        "a.py": [("b.py", 3, 4, "commit:1")],
        "b.py": [("a.py", 3, 3, "commit:1")],
    }


def test_two_are_a_coincidence():
    assert _rules(("a.py", "b.py"), ("a.py", "b.py")) == {}


def test_a_file_that_changes_mostly_alone_announces_nothing():
    alone = [("a.py",)] * 4
    assert _rules(*[("a.py", "b.py")] * 3, *alone) == {
        "b.py": [("a.py", 3, 3, "commit:0")]
    }


def test_a_mass_edit_ties_nothing():
    mass = ("a.py", "b.py", *(f"f{n}.py" for n in range(MAX_FILES - 1)))
    assert _rules(*[mass] * 3) == {}


def test_a_file_that_is_gone_is_not_announced():
    assert _rules(*[("a.py", "gone.py")] * 3) == {}


def test_a_path_listed_twice_counts_once():
    assert _rules(*[("a.py", "b.py", "a.py")] * 2) == {}
