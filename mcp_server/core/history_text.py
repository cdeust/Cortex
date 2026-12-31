"""How the text of a history event is cleaned and cut into sentences.

The same cleaning runs when an event is read and when its quote is checked, so
a quote is always compared with the text it was taken from. Trailers go first:
``Co-Authored-By`` and its kin carry names and e-mail addresses, which no fact
needs.

source: ADR-1148"""

from __future__ import annotations

import re

# A trailer is `Token: value`. Only those that name people, sessions or tools
# are dropped; `Fixes:` and `Refs:` say what a commit is about and stay
# (git-interpret-trailers(1); ADR-1148).
_TRAILER = re.compile(
    r"^\s*(?:co-authored-by|signed-off-by|reviewed-by|acked-by|tested-by|"
    r"reported-by|cc|claude-session|change-id|reviewed-on|git-svn-id)\s*:.*$",
    re.IGNORECASE | re.MULTILINE,
)
_EMAIL = re.compile(r"<?[\w.+-]+@[\w-]+\.[\w.-]+>?")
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


def section(text: str, names: tuple[str, ...]) -> str:
    """The body under the first Markdown heading whose title is in ``names``."""
    wanted = {name.lower() for name in names}
    body: list[str] = []
    inside = False
    for line in text.split("\n"):
        if _HEADING.match(line):
            if inside:
                break
            title = _HEADING.sub("", line).strip().strip("#").strip().lower()
            inside = re.sub(r"^\d+[.)]\s*", "", title) in wanted
        elif inside:
            body.append(line)
    return "\n".join(body).strip()
