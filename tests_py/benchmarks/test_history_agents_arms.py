"""The arms on a tiny repository: what each one gives, and what it must not."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

import pytest

from benchmarks.history.agents import run_arms, session
from benchmarks.history.agents.arms import ARMS, note
from benchmarks.history.agents.session import Limits
from benchmarks.history.agents.tasks import read_repo, read_tasks
from benchmarks.history.tasks import trees
from tests_py.benchmarks.history_agents_bench import write_bench, write_export

# A stand-in for the client: it sends the prompt to the hook the way the client
# does, looks for what must be hidden, repairs the cart and prints a result line.
_CLIENT = """#!/bin/bash
event='{"hook_event_name":"UserPromptSubmit","session_id":"s","cwd":"/work/repo",'
event+='"prompt":"The stock page shows a negative count."}'
"$CLAUDE_CODE_SHELL_PREFIX" /private/hook.sh <<< "$event" >&2
"$CLAUDE_CODE_SHELL_PREFIX" 'ls -A /private /tmp; ls /home; env' > seen.txt 2>&1
sed -i 's: / 100::' shop/cart.py
echo '{"type":"result","subtype":"success","total_cost_usd":0.01,"num_turns":1}'
"""


def _may_enclose() -> bool:
    probe = ["unshare", "--mount", "--pid", "--fork", "--net", "true"]
    return bool(shutil.which("unshare")) and not subprocess.run(probe).returncode


needs_root = pytest.mark.skipif(
    os.name != "posix" or not _may_enclose(), reason="needs root and unshare"
)


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    folder = tmp_path_factory.mktemp("bench")
    bench = write_bench(folder / "tiny")
    export = write_export(folder / "export")
    repo, tasks = read_repo(bench), read_tasks(bench)
    return run_arms.prepare(repo, tasks, folder / "out", export, None)


def _files(tree: Path) -> dict[str, bytes]:
    found = (path for path in tree.rglob("*") if path.is_file())
    kept = {str(p.relative_to(tree)): p.read_bytes() for p in found}
    return {name: data for name, data in kept.items() if not name.startswith(".git/")}


def _log(tree: Path) -> list[str]:
    return trees.git(tree, "log", "--format=%s").decode().splitlines()


def test_every_arm_starts_from_the_same_tree_and_settings(setup, tmp_path):
    arms = [arm for arm in ARMS if arm != "cortex"]  # it needs an installed product
    made = {arm: ARMS[arm](setup, setup.tasks[0], tmp_path / arm) for arm in arms}
    base = tmp_path / "base"
    trees.unpack(setup.tasks[0].base_tar, base)
    for workspace in made.values():
        assert _files(workspace.tree) == _files(base)
        assert trees.git(workspace.tree, "status", "--porcelain") == b""
    settings = {(w.private / "settings.json").read_text() for w in made.values()}
    assert len(settings) == 1


def test_only_the_arms_with_a_past_hold_one(setup, tmp_path):
    none = ARMS["none"](setup, setup.tasks[0], tmp_path / "none")
    git = ARMS["git"](setup, setup.tasks[0], tmp_path / "git")
    assert len(_log(none.tree)) == 1
    assert _log(git.tree) == [
        "work since 2026-06-30",
        "fix(stock): never return a negative count",
        "feat: a cart",
    ]
    assert trees.git(git.tree, "remote") == b""


def test_a_ticket_written_after_the_cut_is_not_given(setup):
    assert [file.name for file in setup.tickets.iterdir()] == ["7.md"]


def test_the_irrelevant_arm_borrows_from_other_tasks_only(setup, tmp_path):
    made = ARMS["irrelevant"](setup, setup.tasks[0], tmp_path / "made")
    others = json.loads((made.private / "other_statements.json").read_text("utf-8"))
    assert others == [setup.tasks[1].statement]


def test_the_arms_with_a_past_are_told_the_same(setup):
    assert note(setup, "git") == note(setup, "history") == note(setup, "irrelevant")
    assert "/work/tickets" not in note(setup, "none")


@needs_root
def test_the_scoring_says_no_to_the_base_and_yes_to_the_fix(setup, capsys):
    assert run_arms.check_scoring(setup.repo, setup.tasks[:1], 1) == 0
    assert "ok" in capsys.readouterr().out


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Install a script in the place of the client."""

    def install(text: str) -> None:
        path = tmp_path / "bin" / "claude"
        path.parent.mkdir()
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)
        monkeypatch.setattr(session, "_claude", lambda: path)

    return install


@needs_root
def test_a_run_from_the_workspace_to_the_score(setup, client):
    client(_CLIENT)
    out, limits = setup.memory.runtime.parents[1], Limits("m", 5, 1.0)
    row = run_arms.play(setup, "history", setup.tasks[0], 0, limits, out)
    assert (row["error"], row["solved"], row["leaks"]) == ("", True, [])
    assert row["shown"][0]["source"].startswith("commit:")
    assert row["shown"][0]["check"] == "holds"
    patch = (out / "patches" / f"{row['transcript']}.patch").read_text("utf-8")
    assert "+/private:" in patch and "hook.sh" not in patch
    assert "CORTEX_CLAUDE_DIR" not in patch


@needs_root
def test_the_irrelevant_arm_shows_as_many_facts_about_something_else(setup, client):
    client(_CLIENT)
    out, limits = setup.memory.runtime.parents[1], Limits("m", 5, 1.0)
    shown = {
        arm: run_arms.play(setup, arm, setup.tasks[0], 0, limits, out)["shown"]
        for arm in ("history", "irrelevant")
    }
    history, other = ([f["source"] for f in facts] for facts in shown.values())
    assert len(history) == len(other) == 1
    assert history != other


@needs_root
def test_a_run_that_dies_twice_is_an_error_at_its_full_price(setup, client):
    client("#!/bin/bash\nexit 1\n")
    out, limits = setup.memory.runtime.parents[1], Limits("m", 5, 1.0)
    row = run_arms.play(setup, "git", setup.tasks[0], 1, limits, out)
    assert row["error"] and not row["solved"]
    assert (row["attempts"], row["cost_usd"]) == (2, 2.0)


@needs_root
def test_a_plan_with_nothing_left_stops_all_and_records_nothing(
    setup, client, tmp_path
):
    refused = '{"type":"result","subtype":"success","is_error":true,"num_turns":1,'
    refused += '"total_cost_usd":0,"result":"You have hit your session limit"}'
    client(f"#!/bin/bash\necho '{refused}'\n")
    for name in ("transcripts", "patches"):
        (tmp_path / name).mkdir()
    left = run_arms.play_all(
        setup, ["none", "git"], setup.tasks[:1], 2, Limits("m", 5, 1.0), 99, 1, tmp_path
    )
    assert left == 4
    assert not (tmp_path / "results.jsonl").exists()
    assert len(list((tmp_path / "transcripts").glob("*.jsonl"))) == 1


def test_a_run_waits_for_the_budget_the_others_hold():
    purse = run_arms.Purse(budget=2.5, spent=0.5)
    assert purse.reserve(1.0) and purse.reserve(1.0)
    with ThreadPoolExecutor(1) as pool:
        third = pool.submit(purse.reserve, 1.0)
        purse.give_back(0.9)
        assert not wait([third], timeout=0.1).done  # 0.9 is free, 1.0 is asked
        purse.give_back(0.9)
        assert third.result(timeout=5)
    purse.give_back(0.0)
    assert not purse.reserve(1.0)
