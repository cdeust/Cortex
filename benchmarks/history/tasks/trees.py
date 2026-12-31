"""Trees, patches and archives of a commit, written so that a sum identifies them.

A tree is written with ``git checkout-index`` and not ``git archive``: the second
obeys ``export-ignore`` and would leave tests out.

source: git-checkout-index(1), git-archive(1); PROTOCOL.md"""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import tarfile
import tempfile
from collections.abc import Sequence
from pathlib import Path


def git(root: Path, *args: str, index: Path | None = None, stdin: bytes = b"") -> bytes:
    """Output of one git command that may write to an index or a tree."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    if index:
        env["GIT_INDEX_FILE"] = str(index)
    done = subprocess.run(
        ["git", "-C", str(root), *args], input=stdin, env=env, capture_output=True,
        check=False,
    )  # fmt: skip
    if done.returncode:
        raise RuntimeError(f"git {args[0]}: {done.stderr.decode(errors='replace')}")
    return done.stdout


def write_tree(clone: Path, sha: str, target: Path, paths: Sequence[str] = ()) -> None:
    """The files of ``sha`` (all, or ``paths``) under ``target``."""
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        index = Path(folder) / "index"
        git(clone, "read-tree", sha, index=index)
        git_dir = Path(git(clone, "rev-parse", "--absolute-git-dir").decode().strip())
        chosen = ["--", *paths] if paths else ["-a"]
        git(
            target, f"--git-dir={git_dir}", f"--work-tree={target.resolve()}",
            "checkout-index", "-f", *chosen, index=index,
        )  # fmt: skip


def commit_all(tree: Path) -> None:
    """Make ``tree`` a repository of one commit, as an agent receives it."""
    git(tree, "init", "-q", "-b", "main")
    git(tree, "add", "-A", "-f")
    identity = ("-c", "user.name=bench", "-c", "user.email=bench@localhost")
    git(tree, *identity, "commit", "-q", "--no-verify", "-m", "base")


def source_patch(clone: Path, sha: str, paths: Sequence[str]) -> bytes:
    options = ("--no-renames", "--binary", "--no-color", "--no-ext-diff")
    return git(clone, "diff", *options, f"{sha}^", sha, "--", *paths)


def apply_patch(tree: Path, patch: bytes) -> None:
    git(tree, "apply", "--whitespace=nowarn", "-", stdin=patch)


def pack(tree: Path, target: Path, mtime: int) -> str:
    """Tar ``tree`` with fixed owners, order and dates; returns its SHA-256."""

    def fixed(member: tarfile.TarInfo) -> tarfile.TarInfo:
        member.uid = member.gid = 0
        member.uname = member.gname = ""
        member.mtime = mtime
        return member

    with tarfile.open(target, "w", format=tarfile.PAX_FORMAT) as tar:
        for path in sorted(tree.rglob("*")):
            tar.add(path, str(path.relative_to(tree)), recursive=False, filter=fixed)
    return file_sha256(target)


def unpack(archive: Path, tree: Path) -> None:
    tree.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as tar:
        tar.extractall(tree, filter="tar")


def file_sha256(path: Path) -> str:
    with io.FileIO(path) as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()
