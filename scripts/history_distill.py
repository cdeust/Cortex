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
from mcp_server.handlers.history_reading import anchor_facts, read_history  # noqa: E402 — sys.path is set above
from mcp_server.infrastructure import history_git as git  # noqa: E402 — sys.path is set above
from mcp_server.infrastructure.history_tickets import read_tickets  # noqa: E402 — sys.path is set above
from mcp_server.shared.redaction_gate import redact_text  # noqa: E402 — sys.path is set above

# source: ADR-1148 — about 12 000 tokens of events per call: long enough to
# share the fixed prompt, short enough that every event is read
_BATCH_CHARS = 48_000
_TIMEOUT_S = 900  # source: operational cap on one call; ADR-1148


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
        f"{COMMIT}:{sha}": redact_text(
            "\n".join(
                f"{path}: + {line.strip()}"
                for path, lines in files.items()
                for line in lines
                if line.strip()
            )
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
    kept.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return record


def distill(root: Path, rev: str, tickets: list, model: str, cache: Path, jobs: int):
    """Facts of the whole history, tied to the tree of ``rev``, and the run's count."""
    history = read_history(root, rev, tickets)
    groups = batches(history.events.values(), _BATCH_CHARS)
    cache.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(jobs) as pool:
        answers = list(
            pool.map(lambda group: _distill_batch(root, group, model, cache), groups)
        )
    facts, refused, unread = [], [], 0
    for group, record in zip(groups, answers, strict=True):
        try:
            read = read_answer(record["answer"], group, model)
        except ValueError:
            unread += 1
            continue
        facts += read.facts
        refused += read.refused
    stats = {
        "events": len(history.events), "batches": len(groups), "facts": len(facts),
        "refused": len(refused), "unread_batches": unread,
        "cost_usd": round(sum(record["cost_usd"] for record in answers), 4),
    }  # fmt: skip
    return anchor_facts(history, facts), stats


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
    lines = [json.dumps({"content": render_fact(f)}, ensure_ascii=False) for f in facts]
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
