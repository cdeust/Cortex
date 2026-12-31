"""The history memory of one repository, built once and lent to its runs.

``build_memory`` reads the cut clone with ``ingest_history`` and copies the code
the hook runs, so that a run neither sees the checkout the benchmark starts from
nor changes when that checkout does.

source: ADR-1148"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from benchmarks.history.agents.sandbox import HERE, REPO
from benchmarks.history.agents.tasks import Repo
from mcp_server.shared.project_ids import cwd_to_project_id

ROOT = HERE.parents[2]

_INGEST = """
import asyncio, json, sys
from mcp_server.hooks.wiring import wire_composition_root
wire_composition_root()
from mcp_server.handlers.ingest_history import handler
print(json.dumps(asyncio.run(handler(json.loads(sys.argv[1])))))
"""


@dataclass(frozen=True)
class Memory:
    """The ledger, the code that reads it, and a name for both."""

    ledger: Path
    runtime: Path
    version: str
    counts: dict


def _fingerprint(*folders: Path) -> str:
    seen = hashlib.sha256()
    for folder in folders:
        for file in sorted(folder.rglob("*")):
            if file.suffix in (".py", ".jsonl"):
                seen.update(file.read_bytes())
    return seen.hexdigest()[:12]


def _copy_runtime(target: Path) -> Path:
    shutil.copytree(
        ROOT / "mcp_server",
        target / "mcp_server",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copy(HERE / "arm_hook.py", target)
    subprocess.run([sys.executable, "-m", "compileall", "-q", str(target)], check=True)
    return target


def ingest(clone: Path, claude_dir: Path, args: dict) -> dict:
    """``ingest_history`` on ``clone`` with its ledger kept under ``claude_dir``."""
    done = subprocess.run(
        [sys.executable, "-c", _INGEST, json.dumps({"directory": str(clone), **args})],
        cwd=ROOT,
        env={**os.environ, "CORTEX_CLAUDE_DIR": str(claude_dir)},
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(f"ingest_history: {done.stderr[-500:]}")
    result = json.loads(done.stdout.splitlines()[-1])
    if not result["ingested"]:
        raise RuntimeError(f"ingest_history: {result['reason']}")
    return result


def build_memory(
    repo: Repo, tickets: Path | None, facts: Path | None, folder: Path
) -> Memory:
    """Read the cut clone once; ``facts`` are those an agent read in it."""
    clone = folder / "clone"
    subprocess.run(
        ["git", "clone", "-q", "--no-hardlinks", str(repo.history), str(clone)],
        check=True,
    )
    args = {"before": repo.cut_date}
    if tickets:
        args["tickets_path"] = str(tickets)
    if facts:
        args["facts_path"] = str(facts)
    counts = ingest(clone, folder / "claude", args)
    ledger, runtime = Path(counts.pop("ledger")), _copy_runtime(folder / "runtime")
    return Memory(ledger, runtime, _fingerprint(ledger, runtime), counts)


def place_ledger(memory: Memory, claude_dir: Path) -> None:
    """Put the ledger where the hook looks for the project at ``REPO``."""
    project = cwd_to_project_id(REPO)
    assert project, REPO
    shutil.copytree(memory.ledger, claude_dir / "methodology" / "history" / project)
