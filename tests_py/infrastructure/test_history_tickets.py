"""A ticket export is read up to a date, and nothing written later comes in."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mcp_server.infrastructure.history_tickets import read_tickets
from tests_py._history_repo import export_tickets, ticket

_CUT = "2026-02-01"
_BEFORE, _AFTER = "2026-01-20T00:00:00Z", "2026-02-01T00:00:01Z"


def _comment(number: int, body: str, date: str, kind: str = "User", **more) -> dict:
    return {
        "issue_url": f"https://api.github.com/repos/o/r/issues/{number}",
        "body": body,
        "created_at": date,
        "updated_at": date,
        "user": {"login": "someone", "type": kind},
        **more,
    }


@pytest.mark.parametrize("until", ["", _CUT])
def test_comments_come_with_their_ticket_in_date_order(tmp_path, until):
    folder = export_tickets(
        tmp_path,
        _comment(1, "third", "2026-01-12T00:00:00Z"),
        _comment(1, "first", "2026-01-10T00:00:00Z"),
        ticket(1, "body"),
        _comment(1, "second", "2026-01-11T00:00:00Z"),
        _comment(2, "of a ticket that is not in the export", _BEFORE),
        _comment(1, "from a robot", _BEFORE, "Bot"),
    )
    (read,) = read_tickets(Path(folder), until)
    assert (read.number, read.body) == (1, "body")
    assert read.comments == ["first", "second", "third"]


def test_what_was_created_or_edited_after_the_cut_is_not_read(tmp_path):
    folder = export_tickets(
        tmp_path,
        ticket(1, "kept", _BEFORE),
        ticket(2, "created later", _AFTER),
        ticket(3, "edited later", _BEFORE, updated_at=_AFTER),
        _comment(1, "in time", _BEFORE),
        _comment(1, "written later", _AFTER),
        _comment(1, "comment edited later", _BEFORE, updated_at=_AFTER),
    )
    (read,) = read_tickets(Path(folder), _CUT)
    assert (read.body, read.comments) == ("kept", ["in time"])
    assert len(read_tickets(Path(folder))) == 3


def test_the_cut_is_one_instant_whatever_its_time_zone(tmp_path):
    folder = Path(export_tickets(tmp_path, ticket(1, "b", "2026-01-31T23:30:00Z")))
    assert read_tickets(folder, "2026-02-01T00:00:00+00:00")
    assert not read_tickets(folder, "2026-02-01T01:00:00+02:00")  # 23:00 UTC


def test_a_record_edited_at_no_date_counts_from_its_creation(tmp_path):
    folder = Path(export_tickets(tmp_path, ticket(1, "b", _BEFORE, updated_at=None)))
    assert read_tickets(folder, _CUT)[0].updated_at == _BEFORE


def test_a_record_with_no_date_at_all_is_refused(tmp_path):
    undated = ticket(1, "b", updated_at=None, created_at=None)
    with pytest.raises(ValueError, match="no date"):
        read_tickets(Path(export_tickets(tmp_path, undated)), _CUT)


def test_a_date_that_is_not_one_is_refused(tmp_path):
    folder = Path(export_tickets(tmp_path, ticket(1, "b")))
    with pytest.raises(ValueError):
        read_tickets(folder, "yesterday")


def test_a_folder_that_is_not_an_export_is_said_so(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_tickets(tmp_path / "absent")
    (tmp_path / "x.json").write_text(json.dumps({"message": "Not Found"}))
    with pytest.raises(ValueError, match="expected a list"):
        read_tickets(tmp_path)


def test_a_pull_request_is_told_from_an_issue(tmp_path):
    pull = ticket(2, "b", pull_request={"url": "u"}, labels=[{"name": "bug"}])
    issue, change = read_tickets(Path(export_tickets(tmp_path, ticket(1, "b"), pull)))
    assert (issue.is_pull_request, change.is_pull_request) == (False, True)
    assert change.labels == ("bug",)
