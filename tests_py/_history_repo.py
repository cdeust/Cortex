"""Small git repositories for the tests of the history reader (ADR-1148).

Real git, no mock: what the reader promises is about what git answers. The
user's git configuration is not read, and every date is given.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from mcp_server.core.history_model import HistoryFact, parse_fact, render_fact
from mcp_server.handlers import history_search, ingest_history, recall_history
from mcp_server.infrastructure.history_ledger import ledger_dir, read_ledger

DATE = "2026-01-05T10:00:00+00:00"
# One repair whose message says what broke and why, and the line it wrote.
FIX = (
    "fix: retry the upload when the server closes the connection\n\n"
    "The upload was lost because the server closes idle connections after a minute.\n"
)
LINE = "    return retry_upload(connection, attempts=3)"
TASK = "the upload is lost when the server closes an idle connection"


class TwoIdeas:
    """An embedding model that knows two ideas: reading, and everything else."""

    model_name = "two-ideas"

    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.encoded = 0

    def encode(self, text: str) -> bytes:
        reading = any(word in text for word in ("epub", "book", "novel"))
        return np.array([reading, not reading], np.float32).tobytes()

    def encode_batch(self, texts: list[str]) -> list[bytes]:
        self.encoded += len(texts)
        return [self.encode(text) for text in texts]


def use_engine(monkeypatch: Any, mode: str) -> TwoIdeas:
    """The model the archive is read with: ``neural``, or ``fallback`` for none."""
    engine = TwoIdeas(mode)
    monkeypatch.setattr(history_search, "get_embedding_engine", lambda: engine)
    return engine


class HistoryRepo:
    """A repository in ``root`` whose commits a test writes one by one."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str, date: str = DATE) -> str:
        env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_DATE": date,
            "GIT_COMMITTER_DATE": date,
        }
        who = ["-c", "user.name=Some Person", "-c", "user.email=someone@example.com"]
        done = subprocess.run(
            ["git", "-C", str(self.root), *who, *args],
            env=env,
            capture_output=True,
            check=True,
        )
        return done.stdout.decode("utf-8", "replace").strip()

    def write(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode())

    def commit(self, message: str, date: str = DATE, **files: str | None) -> str:
        """Commit ``files`` (``a__b_py`` stands for ``a/b.py``; None deletes)."""
        named = {_path(name): text for name, text in files.items()}
        return self.commit_files(message, named, date)

    def commit_files(
        self, message: str, files: dict[str, str | None], date: str = DATE
    ) -> str:
        for path, text in files.items():
            if text is None:
                (self.root / path).unlink()
            else:
                self.write(path, text)
        self.git("add", "-A")
        self.git(
            "commit", "-q", "--allow-empty", "--cleanup=verbatim", "-m", message,
            date=date,
        )  # fmt: skip
        return self.git("rev-parse", "HEAD")

    def with_fix(self) -> str:
        """The repository most tests start from: one file, then its repair."""
        self.commit("add the client", src__client_py="def upload():\n    pass\n")
        return self.commit(FIX, src__client_py=f"def upload(connection):\n{LINE}\n")

    def ingest(self, **args: Any) -> dict[str, Any]:
        return asyncio.run(
            ingest_history.handler({"directory": str(self.root), **args})
        )

    def recall(self, task: str = "", *files: str) -> dict[str, Any]:
        asked = {"directory": str(self.root), "task": task, "files": list(files)}
        return asyncio.run(recall_history.handler(asked))

    def ledger(self) -> Path:
        return ledger_dir(self.root)

    def facts(self) -> list[HistoryFact]:
        read = read_ledger(self.ledger())
        assert read is not None
        return [fact for fact in map(parse_fact, read[0]) if fact]


def _path(name: str) -> str:
    folder, _, extension = name.replace("__", "/").rpartition("_")
    return f"{folder}.{extension}"


def write_agent_facts(path: Path, *facts: HistoryFact, read: tuple = ()) -> str:
    """A facts file as ``scripts/history_distill.py`` writes it."""
    found: dict[str, list[str]] = {source: [] for source in read}
    for fact in facts:
        found.setdefault(fact.source, []).append(render_fact(fact))
    rows = [json.dumps({"source": s, "facts": f}) + "\n" for s, f in found.items()]
    path.write_text("".join(rows), encoding="utf-8")
    return str(path)


def ticket(number: int, body: str, date: str = "2026-01-06T00:00:00Z", **more: Any):
    """An issue as the GitHub REST API returns it."""
    return {
        "number": number,
        "title": "Upload lost on a slow link",
        "body": body,
        "labels": [],
        "created_at": date,
        "updated_at": date,
        "closed_at": None,
        "user": {"login": "someone", "type": "User"},
        **more,
    }


def export_tickets(folder: Path, *records: dict[str, Any]) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "issues_1.json").write_text(json.dumps(list(records)), encoding="utf-8")
    return str(folder)
