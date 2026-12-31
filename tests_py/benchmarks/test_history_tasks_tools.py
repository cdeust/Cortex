"""The tools of a repository are read where its own tree pins them."""

import json

import pytest

from benchmarks.history.tasks.environment import RECIPES
from benchmarks.history.tasks.suite import Suite
from benchmarks.history.tasks.tools import passes, pinned
from tests_py.benchmarks.history_tasks_repo import commit, git
from tests_py.benchmarks.test_history_tasks_validate import needs_unshare

_FILE, _DATE = ".pre-commit-config.yaml", "2026-01-01T00:00:00Z"
_TOOLS = {"ruff": [_FILE, r"ruff-pre-commit\s+rev: v(\S+)"]}


def _pin(version: str) -> dict[str, str]:
    return {_FILE: f"- repo: https://x.org/ruff-pre-commit\n  rev: v{version}\n"}


@pytest.fixture
def root(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    return tmp_path


def test_the_version_is_the_one_of_the_tree_asked_about(root):
    old = commit(root, "pin a linter", _DATE, _pin("0.4.8"))
    new = commit(root, "raise it", _DATE, _pin("0.5.0"))

    assert pinned(root, old, _TOOLS) == ["ruff==0.4.8"]
    assert pinned(root, new, _TOOLS) == ["ruff==0.5.0"]


def test_a_tree_that_pins_no_tool_demands_none(root):
    sha = commit(root, "no linter", _DATE, {"a.py": "A = 1\n"})

    assert pinned(root, sha, _TOOLS) == []


@needs_unshare
@pytest.mark.parametrize(("command", "good"), [("true", True), ("false", False)])
def test_a_check_is_good_when_its_command_is(tmp_path, command, good):
    assert passes(tmp_path, Suite("/usr"), tmp_path, command) is good


def test_a_recipe_with_checks_says_where_its_tools_are_pinned():
    recipes = json.loads(RECIPES.read_text("utf-8")).values()
    pins = [pin for recipe in recipes for pin in recipe.get("tools", {}).values()]

    assert pins and all(len(pin) == 2 for pin in pins)
    assert all("tools" in recipe for recipe in recipes if "checks" in recipe)
