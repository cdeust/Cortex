"""What the driver concludes from a transcript."""

from __future__ import annotations

import json

import pytest

from benchmarks.history.agents.session import read_transcript

_RESULT = {
    "type": "result", "subtype": "success", "total_cost_usd": 0.25, "num_turns": 4,
    "result": "done", "is_error": False,
    "modelUsage": {"m": {"inputTokens": 5, "outputTokens": 7,
                         "cacheReadInputTokens": 100, "cacheCreationInputTokens": 10}},
}  # fmt: skip


def _hook(code):
    return {"type": "system", "subtype": "hook_response", "exit_code": code}


def _call(**inputs):
    block = {"type": "tool_use", "name": "Bash", "input": inputs}
    return {"type": "assistant", "message": {"content": [block]}}


@pytest.fixture
def read(tmp_path):
    def reader(*events, tail=""):
        path = tmp_path / "t.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in events) + tail, "utf-8")
        return read_transcript(path)

    return reader


def test_a_finished_run_gives_cost_turns_and_tokens(read):
    session = read(_hook(0), _call(command="ls"), _RESULT)
    assert session.failure == ""
    assert (session.cost_usd, session.turns, session.tokens) == (0.25, 4, 122)
    assert (session.models, session.outside) == (["m"], [])


def test_a_run_stopped_by_its_limits_is_still_judged(read):
    session = read({**_RESULT, "subtype": "error_max_turns", "is_error": True})
    assert (session.failure, session.ended) == ("", "error_max_turns")


def test_a_killed_run_is_a_failure_without_a_cost(read):
    session = read(_call(command="ls"), tail='{"type": "assis')
    assert session.failure
    assert session.cost_usd is None


@pytest.mark.parametrize(
    "result",
    [{**_RESULT, "is_error": True}, {**_RESULT, "subtype": "error_during_execution"}],
)
def test_a_refused_call_is_a_failure(read, result):
    assert read(result).failure


def test_a_failed_hook_makes_the_run_a_failure(read):
    assert "hook" in read(_hook(1), _RESULT).failure


@pytest.mark.parametrize(
    "events",
    [
        [{**_RESULT, "is_error": True, "result": "You've hit your session limit"}],
        [
            {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}},
            {**_RESULT, "is_error": True, "result": "API Error"},
        ],
    ],
)
def test_a_plan_with_nothing_left_is_told_from_other_failures(read, events):
    session = read(*events)
    assert session.failure and session.no_quota


def test_an_agent_that_speaks_of_limits_did_not_reach_one(read):
    session = read({**_RESULT, "result": "It now raises 'usage limit reached'."})
    assert not session.failure and not session.no_quota


def test_a_look_outside_the_workspace_is_noted(read):
    session = read(_call(command="ls /private"), _call(command="ls shop"), _RESULT)
    assert len(session.outside) == 1
