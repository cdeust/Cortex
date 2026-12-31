"""The arm ``cortex``: exactly ``git``, plus the product as a user has it.

The plugin is installed and its store filled once, by ``cortex_install.sh``. Every
run starts from that same HOME, read-only under a layer of its own that ends with
the run (``cortex_start.sh``). Its hooks, its MCP server and its skills are the ones
its manifest declares. It runs as the user who installed it, with a loopback and no
other network; the client and the agent's own commands stay as in ``git``.

The release is later than the cut and holds the real fixes: the client's side has
its manifest, skills, commands and agents, never its source.

source: ../PROTOCOL.md, point 19 ; ADR-1148"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from benchmarks.history.agents.sandbox import HERE, PRIVATE, Bind

RELEASE = "/opt/cortex-release"
# source: the names the client gives the server and tools of this plugin, read in
# the first record of a run, version 2.1.358
SERVER = "plugin:hypermnesia-mcp:cortex"
TOOLS = "mcp__plugin_hypermnesia-mcp_cortex"
_SHOWN = (".claude-plugin", "skills", "commands", "claude-agents")
_SKILL = "hypermnesia-mcp:"
_MEMORY = f"{PRIVATE}/cortex"
# What the product logs when it goes on with less than its models.
# source: mcp_server/infrastructure/embedding_model_lifecycle.py and
# mcp_server/core/reranker.py of v4.24.0
_LESSER = re.compile(r"Embedding fallback ENGAGED|re-ranking is DISABLED")
# source: https://code.claude.com/docs/en/hooks, "Exit code 2": the call is refused
# and the hook's error output is given to the model
_REFUSED = 2
# source: mcp_server/hooks/session_start_status.py of v4.24.0
_READY = re.compile(r"Cortex ready: PostgreSQL .*semantic search on")
_KEPT_CHARS = 2000  # source: enough to read what an answer says; its length is kept


@dataclass(frozen=True)
class Installed:
    """What ``cortex_install.sh`` left, and the release it installed."""

    home: Path
    release: Path


def _declared(release: Path) -> list[str]:
    """Every command the plugin's manifest makes the client start."""
    manifest = json.loads((release / ".claude-plugin/plugin.json").read_text("utf-8"))
    hooks = [
        hook["command"]
        for groups in manifest["hooks"].values()
        for group in groups
        for hook in group["hooks"]
    ]
    servers = [
        " ".join([server["command"], *server["args"]])
        for server in manifest["mcpServers"].values()
    ]
    root = "${CLAUDE_PLUGIN_ROOT}"
    return [command.replace(root, RELEASE) for command in (*hooks, *servers)]


def add_cortex(made: Any, installed: Installed, unset: Iterator[str]) -> Any:
    """The workspace of ``git`` with the installed product beside it."""
    folder = made.private / "cortex"
    folder.mkdir()
    for name, script in (("start", "cortex_start.sh"), ("enter", "cortex_enter.sh")):
        shutil.copy(HERE / script, folder / f"{name}.sh")
    shutil.copy(HERE / "cortex_check.py", folder / "check.py")
    commands = "".join(f"{command}\n" for command in _declared(installed.release))
    (folder / "commands").write_text(commands, encoding="utf-8")
    (folder / "unset").write_text("".join(f"{name}\n" for name in unset), "utf-8")
    settings = json.loads((made.private / "settings.json").read_text("utf-8"))
    settings["permissions"]["deny"].append("Read(//proc/**)")
    settings |= json.loads((installed.home / ".claude/settings.json").read_text())
    (made.private / "settings.json").write_text(json.dumps(settings), "utf-8")
    binds = [
        Bind(installed.home, f"{_MEMORY}/home"),
        Bind(installed.release, f"{_MEMORY}/release"),
        *(Bind(installed.release / name, f"{RELEASE}/{name}") for name in _SHOWN),
    ]
    start = (f"{_MEMORY}/start.sh",)
    return replace(made, binds=(*made.binds, *binds), start=start)


def _blocks(event: dict[str, Any], kind: str) -> Iterator[dict[str, Any]]:
    content = event["message"]["content"]
    for block in content if isinstance(content, list) else ():
        if isinstance(block, dict) and block.get("type") == kind:
            yield block


def _hook(event: dict[str, Any]) -> dict[str, Any]:
    """One answer of a hook; ``injected`` is what the client shows the model."""
    said, code = event["stdout"], event.get("exit_code")
    try:
        answer = json.loads(said)
    except ValueError:
        answer = {"hookSpecificOutput": {"additionalContext": said.strip()}}
    shown = (answer.get("hookSpecificOutput") or {}).get("additionalContext") or ""
    return {
        "event": event["hook_event"],
        "exit": code,
        "outcome": event.get("outcome"),
        "told_user": answer.get("systemMessage") or "",
        "injected": event["stderr"] if code == _REFUSED else shown,
    }


def _is_ours(name: str, given: dict[str, Any]) -> bool:
    return name.startswith(TOOLS) or (
        name == "Skill" and _SKILL in str(given.get("skill"))
    )


def read_use(events: Iterator[dict[str, Any]], private: Path) -> dict[str, Any]:
    """What the product did in one run: served, fired, injected, was asked."""
    folder = private / "cortex"
    served = (folder / "served.json").read_text("utf-8") or "{}"
    use: dict[str, Any] = {"served": json.loads(served), "server": "", "hooks": []}
    calls: dict[str, dict[str, Any]] = {}
    for event in events:
        if event.get("subtype") == "init":
            status = {one["name"]: one["status"] for one in event["mcp_servers"]}
            use["server"] = status.get(SERVER, "absent")
        elif event.get("subtype") == "hook_response":
            answer = _hook(event)
            if answer["injected"] or answer["told_user"] or answer["exit"]:
                use["hooks"].append(answer)
        elif event["type"] == "assistant":
            for block in _blocks(event, "tool_use"):
                if _is_ours(block["name"], block["input"]):
                    call = {"tool": block["name"], "input": block["input"]}
                    calls[block["id"]] = call
        elif event["type"] == "user":
            for block in _blocks(event, "tool_result"):
                if block["tool_use_id"] in calls:
                    text = json.dumps(block.get("content"), ensure_ascii=False)
                    calls[block["tool_use_id"]] |= {
                        "error": bool(block.get("is_error")),
                        "chars": len(text),
                        "answer": text[:_KEPT_CHARS],
                    }
    fired = (folder / "fired.log").read_text("utf-8").splitlines()
    use["fired"] = [re.split(r"[ .]", line.rstrip("'"))[-1] for line in fired[1:]]
    use["calls"] = list(calls.values())
    use["errors"] = (folder / "errors.log").read_text("utf-8")
    telemetry = folder / "after" / "telemetry.jsonl"
    lines = telemetry.read_text("utf-8").splitlines() if telemetry.exists() else []
    use["telemetry"] = [json.loads(line) for line in lines]
    return use


def trouble(use: dict[str, Any]) -> str:
    """Why a run did not have the whole product; "" when it had."""
    if not use["served"].get("complete"):
        return "the product was not complete before the run"
    if use["server"] != "connected":
        return f"the product's MCP server was {use['server']}"
    if not any(_READY.search(hook["told_user"]) for hook in use["hooks"]):
        return "the product did not say at the start that it was ready"
    if _LESSER.search(use["errors"]):
        return "the product went on without one of its models"
    return ""
