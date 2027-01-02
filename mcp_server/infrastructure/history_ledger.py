"""The file a repository's history facts live in, apart from the memory store.

Facts are not memories: consolidation rewrites a memory's text as it ages, and
a fact is worth its exact words. They also must not surface unchecked, and the
memory store has no way to run a fact's check before a recall. So each project
has a folder ``methodology/history/<project>/`` with these files:

- ``facts-*.jsonl``: one ``render_fact`` text per line;
- ``tickets-*.jsonl``: the cleaned text of the tickets the facts quote, so a
  quoted ticket opens without a network;
- ``manifest.json``: what was read, up to which commit, the counts, and the
  names of the files above that belong to this reading.

The whole archive stands beside them (``history_archive_file``).

A file is named after its content: the same history gives the same bytes, a
reading that was interrupted cannot be mistaken for another, and a file that lost
lines is refused when it is read.

Records are split over files because redaction takes more than twice the time
on twice the text: the 3 066 facts of this repository (4 MB) took 49 s in one
file and 11 s by hundreds, measured 2026-12-31 on 4 cores.

A ledger is plain files: a team copies one folder to every workstation, and
deleting the folder forgets the history. Every write is redacted
(``gated_files``) and private to the user (ADR-1112).

source: ADR-1148"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from mcp_server.infrastructure.config import METHODOLOGY_DIR
from mcp_server.shared import gated_files
from mcp_server.shared.project_ids import cwd_to_project_id

HISTORY_DIR = METHODOLOGY_DIR / "history"
_MANIFEST = "manifest.json"
_KINDS = ("facts", "tickets")
# source: ADR-1148 — records per file; the same facts gave files of 171 kB at most
PER_FILE = 100


def ledger_dir(root: Path) -> Path:
    """The ledger folder of the project at ``root``."""
    project = cwd_to_project_id(str(root))
    assert project is not None  # the text of a path is never empty
    return HISTORY_DIR / project


def _digest(content: bytes) -> str:
    """What the name of a file says of its content."""
    return hashlib.sha256(content).hexdigest()[:16]


def write_parts(
    folder: Path, kind: str, lines: list[str], suffix: str = ".jsonl"
) -> tuple[list[str], int]:
    """The names of the files written, and how many records were left out.

    The gate can find a secret's shape in the quotes and escapes of a record's
    JSON although its texts hold none. What it then writes is not the record any
    more, nor always JSON: such a record is searched for by halves and left out.
    """
    text = "".join(lines)
    name = f"{kind}-{_digest(text.encode())}{suffix}"
    if gated_files.write_text(folder / name, text) == text.encode():
        return [name], 0
    (folder / name).unlink()
    if len(lines) == 1:
        return [], 1
    half = len(lines) // 2
    first, less = write_parts(folder, kind, lines[:half], suffix)
    second, fewer = write_parts(folder, kind, lines[half:], suffix)
    return first + second, less + fewer


def write_ledger(
    folder: Path,
    facts: Iterable[str],
    tickets: Iterable[dict[str, Any]],
    manifest: dict[str, Any],
) -> dict[str, int]:
    """Replace the ledger; how many records of each kind the gate kept out.

    Until the manifest is written the old ledger stands."""
    records = {"facts": [{"content": f} for f in facts], "tickets": list(tickets)}
    files: dict[str, list[str]] = {kind: [] for kind in records}
    left_out = dict.fromkeys(records, 0)
    for kind, rows in records.items():
        lines = [json.dumps(row, ensure_ascii=False) + "\n" for row in rows]
        for at in range(0, len(lines), PER_FILE):
            names, less = write_parts(folder, kind, lines[at : at + PER_FILE])
            files[kind] += names
            left_out[kind] += less
    manifest = {**manifest, "left_out": left_out, "files": files}
    gated_files.write_json(folder / _MANIFEST, manifest)
    current = {name for names in files.values() for name in names}
    for stale in folder.glob("*.jsonl"):
        if stale.name not in current:
            stale.unlink()
    return left_out


def _records(content: bytes) -> list[dict[str, Any]]:
    text = content.decode()  # UTF-8, bytes.decode default
    return [json.loads(line) for line in text.split("\n") if line.strip()]


def read_part(path: Path) -> bytes:
    """One file of the ledger. Cut at the end of a line, it would still be JSON and
    only shorter: its name tells."""
    content = path.read_bytes()
    if not path.stem.endswith(f"-{_digest(content)}"):
        raise ValueError(f"{path.name} is not the file that was written")
    return content


def read_facts(path: Path) -> dict[str, list[str]]:
    """Fact texts per event of a file ``scripts/history_distill.py`` wrote.

    An event the agent read and found nothing in is there with no fact.
    """
    return {record["source"]: record["facts"] for record in _records(path.read_bytes())}


def read_ledger(
    folder: Path,
) -> tuple[list[str], list[dict[str, Any]], dict[str, Any]] | None:
    """Fact texts, ticket records and manifest; None when nothing was read yet."""
    if not (folder / _MANIFEST).is_file():
        return None
    manifest = json.loads((folder / _MANIFEST).read_bytes().decode())
    facts, tickets = (
        [
            row
            for name in manifest["files"][kind]
            for row in _records(read_part(folder / name))
        ]
        for kind in _KINDS
    )
    return [row["content"] for row in facts], tickets, manifest


def ledger_stamp(folder: Path) -> int:
    """Changes when the ledger is rewritten: a cache key."""
    return (folder / _MANIFEST).stat().st_mtime_ns
