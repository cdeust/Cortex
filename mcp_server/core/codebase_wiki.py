"""Ingest the Codebase wiki skeleton without re-deriving any graph facts.

Source: Codebase #196 (schema ai-architect.wiki-skeleton/1), Cortex #357.
"""

from __future__ import annotations

import json
from hashlib import sha256
from textwrap import indent
from typing import Any, Iterator

SCHEMA = "ai-architect.wiki-skeleton/1"


class WikiInputError(ValueError):
    """The producer did not establish a prerequisite or artifact invariant."""


def ingest_skeleton(
    data: bytes, metadata: dict[str, Any], count: int
) -> list[dict[str, Any]]:
    """Bind the receipt to the consumed bytes and retain every community page."""
    if metadata.get("schema_version") != SCHEMA:
        raise WikiInputError(f"Unsupported wiki skeleton schema; expected {SCHEMA}.")
    if metadata.get("artifact_sha256") != sha256(data).hexdigest():
        raise WikiInputError("The wiki skeleton does not match the export SHA-256.")
    artifact = json.loads(data)
    if not isinstance(artifact, dict) or artifact.get("schema_version") != SCHEMA:
        raise WikiInputError(f"Unsupported wiki artifact schema; expected {SCHEMA}.")
    pages = artifact.get("pages")
    if not isinstance(pages, list) or not all(isinstance(page, dict) for page in pages):
        raise WikiInputError("The wiki skeleton has no valid page list.")
    communities = [page for page in pages if page.get("kind") == "community"]
    if len(communities) != count:
        raise WikiInputError(
            "The wiki skeleton community count differs from cluster_graph."
        )
    if any(not isinstance(page.get("members"), list) for page in communities):
        raise WikiInputError("The wiki skeleton has no valid community member list.")
    return communities


def _evidence(value: Any) -> str:
    """Render upstream data as literal Markdown text, not markup or prose."""
    return indent(json.dumps(value, ensure_ascii=True, indent=2), "    ")


def documents(
    pages: list[dict[str, Any]],
) -> Iterator[tuple[str, str]]:
    """Project the existing skeleton, and yield the index after every target."""
    rows: list[str] = []
    for number, page in enumerate(pages, start=1):
        name = f"community-{number}.md"
        rows.append(f"- [Community {number}]({name})")
        yield (
            name,
            f"# Community {number}\n\n## Structural evidence\n\n{_evidence(page)}\n",
        )
    members = sum(len(page["members"]) for page in pages)
    heading = (
        f"# Codebase wiki\n\nCommunities: {len(pages)}. Citable members: {members}.\n"
    )
    if members == 0:
        rows[:0] = [
            "No citable symbols in the exported graph.",
            "",
        ]
    yield "index.md", f"{heading}\n" + "\n".join(rows).rstrip() + "\n"
