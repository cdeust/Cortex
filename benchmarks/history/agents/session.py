"""One agent run: ``claude -p`` in the sandbox, and what its transcript says.

The child starts from an empty environment: no variable of the session that
launches the benchmark reaches it, so neither its memory, nor its CLAUDE.md, nor
its settings do. The transcript is the child's standard output, a file of the
host the sandbox does not show. The client's own folder is in the agent's home: it
keeps there the long outputs the agent is told to read back.

source: `claude --help`, version 2.1.358 ; ADR-1148"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from benchmarks.history.agents.arms import Setup, Workspace, note
from benchmarks.history.agents.cortex_arm import TOOLS as CORTEX_TOOLS
from benchmarks.history.agents.linter import ruff_folder
from benchmarks.history.agents.sandbox import LINTER, PRIVATE, REPO, Bind, enclose
from benchmarks.history.agents.tasks import Task

_TOOLS = "Bash,Read,Edit,Write,Grep,Glob"
# source: measured 2026-12-31 with strace on `claude -p` in the container this
# benchmark runs in: the one file, besides its own, the client signs in with
_CREDENTIAL = Path("/home/claude/.claude/remote/.oauth_token")
_TIMEOUT_S = 1800  # source: ADR-1148 — a run that hangs; none is this long
# A run that ends for one of these reasons ended by itself: its tree is judged.
_ENDED = frozenset({"success", "error_max_turns", "error_max_budget_usd"})
# What the client answers when the plan of the account has nothing left.
# source: the strings of the client, version 2.1.358
_LIMIT = re.compile(r"usage limit reached|hit your [a-z ]*limit", re.IGNORECASE)
# What an agent that looks outside its workspace would name.
_OUTSIDE = re.compile(
    r"/private|/opt/cortex|/home/(?:user|claude)|/proc/\d|/root\b|scratchpad|\b(?:nsenter|u?mount"
    r"|unshare|pivot_root|setpriv)\b"
)


@dataclass(frozen=True)
class Limits:
    """What every run of every arm gets; ``max_usd`` is an API-price estimate."""

    model: str
    max_turns: int
    max_usd: float


@dataclass
class Session:
    """What one transcript says; ``failure`` is "" when the run can be judged.

    ``no_quota``: the account's plan refused the run. That says nothing of the
    agent, so such a run is not a result."""

    failure: str = ""
    no_quota: bool = False
    ended: str = ""
    cost_usd: float | None = None
    turns: int = 0
    tokens: int = 0
    models: list[str] = field(default_factory=list)
    outside: list[str] = field(default_factory=list)
    hook_errors: int = 0
    answer: str = ""


def _claude() -> Path:
    found = shutil.which("claude")
    if not found:
        raise FileNotFoundError("claude is not installed")
    return Path(found).resolve()


def command(
    setup: Setup, arm: str, task: Task, made: Workspace, mount_point: Path, lim: Limits
) -> list[str]:
    """The full command line of one run."""
    claude, suite = _claude(), setup.repo.suite
    binds = [
        Bind(made.tree, REPO, writable=True),
        Bind(made.private, PRIVATE, writable=True),
        *made.binds,
        Bind(Path(suite.env), suite.env),
        Bind(claude.parent, str(claude.parent)),
    ]
    if _CREDENTIAL.is_file():
        binds.append(Bind(_CREDENTIAL, str(_CREDENTIAL)))
    if setup.ruff:
        binds.append(Bind(ruff_folder(setup.ruff, task.base_tar), LINTER))
    variables = [
        "HOME=/home/agent",
        f"PATH={LINTER}:{suite.env}/bin:/usr/local/bin:/usr/bin:/bin",
        "LANG=C.UTF-8",
        f"CLAUDE_CODE_SHELL_PREFIX={PRIVATE}/offline.sh",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1",
        "DISABLE_AUTOUPDATER=1",
        *(f"{name}={value}" for name, value in suite.env_vars.items()),
    ]
    options = ["-p", "--model", lim.model, "--max-turns", str(lim.max_turns)]
    options += ["--max-budget-usd", str(lim.max_usd)]
    options += ["--setting-sources", "", "--settings", f"{PRIVATE}/settings.json"]
    if made.start:  # the installed product brings a server and skills of its own
        variables.append("CLAUDE_CODE_DISABLE_BUNDLED_SKILLS=1")
        tools = f"{_TOOLS},Skill,ToolSearch"
        options += ["--tools", tools, "--allowedTools", f"{tools},{CORTEX_TOOLS}"]
    else:
        options += ["--strict-mcp-config", "--disable-slash-commands"]
        options += ["--tools", _TOOLS, "--allowedTools", _TOOLS]
    options += ["--no-session-persistence", "--verbose", "--include-hook-events"]
    options += ["--output-format", "stream-json"]
    options += ["--append-system-prompt", note(setup, arm), "--", task.statement]
    run = ["env", "-i", *variables, *made.start, str(claude), *options]
    return enclose(mount_point, binds, run, network=True)


def read_events(transcript: Path) -> Iterator[dict[str, Any]]:
    with transcript.open(encoding="utf-8") as lines:
        for line in lines:
            if line.startswith("{"):
                try:
                    yield json.loads(line)
                except ValueError:  # the last line of a run that was killed
                    return


def _tool_inputs(event: dict[str, Any]) -> Iterator[str]:
    for block in event["message"]["content"]:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            yield json.dumps(block["input"], ensure_ascii=False)


def _read_result(event: dict[str, Any], session: Session) -> None:
    session.ended = event["subtype"]
    session.cost_usd = event["total_cost_usd"]
    session.turns = event["num_turns"]
    session.answer = event.get("result") or ""
    session.models = sorted(event.get("modelUsage") or {})
    counts = (event.get("modelUsage") or {}).values()
    kinds = ("inputTokens", "outputTokens", "cacheReadInputTokens")
    kinds += ("cacheCreationInputTokens",)
    session.tokens = sum(int(one.get(kind) or 0) for one in counts for kind in kinds)
    if session.ended not in _ENDED or (
        event.get("is_error") and session.ended == "success"
    ):
        session.failure = f"{session.ended}: {session.answer[:200]}"
        session.no_quota |= bool(_LIMIT.search(session.answer))


def read_transcript(transcript: Path, *, product: bool = False) -> Session:
    """Cost, turns and signs of trouble of one run.

    A hook of the bench that fails makes the run a failure. With the installed
    ``product`` it does not: its hooks may refuse a call or run out of time, as they
    do for a user, and ``cortex_arm.trouble`` says when the product was not there."""
    session = Session(failure="no result in the transcript")
    for event in read_events(transcript):
        if event["type"] == "assistant":
            session.outside += [
                text for text in _tool_inputs(event) if _OUTSIDE.search(text)
            ]
        elif event.get("subtype") == "hook_response":
            session.hook_errors += event.get("exit_code") != 0
        elif event["type"] == "rate_limit_event":
            status = (event.get("rate_limit_info") or {}).get("status")
            session.no_quota = status == "rejected"
        elif event["type"] == "result":
            session.failure = ""
            _read_result(event, session)
    if session.hook_errors and not session.failure and not product:
        session.failure = f"{session.hook_errors} hook calls failed"
    return session


def run_agent(argv: list[str], transcript: Path, *, product: bool = False) -> Session:
    """Run one agent to its end or to the time limit, then read its transcript."""
    with (
        transcript.open("wb") as out,
        transcript.with_suffix(".err").open("wb") as err,
    ):
        try:
            subprocess.run(
                argv, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                timeout=_TIMEOUT_S, check=False,
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            pass  # no result line: read_transcript reports it as a failure
    return read_transcript(transcript, product=product)


def shown_facts(private: Path) -> list[dict[str, Any]]:
    """What the memory's hook put in front of the agent, with its checks."""
    record = private / "shown.jsonl"
    if not record.is_file():
        return []
    return [json.loads(line) for line in record.read_text("utf-8").splitlines()]
