"""How the text of a history event is cleaned and cut into sentences.

The same cleaning runs when an event is read and when its quote is checked, so
a quote is always compared with the text it was taken from. Trailers go first:
``Co-Authored-By`` and its kin carry names and e-mail addresses, which no fact
needs.

source: ADR-1148"""

from __future__ import annotations

import re
from functools import lru_cache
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
# `lodash@4.17.21` and `xsdk@xsdk-0.2.0` are versions; `root@10.0.0.1` is an address.
# source: RFC 3696, section 2 -- the last part of a host name is not a number
_EMAIL = re.compile(
    r"<?(?<![\w.%+'-])[\w.%+'-]+@(?!v?\d+\.\d+(?:\.\d+)?(?!\.?\d))"
    r"(?:(?:[\w-]+\.)+[^\W\d_](?:[\w-]*\w)?|\d+(?:\.\d+){3}(?!\.?\d))>?"
)
# What stands for the words taken out of a sentence: a reader must see that some are
# missing.
# source: ADR-1148 -- of 103,416 quotes, 21 had lost words or a separator unsaid
_OMITTED = "[…]"
_OPEN, _CLOSE = "<!--", "-->"
# Holds the place of a comment until its line is known; git refuses it in a message.
_HIDDEN = "\0"
_HIDDEN_LINE = re.compile(r"^(?=[ \t\0]*$)[ \t]*\0[ \t\0]*", re.MULTILINE)
_HIDDEN_RUN = re.compile(r"\0(?:\s*\0)*")
_FENCE = re.compile(r"^\s*(```|~~~).*?^\s*\1\s*$", re.DOTALL | re.MULTILINE)
_BULLET = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
_HEADING = re.compile(r"^\s*#{1,6}\s+")
# A sentence ends at `.`, `!` or `?` before a space and a capital, a quote, a
# backtick or a digit: `e.g. foo` and `v3.24.1` do not end one.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z`\"'“(\d])")


def _without_comments(text: str) -> str:
    """Comments on lines of their own go; one inside a sentence leaves a sign."""
    parts, at = [], 0
    for _ in range(text.count(_OPEN)):
        start = text.find(_OPEN, at)
        close = text.find(_CLOSE, start + len(_OPEN))
        if min(start, close) < 0:
            break
        parts.append(text[at:start])
        at = close + len(_CLOSE)
    text = _HIDDEN.join([*parts, text[at:]])
    return _HIDDEN_RUN.sub(_OMITTED, _HIDDEN_LINE.sub("", text))


def clean_text(text: str) -> str:
    """Drop people trailers and HTML comments; "[…]" stands for an e-mail address, or
    for a comment inside a sentence."""
    text = _without_comments((text or "").replace("\r\n", "\n").replace(_HIDDEN, ""))
    text = _TRAILER.sub("", text)
    return _EMAIL.sub(_OMITTED, text).strip()


@lru_cache(maxsize=256)
def cleaned(text: str) -> str:
    """``clean_text``, then every secret replaced by the redaction gate.

    Kept: a page of a search opens the same few documents again and again, and the
    gate takes 40 ms on a long one (2027-01-02, certbot's documents)."""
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
