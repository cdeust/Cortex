"""How the text of a history event is cleaned and cut into sentences.

The same cleaning runs when an event is read and when its quote is checked, so
a quote is always compared with the text it was taken from. Trailers go first:
``Co-Authored-By`` and its kin carry names and e-mail addresses, which no fact
needs.

source: ADR-1148"""

from __future__ import annotations

import re
from itertools import takewhile

from mcp_server.shared.redaction_gate import redact_text

# A trailer is `Token: value`, continued on lines that start with a space
# (git-interpret-trailers(1)). Those that name people, sessions or tools are
# dropped: every `…-by:` but the ones that point at a change (git's own
# SubmittingPatches lists ten, all of people). `Fixes:` and `Refs:` say what a
# commit is about and stay. source: ADR-1148
_TRAILER = re.compile(
    r"^[ \t>*+-]*(?:(?!(?:caused|introduced|fixed|blocked|replaced|superseded)-by)"
    r"[a-z][a-z-]*-by|cc|author|committer|thanks-to|on-behalf-of|claude-session|"
    r"change-id|reviewed-on|git-svn-id)[ \t*]*:.*(?:\n[ \t]+\S.*)*$",
    re.IGNORECASE | re.MULTILINE,
)
# `lodash@4.17.21` is a version, not an address; `root@10.0.0.1` is one.
_EMAIL = re.compile(
    r"<?(?<![\w.%+'-])[\w.%+'-]+@(?!v?\d+\.\d+(?:\.\d+)?(?!\.?\d))[\w-]+\.[\w.-]*\w>?"
)
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_FENCE = re.compile(r"^\s*(```|~~~).*?^\s*\1\s*$", re.DOTALL | re.MULTILINE)
_BULLET = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
_HEADING = re.compile(r"^\s*#{1,6}\s+")
# A sentence ends at `.`, `!` or `?` before a space and a capital, a quote, a
# backtick or a digit: `e.g. foo` and `v3.24.1` do not end one.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z`\"'“(\d])")


def clean_text(text: str) -> str:
    """Drop people trailers, e-mail addresses and HTML comments."""
    text = _HTML_COMMENT.sub("", (text or "").replace("\r\n", "\n"))
    text = _TRAILER.sub("", text)
    return _EMAIL.sub("", text).strip()


def cleaned(text: str) -> str:
    """``clean_text``, then every secret replaced by the redaction gate."""
    return redact_text(clean_text(text))


def is_clean(text: str) -> bool:
    """True when ``text`` names no person's address and holds no secret."""
    return cleaned(text) == text


def _blocks(text: str) -> list[str]:
    """Paragraphs and list items, each on one line, code blocks left out."""
    blocks: list[list[str]] = [[]]
    for line in _FENCE.sub("\n", text).split("\n"):
        if not line.strip() or _HEADING.match(line):
            blocks.append([])
        elif _BULLET.match(line):
            blocks.append([_BULLET.sub("", line).strip()])
        else:
            blocks[-1].append(line.strip())
    return [" ".join(block) for block in blocks if block]


def sentences(text: str) -> list[str]:
    """The sentences of ``text`` in order; each is a verbatim run of words."""
    found: list[str] = []
    for block in _blocks(text):
        found.extend(s.strip() for s in _SENTENCE_END.split(block) if s.strip())
    return found


def _title(heading: str) -> str:
    """The words of a Markdown heading, lowercase, without marks and number."""
    title = _HEADING.sub("", heading).strip().strip("#").strip().lower()
    return re.sub(r"^\d+[.)]\s*", "", title)


def section(text: str, names: tuple[str, ...]) -> str:
    """The body under the first Markdown heading whose title is in ``names``.

    ``names`` are lowercase: a title is compared without its case."""
    lines = iter(text.split("\n"))
    for line in lines:
        if _HEADING.match(line) and _title(line) in names:
            body = takewhile(lambda below: not _HEADING.match(below), lines)
            return "\n".join(body).strip()
    return ""
