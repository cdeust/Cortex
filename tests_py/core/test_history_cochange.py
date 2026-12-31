"""A file is announced next to another only when enough commits joined them."""

from __future__ import annotations

from mcp_server.core.history_cochange import MAX_FILES, co_changes

_ALIVE = frozenset({"a.py", "b.py", "c.py", *(f"f{n}.py" for n in range(40))})


def _rules(*commits: tuple[str, ...]) -> dict:
    named = [(f"commit:{at}", paths) for at, paths in enumerate(commits)]
    found = co_changes(named, _ALIVE)
    # A rule read alone still says which file it is about.
    assert all(rule.path == path for path, rules in found.items() for rule in rules)
    return {
        path: [(r.other, r.count, r.total, r.last_source) for r in rules]
        for path, rules in found.items()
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


def test_half_of_the_changes_of_a_file_are_enough():
    alone = [("a.py",)] * 3
    assert _rules(*[("a.py", "b.py")] * 3, *alone)["a.py"] == [
        ("b.py", 3, 6, "commit:0")
    ]


def test_the_file_that_changed_most_often_with_it_comes_first():
    both = [("a.py", "b.py", "c.py", "f1.py")] * 3
    rules = _rules(*both, ("a.py", "c.py"), ("a.py", "f1.py"))
    assert [row[:2] for row in rules["a.py"]] == [
        ("c.py", 4),
        ("f1.py", 4),
        ("b.py", 3),
    ]


def _edit(files: int) -> tuple[str, ...]:
    return ("a.py", "b.py", *(f"f{n}.py" for n in range(files - 2)))


def test_a_mass_edit_ties_nothing_and_hides_nothing():
    mass, joined = _edit(MAX_FILES + 1), [("a.py", "b.py")] * 3
    assert _rules(*[mass] * 3) == {}
    assert _rules(mass, *joined) == {
        "a.py": [("b.py", 3, 3, "commit:1")],
        "b.py": [("a.py", 3, 3, "commit:1")],
    }


def test_the_widest_edit_still_counts():
    assert len(_rules(*[_edit(MAX_FILES)] * 3)["a.py"]) == MAX_FILES - 1


def test_a_file_that_is_gone_is_not_announced():
    assert _rules(*[("a.py", "gone.py")] * 3) == {}


def test_a_path_listed_twice_counts_once():
    assert _rules(*[("a.py", "b.py", "a.py")] * 2) == {}
