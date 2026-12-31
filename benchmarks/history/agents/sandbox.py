"""A command line that runs a process in a file system made for it alone.

The agent under test must not reach the answers: the hidden tests, the real
fix, the later history of the repository, the transcripts of other runs. So the
process gets a new root that holds the system, its workspace and what is listed,
and nothing else (``enclose.sh``). It is a white list: a folder nobody thought
of is absent, not covered.

Needs root and ``unshare`` (util-linux).

source: ADR-1148"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Where the workspace, the tickets and the harness's own files are inside.
REPO, TICKETS, PRIVATE = "/work/repo", "/work/tickets", "/private"
LINTER = "/opt/ruff"


@dataclass(frozen=True)
class Bind:
    """``source`` of the host, seen at ``target`` inside."""

    source: Path
    target: str
    writable: bool = False


def enclose(
    mount_point: Path, binds: Sequence[Bind], command: Sequence[str], *, network: bool
) -> list[str]:
    """``command`` in a root of its own, started in the workspace.

    ``mount_point`` is an empty folder; nothing is written to it on the host.
    Every process inside ends with the first one.
    """
    argv = ["unshare", "--mount", "--pid", "--fork", "--kill-child"]
    if not network:
        argv.append("--net")
    argv += [str(HERE / "enclose.sh"), str(mount_point), REPO]
    for bind in binds:
        flag = "--rw" if bind.writable else "--ro"
        argv += [flag, str(bind.source), bind.target]
    return [*argv, "--", *command]
