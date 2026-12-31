"""The arm with the installed product, on a stand-in for the product."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from benchmarks.history.agents import run_arms, session
from benchmarks.history.agents.arms import ARMS
from benchmarks.history.agents.cortex_arm import (
    SERVER,
    TOOLS,
    Installed,
    read_use,
    trouble,
)
from benchmarks.history.agents.session import Limits
from benchmarks.history.agents.tasks import read_repo, read_tasks
from tests_py.benchmarks.history_agents_bench import write_bench, write_export

_HOOK = (
    "bash -c 'cat; id -u; env; ls /opt/cortex-release /home/claude; exit 0' #a.start"
)
_SERVER_COMMAND = "python3 /opt/cortex-release/scripts/launcher.py mcp_server"
_READY = "Cortex ready: PostgreSQL memory store, 28 memories; semantic search on."
_NOBODY = 65534  # source: Debian Policy 9.2.2, uid of the account `nobody`
# A stand-in for the client: it starts the hook the way the client does, then a
# command of the agent, and says what a client says of its servers.
_CLIENT = f"""#!/bin/bash
hook=$(head -1 /private/cortex/commands)
"$CLAUDE_CODE_SHELL_PREFIX" "$hook" <<< 'the event' > hook.txt
"$CLAUDE_CODE_SHELL_PREFIX" "eval 'cat; ls /private /opt/cortex-release'
$hook" < /dev/null > agent.txt 2>&1
echo '{{"type":"system","subtype":"init","mcp_servers":'\
'[{{"name":"{SERVER}","status":"connected"}}]}}'
echo '{{"type":"system","subtype":"hook_response","hook_event":"SessionStart",'\
'"stderr":"","exit_code":0,"stdout":"{{\\"systemMessage\\":\\"{_READY}\\"}}"}}'
echo '{{"type":"system","subtype":"hook_response","hook_event":"PostToolUse",'\
'"stderr":"","exit_code":1,"stdout":""}}'
echo '{{"type":"result","subtype":"success","total_cost_usd":0.01,"num_turns":1}}'
"""


def _may_enclose() -> bool:
    probe = ["unshare", "--mount", "--pid", "--fork", "--net", "true"]
    overlay = Path("/proc/filesystems")
    if os.name != "posix" or not shutil.which("unshare") or not overlay.exists():
        return False
    return "overlay" in overlay.read_text() and not subprocess.run(probe).returncode


needs_root = pytest.mark.skipif(
    not _may_enclose(), reason="needs root, unshare and overlayfs"
)


@pytest.fixture
def product(tmp_path) -> Installed:
    """A release with one hook and one server, and the HOME that installed it."""
    release, home = tmp_path / "release", tmp_path / "home"
    for name in (".claude-plugin", "skills", "commands", "claude-agents", "scripts"):
        (release / name).mkdir(parents=True)
    launcher = "${CLAUDE_PLUGIN_ROOT}/scripts/launcher.py"
    server = {"command": "python3", "args": [launcher, "mcp_server"]}
    hooks = {"SessionStart": [{"hooks": [{"type": "command", "command": _HOOK}]}]}
    manifest = json.dumps({"hooks": hooks, "mcpServers": {"cortex": server}})
    (release / ".claude-plugin/plugin.json").write_text(manifest, encoding="utf-8")
    for name in (".claude/plugins", ".claude/methodology"):
        (home / name).mkdir(parents=True)
    (home / ".claude/plugins/installed_plugins.json").write_text("{}")
    (home / ".claude/settings.json").write_text('{"enabledPlugins": {"p@m": true}}')
    (home / ".claude/methodology/telemetry.jsonl").write_text('{"op": "installed"}\n')
    return Installed(home, release)


@pytest.fixture
def setup(tmp_path, product):
    bench, export = write_bench(tmp_path / "b/tiny"), write_export(tmp_path / "export")
    repo = read_repo(bench)
    suite = replace(repo.suite, env_vars={**repo.suite.env_vars, "OTHER_STORE": "1"})
    repo = replace(repo, suite=suite)
    made = run_arms.prepare(repo, read_tasks(bench), tmp_path / "out", export, None)
    return replace(made, installed=product)


def test_it_is_the_git_arm_plus_what_the_plugin_declares(setup, tmp_path):
    git = ARMS["git"](setup, setup.tasks[0], tmp_path / "git")
    made = ARMS["cortex"](setup, setup.tasks[0], tmp_path / "cortex")
    commands = (made.private / "cortex/commands").read_text("utf-8").splitlines()
    assert commands == [_HOOK, _SERVER_COMMAND]
    before, after = (
        json.loads((one.private / "settings.json").read_text("utf-8"))
        for one in (git, made)
    )
    assert after["hooks"] == before["hooks"]
    assert after["enabledPlugins"] == {"p@m": True}
    assert made.binds[: len(git.binds)] == git.binds
    shown = {b.target for b in made.binds if b.target.startswith("/opt/cortex")}
    assert "/opt/cortex-release/skills" in shown
    assert not any(target.endswith(("release", "scripts")) for target in shown)


def test_the_arm_without_an_installed_product_is_refused(setup, tmp_path):
    with pytest.raises(ValueError, match="--installed"):
        ARMS["cortex"](
            replace(setup, installed=None), setup.tasks[0], tmp_path / "none"
        )


def _play(setup, tmp_path, monkeypatch, complete: str) -> tuple[dict, str]:
    """One run whose check of the product answers ``complete``; row and patch."""
    client = tmp_path / "bin/claude"
    client.parent.mkdir()
    client.write_text(_CLIENT, encoding="utf-8")
    client.chmod(0o755)
    monkeypatch.setattr(session, "_claude", lambda: client)
    check = tmp_path / "scripts"
    shutil.copytree(Path(run_arms.__file__).parent, check)
    served = f"import json; print(json.dumps({{'complete': {complete}}}))"
    (check / "cortex_check.py").write_text(served, encoding="utf-8")
    monkeypatch.setattr("benchmarks.history.agents.cortex_arm.HERE", check)
    subprocess.run(
        ["chown", "-R", f"{_NOBODY}:{_NOBODY}", str(setup.installed.home)], check=True
    )
    out, limits = tmp_path / "out", Limits("m", 5, 1.0)
    row = run_arms.play(setup, "cortex", setup.tasks[0], 0, limits, out)
    patch = (out / "patches" / f"{row['transcript']}.patch").read_text("utf-8")
    return row, patch


@needs_root
def test_a_hook_runs_beside_the_product_and_the_agent_does_not(
    setup, tmp_path, monkeypatch
):
    row, patch = _play(setup, tmp_path, monkeypatch, "True")
    assert row["error"] == ""
    assert row["cortex"]["served"] == {"complete": True}
    assert row["cortex"]["fired"] == ["start"]
    assert (
        row["cortex"]["telemetry"] == []
    )  # what the installation did is not the run's
    agent, hook = patch.split("diff --git")[1:3]
    assert "agent.txt" in agent and "hook.txt" in hook
    assert "+the event" in hook and f"+{_NOBODY}" in hook  # its input, its user
    assert "+scripts" in hook and "OTHER_STORE" not in hook
    assert "+skills" in agent and "OTHER_STORE=1" in agent  # as in every arm
    assert "+scripts" not in agent and "+cortex" not in agent
    assert ".oauth_token" not in hook and "+remote" not in hook


@needs_root
def test_a_product_that_is_not_complete_makes_the_run_a_failure(
    setup, tmp_path, monkeypatch
):
    row, _ = _play(setup, tmp_path, monkeypatch, "False")
    assert row["error"] == "the product was not complete before the run"
    assert not row["solved"]


_WHOLE = {
    "served": {"complete": True},
    "server": "connected",
    "hooks": [{"told_user": _READY}],
    "errors": "",
}


@pytest.mark.parametrize(
    ("changed", "said"),
    [
        ({}, ""),
        ({"served": {}}, "not complete"),
        ({"server": "failed"}, "was failed"),
        ({"hooks": [{"told_user": "Cortex not ready: no store"}]}, "did not say"),
        (
            {"hooks": [{"told_user": "Cortex ready: SQLite memory store"}]},
            "did not say",
        ),
        ({"errors": "Embedding fallback ENGAGED (x)"}, "without one of its models"),
        ({"errors": "re-ranking is DISABLED"}, "without one of its models"),
    ],
)
def test_a_run_without_the_whole_product_is_named(changed, said):
    found = trouble(_WHOLE | changed)
    assert said in found and bool(said) == bool(found)


def test_what_was_injected_and_asked_is_read_from_the_transcript(tmp_path):
    folder = tmp_path / "cortex"
    folder.mkdir()
    (folder / "served.json").write_text('{"complete": true}')
    (folder / "fired.log").write_text(f"check\n{_SERVER_COMMAND}\n")
    (folder / "errors.log").write_text("")
    context = {"hookSpecificOutput": {"additionalContext": "a memory"}}
    context = json.dumps(context | {"systemMessage": _READY})
    call = {"type": "tool_use", "id": "1", "name": f"{TOOLS}__recall", "input": {}}
    answer = {"type": "tool_result", "tool_use_id": "1", "content": "found"}
    hook = {"type": "system", "subtype": "hook_response", "stderr": "", "exit_code": 0}
    refusal = {"exit_code": 2, "stderr": "BLOCKED: a long comment", "stdout": ""}
    events = [
        {**hook, "hook_event": "SessionStart", "stdout": context},
        {**hook, "hook_event": "UserPromptSubmit", "stdout": ""},
        {**hook, "hook_event": "PreToolUse", **refusal},
        {"type": "assistant", "message": {"content": [call]}},
        {"type": "user", "message": {"content": [answer]}},
    ]
    use = read_use(iter(events), tmp_path)
    injected = [hook["injected"] for hook in use["hooks"]]
    assert injected == ["a memory", "BLOCKED: a long comment"]
    assert use["hooks"][0]["told_user"] == _READY
    assert use["calls"][0]["tool"] == f"{TOOLS}__recall"
    assert (use["calls"][0]["answer"], use["calls"][0]["error"]) == ('"found"', False)
    assert use["fired"] == ["mcp_server"]
