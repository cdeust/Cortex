"""The ticket export: every page saved as returned, or no folder at all.

No network: the runner that stands for ``gh api`` answers from a dictionary.
"""

from __future__ import annotations

import json
import re
import stat
import subprocess
import sys

import pytest

from mcp_server.infrastructure.history_tickets import read_tickets
from scripts import export_history_tickets as ex

_PAGE = re.compile(r"&page=(\d+)$")


def _ticket(number: int, comments: int = 0, **more) -> dict:
    return {
        "number": number,
        "title": f"ticket {number}",
        "body": f"body {number}",
        "labels": [{"name": "bug"}],
        "comments": comments,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-02T00:00:00Z",
        "closed_at": None,
        "user": {"login": "someone", "type": "User"},
        **more,
    }


def _comment(number: int, body: str) -> dict:
    return {
        "issue_url": f"https://api.github.com/repos/o/r/issues/{number}",
        "body": body,
        "created_at": "2026-01-03T00:00:00Z",
        "updated_at": "2026-01-03T00:00:00Z",
        "user": {"login": "someone", "type": "User"},
    }


class FakeGitHub:
    """Answers a page of ``issues`` or ``comments``; past the last one, ``[]``."""

    def __init__(self, issues: list[list[dict]], comments: list[list[dict]]) -> None:
        self.pages = {"issues": issues, "comments": comments}
        self.asked: list[str] = []

    def __call__(self, endpoint: str) -> bytes:
        self.asked.append(endpoint)
        name = "comments" if "issues/comments?" in endpoint else "issues"
        page = int(_PAGE.search(endpoint).group(1))
        pages = self.pages[name]
        found = pages[page - 1] if page <= len(pages) else []
        return json.dumps(found, indent=1).encode()


def _two_pages() -> FakeGitHub:
    # A short first page: only an empty page ends a list.
    return FakeGitHub(
        [[_ticket(1, 2)], [_ticket(2, pull_request={"merged_at": None})]],
        [[_comment(1, "first")], [_comment(1, "second")]],
    )


def test_every_page_is_saved_as_returned_until_an_empty_one(tmp_path):
    github, out = _two_pages(), tmp_path / "new" / "tickets"

    counts = ex.export("o/r", out, github)

    assert counts == {
        "folder": str(out),
        "tickets": 2,
        "comments": 2,
        "missing_comments": {},
    }
    assert sorted(p.name for p in out.iterdir()) == [
        "comments_1.json",
        "comments_2.json",
        "issues_1.json",
        "issues_2.json",
    ]
    assert (out / "issues_1.json").read_bytes() == json.dumps(
        [_ticket(1, 2)], indent=1
    ).encode()
    assert list(out.parent.iterdir()) == [out]


def test_the_requests_are_pages_of_a_hundred_oldest_first(tmp_path):
    github = _two_pages()
    ex.export("o/r", tmp_path / "tickets", github)
    order = "sort=created&direction=asc&per_page=100"
    assert github.asked == [
        *(f"repos/o/r/issues?state=all&{order}&page={n}" for n in (1, 2, 3)),
        *(f"repos/o/r/issues/comments?{order}&page={n}" for n in (1, 2, 3)),
    ]


def test_the_reader_opens_the_export(tmp_path):
    out = tmp_path / "tickets"
    ex.export("o/r", out, _two_pages())
    issue, pull = read_tickets(out)
    assert (issue.number, issue.is_pull_request, issue.labels) == (1, False, ("bug",))
    assert issue.comments == ["first", "second"]
    assert (pull.number, pull.is_pull_request) == (2, True)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_the_folder_is_readable_by_its_owner_only(tmp_path):
    out = tmp_path / "tickets"
    ex.export("o/r", out, _two_pages())
    assert stat.S_IMODE(out.stat().st_mode) == 0o700


def test_a_refused_page_leaves_no_folder_and_says_why(tmp_path, capsys):
    github = _two_pages()

    def refuses_the_second_page(endpoint: str) -> bytes:
        if "comments" in endpoint and endpoint.endswith("&page=2"):
            raise ex.ExportError(f"{endpoint}: HTTP 403: rate limit")
        return github(endpoint)

    out = tmp_path / "tickets"
    status = ex.main(["o/r", "--out", str(out)], refuses_the_second_page)

    assert status == 1
    assert list(tmp_path.iterdir()) == []
    assert "nothing written" in (said := capsys.readouterr().err)
    assert "rate limit" in said


@pytest.mark.parametrize("body", [b'{"message": "Not Found"}', b"<html>"])
def test_an_answer_that_is_not_a_list_stops_the_export(tmp_path, body):
    assert ex.main(["o/r", "--out", str(tmp_path / "t")], lambda _endpoint: body) == 1
    assert list(tmp_path.iterdir()) == []


def test_a_folder_that_exists_is_never_mixed_with_a_new_export(tmp_path):
    github = _two_pages()
    with pytest.raises(ex.ExportError, match="exists; name a new folder"):
        ex.export("o/r", tmp_path, github)
    assert github.asked == []


def test_comments_that_did_not_come_are_named_and_fail_the_run(tmp_path, capsys):
    github = FakeGitHub([[_ticket(1, 2), _ticket(2)]], [[_comment(1, "only one")]])
    out = tmp_path / "tickets"

    assert ex.main(["o/r", "--out", str(out)], github) == 1

    said = capsys.readouterr()
    assert json.loads(said.out)["missing_comments"] == {"1": 1}
    assert "fewer comments" in said.err
    assert (out / "comments_1.json").is_file()


def test_a_complete_export_prints_its_counts_and_succeeds(tmp_path, capsys):
    assert ex.main(["o/r", "--out", str(tmp_path / "t")], _two_pages()) == 0
    said = capsys.readouterr()
    assert json.loads(said.out)["tickets"] == 2
    assert said.err == ""


@pytest.mark.parametrize("name", ["repo", "o/r/issues", "o/r?x=1", "-o /r", ""])
def test_a_name_that_is_not_a_repository_is_refused(tmp_path, name):
    with pytest.raises(SystemExit):
        ex.main([name, "--out", str(tmp_path / "t")], _two_pages())


def test_the_request_is_a_get_and_its_failure_carries_the_message(monkeypatch):
    seen = []

    def run(argv, **_options):
        seen.append(argv)
        code = 0 if len(seen) == 1 else 1
        return subprocess.CompletedProcess(argv, code, b"[]", b"gh: Not Found\n")

    monkeypatch.setattr(ex.subprocess, "run", run)
    assert ex.gh_get("repos/o/r/issues") == b"[]"
    assert seen == [["gh", "api", "--method", "GET", "repos/o/r/issues"]]
    with pytest.raises(ex.ExportError, match="repos/o/r/issues: gh: Not Found"):
        ex.gh_get("repos/o/r/issues")


def test_a_missing_gh_is_named(monkeypatch):
    def run(argv, **_options):
        raise FileNotFoundError("gh")

    monkeypatch.setattr(ex.subprocess, "run", run)
    with pytest.raises(ex.ExportError, match="gh"):
        ex.gh_get("repos/o/r/issues")
