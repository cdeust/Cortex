#!/usr/bin/env python3
"""Build the environment of a repository as of the cut, and try its suite there.

    python -m benchmarks.history.tasks.environment OWNER/NAME --screened FILE \
        --clones DIR --bench DIR

``recipes.json`` says what to install and which tests make the suite; it was written
from the tree of the cut commit only. The package itself is installed for its metadata
and commands, then its code is removed: only the tree's code can run. This is
criterion 9 of the protocol; the result is written in ``work/config.json``.

source: PROTOCOL.md, "Dependencies" and "Frozen repositories: criteria" """

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path

from benchmarks.history.tasks import trees
from benchmarks.history.tasks.suite import (
    PASSED,
    Suite,
    SuiteTimeoutError,
    run_tests,
    scratch,
)

PYTHON = "3.12"  # source: choice — accepted by every recipe, present on the machine
SUITE_SECONDS = 600  # source: PROTOCOL.md, criterion 9
MIN_PASSED = 0.95  # source: PROTOCOL.md, criterion 9
RECIPES = Path(__file__).resolve().parent.parent / "recipes.json"
_PREFIX = ("-p", "no:cacheprovider")  # nothing is kept between two runs
_NOT_RANDOM = ("-p", "no:randomly")  # unless the recipe fixes the seed


def uv(*args: str, cwd: Path, extra: dict[str, str] | None = None) -> str:
    """What uv says; an error when it fails."""
    done = subprocess.run(
        ["uv", *args], cwd=cwd, env={**os.environ, **(extra or {})},
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if done.returncode:
        raise RuntimeError(f"uv {args[0]}: {done.stderr[-2000:]}")
    return done.stdout


def strip_code(env: Path, package: str) -> None:
    """Remove an installed package's modules; keep its metadata and commands."""
    site = next((env / "lib").glob("python*/site-packages"))
    stem = package.replace("-", "_").lower()
    found = [
        d for d in site.glob("*.dist-info") if d.name.lower().startswith(f"{stem}-")
    ]
    for line in (found[0] / "RECORD").read_text("utf-8").splitlines():
        path = line.rsplit(",", 2)[0].strip('"')
        if not path.startswith("..") and ".dist-info/" not in path:
            (site / path).unlink(missing_ok=True)


def build(tree: Path, env: Path, recipe: dict, cut_date: str) -> list[str]:
    """Install what the recipe asks as of the cut; returns the pinned lines."""
    uv("venv", "-q", "--python", PYTHON, str(env), cwd=tree)
    # pytest-xdist only shortens the suite's trial; tasks run in one process
    wanted = [*recipe["install"], "pytest-xdist"]
    uv(
        "pip", "install", "-q", "--python", str(env / "bin" / "python"),
        "--exclude-newer", cut_date, *wanted, cwd=tree, extra=recipe.get("build_vars"),
    )  # fmt: skip
    for package in recipe["packages"]:
        strip_code(env, package)
    listed = uv("pip", "freeze", "--python", str(env / "bin" / "python"), cwd=tree)
    return [line for line in listed.splitlines() if " @ file:" not in line]


def try_suite(tree: Path, suite: Suite, targets: list[str]) -> dict:
    """Outcomes of the suite of the cut commit, and what criterion 9 says."""
    trees.commit_all(tree)
    began = time.monotonic()
    try:
        found = run_tests(tree, suite, ["-n", "4", *targets], SUITE_SECONDS)
    except SuiteTimeoutError:
        return {"failed": "9 suite too slow"}
    counts = Counter(found.values())
    ran = counts[PASSED] + counts["failed"]
    share = counts[PASSED] / ran if ran else 0.0
    record = {"outcomes": dict(counts), "seconds": round(time.monotonic() - began)}
    record["passed_share"] = round(share, 4)
    return record if share >= MIN_PASSED else {**record, "failed": "9 suite"}


def prepare(name: str, screened: dict, clone: Path, cut_date: str, bench: Path) -> dict:
    """Environment, trial and ``work/config.json`` of one repository."""
    recipe = json.loads(RECIPES.read_text("utf-8"))[name]
    short = name.split("/")[1].lower()
    repo = bench / short
    env = repo / "public" / "venv"
    (repo / "work").mkdir(parents=True, exist_ok=True)
    env.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hb-", dir=repo / "work") as folder:
        tree = Path(folder) / "tree"
        trees.write_tree(clone, screened["cut_sha"], tree)
        trees.commit_all(tree)  # some build scripts ask git for the commit
        try:
            pinned = build(tree, env, recipe, cut_date)
        except RuntimeError as failed:
            return {"failed": "9 environment", "detail": str(failed)}
        with scratch(repo / "work") as clean:
            trees.write_tree(clone, screened["cut_sha"], Path(clean))
            variables = recipe.get("env_vars", {})
            prefix = (*_PREFIX, *recipe.get("test_prefix", _NOT_RANDOM))
            suite = Suite(str(env), prefix, variables)
            trial = try_suite(Path(clean), suite, recipe["suite"])
    config = {
        "name": short, "url": f"https://github.com/{name}",
        "clone": str(clone.resolve()),
        "cut_date": cut_date, "cut_sha": screened["cut_sha"], "tip": screened["tip"],
        "python": PYTHON, "install": pinned, "test_prefix": list(prefix),
        "env_vars": variables, "env": str(env), "trial": trial,
    }  # fmt: skip
    (repo / "work" / "config.json").write_text(json.dumps(config, indent=1), "utf-8")
    return trial


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("name")
    parser.add_argument("--screened", type=Path, required=True)
    parser.add_argument("--clones", type=Path, required=True)
    parser.add_argument("--bench", type=Path, required=True)
    parser.add_argument("--cut", required=True)
    args = parser.parse_args()
    records = json.loads(args.screened.read_text("utf-8"))
    screened = next(r for r in records if r["repository"] == args.name)
    clone = args.clones / "full" / f"{args.name.replace('/', '__')}.git"
    print(json.dumps(prepare(args.name, screened, clone, args.cut, args.bench)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
