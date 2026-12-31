"""A ticket export is read up to a date, and nothing written later comes in."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mcp_server.infrastructure.history_tickets import read_tickets
from tests_py._history_repo import export_tickets, ticket

_CUT = "2026-02-01"
_FIRST, _FOURTH = "2026-01-10T00:00:00Z", "2026-01-13T00:00:00Z"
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
        _comment(1, "c: written third", "2026-01-12T00:00:00Z"),
        _comment(1, "d: written first, edited last", _FIRST, updated_at=_BEFORE),
        ticket(1, "body"),
        _comment(1, "a: edited at a date, written at none", _FOURTH, created_at=None),
        _comment(1, "b: written second", "2026-01-11T00:00:00Z"),
        _comment(2, "of a ticket that is not in the export", _BEFORE),
        _comment(1, "from a robot", _BEFORE, "Bot"),
    )
    (read,) = read_tickets(Path(folder), until)
    assert (read.number, read.body) == (1, "body")
    assert [comment[0] for comment in read.comments] == ["d", "b", "c", "a"]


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


def test_what_was_written_at_the_very_instant_of_the_cut_is_not_after_it(tmp_path):
    folder = Path(export_tickets(tmp_path, ticket(1, "b", "2026-02-01T00:00:00Z")))
    assert read_tickets(folder, _CUT)


@pytest.mark.parametrize(
    ("created", "updated", "read_as"),
    [
        (_FIRST, _BEFORE, (_FIRST, _BEFORE)),
        (_FIRST, None, (_FIRST, _FIRST)),
        (None, _BEFORE, (_BEFORE, _BEFORE)),
    ],
)
def test_a_date_that_is_missing_is_the_other_one(tmp_path, created, updated, read_as):
    raw = ticket(1, "b", created_at=created, updated_at=updated)
    (read,) = read_tickets(Path(export_tickets(tmp_path, raw)), _CUT)
    assert (read.created_at, read.updated_at) == read_as


@pytest.mark.parametrize(
    ("named", "said"),
    [({"url": "https://a.test/issues/7", "id": 41}, "issues/7"), ({"id": 41}, "41")],
)
def test_a_record_with_no_date_at_all_is_refused_and_named(tmp_path, named, said):
    undated = ticket(1, "b", updated_at=None, created_at=None, **named)
    with pytest.raises(ValueError, match=f"no date: .*{said}$"):
        read_tickets(Path(export_tickets(tmp_path, undated)), _CUT)


def test_a_date_that_is_not_one_is_refused(tmp_path):
    folder = Path(export_tickets(tmp_path, ticket(1, "b")))
    with pytest.raises(ValueError):
        read_tickets(folder, "yesterday")


def test_a_folder_that_is_not_an_export_is_said_so(tmp_path):
    with pytest.raises(FileNotFoundError, match="no ticket export at .*absent"):
        read_tickets(tmp_path / "absent")
    (tmp_path / "x.json").write_text(json.dumps({"message": "Not Found"}))
    with pytest.raises(ValueError, match="expected a list"):
        read_tickets(tmp_path)


def test_a_pull_request_is_told_from_an_issue(tmp_path):
    """GitHub marks a pull request in the list of issues, not in its own list."""
    listed = ticket(2, "b", pull_request={"url": "u"}, labels=[{"name": "bug"}])
    own = ticket(3, "b", merged_at=None)
    folder = Path(export_tickets(tmp_path, ticket(1, "b"), listed, own))
    read = read_tickets(folder)
    assert [record.is_pull_request for record in read] == [False, True, True]
    assert read[1].labels == ("bug",)


def test_a_text_github_leaves_out_is_empty(tmp_path):
    bare = ticket(2, None, title=None, labels=None)
    full, empty = read_tickets(Path(export_tickets(tmp_path, ticket(1, "b"), bare)))
    assert (full.title, full.body) == ("Upload lost on a slow link", "b")
    assert (empty.title, empty.body, empty.labels) == ("", "", ())
