"""A candidate is a task when its tests fail before, pass after, and stay stable."""

import subprocess
import sys

import pytest

from benchmarks.history.tasks.mine import find_candidates
from benchmarks.history.tasks.suite import Suite, run_tests
from benchmarks.history.tasks.validate import Judged, NotATaskError, judge, validate
from tests_py.benchmarks.history_tasks_repo import CUT, make_shop


def test_the_two_lists():
    before = {"a": "failed", "b": "passed", "c": "passed", "d": "skipped"}
    after = {"a": "passed", "b": "passed", "c": "failed", "d": "passed", "e": "passed"}

    assert judge([before] * 3, [after] * 3) == Judged(("a", "d", "e"), ("b",))


@pytest.mark.parametrize(
    ("before", "after", "why"),
    [
        ([{}], [{}], "do not run"),
        ([{"a": "failed"}], [{"a": "failed"}], "do not run"),
        ([{"a": "passed"}], [{"a": "passed"}], "no test goes"),
        (
            [{"a": "failed", "b": "passed"}, {"a": "failed", "b": "failed"}],
            [{"a": "passed", "b": "passed"}] * 2,
            "flaky",
        ),
    ],
)
def test_what_is_not_a_task(before, after, why):
    with pytest.raises(NotATaskError, match=why):
        judge(before, after)


def _can_unshare():
    try:
        done = subprocess.run(["unshare", "-n", "true"], check=False)
    except FileNotFoundError:
        return False
    return done.returncode == 0


needs_unshare = pytest.mark.skipif(
    not _can_unshare(), reason="unshare -n is refused here (it needs root on Linux)"
)


@needs_unshare
def test_a_real_fix_is_judged_by_its_own_tests(tmp_path):
    shop = make_shop(tmp_path / "shop")
    found, _ = find_candidates(tmp_path / "shop", shop["cut"], CUT, "HEAD")
    suite = Suite(sys.prefix, ("-p", "no:cacheprovider"))

    judged = validate(tmp_path / "shop", found[0], suite, tmp_path / "work")

    assert judged == Judged(
        ("tests/test_cart.py::test_total_is_the_sum",),
        ("tests/test_cart.py::test_total_is_a_number",),
    )


@needs_unshare
def test_there_is_no_network_and_each_outcome_is_read(tmp_path):
    (tmp_path / "test_it.py").write_text(
        "import os, pathlib, socket, pytest\n"
        "def test_net():\n    socket.create_connection(('127.0.0.1', 9), 1)\n"
        "def test_home():\n    assert os.listdir(pathlib.Path.home()) == []\n"
        "def test_skip():\n    pytest.skip()\n"
        "@pytest.mark.xfail\ndef test_expected():\n    assert 0\n"
        "@pytest.fixture\ndef broken():\n    yield\n    assert 0\n"
        "def test_teardown(broken):\n    pass\n",
        encoding="utf-8",
    )

    found = run_tests(tmp_path, Suite(sys.prefix), ["test_it.py"])

    assert {name.split("::")[1]: outcome for name, outcome in found.items()} == {
        "test_net": "failed",
        "test_home": "passed",
        "test_skip": "skipped",
        "test_expected": "skipped",
        "test_teardown": "failed",
    }


@needs_unshare
def test_a_file_that_cannot_be_collected_does_not_hide_the_others(tmp_path):
    (tmp_path / "test_broken.py").write_text("import absent_module\n", encoding="utf-8")
    (tmp_path / "test_sound.py").write_text("def test_ok():\n    pass\n", "utf-8")
    suite = Suite(sys.prefix)

    found = run_tests(tmp_path, suite, ["test_broken.py", "test_sound.py"])

    assert found == {"test_sound.py::test_ok": "passed"}
