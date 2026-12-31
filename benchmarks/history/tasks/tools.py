#!/usr/bin/env python3
"""The linters, formatters and gates a repository demands, at the version it pins.

    python -m benchmarks.history.tasks.tools OWNER/NAME --bench DIR

``recipes.json`` says for each tool the file that pins it and how to read the version
there, and the command of each check. This installs the tools of the cut commit in
``public/tools``, runs the checks on its tree without network, and records both in
``work/config.json``. The version is read again in the parent tree of every task.

source: PROTOCOL.md, "Dependencies" and "How a patch is judged" """

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from benchmarks.history.tasks import trees
from benchmarks.history.tasks.environment import PYTHON, RECIPES, uv
from benchmarks.history.tasks.suite import RUN_SECONDS, Suite, scratch


def pinned(clone: Path, sha: str, tools: Mapping[str, Sequence[str]]) -> list[str]:
    """``name==version`` of each tool the tree of ``sha`` pins."""
    listed = trees.git(clone, "ls-tree", "-r", "-z", "--name-only", sha).decode()
    present, found = set(listed.split("\0")), []
    for name, (path, pattern) in tools.items():
        text = trees.git(clone, "show", f"{sha}:{path}") if path in present else b""
        pin = re.search(pattern, text.decode("utf-8", "replace"))
        if pin:
            found.append(f"{name}=={pin[1]}")
    return found


def passes(tree: Path, suite: Suite, tools: Path, command: str) -> bool:
    """Whether ``command`` ends well in ``tree``, without network.

    The environment of the tests comes first on the ``PATH``: a linter the project
    installs next to its tests may need the project to be importable."""
    with scratch() as home:
        variables = suite.variables(Path(home))
        own, rest = variables["PATH"].split(":", 1)
        variables["PATH"] = f"{own}:{tools}/bin:{rest}"
        done = subprocess.run(
            ["unshare", "-n", "--", *command.split()], cwd=tree, env=variables,
            capture_output=True, timeout=RUN_SECONDS, check=False,
        )  # fmt: skip
    return done.returncode == 0


def try_tools(repo: Path, config: dict, recipe: dict) -> dict:
    """Install the tools of the cut commit; what they are and which checks pass."""
    clone, env = Path(config["clone"]), repo / "public" / "tools"
    wanted = pinned(clone, config["cut_sha"], recipe["tools"])
    if len(wanted) != len(recipe["tools"]):
        raise ValueError(f"the cut commit pins only {wanted}")
    version = recipe.get("tools_python", PYTHON)
    uv("venv", "-q", "--clear", "--python", version, str(env), cwd=repo)
    python = str(env / "bin" / "python")
    until = ("--exclude-newer", config["cut_date"])
    uv("pip", "install", "-q", "--python", python, *until, *wanted, cwd=repo)
    with tempfile.TemporaryDirectory(prefix="hb-", dir=repo / "work") as tree:
        trees.write_tree(clone, config["cut_sha"], Path(tree))
        trees.commit_all(Path(tree))
        suite = Suite(config["env"])
        tried = {
            name: passes(Path(tree), suite, env, command)
            for name, command in recipe["checks"].items()
        }
    return {
        "tools": wanted, "tools_env": str(env), "tool_pins": recipe["tools"],
        "checks": recipe["checks"], "checks_at_cut": tried,
    }  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("name")
    parser.add_argument("--bench", type=Path, required=True)
    args = parser.parse_args()
    recipe = json.loads(RECIPES.read_text("utf-8"))[args.name]
    repo = args.bench / args.name.split("/")[1].lower()
    file = repo / "work" / "config.json"
    config = json.loads(file.read_text("utf-8"))
    found = try_tools(repo, config, recipe)
    config |= found
    file.write_text(json.dumps(config, indent=1), "utf-8")
    print(json.dumps({key: found[key] for key in ("tools", "checks_at_cut")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
