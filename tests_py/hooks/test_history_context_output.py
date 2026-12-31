"""What the hook writes: one line per fact, one JSON object for the host."""

from __future__ import annotations

import io
import json
import sys

import pytest

from mcp_server.core.history_check import HOLDS, CheckResult
from mcp_server.core.history_model import HistoryFact
from mcp_server.core.history_rank import Match
from mcp_server.hooks import history_context as hook
from mcp_server.hooks.stdin_event import HookStdinDecodeError
from tests_py._history_repo import TASK, HistoryRepo


@pytest.mark.parametrize(
    ("source", "more", "expected"),
    [
        (
            f"commit:{'a' * 40}",
            {"when": "The link is slow.", "why": "The server closes it."},
            "- pitfall: Retry the upload. Applies when: The link is slow. "
            'Why, in its words: "The server closes it." '
            "[commit aaaaaaaaaaaa, 2026-01-05; checked]",
        ),
        (
            f"doc:docs/uploads: v2@final.md@{'b' * 40}",
            {},
            "- pitfall: Retry the upload. Why: reason unknown. "
            "[doc docs/uploads: v2@final.md, 2026-01-05; checked]",
        ),
        (
            "issue:1234567890123",
            {},
            "- pitfall: Retry the upload. Why: reason unknown. "
            "[issue 1234567890123, 2026-01-05; checked]",
        ),
    ],
)
def test_a_fact_is_one_line_that_names_its_source(source, more, expected):
    fact = HistoryFact(
        kind="pitfall",
        claim="Retry the upload.",
        quote="retry the upload",
        source=source,
        date="2026-01-05T10:00:00Z",
        **more,
    )
    match = Match(fact, score=1.0, words=(), paths=())
    assert hook.render(match, CheckResult(HOLDS, "checked")) == expected


@pytest.fixture
def host(monkeypatch, capsys):
    """Give the hook what the host writes; return what it prints on each stream."""

    def call(written: bytes) -> tuple[str, str]:
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(written)))
        hook.main()
        return capsys.readouterr()

    return call


def test_the_host_gets_the_context_for_its_event(tmp_path, monkeypatch, host):
    repo = HistoryRepo(tmp_path / "repo")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo.root))
    monkeypatch.delenv("CLAUDE_PROJECT_ROOT", raising=False)
    repo.with_fix()
    event = {"hook_event_name": "UserPromptSubmit", "prompt": TASK}
    event["cwd"] = str(repo.root)
    asked = json.dumps({**event, "session_id": f"{tmp_path} host"}).encode()
    assert host(asked) == ("", "")  # nothing was read yet
    repo.ingest()
    context = hook.process_event({**event, "session_id": f"{tmp_path} other"})
    assert "The upload was lost" in context
    printed, _errors = host(asked)
    assert json.loads(printed) == {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": context,
        }
    }


def test_no_event_is_silence_and_a_damaged_one_is_reported(host, capsys):
    assert host(b" \n") == ("", "")
    with pytest.raises(HookStdinDecodeError):
        host(b'{"prompt": "caf\xe9"}')
    printed, errors = capsys.readouterr()
    assert printed == ""
    assert errors.startswith("[cortex-history] Failed to decode event: ")
