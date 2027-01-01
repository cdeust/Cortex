"""The same questions asked of both stores, through the product's own functions.

Rules and results: benchmarks/two_stores/PROTOCOL.md and ADR-1149. The code under test
is the one on PYTHONPATH, so "before" and "after" are two trees. Never run it against a
live store: the database must be named ``bench_*`` and empty.

    python -m benchmarks.two_stores.bench embed --data longmemeval_s.json --work DIR
    python -m benchmarks.two_stores.bench load  --data ... --work DIR --store sqlite
    python -m benchmarks.two_stores.bench hook  --data ... --work DIR --store sqlite
    python -m benchmarks.two_stores.bench recall ...
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
import random
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from benchmarks.longmemeval.run_benchmark import (
    compute_heat_with_decay,
    parse_longmemeval_date,
)
from mcp_server.core.reranker import ensure_reranker_loaded
from mcp_server.handlers import recall
from mcp_server.hooks import auto_recall
from mcp_server.hooks.wiring import wire_composition_root
from mcp_server.infrastructure.embedding_engine import EmbeddingEngine
from mcp_server.infrastructure.memory_config import get_memory_settings
from mcp_server.infrastructure.memory_store import get_shared_store

# source: PROTOCOL.md -- 150 questions for the result, 50 kept apart for any choice
SEED, FINAL, TUNING = 1148, 150, 50
_DIM = 384  # source: memory_config.EMBEDDING_DIM
_SHOWN = 10  # source: PROTOCOL.md, hit@10


def questions(data: Path, part: str) -> list[dict]:
    """The questions of one part, always the same ones in the same order."""
    every = json.loads(data.read_text("utf-8"))
    picked = random.Random(SEED).sample(range(len(every)), FINAL + TUNING)
    return [every[i] for i in (picked[:FINAL] if part == "final" else picked[FINAL:])]


def text_of(session: list[dict]) -> str:
    return "\n".join(
        f"[{t.get('role', 'user')}]: {t.get('content', '')}" for t in session
    )


def _key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _root(item: dict) -> str:
    return f"/bench/{item['question_id']}"


def open_store(args: argparse.Namespace) -> Any:
    """The product's store, on the bench's own database."""
    os.environ["CORTEX_MEMORY_STORE_BACKEND"] = (
        "postgresql" if args.store == "pg" else "sqlite"
    )
    if args.store == "pg":
        name = os.environ["DATABASE_URL"].rsplit("/", 1)[1]
        if not name.startswith("bench_"):
            raise SystemExit(f"{name}: the database must be named bench_*")
    else:
        os.environ.pop("DATABASE_URL", None)
        for name in ("DB_PATH", "SQLITE_FALLBACK_PATH"):
            os.environ[f"CORTEX_MEMORY_{name}"] = str(args.work / "bench.db")
    wire_composition_root()
    settings = get_memory_settings()
    return get_shared_store(settings.DB_PATH, settings.EMBEDDING_DIM)


def embed(args: argparse.Namespace) -> None:
    """One vector a session, by the product's model, shared by the two stores."""
    engine, found = EmbeddingEngine(dim=_DIM), {}
    for part in ("final", "tuning"):
        for item in questions(args.data, part):
            for text in map(text_of, item["haystack_sessions"]):
                if _key(text) not in found:
                    found[_key(text)] = np.frombuffer(
                        engine.encode(text), dtype=np.float32
                    )
    if engine.mode != "neural":
        raise SystemExit(f"the model is {engine.mode}, not neural")
    np.savez(
        args.work / "vectors.npz",
        keys=np.array(list(found)),
        vectors=np.stack(list(found.values())),
    )


def _vectors(work: Path) -> dict[str, Any]:
    saved = np.load(work / "vectors.npz")
    return dict(zip(saved["keys"].tolist(), saved["vectors"], strict=True))


def _rows(item: dict, equal_heat: bool) -> list[dict]:
    """The sessions of one question as memories; its project is the question."""
    asked, rows = parse_longmemeval_date(item["question_date"]), []
    for session, name, day in zip(
        item["haystack_sessions"],
        item["haystack_session_ids"],
        item["haystack_dates"],
        strict=True,
    ):
        when = parse_longmemeval_date(day)
        heat = 1.0 if equal_heat else compute_heat_with_decay(when, asked)
        rows.append({"content": text_of(session), "source": name, "heat": heat})
        rows[-1] |= {"domain": item["question_id"], "directory_context": _root(item)}
        rows[-1] |= {"created_at": when}
    return rows


def load(args: argparse.Namespace) -> None:
    """Every part's questions in one store, each in its own project."""
    store, sessions = open_store(args), {}
    if store.count_memories()["total"]:
        raise SystemExit("the store is not empty")
    vectors = {} if args.equal_heat else _vectors(args.work)
    for item in questions(args.data, args.part):
        for row in _rows(item, args.equal_heat):
            vector = vectors.get(_key(row["content"]))
            row["embedding"] = None if vector is None else vector.tobytes()
            sessions[str(store.insert_memory(row))] = row["source"]
    if args.equal_heat and args.store == "pg":
        # PostgreSQL ages a memory from its date; these conversations are of 2023.
        store._conn.execute("UPDATE memories SET heat_base_set_at = NOW()")
        store._conn.commit()
    (args.work / f"sessions-{args.store}.json").write_text(json.dumps(sessions))


def _hook(args: argparse.Namespace, store: Any) -> Callable[[str, dict], list[str]]:
    """What the prompt hook would show, its own formatting included."""

    def ask(prompt: str, item: dict) -> list[str]:
        if args.store == "pg":
            found = auto_recall._recall_memories(store._conn, prompt, _root(item))
        else:
            found = auto_recall._recall_memories_sqlite(store, prompt, _root(item))
        return [str(m["id"]) for m in auto_recall._format_injection(found)[1]]

    return ask


def _tool(_args: argparse.Namespace, _store: Any) -> Callable[[str, dict], list[str]]:
    """The ``recall`` tool, with its reranker."""
    if ensure_reranker_loaded().state != "loaded":
        raise SystemExit("the reranker is not loaded")

    def ask(prompt: str, item: dict) -> list[str]:
        asked = {"query": prompt, "domain": item["question_id"], "max_results": _SHOWN}
        found = asyncio.run(recall.handler(asked))["memories"]
        return [str(m.get("memory_id", m.get("id"))) for m in found]

    return ask


def ask_all(args: argparse.Namespace) -> None:
    """One row a question: the rank of its memory, and what another question shows."""
    ask = (_hook if args.do == "hook" else _tool)(args, open_store(args))
    sessions = json.loads((args.work / f"sessions-{args.store}.json").read_text())
    picked, out = questions(args.data, args.part), csv.writer(args.out.open("w"))
    out.writerow(
        ["question_id", "type", "rank", "shown", "shown_in_wrong_project", "seconds"]
    )
    for at, item in enumerate(picked):
        began = time.perf_counter()
        ids = ask(item["question"], item)
        took = round(time.perf_counter() - began, 3)
        shown = [sessions[i] for i in ids]
        right = (n for n, s in enumerate(shown, 1) if s in item["answer_session_ids"])
        wrong = ""
        if args.do == "hook":
            wrong = len(ask(picked[(at + 1) % len(picked)]["question"], item))
        row = [item["question_id"], item["question_type"], next(right, "")]
        out.writerow([*row, len(shown), wrong, took])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("do", choices=["embed", "load", "hook", "recall"])
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--store", choices=["pg", "sqlite"])
    parser.add_argument("--part", default="final", choices=["final", "tuning"])
    parser.add_argument("--equal-heat", action="store_true", help="for the hook")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    {"embed": embed, "load": load}.get(args.do, ask_all)(args)


if __name__ == "__main__":
    main()
