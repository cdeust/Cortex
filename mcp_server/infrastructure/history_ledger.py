"""The file a repository's history facts live in, apart from the memory store.

Facts are not memories: consolidation rewrites a memory's text as it ages, and
a fact is worth its exact words. They also must not surface unchecked, and the
memory store has no way to run a fact's check before a recall. So each project
has a folder ``methodology/history/<project>/`` with three files:

- ``facts-*.jsonl``: one ``render_fact`` text per line;
- ``tickets-*.jsonl``: the cleaned text of the tickets the facts quote, so a
  quoted ticket opens without a network;
- ``manifest.json``: what was read, up to which commit, the counts, and the
  names of the files above that belong to this reading.

Records are split over files because redaction takes more than twice the time
on twice the text: measured 2026-12-31 on 3 848 events, one file of 6 MB did
not finish in 100 s.

A ledger is plain files: a team copies one folder to every workstation, and
deleting the folder forgets the history. Every write is redacted
(``gated_files``) and private to the user (ADR-1112).

source: ADR-1148"""

from __future__ import annotations

import json
import shutil
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from mcp_server.infrastructure.config import METHODOLOGY_DIR
from mcp_server.shared import gated_files
from mcp_server.shared.project_ids import cwd_to_project_id

HISTORY_DIR = METHODOLOGY_DIR / "history"
_MANIFEST = "manifest.json"
_KINDS = ("facts", "tickets")
_PER_FILE = 100  # source: ADR-1148 — keeps one redaction pass under 200 kB


def ledger_dir(root: Path) -> Path:
    """The ledger folder of the project at ``root``."""
    project = cwd_to_project_id(str(root))
    if not project:
        raise ValueError(f"no project at {root}")
    return HISTORY_DIR / project


def _write_part(folder: Path, name: str, records: list[Any]) -> str:
    lines = (json.dumps(record, ensure_ascii=False) + "\n" for record in records)
    gated_files.write_text(folder / name, "".join(lines))
    return name


def write_ledger(
    folder: Path,
    facts: Iterable[str],
    tickets: Iterable[dict[str, Any]],
    manifest: dict[str, Any],
) -> None:
    """Replace the ledger. Until the manifest is written the old one stands."""
    reading = uuid.uuid4().hex[:8]
    records = {"facts": [{"content": f} for f in facts], "tickets": list(tickets)}
    files = {
        kind: [
            _write_part(
                folder, f"{kind}-{reading}-{at}.jsonl", rows[at : at + _PER_FILE]
            )
            for at in range(0, len(rows), _PER_FILE)
        ]
        for kind, rows in records.items()
    }
    gated_files.write_json(folder / _MANIFEST, {**manifest, "files": files})
    current = {name for names in files.values() for name in names}
    for stale in folder.glob("*.jsonl"):
        if stale.name not in current:
            stale.unlink()


def _read_lines(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.split("\n") if line.strip()]


def read_facts(path: Path) -> list[str]:
    """Fact texts of a file an agent wrote (``scripts/history_distill.py``)."""
    return [record["content"] for record in _read_lines(path)]


def read_ledger(
    folder: Path,
) -> tuple[list[str], list[dict[str, Any]], dict[str, Any]] | None:
    """Fact texts, ticket records and manifest; None when nothing was read yet."""
    if not (folder / _MANIFEST).is_file():
        return None
    manifest = json.loads((folder / _MANIFEST).read_text(encoding="utf-8"))
    facts, tickets = (
        [row for name in manifest["files"][kind] for row in _read_lines(folder / name)]
        for kind in _KINDS
    )
    return [row["content"] for row in facts], tickets, manifest


def ledger_stamp(folder: Path) -> int:
    """Changes when the ledger is rewritten: a cache key."""
    return (folder / _MANIFEST).stat().st_mtime_ns


def forget_ledger(folder: Path) -> bool:
    """Delete the project's history facts; False when there was none."""
    if not folder.is_dir():
        return False
    shutil.rmtree(folder)
    return True
