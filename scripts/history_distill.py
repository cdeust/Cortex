#!/usr/bin/env python3
"""Have an agent read a repository's history and write its facts, once.

Runs before any retrieval: events go out in batches to ``claude -p`` with no
tool and no setting loaded, facts come back, and each is kept only if its quote
and its reason are in the event word for word (``core/history_distill.py``).
Answers are cached by batch, so a stopped run resumes and pays nothing twice.

    python scripts/history_distill.py <clone> --out facts.jsonl \
        [--rev REV] [--before DATE] [--tickets DIR] [--model NAME] [--jobs N]

The facts file is what ``ingest_history`` takes as ``facts_path``.

source: ADR-1148"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp_server.core.history_distill import batches, build_prompt, read_answer  # noqa: E402 — sys.path is set above
from mcp_server.core.history_model import COMMIT, HistoryEvent, render_fact  # noqa: E402 — sys.path is set above
from mcp_server.core.history_text import cleaned  # noqa: E402 — sys.path is set above
from mcp_server.handlers.history_reading import anchor_facts, read_history  # noqa: E402 — sys.path is set above
from mcp_server.infrastructure import history_git as git  # noqa: E402 — sys.path is set above
from mcp_server.infrastructure.history_tickets import read_tickets  # noqa: E402 — sys.path is set above

# source: ADR-1148 — characters of events per call: long enough to share the
# fixed prompt, short enough that every event is read
_BATCH_CHARS = 48_000
_TIMEOUT_S = 900  # source: operational cap on one call; ADR-1148
# source: ADR-1148 — start of a patch that is cleaned: ten times what the prompt
# shows, so that no secret is cut in two where it shows. Not the whole patch: one
# of 2 MB takes 14 s to redact, measured 2026-12-31 on 4 cores
_DIFF_CHARS = 18_000


def ask_claude(prompt: str, model: str) -> dict:
    """One answer of ``claude -p`` with no tools, no settings and no MCP server."""
    argv = ["claude", "-p", "--safe-mode", "--strict-mcp-config", "--tools", ""]
    argv += ["--no-session-persistence", "--output-format", "json"]
    argv += ["--system-prompt", "You extract sourced facts and answer in JSON."]
    argv += ["--model", model]
    with tempfile.TemporaryDirectory() as empty:
        done = subprocess.run(
            argv, input=prompt, cwd=empty, capture_output=True, text=True,
            timeout=_TIMEOUT_S, check=False,
        )  # fmt: skip
    if done.returncode != 0:
        raise RuntimeError(f"claude -p: {done.stderr[:300] or done.stdout[:300]}")
    return json.loads(done.stdout)


def _diffs(root: Path, events: list[HistoryEvent]) -> dict[str, str]:
    shas = [event.ref for event in events if event.kind == COMMIT]
    return {
        f"{COMMIT}:{sha}": cleaned(
            "\n".join(
                f"{path}: + {line.strip()}"
                for path, lines in files.items()
                for line in lines
                if line.strip()
            )[:_DIFF_CHARS]
        )
        for sha, files in git.added_lines(root, shas).items()
    }


def _distill_batch(
    root: Path, events: list[HistoryEvent], model: str, cache: Path
) -> dict:
    prompt = build_prompt(events, _diffs(root, events))
    key = hashlib.sha256(f"{model}\n{prompt}".encode()).hexdigest()[:16]
    kept = cache / f"{key}.json"
    if kept.exists():
        return json.loads(kept.read_text(encoding="utf-8"))
    answer = ask_claude(prompt, model)
    record = {"answer": answer["result"], "cost_usd": answer["total_cost_usd"]}
    # Whole or absent: half an answer would stop every later run.
    part = kept.with_suffix(".part")
    part.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    part.replace(kept)
    return record


def distill(root: Path, rev: str, tickets: list, model: str, cache: Path, jobs: int):
    """Facts per event read, tied to the tree of ``rev``, and the run's count."""
    history = read_history(root, rev, tickets)
    groups = batches(history.events.values(), _BATCH_CHARS)
    cache.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(jobs) as pool:
        answers = list(
            pool.map(lambda group: _distill_batch(root, group, model, cache), groups)
        )
    facts, refused, unread, sources = [], [], 0, []
    for group, record in zip(groups, answers, strict=True):
        try:
            read = read_answer(record["answer"], group, model)
        except ValueError:
            unread += 1
            continue
        sources += [event.source for event in group]
        facts += read.facts
        refused += read.refused
    stats = {
        "events": len(history.events), "batches": len(groups), "facts": len(facts),
        "refused": len(refused), "unread_batches": unread,
        "cost_usd": round(sum(record["cost_usd"] for record in answers), 4),
    }  # fmt: skip
    by_event: dict[str, list[str]] = {source: [] for source in sources}
    for fact in anchor_facts(history, facts):
        by_event[fact.source].append(render_fact(fact))
    return by_event, stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("clone", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rev", default="HEAD")
    parser.add_argument("--before", default="", help="ISO date: read nothing later")
    parser.add_argument("--tickets", type=Path)
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args()
    root = args.clone.resolve()
    rev = (
        git.last_commit_before(root, args.before, args.rev) if args.before else args.rev
    )
    tickets = read_tickets(args.tickets, args.before) if args.tickets else []
    cache = args.out.with_suffix(".cache")
    facts, stats = distill(root, rev, tickets, args.model, cache, args.jobs)
    lines = [
        json.dumps({"source": source, "facts": found}, ensure_ascii=False)
        for source, found in facts.items()
    ]
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    from mcp_server.hooks.wiring import wire_composition_root  # noqa: PLC0415 — source: issue #560

    wire_composition_root()
    raise SystemExit(main())
