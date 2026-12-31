"""The agent that reads a history once: what it is sent, kept, and paid for."""

from __future__ import annotations

import json
import re
import sys

import pytest

from mcp_server.core.history_model import parse_fact
from scripts import history_distill as distill
from tests_py._history_repo import FIX, HistoryRepo, export_tickets, ticket

_QUOTE = "the server closes idle connections after a minute."


class FakeAgent:
    """Stands for ``claude -p``: no network, and every prompt is kept."""

    def __init__(self, quote: str = _QUOTE) -> None:
        self.prompts: list[str] = []
        self.quote = quote

    def __call__(self, prompt: str, model: str) -> dict:
        self.prompts.append(prompt)
        numbers = re.findall(r'<event number="(\d+)" kind="commit"', prompt)
        found = re.search(r'number="(\d+)"[^>]*>\nTEXT:\nfix: retry', prompt)
        rows = [
            {"event": int(number), "kind": "pitfall", "claim": "Retry the upload.",
             "when": "sending a file", "quote": self.quote, "why": "", "files": []}
            for number in ([found[1]] if found else numbers[:1])
        ]  # fmt: skip
        return {"result": json.dumps(rows), "total_cost_usd": 0.25}


@pytest.fixture
def repo(tmp_path) -> HistoryRepo:
    repo = HistoryRepo(tmp_path / "repo")
    repo.with_fix()
    return repo


def _run(repo, tmp_path, monkeypatch, capsys, agent, *more: str) -> tuple[dict, dict]:
    """The facts per event of the file written, and the count printed."""
    out = tmp_path / "facts.jsonl"
    monkeypatch.setattr(distill, "ask_claude", agent)
    argv = ["history_distill.py", str(repo.root), "--out", str(out), *more]
    monkeypatch.setattr(sys, "argv", argv)
    assert distill.main() == 0
    lines = out.read_text("utf-8").split("\n")
    rows = [json.loads(line) for line in lines if line]
    printed = json.loads(capsys.readouterr().out)
    return {row["source"]: row["facts"] for row in rows}, printed


@pytest.fixture
def run(repo, tmp_path, monkeypatch, capsys):
    return lambda agent, *more: _run(repo, tmp_path, monkeypatch, capsys, agent, *more)


def test_every_event_read_is_listed_with_what_was_kept(repo, run):
    found, count = run(FakeAgent(), "--model", "agent-1")
    fix = f"commit:{repo.git('rev-parse', 'HEAD')}"
    assert len(found) == count["events"] == 2
    assert [len(texts) for source, texts in found.items() if source != fix] == [0]
    (text,) = found[fix]
    fact = parse_fact(text)
    assert (fact.quote, fact.origin, fact.paths) == (
        _QUOTE, "agent-1", ("src/client.py",),
    )  # fmt: skip
    assert fact.anchors and count["cost_usd"] == 0.25


def test_the_file_is_what_the_reader_takes(repo, run, tmp_path, monkeypatch):
    run(FakeAgent(), "--model", "agent-1")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo.root))
    result = repo.ingest(facts_path=str(tmp_path / "facts.jsonl"))
    assert (result["origins"], result["refused"]) == ({"agent-1": 1}, 0)


def test_words_that_are_not_in_the_event_are_refused_and_counted(run):
    found, count = run(FakeAgent("the server closes idle links after a minute."))
    assert (count["facts"], count["refused"]) == (0, 1)
    assert not any(found.values())


def test_a_second_run_pays_nothing_and_gives_the_same_file(run, tmp_path):
    first, _count = run(FakeAgent())
    before = (tmp_path / "facts.jsonl").read_bytes()
    again = FakeAgent()
    assert run(again)[0] == first
    assert again.prompts == []
    assert (tmp_path / "facts.jsonl").read_bytes() == before


def test_a_run_stopped_while_it_saves_an_answer_resumes(run, tmp_path, monkeypatch):
    real = type(tmp_path).replace

    def stop(path, target):
        raise KeyboardInterrupt

    monkeypatch.setattr(type(tmp_path), "replace", stop)
    with pytest.raises(KeyboardInterrupt):
        run(FakeAgent())
    monkeypatch.setattr(type(tmp_path), "replace", real)
    again = FakeAgent()
    assert run(again)[1]["facts"] == 1
    assert len(again.prompts) == 1


def test_an_answer_that_cannot_be_read_leaves_its_events_to_the_rules(run):
    def silent(_prompt: str, _model: str) -> dict:
        return {"result": "I cannot do that.", "total_cost_usd": 0.1}

    found, count = run(silent)
    assert (found, count["unread_batches"], count["facts"]) == ({}, 1, 0)


def test_the_agent_is_sent_no_address_no_name_and_nothing_later(repo, run, tmp_path):
    line = '__author__ = "jane@example.com"\nupload = 1\n'
    people = f"{FIX}\nCo-Authored-By: Jane Roe <jane@example.com>"
    repo.commit_files(people, {"src/more.py": line})
    late = "2026-02-03T00:00:00+00:00"
    repo.commit("fix: LATER", late, src__late_py="1\n")
    folder = export_tickets(
        tmp_path / "gh",
        ticket(1, "Seen by jane@example.com on a slow link."),
        ticket(2, "LATER than the cut.", late),
    )
    agent = FakeAgent()
    run(agent, "--before", "2026-02-01", "--tickets", folder)
    sent = "".join(agent.prompts)
    assert "Seen by" in sent and "upload = 1" in sent
    assert "Jane" not in sent and "example.com" not in sent and "LATER" not in sent


def test_only_the_start_of_a_large_patch_is_cleaned_and_sent(repo, run, monkeypatch):
    lines = "".join(f"value_{n} = {n}\n" for n in range(20_000))
    repo.commit("add the table of values", src__table_py=lines)
    seen, real = [], distill.cleaned
    monkeypatch.setattr(
        distill, "cleaned", lambda text: seen.append(text) or real(text)
    )
    agent = FakeAgent()
    run(agent)
    assert "value_1 = 1" in agent.prompts[0] and "value_9999" not in agent.prompts[0]
    assert max(map(len, seen)) <= 18_000


def test_the_agent_has_no_tool_and_no_setting(monkeypatch):
    seen = {}

    class Done:
        returncode, stdout, stderr = 0, '{"result": "[]", "total_cost_usd": 0}', ""

    def run(argv, **options):
        seen.update(options, argv=argv)
        return Done

    monkeypatch.setattr(distill.subprocess, "run", run)
    assert distill.ask_claude("the prompt", "agent-1")["result"] == "[]"
    argv = seen["argv"]
    assert argv[argv.index("--tools") + 1] == ""
    assert {"--safe-mode", "--strict-mcp-config"} <= set(argv)
    assert seen["input"] == "the prompt" and "the prompt" not in argv


def test_a_call_that_fails_stops_the_run(monkeypatch):
    class Done:
        returncode, stdout, stderr = 1, "", "not signed in"

    monkeypatch.setattr(distill.subprocess, "run", lambda *_a, **_k: Done)
    with pytest.raises(RuntimeError, match="not signed in"):
        distill.ask_claude("p", "agent-1")
