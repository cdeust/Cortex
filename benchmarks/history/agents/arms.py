"""The arms: what each one puts in front of the same agent for the same task.

- ``none``: the task's tree, one commit, no past;
- ``git``: the real history up to the cut date, one commit that brings the tree
  to the task's base, and the tickets as text files;
- ``history``: exactly ``git``, plus the history memory through its hook;
- ``irrelevant``: exactly ``history``, with the facts of other tasks;
- ``cortex``: exactly ``git``, plus the installed product (``cortex_arm.py``).

Everything else is equal: same prompt, same options, same settings file. An arm
without a memory has a hook too; it says nothing.

source: ADR-1148"""

from __future__ import annotations

import json
import random
import shutil
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from benchmarks.history.agents.arm_hook import OTHERS
from benchmarks.history.agents.cortex_arm import Installed, add_cortex
from benchmarks.history.agents.memory import Memory, place_ledger
from benchmarks.history.agents.sandbox import HERE, PRIVATE, REPO, TICKETS, Bind
from benchmarks.history.agents.tasks import Repo, Task
from benchmarks.history.tasks import trees
from mcp_server.infrastructure.history_tickets import TicketRecord, read_tickets

_IDENTITY = ("-c", "user.name=bench", "-c", "user.email=bench@localhost")
_SILENT_HOOK = "#!/bin/bash\nexec cat > /dev/null\n"
# Started by its path, not with ``-m``, and without the PYTHONPATH of the tests:
# both put the workspace first, and the workspace may hold an ``mcp_server`` too.
_MEMORY_HOOK = f"""#!/bin/bash
unset PYTHONPATH
export CORTEX_CLAUDE_DIR={PRIVATE}/cortex
exec {PRIVATE}/venv/bin/python {PRIVATE}/runtime/arm_hook.py
"""
_COMMAND = [{"type": "command", "command": f"{PRIVATE}/hook.sh"}]
# The same file in every arm. The deny rules keep the file tools out of what
# offline.sh hides from the shell.
_SETTINGS = {
    "permissions": {"deny": [f"Read(/{PRIVATE}/**)", "Read(//home/claude/**)"]},
    "hooks": {
        "UserPromptSubmit": [{"hooks": _COMMAND}],
        "PostToolUse": [{"matcher": "Read|Edit|Write", "hooks": _COMMAND}],
    },
}


@dataclass(frozen=True)
class Setup:
    """What the arms of one repository are built from."""

    repo: Repo
    tasks: Sequence[Task]
    memory: Memory
    tickets: Path | None  # text files, one per ticket
    ruff: Path | None = None  # the store of ``linter.py``
    installed: Installed | None = None  # what the arm ``cortex`` adds


@dataclass(frozen=True)
class Workspace:
    """One prepared run: the agent's tree, and what the sandbox shows."""

    tree: Path
    private: Path
    binds: tuple[Bind, ...]
    start: tuple[str, ...] = ()  # what starts the client; none: it starts alone


def _commit_base(tree: Path, task: Task, message: str) -> None:
    """Make the tree the task's base, whatever it was, in one commit."""
    trees.unpack(task.base_tar, tree)
    trees.git(tree, "add", "-A", "-f")
    trees.git(tree, *_IDENTITY, "commit", "-q", "--allow-empty", "-m", message)
    # what a gate that compares with the main branch looks for: this very commit
    trees.git(tree, "update-ref", "refs/remotes/origin/main", "HEAD")


def _private(folder: Path, hook: str) -> Path:
    private = folder / "private"
    private.mkdir()
    shutil.copy(HERE / "offline.sh", private)
    (private / "hook.sh").write_text(hook, encoding="utf-8")
    (private / "hook.sh").chmod(0o755)
    (private / "settings.json").write_text(json.dumps(_SETTINGS), encoding="utf-8")
    return private


def none(setup: Setup, task: Task, folder: Path) -> Workspace:
    tree = folder / "repo"
    tree.mkdir(parents=True)
    trees.git(tree, "init", "-q", "-b", "main")
    _commit_base(tree, task, "initial commit")
    return Workspace(tree, _private(folder, _SILENT_HOOK), ())


def git(setup: Setup, task: Task, folder: Path) -> Workspace:
    tree = folder / "repo"
    folder.mkdir(parents=True)
    source = str(setup.repo.history)
    trees.git(folder, "clone", "-q", "--no-hardlinks", source, str(tree))
    trees.git(tree, "remote", "remove", "origin")
    trees.git(tree, "rm", "-r", "-q", "-f", ".")
    _commit_base(tree, task, f"work since {setup.repo.cut_date[:10]}")
    binds = (Bind(setup.tickets, TICKETS),) if setup.tickets else ()
    return Workspace(tree, _private(folder, _SILENT_HOOK), binds)


def history(setup: Setup, task: Task, folder: Path) -> Workspace:
    base = git(setup, task, folder)
    (base.private / "hook.sh").write_text(_MEMORY_HOOK, encoding="utf-8")
    place_ledger(setup.memory, base.private / "cortex")
    code = Bind(setup.memory.runtime, f"{PRIVATE}/runtime")
    python = Bind(Path(sys.prefix), f"{PRIVATE}/venv")
    return Workspace(base.tree, base.private, (*base.binds, code, python))


def irrelevant(setup: Setup, task: Task, folder: Path) -> Workspace:
    made = history(setup, task, folder)
    others = [other.statement for other in setup.tasks if other.id != task.id]
    random.Random(task.id).shuffle(others)
    (made.private / OTHERS).write_text(json.dumps(others), encoding="utf-8")
    return made


def cortex(setup: Setup, task: Task, folder: Path) -> Workspace:
    if setup.installed is None:
        raise ValueError("the arm cortex needs --installed")
    names = iter(setup.repo.suite.env_vars)
    return add_cortex(git(setup, task, folder), setup.installed, names)


ARMS: dict[str, Callable[[Setup, Task, Path], Workspace]] = {
    "none": none,
    "git": git,
    "history": history,
    "irrelevant": irrelevant,
    "cortex": cortex,
}


def _ticket_text(ticket: TicketRecord) -> str:
    kind = "Pull request" if ticket.is_pull_request else "Issue"
    head = f"{kind} #{ticket.number}: {ticket.title}\nOpened: {ticket.created_at[:10]}"
    if ticket.labels:
        head += f"\nLabels: {', '.join(ticket.labels)}"
    comments = [f"Comment:\n{comment}" for comment in ticket.comments]
    return "\n\n".join([head, ticket.body, *comments]) + "\n"


def write_tickets(export: Path, cut_date: str, folder: Path) -> Path:
    """The tickets as they stood at the cut, one readable file each."""
    folder.mkdir(parents=True)
    for ticket in read_tickets(export, cut_date):
        text = _ticket_text(ticket)
        (folder / f"{ticket.number}.md").write_text(text, encoding="utf-8")
    return folder


def note(setup: Setup, arm: str) -> str:
    """What the agent is told about its surroundings, besides the task."""
    cut = setup.repo.cut_date[:10]
    text = (
        f"The project is in {REPO}. Make the change the user describes in its source "
        "files. Work alone to the end: nobody answers questions, there is no network "
        "and nothing can be installed. "
        "Run only the tests that concern your change, the whole suite is slow here: "
        f"python -m pytest {' '.join(setup.repo.suite.test_prefix)} FILE..."
    )
    if arm == "none":
        return text
    text += f"\nThe git history goes back to the start of the project, up to {cut}."
    if setup.tickets:
        text += (
            f" Its issues and pull requests up to that date are text files in "
            f"{TICKETS}, one per number."
        )
    return text
