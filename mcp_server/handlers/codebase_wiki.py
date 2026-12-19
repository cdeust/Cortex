"""Single-invocation, deterministic Codebase → wiki export (Cortex #357)."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory

from mcp_server.core.codebase_wiki import (
    WikiInputError,
    documents,
    ingest_skeleton,
)
from mcp_server.infrastructure.codebase_wiki_mcp import (
    CodebaseWikiMcpError,
    build_skeleton,
)
from mcp_server.infrastructure.upstream_identity import (
    ALLOWED_UPSTREAM_COMMANDS,
    CANONICAL_BINARY,
)
from mcp_server.shared.gated_files import write_text
from mcp_server.shared.private_paths import PRIVATE_DIR_MODE, PRIVATE_FILE_MODE
from mcp_server.shared.redaction_gate import redact_text


def _binary(command: str) -> str:
    path = which(command)
    if path is None:
        raise WikiInputError(
            "Codebase binary not found. "
            f"Pass --codebase-bin /path/to/{CANONICAL_BINARY}."
        )
    binary = Path(path).absolute()
    if binary.stem not in ALLOWED_UPSTREAM_COMMANDS:
        raise WikiInputError(f"Expected a Codebase binary named {CANONICAL_BINARY}.")
    return str(binary)


def _write(output: Path, pages: list[dict]) -> Path:
    output.mkdir(mode=PRIVATE_DIR_MODE)
    written: list[Path] = []
    try:
        for name, body in documents(pages):
            path = output / name
            write_text(path, body, mode=PRIVATE_FILE_MODE, exclusive=True)
            written.append(path)
    except OSError:
        for path in written:
            path.unlink()
        output.rmdir()
        raise
    return output / "index.md"


async def codebase_wiki(binary: str, checkout: Path, output: Path) -> Path:
    """Keep the upstream graph, scratch store and Claude home disposable."""
    if not checkout.is_dir():
        raise WikiInputError("The checkout must be an existing directory.")
    if output.exists() or output.is_symlink() or not output.parent.is_dir():
        raise WikiInputError("Choose a new wiki directory whose parent already exists.")
    with TemporaryDirectory(prefix="cortex-codebase-wiki-") as root:
        scratch = Path(root).resolve()
        count, export = await build_skeleton(binary, checkout, scratch)
        artifact = scratch / "wiki_skeleton.json"
        if export.get("artifact_path") != str(artifact) or not artifact.is_file():
            raise WikiInputError("Missing skeleton artifact. Run export_wiki_skeleton.")
        warnings = export.get("warnings", [])
        if warnings and not (
            count == 0
            and isinstance(warnings, list)
            and all(
                isinstance(item, dict) and item.get("code") == "no_community"
                for item in warnings
            )
        ):
            raise WikiInputError(
                "The skeleton export reports warnings; no wiki was written."
            )
        pages = ingest_skeleton(artifact.read_bytes(), export, count)
    return _write(output, pages)


def main(argv: list[str] | None = None) -> int:
    """Print exactly one absolute index path on success."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--codebase-bin", default=CANONICAL_BINARY)
    args = parser.parse_args(argv)
    try:
        index = asyncio.run(
            codebase_wiki(
                _binary(args.codebase_bin),
                args.checkout.resolve(),
                args.output_dir.absolute(),
            )
        )
    except (OSError, ValueError, CodebaseWikiMcpError) as error:
        print(f"codebase-wiki: {redact_text(str(error))}", file=sys.stderr)
        return 1
    print(index.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
