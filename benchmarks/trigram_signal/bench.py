"""LoCoMo asked of PostgreSQL's recall, one memory a turn, through one tree's code.

Rules and results: benchmarks/trigram_signal/PROTOCOL.md and ADR-1152. The code under
test is the one on PYTHONPATH, so "before" and "after" are two trees. Never run it
against a live store: DATABASE_URL must name an empty database ``bench_*``. ``load``
ends by freezing the memories: the ``recall`` tool counts what it returns, so each
answer changed the next ones.

    python -m benchmarks.trigram_signal.bench load  --data locomo10.json --work DIR
    python -m benchmarks.trigram_signal.bench first --data ... --work DIR --out rows.csv
    python -m benchmarks.trigram_signal.bench tool  --data ... --work DIR --out rows.csv
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import random
import re
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

from benchmarks.two_stores.bench import open_store
from mcp_server.core.reranker import ensure_reranker_loaded
from mcp_server.handlers import recall
from mcp_server.infrastructure.embedding_engine import EmbeddingEngine

SEED, SAMPLE = 1152, 300  # source: PROTOCOL.md
_DIM = 384  # source: memory_config.EMBEDDING_DIM
_SHOWN, _POOL = 10, 30  # source: PROTOCOL.md, hit@10 over the first stage's 30
_TYPOS, _LONG_WORD = 2, 5  # source: PROTOCOL.md, two words of five letters or more
_ANSWERABLE = (1, 2, 3, 4)  # source: LoCoMo, category 5 has no answer to find
_MAX_SESSIONS = 100  # source: LoCoMo, above its longest conversation
_BATCH = 128  # source: test fixture -- memory use only, the vectors do not depend on it
_WRITTEN = datetime(2026, 12, 1, tzinfo=timezone.utc)  # source: PROTOCOL.md, one age
# No UPDATE of a memory goes through any more.
_FREEZE = """
CREATE OR REPLACE FUNCTION bench_keep() RETURNS trigger LANGUAGE plpgsql
AS 'BEGIN RETURN NULL; END';
CREATE OR REPLACE TRIGGER bench_frozen BEFORE UPDATE ON memories
FOR EACH ROW EXECUTE FUNCTION bench_keep()
"""
# source: core/pg_recall_weights.py at 4.24.0, a question with no special intent
_WEIGHTS = {"vector": 1.0, "fts": 0.5, "heat": 0.3, "ngram": 0.3, "recency": 0.0}


class Question(NamedTuple):
    """A question, its two writings, and the turns that answer it."""

    name: str
    domain: str
    texts: dict[str, str]
    evidence: list[str]


def misspell(text: str, rng: random.Random) -> str:
    """Two neighbouring letters swapped, in two of the longer words."""
    words = text.split(" ")
    longer = [i for i, w in enumerate(words) if len(re.sub(r"\W", "", w)) >= _LONG_WORD]
    for i in rng.sample(longer, min(_TYPOS, len(longer))):
        word, at = words[i], rng.randrange(1, len(words[i]) - 2)
        words[i] = word[:at] + word[at + 1] + word[at] + word[at + 2 :]
    return " ".join(words)


def turns(data: list[dict]) -> Iterator[tuple[str, str, str]]:
    """Every turn of every conversation: its project, its name, its text."""
    for number, item in enumerate(data):
        talk = item["conversation"]
        for session in range(1, _MAX_SESSIONS):
            for turn in talk.get(f"session_{session}") or []:
                said = f"[{talk[f'session_{session}_date_time']}] "
                said += f"{turn['speaker']}: {turn['text']}"
                if turn.get("blip_caption"):
                    said += f" ({turn['blip_caption']})"
                yield f"c{number}", turn["dia_id"], said


def questions(data: list[dict]) -> list[Question]:
    """The questions that name the turns where their answer is."""
    rng, found = random.Random(SEED), []
    for number, item in enumerate(data):
        for at, asked in enumerate(item["qa"]):
            cited = " ".join(asked.get("evidence") or [])
            evidence = sorted(set(re.findall(r"D\d+:\d+", cited)))
            if asked["category"] in _ANSWERABLE and evidence:
                text = str(asked["question"])
                texts = {"as written": text, "misspelt": misspell(text, rng)}
                found.append(Question(f"{number}:{at}", f"c{number}", texts, evidence))
    return found


def load(args: argparse.Namespace, data: list[dict]) -> None:
    """One memory a turn, each conversation in a project of its own."""
    store, engine, names = open_store(args), EmbeddingEngine(dim=_DIM), {}
    if store.count_memories()["total"]:
        raise SystemExit("the store is not empty")
    rows = list(turns(data))
    for start in range(0, len(rows), _BATCH):
        part = rows[start : start + _BATCH]
        vectors = engine.encode_batch([text for _, _, text in part])
        for (domain, name, text), vector in zip(part, vectors, strict=True):
            row = {"content": text, "embedding": vector, "domain": domain}
            row |= {"created_at": _WRITTEN, "heat": 1.0, "source": "bench"}
            row |= {"directory_context": f"/bench/{domain}"}
            names[str(store.insert_memory(row))] = name
    if engine.mode != "neural":
        raise SystemExit(f"the model is {engine.mode}, not neural")
    store._conn.execute("ANALYZE memories")
    store._conn.execute(_FREEZE)
    store._conn.commit()
    (args.work / "turns.json").write_text(json.dumps(names))


def _first(store: Any) -> Callable[[str, str], list[str]]:
    """``recall_memories`` alone, with the weights of production."""
    engine = EmbeddingEngine(dim=_DIM)

    def ask(text: str, domain: str) -> list[str]:
        asked = {"query_text": text, "query_embedding": engine.encode(text)}
        asked |= {"domain": domain, "min_heat": 0.0, "max_results": _POOL}
        found = store.recall_memories(**asked, weights=_WEIGHTS)
        return [str(m["memory_id"]) for m in found][:_SHOWN]

    return ask


def _tool(_store: Any) -> Callable[[str, str], list[str]]:
    """The ``recall`` tool, with its reranker."""
    if ensure_reranker_loaded().state != "loaded":
        raise SystemExit("the reranker is not loaded")

    def ask(text: str, domain: str) -> list[str]:
        asked = {"query": text, "domain": domain, "max_results": _SHOWN}
        found = asyncio.run(recall.handler(asked))["memories"]
        return [str(m.get("memory_id", m.get("id"))) for m in found]

    return ask


def ask_all(args: argparse.Namespace, data: list[dict]) -> None:
    """One row a question and a writing: the rank of the first right turn."""
    ask = (_first if args.do == "first" else _tool)(open_store(args))
    names, picked = json.loads((args.work / "turns.json").read_text()), questions(data)
    if args.do == "tool":
        picked = random.Random(SEED).sample(picked, SAMPLE)
    with args.out.open("w", newline="") as lines:
        out = csv.writer(lines)
        out.writerow(["question_id", "series", "rank", "seconds"])
        for question in picked:
            for series, text in question.texts.items():
                began = time.perf_counter()
                shown = [names[i] for i in ask(text, question.domain)]
                took = round(time.perf_counter() - began, 4)
                right = (n for n, s in enumerate(shown, 1) if s in question.evidence)
                out.writerow([question.name, series, next(right, ""), took])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("do", choices=["load", "first", "tool"])
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    args.store = "pg"
    data = json.loads(args.data.read_text("utf-8"))
    (load if args.do == "load" else ask_all)(args, data)


if __name__ == "__main__":
    main()
