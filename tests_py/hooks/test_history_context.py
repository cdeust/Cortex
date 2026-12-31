"""The hook speaks once, only of what applies, and only of what still holds."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from mcp_server.core.history_rank import FactIndex
from mcp_server.core.history_recall import open_ledger
from mcp_server.hooks import history_context as hook
from mcp_server.infrastructure.config import METHODOLOGY_DIR
from mcp_server.infrastructure.history_ledger import ledger_dir, read_ledger
from tests_py._history_repo import LINE, TASK, HistoryRepo

_FIXED, _BESIDE = "src/client.py", "src/pool.py"
_STATE = METHODOLOGY_DIR / "hook-cooldowns" / "history_context.json"


@pytest.fixture
def repo(tmp_path, monkeypatch) -> HistoryRepo:
    """The repair of one file, and two files that change together."""
    repo = HistoryRepo(tmp_path / "repo")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo.root))
    monkeypatch.delenv("CLAUDE_PROJECT_ROOT", raising=False)
    for step in range(3):
        repo.commit(f"step {step}", src__pool_py=f"{step}\n", tests__pool_py=f"{step}")
    repo.with_fix()
    return repo


@pytest.fixture
def session(repo, tmp_path):
    return Session(repo, str(tmp_path))


class Session:
    """One session: what the hook adds to a prompt and to a tool call."""

    def __init__(self, repo: HistoryRepo, name: str) -> None:
        self.common = {"session_id": name, "cwd": str(repo.root)}

    def prompt(self, text: str) -> str:
        event = {"hook_event_name": "UserPromptSubmit", "prompt": text}
        return hook.process_event({**self.common, **event})

    def tool(self, path: object, name: str = "Read") -> str:
        return self.tool_with({"file_path": path}, name)

    def tool_with(self, inputs: object, name: str = "Read") -> str:
        event = {"hook_event_name": "PostToolUse", "tool_name": name}
        return hook.process_event({**self.common, **event, "tool_input": inputs})


def test_silence_without_a_ledger(session):
    assert session.prompt(TASK) == session.tool(_FIXED) == ""


def test_silence_without_a_project():
    assert hook.process_event({"hook_event_name": "UserPromptSubmit"}) == ""


def test_a_prompt_gets_the_fact_with_its_reason_and_its_source(repo, session):
    repo.ingest()
    said = session.prompt(TASK)
    sha = repo.git("rev-parse", "HEAD")
    assert "The upload was lost because the server closes idle" in said
    assert f"[commit {sha[:12]}, 2026-01-05; still in {_FIXED}: {LINE.strip()}]" in said


def test_a_prompt_about_something_else_gets_nothing(repo, session):
    repo.ingest()
    assert session.prompt("translate the documentation to French") == ""


def test_a_source_is_shown_once_per_session(repo, session):
    repo.ingest()
    assert session.prompt(TASK)
    assert session.prompt(TASK) == ""
    assert session.tool(_FIXED) == ""
    assert Session(repo, "another " + session.common["session_id"]).prompt(TASK)


def test_an_opened_file_brings_its_facts_that_fit_the_prompt(repo, session):
    repo.ingest()
    session.prompt("the upload")  # one word in common: silence so far
    assert session.tool(_FIXED) == ""
    other = Session(repo, "other " + session.common["session_id"])
    state = hook.SessionState(other.common["session_id"])
    state.task = TASK
    state.save()
    assert "The upload was lost" in other.tool(str(repo.root / _FIXED), "Edit")


def test_the_files_that_change_with_it_are_named_once(repo, session):
    repo.ingest()
    said = session.tool(_BESIDE)
    assert "usually also changed: tests/pool.py (3 of 3)" in said
    assert session.tool(_BESIDE) == session.tool(_BESIDE, "Edit") == ""
    assert session.tool(f"./{_BESIDE}") == session.tool(str(repo.root / _BESIDE)) == ""


def test_a_file_outside_the_project_or_another_tool_says_nothing(repo, session):
    repo.ingest()
    outside = repo.root.parent / _BESIDE
    outside.parent.mkdir()
    outside.write_text("x")
    for path in ("../src/pool.py", str(outside), "/etc/passwd", "", None, 3):
        assert session.tool(path) == ""
    assert session.tool(_BESIDE, "Bash") == ""


def test_a_call_about_no_file_of_the_project_leaves_no_trace(repo, session):
    repo.ingest()
    assert session.tool("/etc/passwd") == session.tool(_BESIDE, "Bash") == ""
    for inputs in ({}, None, _BESIDE, [_BESIDE]):
        assert session.tool_with(inputs) == ""
    state = hook.SessionState(session.common["session_id"])
    assert (state.task, state.sources, state.files) == ("", [], [])


def _rewrite(repo: HistoryRepo) -> None:
    repo.write(_FIXED, "def upload(connection):\n    return queue(connection)\n")


def _delete(repo: HistoryRepo) -> None:
    (repo.root / _FIXED).unlink()


def _revert(repo: HistoryRepo) -> None:
    repo.git("revert", "--no-edit", "HEAD")


def _amend(repo: HistoryRepo) -> None:
    repo.git("commit", "-q", "--amend", "-m", "other words")


@pytest.mark.parametrize("change", [_delete, _revert, _amend])
def test_a_fact_that_no_longer_holds_is_not_shown(repo, session, change):
    repo.ingest()
    change(repo)
    assert session.prompt(TASK) == session.tool(_FIXED) == ""


def test_a_fact_whose_line_was_rewritten_is_shown_with_a_warning(repo, session):
    repo.ingest()
    _rewrite(repo)
    said = session.prompt(TASK)
    assert "The upload was lost" in said
    assert f"may be outdated: the line it wrote in {_FIXED} was rewritten]" in said


def _with_repairs_of_one_file(repo: HistoryRepo) -> None:
    """The same file repaired for two other reasons, and other files besides."""
    for number, trouble in enumerate(("the token expires", "the header is empty")):
        code = f"def step_{number}():\n    return handle_case_{number}(attempts=3)\n"
        text = f"fix: handle it\n\nThe upload failed because {trouble}.\n"
        repo.commit(text, src__client_py=f"{LINE}\n{code}")
        text = f"fix: page {number}\n\nThe page was blank because of bug {number}.\n"
        repo.commit(text, **{f"src__page{number}_py": code})


def test_an_opened_file_brings_one_fact_the_closest_to_the_prompt(repo, session):
    _with_repairs_of_one_file(repo)
    repo.ingest()
    state = hook.SessionState(session.common["session_id"])
    state.task = "the upload failed when the token expires"  # near both repairs
    state.save()
    said = session.tool(_FIXED)
    assert "the token expires" in said
    assert said.count("- pitfall:") == 1


def test_a_fact_too_far_for_the_prompt_is_near_enough_for_its_file(repo, session):
    _with_repairs_of_one_file(repo)
    repo.ingest()
    vague = "the upload failed for several customers"
    assert session.prompt(vague) == ""
    assert "The upload failed because" in session.tool(_FIXED)


def test_the_words_of_an_opened_file_are_weighed_among_all_the_facts(repo):
    """Among the facts of one file, the words that they share weigh nothing."""
    _with_repairs_of_one_file(repo)
    repo.ingest()
    ledger = open_ledger(*read_ledger(ledger_dir(repo.root)))
    state = hook.SessionState("weighed")
    state.task = "the upload fails when the token expires"
    (first, *_rest) = hook._ranked(ledger, state, _FIXED)
    everywhere = FactIndex(ledger.facts).match(state.task)
    assert first.score == next(m.score for m in everywhere if m.fact == first.fact)
    assert all(_FIXED in m.fact.paths for m in hook._ranked(ledger, state, _FIXED))
    assert hook._ranked(ledger, state, "src/unknown.py") == []


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_the_start_of_the_prompt_is_kept_private(repo, session):
    repo.ingest()
    session.prompt(TASK)
    assert TASK in _STATE.read_text(encoding="utf-8")
    assert _STATE.stat().st_mode & 0o777 == 0o600
    assert _STATE.parent.stat().st_mode & 0o777 == 0o700


def test_the_state_keeps_no_secret_and_no_old_session(repo, session):
    repo.ingest()
    session.prompt("the login fails with password=hunter2hunter2 since today")
    assert "hunter2" not in _STATE.read_text(encoding="utf-8")
    for number in range(25):
        Session(repo, f"{session.common['session_id']} {number}").prompt("x")
    kept = json.loads(_STATE.read_text(encoding="utf-8"))
    assert len(kept) == 20 and session.common["session_id"] not in kept


def test_a_session_still_in_use_is_not_an_old_one(repo, session):
    repo.ingest()
    assert session.prompt(TASK)
    others = [f"{session.common['session_id']} {number}" for number in range(20)]
    for name in others[:-1]:
        Session(repo, name).prompt("x")
    session.prompt("x")
    Session(repo, others[-1]).prompt("x")  # one more than the file keeps
    assert session.prompt(TASK) == ""  # it was shown in this session


def test_a_prompt_without_text_is_no_task(repo, session):
    repo.ingest()
    event = {**session.common, "hook_event_name": "UserPromptSubmit"}
    assert hook.process_event(event) == ""
    kept = json.loads(_STATE.read_text(encoding="utf-8"))
    assert kept[session.common["session_id"]]["task"] == ""


def test_a_damaged_state_is_an_empty_one(repo, session):
    repo.ingest()
    session.prompt(TASK)
    _STATE.write_text("{", encoding="utf-8")
    assert session.prompt(TASK)


def _process(event: dict) -> str:
    done = subprocess.run(
        [sys.executable, "-m", "mcp_server.hooks.history_context"],
        input=json.dumps(event).encode(),
        env=dict(os.environ),
        capture_output=True,
        check=True,
    )
    return done.stdout.decode("utf-8")


def test_the_process_answers_the_host_or_prints_nothing(repo, session):
    event = {**session.common, "hook_event_name": "UserPromptSubmit", "prompt": TASK}
    assert _process(event) == ""
    repo.ingest()
    said = json.loads(_process(event))["hookSpecificOutput"]
    assert said["hookEventName"] == "UserPromptSubmit"
    assert "The upload was lost" in said["additionalContext"]
    assert _process(event) == ""
