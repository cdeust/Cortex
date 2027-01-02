"""The archive's files give back what was written, or refuse by name (ADR-1160)."""

from __future__ import annotations

import json

import pytest

from mcp_server.infrastructure.history_archive_file import (
    archive_stamp,
    read_archive,
    write_archive,
)
from mcp_server.shared.redaction_gate import redact_text


def _event(number: int, **more) -> dict:
    return {
        "kind": "issue",
        "ref": str(number),
        "date": "2026-01-05",
        "title": f"Title {number}",
        "body": f"Body {number}\n\nwith “quotes”, \\ and\ttabs",
        "paths": ["src/a.py"],
        **more,
    }


def test_every_event_comes_back_in_order(tmp_path):
    events = [_event(n) for n in range(250)]
    assert write_archive(tmp_path, events) == 0
    assert read_archive(tmp_path) == events
    assert len(list(tmp_path.glob("archive-*.txt"))) == 3


def test_what_json_would_make_look_like_a_secret_is_kept(tmp_path):
    """Seen on this repository: a clean text whose JSON the gate reads as a password."""
    body = redact_text('`conn = "postgres://u:***@h/db?password=%2A%2A%2A" fails`.')
    as_json = json.dumps({"body": str(body)})
    assert redact_text(as_json) != as_json
    event = _event(1, body=str(body))
    assert write_archive(tmp_path, [event]) == 0
    assert read_archive(tmp_path) == [event]


def test_the_separators_of_the_file_cannot_come_from_an_event(tmp_path):
    write_archive(tmp_path, [_event(1, title="a\x1fb", body="c\x1ed"), _event(2)])
    first, second = read_archive(tmp_path)
    assert (first["title"], first["body"]) == ("a b", "c d")
    assert second == _event(2)


def test_an_event_that_holds_a_secret_is_left_out_and_counted(tmp_path):
    secret = "ghp_" + "a1B2c3D4e5F6" * 3
    events = [_event(1), _event(2, body=f"token {secret}"), _event(3)]
    assert write_archive(tmp_path, events) == 1
    assert read_archive(tmp_path) == [events[0], events[2]]
    assert all(secret not in p.read_text("utf-8") for p in tmp_path.iterdir())


def test_a_new_archive_replaces_the_old_one(tmp_path):
    assert archive_stamp(tmp_path) == 0
    write_archive(tmp_path, [_event(1)])
    (old,) = tmp_path.glob("archive-*.txt")
    assert archive_stamp(tmp_path) > 0
    write_archive(tmp_path, [_event(2)])
    assert read_archive(tmp_path) == [_event(2)]
    assert not old.exists()


def test_a_file_cut_short_is_refused_by_name(tmp_path):
    write_archive(tmp_path, [_event(1), _event(2)])
    (part,) = tmp_path.glob("archive-*.txt")
    part.write_bytes(part.read_bytes()[:-40])
    with pytest.raises(ValueError, match=part.name):
        read_archive(tmp_path)


def test_losses_of_every_file_are_counted_and_the_manifest_says_it(tmp_path):
    secret = "ghp_" + "a1B2c3D4e5F6" * 3
    events = [_event(n, body=secret if n in (5, 120) else "b") for n in range(150)]
    assert write_archive(tmp_path, events) == 2
    manifest = json.loads((tmp_path / "archive.json").read_text("utf-8"))
    written = {path.name for path in tmp_path.glob("archive-*.txt")}
    assert set(manifest.pop("files")) == written
    assert manifest == {"events": 148, "left_out": 2}


def test_an_event_is_written_once_and_as_it_is_read(tmp_path):
    write_archive(tmp_path, [_event(1, title="Fenêtre", paths=["src/café.py"])])
    (part,) = tmp_path.glob("archive-*.txt")
    text = part.read_text("utf-8")
    assert (text.count("Fenêtre"), text.count("src/café.py")) == (1, 1)
