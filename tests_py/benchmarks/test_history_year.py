"""The exam of the year: draw, paper, grade, and the judge's cases (ADR-1160)."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from benchmarks.history.year import bridge, paper
from benchmarks.history.year.draw import draw
from tests_py._history_repo import HistoryRepo

_SERVER = """
import json, sys
TOOL = {"name": "echo", "description": "Says it", "inputSchema": {}, "title": "no"}
for line in sys.stdin:
    asked = json.loads(line)
    if "id" not in asked:
        continue
    result = {"tools": [TOOL]}
    if asked["method"] == "tools/call":
        source = asked["params"]["arguments"]["source"]
        text = json.dumps({"events": [{"text": source}]})
        result = {"content": [{"type": "text", "text": text}]}
    print(json.dumps({"id": asked["id"], "result": result}), flush=True)
"""


def _key(count: int) -> list[dict]:
    return [
        {
            "source": f"commit:{n:040x}",
            "decision": f"d{n}",
            "question": f"q{n}",
            "hard": f"h{n}",
        }
        for n in range(count)
    ]


@pytest.fixture
def socket(tmp_path: Path) -> Iterator[str]:
    script, path = tmp_path / "server.py", str(tmp_path / "s")
    script.write_text(_SERVER)
    command = [bridge.__file__, "serve", path, "--", sys.executable, str(script)]
    running = subprocess.Popen(
        [sys.executable, *command], stdout=subprocess.PIPE, text=True
    )
    assert running.stdout is not None
    assert running.stdout.readline() == "ready\n"
    yield path
    running.terminate()
    assert running.wait(timeout=10) == 0
    running.stdout.close()


def test_the_draw_reads_commits_documents_and_tickets_of_the_year(tmp_path):
    repo = HistoryRepo(tmp_path / "project")
    repo.commit("Use one queue", **{"docs/adr/1.md": "We chose SQLite.\n"})
    repo.commit("Say how", **{"docs/guide.md": "Run it.\n"})
    tickets = tmp_path / "tickets"
    tickets.mkdir()
    issue = {"number": 4, "title": "Slow", "body": None, "created_at": "2026-05-02T1"}
    url = "https://api.github.com/repos/o/r/issues/4"
    said = [
        {"issue_url": url, "body": "Keep it", "user": {"type": "User"}},
        {"issue_url": url, "body": "Coverage", "user": {"type": "Bot"}},
    ]
    (tickets / "issues_1.json").write_text(json.dumps([issue]))
    (tickets / "comments_1.json").write_text(json.dumps(said))
    year = (str(repo.root), "p", "2000-01-01", "2100-01-01", 9)
    events = draw(*year, str(tickets))
    assert {e["text"].strip() for e in events} == {
        "Use one queue",
        "Say how",
        "We chose SQLite.",
        "Slow\n\n\n\nKeep it",
    }
    assert [e["n"] for e in events] == [1, 2, 3, 4]
    assert draw(*year, str(tickets)) == events
    assert draw(str(repo.root), "p", "2000-01-01", "2000-01-02", 9) == []


def test_a_paper_asks_no_question_twice_and_half_of_them_in_other_words():
    key = _key(9)
    key[3]["question"] = "q2"
    asked = paper.drawn(key, "p", 6)
    assert [r["form"] for r in asked] == ["question", "hard"] * 3
    assert len({r["question"] for r in paper.drawn(key, "p", 9)}) == 8
    assert paper.drawn(key, "p", 6) == asked


def test_only_the_decisions_a_reviewer_found_fair_are_asked():
    key = [{**record, "quote": "w"} for record in _key(3)]
    shown = paper.to_review(key)
    assert shown[2] == {
        **{"id": 3, "decision": "d2", "quote": "w"},
        **{"question": "q2", "hard": "h2"},
    }
    verdicts = [
        {"id": 1, "question": True, "hard": False},
        {"id": 3, "question": True, "hard": True},
    ]
    assert paper.fair(key, verdicts) == [key[2]]


def test_an_answer_that_names_the_event_counts_and_the_others_go_to_the_judge():
    asked = paper.drawn(_key(4), "p", 4)
    named = {"q": 1, "answer": "a", "sources": ["pr:3", asked[0]["source"][:19]]}
    late = {"q": 2, "answer": "b", "sources": ["pr:1"] * 6 + [asked[1]["source"]]}
    bare = {"q": 3, "answer": "c", "sources": ["commit:"]}
    found, left = paper.grade(asked, [named, late, bare])
    assert found == 1
    assert [(r["q"], len(r["returned"])) for r in left] == [(2, 7), (3, 1), (4, 0)]


@pytest.mark.parametrize(
    ("named", "event", "same"),
    [
        ("pr:41", "pr:41", True),
        ("pr:41", "pr:419", False),
        ("issue:9", "issue:94", False),
        ("commit:0a1b2c3", "commit:0a1b2c3d4e5f", True),
        ("commit:0a1b2c", "commit:0a1b2c3d4e5f", False),
        ("doc:docs/a.md", "doc:docs/a.md", True),
        ("doc:docs/a", "doc:docs/a.md", False),
    ],
)
def test_only_a_commit_may_be_named_by_its_first_characters(named, event, same):
    assert paper.names_it([named], event) is same


def test_the_judge_reads_the_events_and_not_what_the_agent_says(socket):
    (record,) = paper.drawn(_key(1), "p", 1)
    left = [{**record, "returned": ["pr:1", "pr:2"], "answer": "mine", "sure": True}]
    assert paper.cases(socket, left) == [
        {
            "case": 1,
            "question": "q0",
            "decision": "d0",
            "texts": [
                {"source": "pr:1", "text": "pr:1"},
                {"source": "pr:2", "text": "pr:2"},
            ],
        }
    ]


def test_a_shell_is_told_what_an_mcp_client_is_told(socket):
    command = [sys.executable, bridge.__file__, socket, "describe", "echo"]
    told = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    assert json.loads(told) == {
        "name": "echo",
        "description": "Says it",
        "inputSchema": {},
    }
