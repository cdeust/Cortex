"""The files the whole archive of a repository lives in, beside its facts.

Every event that was read is here: commits, merges, tickets, documents. They are plain
text, one record after the other, and not JSON: the redaction gate reads what is
written, and a quote inside a JSON string can make words look like a secret. Of 7,346
events of six repositories two were lost that way; as text, none (ADR-1160).

- ``archive-<digest>.txt``: up to a hundred events;
- ``archive.json``: the names of these files, in order, and how many events they hold.

The facts are read at each edit an agent makes, the archive only when it is searched: so
the two have separate files.

source: ADR-1160"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from mcp_server.infrastructure.history_ledger import PER_FILE, read_part, write_parts
from mcp_server.shared import gated_files

_MANIFEST = "archive.json"
# The separators ASCII keeps for this: between records, and between the fields of one.
# source: ECMA-48, 8.3 (RS and US). In a text they are white space: no quote holds them.
_RECORD, _FIELD = "\x1e", "\x1f"
_PLAIN = str.maketrans({_RECORD: " ", _FIELD: " "})


def _render(event: Mapping[str, Any]) -> str:
    head = {key: value for key, value in event.items() if key not in ("title", "body")}
    fields = [
        json.dumps(head, ensure_ascii=False),
        event["title"].translate(_PLAIN),
        event["body"].translate(_PLAIN),
    ]
    return f"{_RECORD}{_FIELD.join(fields)}\n"


def _parse(record: str) -> dict[str, Any]:
    head, title, body = record[:-1].split(_FIELD)
    return {**json.loads(head), "title": title, "body": body}


def write_archive(folder: Path, events: Sequence[Mapping[str, Any]]) -> int:
    """Replace the archive; how many events the gate kept out.

    An event is its fields, ``title`` and ``body`` among them. Until ``archive.json`` is
    written the old archive stands."""
    records = [_render(event) for event in events]
    files: list[str] = []
    left_out = 0
    for at in range(0, len(records), PER_FILE):
        part = records[at : at + PER_FILE]
        names, less = write_parts(folder, "archive", part, ".txt")
        files += names
        left_out += less
    manifest = {"files": files, "events": len(records) - left_out}
    gated_files.write_json(folder / _MANIFEST, {**manifest, "left_out": left_out})
    for stale in folder.glob("archive-*.txt"):
        if stale.name not in files:
            stale.unlink()
    return left_out


def read_archive(folder: Path) -> list[dict[str, Any]]:
    """The fields of every event of the archive, in the order it was written."""
    manifest = json.loads((folder / _MANIFEST).read_bytes().decode())
    return [
        _parse(record)
        for name in manifest["files"]
        for record in read_part(folder / name).decode().split(_RECORD)[1:]
    ]


def archive_stamp(folder: Path) -> int:
    """Changes when the archive is rewritten: a cache key; 0 when there is none."""
    try:
        return (folder / _MANIFEST).stat().st_mtime_ns
    except FileNotFoundError:
        return 0
