"""Tree-sitter AST parser — structured code analysis with cross-file resolution.

source: ADR-0105"""

from __future__ import annotations

import hashlib
import logging
from typing import TYPE_CHECKING, TypeGuard

from mcp_server.core.ast_extractor_registry import build_extra_extractors
from mcp_server.core.codebase_parser import (
    FileAnalysis,
    ImportInfo,
    SymbolDef,
    detect_language,
)
from mcp_server.core.codebase_parser import parse_file
from mcp_server.core.ast_extractors import (
    extract_calls_per_function,
    extract_python_definitions,
    extract_python_imports,
    extract_js_definitions,
    extract_js_imports,
)
from mcp_server.core.ast_extractors_extra import (
    extract_go_definitions,
    extract_go_imports,
    extract_swift_definitions,
    extract_swift_imports,
    extract_rust_definitions,
    extract_rust_imports,
)

if TYPE_CHECKING:
    from tree_sitter import Node, Parser
    from tree_sitter_language_pack import SupportedLanguage

    from mcp_server.core.ast_extractor_registry import Extractor

logger = logging.getLogger(__name__)


def is_available() -> bool:
    """Check if tree-sitter is installed."""
    try:
        from tree_sitter_language_pack import Pack  # noqa: PLC0415, F401 — source: ADR-0105

        return True
    except ImportError:
        return False


def grammar_parser(language: SupportedLanguage) -> Parser:
    """Return the installed pack's parser of `language`.

    Precondition: the pack is installed (`is_available()`).
    Raises the pack's `DownloadError` when the grammar is not in its cache
    and cannot be fetched.
    """
    from tree_sitter_language_pack import Pack  # noqa: PLC0415 — source: ADR-0105

    return Pack.default().parser(language)


def _is_ast_language(language: str) -> TypeGuard[SupportedLanguage]:
    """Narrow a detected language name to the language pack's literal type.

    source: ADR-0105"""
    return language in AST_SUPPORTED


def _get_extractor_and_tree(language: str, content: bytes) -> tuple | None:
    """Get tree-sitter extractor and parsed tree, or None for fallback.

    Precondition: `language` is a detected file language name; `content`
    is that file's raw bytes.
    Postcondition: returns `(extractor, tree)` once a parser was obtained
    and used to parse `content`. Returns `None` — the degraded-mode signal
    `parse_file_ast` reads to pick the regex fallback — when `language`
    is unsupported, the pack is not installed (`ImportError`), or the
    pack IS installed but could not fetch `language`'s grammar right now
    (`DownloadError`: offline, air-gapped, proxied, or an upstream outage
    — grammars resolve lazily over the network at `grammar_parser()` call
    time). Never propagates a third-party exception.
    """
    if not _is_ast_language(language):
        return None
    try:
        from tree_sitter_language_pack import (  # noqa: PLC0415 — source: ADR-0105
            DownloadError,
        )
    except ImportError:
        return None

    try:
        tree = grammar_parser(language).parse(content)
    except DownloadError as exc:
        # source: ADR-0105

        logger.warning(
            "tree-sitter grammar for %r could not be obtained (%s); "
            "falling back to the regex parser for this file.",
            language,
            exc,
        )
        return None
    return _EXTRACTORS[language], tree


def parse_file_ast(path: str, content: bytes) -> FileAnalysis:
    """Parse a source file using tree-sitter AST.

    Args:
        path: Relative file path.
        content: Raw file content as bytes.

    Returns:
        FileAnalysis with imports, definitions, and content hash.
    """
    language = detect_language(path)
    content_hash = hashlib.sha256(content).hexdigest()[:16]
    text = content.decode(errors="replace")

    result = _get_extractor_and_tree(language, content)
    if not result:
        return parse_file(path, text)

    extractor, tree = result
    imports, definitions = extractor(tree.root_node, content)
    docstring = _extract_module_doc(tree.root_node, language, content)
    # source: ADR-0105

    calls_per_function = extract_calls_per_function(tree.root_node, content)

    return FileAnalysis(
        path=path,
        language=language,
        content_hash=content_hash,
        imports=imports,
        definitions=definitions,
        docstring=docstring,
        line_count=text.count("\n") + 1,
        calls_per_function=calls_per_function,
    )


def _node_text(node: Node, source: bytes) -> str:
    """Extract text content of a tree-sitter node."""
    return source[node.start_byte : node.end_byte].decode(errors="replace")


def _extract_module_doc(
    root: Node,
    language: str,
    source: bytes,
) -> str:
    """Extract the module-level docstring."""
    if not root.children:
        return ""
    first = root.children[0]
    if language == "python":
        # tree-sitter may wrap as expression_statement or bare string
        target = first
        if first.type == "expression_statement" and first.children:
            target = first.children[0]
        # "docstring" since the grammar of language pack 2.x, "string" before
        if target.type in ("docstring", "string"):
            text = _node_text(target, source).strip("\"'").strip()
            return text[:200]
    if first.type == "comment":
        return _node_text(first, source).lstrip("/#* ").strip()[:200]
    return ""


# ── Python extractor ─────────────────────────────────────────────────────


def _extract_python(
    root: Node,
    source: bytes,
) -> tuple[list[ImportInfo], list[SymbolDef]]:
    """Extract Python imports and definitions."""

    imports = extract_python_imports(root, source)
    definitions = extract_python_definitions(root, source)
    return imports, definitions


# ── JS/TS extractor ──────────────────────────────────────────────────────


def _extract_js(
    root: Node,
    source: bytes,
) -> tuple[list[ImportInfo], list[SymbolDef]]:
    """Extract JavaScript/TypeScript imports and definitions."""

    return extract_js_imports(root, source), extract_js_definitions(root, source)


# ── Go extractor ─────────────────────────────────────────────────────────


def _extract_go(
    root: Node,
    source: bytes,
) -> tuple[list[ImportInfo], list[SymbolDef]]:
    """Extract Go imports and definitions."""

    return extract_go_imports(root, source), extract_go_definitions(root, source)


def _extract_swift(
    root: Node,
    source: bytes,
) -> tuple[list[ImportInfo], list[SymbolDef]]:
    """Extract Swift imports and definitions."""

    return extract_swift_imports(root, source), extract_swift_definitions(root, source)


def _extract_rust(
    root: Node,
    source: bytes,
) -> tuple[list[ImportInfo], list[SymbolDef]]:
    """Extract Rust imports and definitions."""

    return extract_rust_imports(root, source), extract_rust_definitions(root, source)


# source: ADR-0105


_EXTRACTORS: dict[SupportedLanguage, Extractor] = {
    "python": _extract_python,
    "javascript": _extract_js,
    "typescript": _extract_js,
    "go": _extract_go,
    "swift": _extract_swift,
    "rust": _extract_rust,
    **build_extra_extractors(),
}

# source: ADR-0105


AST_SUPPORTED: frozenset[SupportedLanguage] = frozenset(_EXTRACTORS)
