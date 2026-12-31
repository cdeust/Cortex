"""Nothing is sealed unless its archives judge again as they did."""

import json
import sys

import pytest

from benchmarks.history.tasks import seal
from benchmarks.history.tasks.freeze import write_repository
from benchmarks.history.tasks.mine import find_candidates
from benchmarks.history.tasks.suite import PASSED
from tests_py.benchmarks.history_tasks_repo import CUT, make_shop

OLD = "tests/test_cart.py::test_total_is_a_number"
NEW = "tests/test_cart.py::test_total_is_the_sum"


@pytest.fixture
def bench(tmp_path, monkeypatch):
    """One frozen task, and a runner that reads the tree instead of running it."""
    done = make_shop(tmp_path / "shop")
    found, _ = find_candidates(tmp_path / "shop", done["cut"], CUT, "HEAD")
    config = {
        "name": "one", "url": "u", "cut_date": CUT, "cut_sha": done["cut"],
        "python": "3", "install": [], "test_prefix": [], "env_vars": {},
        "env": sys.prefix, "clone": str(tmp_path / "shop"),
    }  # fmt: skip
    settled = {
        "statement": "s", "fail_to_pass": [NEW], "pass_to_pass": [OLD],
        "origin": "written", "names": [],
    }  # fmt: skip
    (tmp_path / "one" / "work").mkdir(parents=True)
    write_repository(tmp_path / "one", config, [(found[0], settled)])

    def run(tree, _suite, _targets):
        fixed = "+ 1" not in (tree / "shop/cart.py").read_text("utf-8")
        return {OLD: PASSED, NEW: PASSED if fixed else "failed"}

    monkeypatch.setattr(seal, "run_tests", run)
    return tmp_path


def _main(bench, monkeypatch):
    out = bench / "frozen.json"
    monkeypatch.setattr(sys, "argv", ["seal", str(bench), "one", "--out", str(out)])
    return seal.main(), out


def test_a_list_that_replays_is_sealed(bench, monkeypatch):
    status, out = _main(bench, monkeypatch)

    assert status == 0
    assert json.loads(out.read_text("utf-8"))["repositories"][0]["tasks"] == 1


def test_a_task_that_does_not_replay_stops_the_seal(bench, monkeypatch, capsys):
    listed = bench / "one/hidden/tasks.jsonl"
    text = listed.read_text("utf-8")
    listed.write_text(text.replace("test_total_is_a_number", "gone"), "utf-8")

    status, out = _main(bench, monkeypatch)

    assert status == 1
    assert not out.exists()
    assert "one:1" in capsys.readouterr().out
