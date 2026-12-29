"""Root-manifest version-split checks for the marketplace pin gate.

source: ADR-0755"""

from __future__ import annotations

import json
from pathlib import Path

# One row per file: adding a manifest never adds a branch to the check
# below, which is what let manifest.json go unguarded for two releases
# when the check was hardcoded to server.json alone (AP #172).
ROOT_VERSION_MANIFESTS: tuple[tuple[str, str, str], ...] = (
    ("server.json", "version", "SERVER_JSON_SPLIT"),
    ("manifest.json", "version", "MANIFEST_JSON_SPLIT"),
)


def read_manifest(path: Path) -> tuple[dict, str]:
    """What this file holds, and why that is not known."""
    if not path.is_file():
        return {}, "is not there"
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        held = None
    return (held, "") if isinstance(held, dict) else ({}, "holds no JSON object")


def check_root_manifests(root: Path, primary_pin: str) -> list[str]:
    """Flag every root manifest that does not have the version of the primary pin.

    Each repository that holds this gate ships both files. A release without one of
    them has no entry in the registry, or no bundle, so its absence is named too.

    source: ADR-0755 (the versions), ADR-1147 (a file or a version that is not there)"""
    failures: list[str] = []
    for filename, key, failure_class in ROOT_VERSION_MANIFESTS:
        held, fault = read_manifest(root / filename)
        if fault:
            unread = failure_class.replace("_SPLIT", "_UNREAD")
            failures.append(
                f"{unread}: {filename} {fault}, "
                f"and the primary marketplace pin is {primary_pin}"
            )
        elif (version := held.get(key)) != primary_pin:
            says = f"says {version}" if version else f"has no {key}"
            failures.append(
                f"{failure_class}: {filename} {says} "
                f"but the primary marketplace pin is {primary_pin}"
            )
    return failures
