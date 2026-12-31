"""Which commits after the cut could become tasks, and in which order."""

import json

import pytest

from benchmarks.history.tasks.build import ordered
from benchmarks.history.tasks.draw import draw, passing
from benchmarks.history.tasks.mine import (
    Candidate,
    find_candidates,
    is_source,
    is_test_file,
    is_test_module,
)
from tests_py.benchmarks.history_tasks_repo import CUT, commit, make_shop


def test_only_a_fix_of_old_source_with_tests_is_a_candidate(tmp_path):
    shop = make_shop(tmp_path / "shop")

    found, dropped = find_candidates(tmp_path / "shop", shop["cut"], CUT, "HEAD")

    assert [c.sha for c in found] == [shop["fix"]]
    assert found[0].parent == shop["docs"]
    assert found[0].source == ("shop/cart.py",)
    assert found[0].tests == ("tests/test_cart.py",)
    assert dropped == {
        "no test module": 1,
        "no source file of the cut": 1,
        "too many source files": 1,
    }


def test_a_commit_dated_before_the_cut_is_dropped(tmp_path):
    shop = make_shop(tmp_path / "shop")

    _found, dropped = find_candidates(
        tmp_path / "shop", shop["cut"], "2026-07-02T12:00:00+00:00", "HEAD"
    )

    assert dropped["written before the cut"] == 1


def test_a_long_patch_is_dropped(tmp_path):
    shop = make_shop(tmp_path / "shop")
    long = "".join(f"N{n} = {n}\n" for n in range(201))
    commit(
        tmp_path / "shop",
        "feat: numbers",
        "2026-07-05T00:00:00Z",
        {"shop/cart.py": long, "tests/test_cart.py": "import shop.cart\n"},
    )

    _found, dropped = find_candidates(tmp_path / "shop", shop["cut"], CUT, "HEAD")

    assert dropped["too many source lines"] == 1


@pytest.mark.parametrize(
    ("path", "source", "test", "module"),
    [
        ("pkg/a.py", True, False, False),
        ("pkg/schema.sql", True, False, False),
        ("pkg/testing/kit.py", True, False, False),
        ("pkg/tests/test_a.py", False, True, True),
        ("pkg/tests/data.json", False, True, False),
        ("a_test.py", False, True, True),
        ("conftest.py", False, True, False),
        ("docs/conf.py", False, False, False),
        ("CHANGELOG.md", False, False, False),
        (".github/workflows/ci.yml", False, False, False),
        ("releasenotes/notes/a.yaml", False, False, False),
    ],
)
def test_roles_of_paths(path, source, test, module):
    assert (is_source(path), is_test_file(path), is_test_module(path)) == (
        source,
        test,
        module,
    )


def _candidate(sha, date, message="x"):
    return Candidate(sha, "p", date, message, ("a.py",), ("test_a.py",), 1)


def test_the_order_is_the_same_whatever_the_order_of_the_input():
    drawn = [_candidate(f"{n:040x}", "2026-07-01T00:00:00Z") for n in range(20)]

    assert ordered(drawn, False) == ordered(drawn[::-1], False)
    assert ordered(drawn, False) != drawn


def test_months_take_turns_and_a_ticket_gives_one_task():
    july = [_candidate(f"{n:040x}", "2026-07-01T00:00:00Z") for n in range(5)]
    august = [_candidate("f" * 40, "2026-08-01T00:00:00Z")]
    twins = [_candidate(c * 40, "2026-09-01T00:00:00Z", "a (#7) (#9)") for c in "de"]

    drawn = ordered([*july, *august, *twins], True)

    assert [c.date[5:7] for c in drawn] == ["07", "08", "09", "07", "07", "07", "07"]


def test_the_draw_is_fixed_and_keeps_two_repositories_of_one_owner():
    names = ["a/1", "a/2", "a/3", "b/1"]

    drawn = draw(names)

    assert drawn == draw(reversed(names))
    assert sorted(name[0] for name in drawn) == ["a", "a", "b"]


def test_only_what_passed_every_criterion_is_drawn(tmp_path):
    screened = tmp_path / "screened.json"
    records = [{"repository": f"o/{n}"} for n in ("Good", "bad", "untried")]
    records.append({"repository": "o/out", "failed": "4 age"})
    screened.write_text(json.dumps(records), encoding="utf-8")
    for name, trial in (("good", {}), ("bad", {"failed": "9 suite"}), ("out", {})):
        (tmp_path / name / "work").mkdir(parents=True)
        config = tmp_path / name / "work" / "config.json"
        config.write_text(json.dumps({"trial": trial}), encoding="utf-8")

    assert passing(screened, tmp_path) == ["o/Good"]
