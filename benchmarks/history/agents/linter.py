"""The ruff a tree asks for, the same one for the agent and for the judge.

A store holds one folder per version, ``STORE/<version>/ruff``. The version is the
one the parent tree pins: in its lock file, else in its project file, else in its
CI file. A project whose gate calls a tool the agent cannot run would measure how
well it formats by hand.

source: ADR-1148"""

from __future__ import annotations

import re
import tarfile
from pathlib import Path

_PINS = {
    "uv.lock": r'name = "ruff"\nversion = "([\d.]+)"',
    "pyproject.toml": r'"ruff==([\d.]+)"',
    ".github/workflows/ci.yml": r"\bruff==([\d.]+)",
}


def pinned(base_tar: Path) -> str:
    """The version, or an error: a guess would judge by other rules."""
    with tarfile.open(base_tar) as tar:
        for name, pin in _PINS.items():
            member = tar.extractfile(name) if name in tar.getnames() else None
            found = re.search(pin, member.read().decode("utf-8")) if member else None
            if found:
                return found[1]
    raise LookupError(f"{base_tar} pins no ruff")


def ruff_folder(store: Path, base_tar: Path) -> Path:
    folder = store.resolve() / pinned(base_tar)
    if not (folder / "ruff").is_file():
        raise FileNotFoundError(f"no ruff in {folder}")
    return folder
