"""What cleaning takes out of a history event, and what it must leave."""

from __future__ import annotations

import pytest

from mcp_server.core.history_model import quoted_in
from mcp_server.core.history_text import (
    clean_text,
    cleaned,
    is_clean,
    section,
    sentences,
)
from scripts.secret_corpus import samples

_CORPUS = samples()

_PEOPLE = [
    "Co-Authored-By: Jane Roe <jane@example.com>",
    "co-authored-by: Jane Roe",
    "Signed-off-by: Jane Roe <jane@example.com>",
    "Reviewed-by: Jane Roe",
    "Tested-by: Jane Roe\nAcked-by: Jane Roe",
    "Mentored-by: Jane Roe",
    "Based-on-patch-by: Jane Roe",
    "Cc: Jane Roe <jane@example.com>",
    "> Reviewed-by: Jane Roe",
    "- Helped-by: Jane Roe",
    "**Reported-by:** Jane Roe",
    "Suggested-by: Jane\n  Roe <jane@example.com>",
    "Author: Jane Roe",
    "Thanks-to: Jane Roe",
    "On-behalf-of: @org <jane@example.com>",
    "Claude-Session: https://example.com/Jane",
]


@pytest.mark.parametrize("trailer", _PEOPLE)
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_a_people_trailer_is_dropped(trailer, newline):
    text = f"The cache was cold.\n\n{trailer}\nFixes: #12".replace("\n", newline)
    assert clean_text(text).split() == "The cache was cold. Fixes: #12".split()


def test_the_line_ends_of_one_system_are_those_of_the_other():
    assert clean_text("a title\r\n\r\nits body\r\n") == "a title\n\nits body"
    assert clean_text("") == ""


@pytest.mark.parametrize(
    "line",
    [
        "Fixes: #12",
        "Refs: ADR-1148",
        "Introduced-by: 1a2b3c4",
        "Caused-by: a race between two writers",
        "The queue is drained step-by-step: first the head.",
    ],
)
def test_a_line_about_the_change_stays(line):
    assert clean_text(f"title\n\n{line}") == f"title\n\n{line}"


@pytest.mark.parametrize(
    "address",
    [
        "jane@example.com",
        "<jane.roe+git@mail.example.co.uk>",
        "o'neil@example.org",
        "root@10.0.0.1",
        "root@10.20.30.40",
        "jane@host-1.example",
        "jane@users.noreply.example.com",
        "jané@exämple.com",
    ],
)
def test_an_address_is_dropped_and_the_quote_shows_that_words_are_missing(address):
    text = f"Ask {address}. The cache was cold."
    assert clean_text(text) == "Ask […]. The cache was cold."


def test_a_quote_is_the_words_of_the_source_around_an_address():
    source = "Found by prah23\n<prah23@example.com>, fixed in `__init__`."
    (quote,) = sentences(cleaned(source))
    assert quote == "Found by prah23 […], fixed in `__init__`."
    assert all(quoted_in(part, source) for part in quote.split(" […]"))


@pytest.mark.parametrize(
    "text",
    [
        "Pin lodash@4.17.21 and actions/checkout@v4.1.2 now.",
        "instead of the previous usage: 'spack install xsdk@xsdk-0.2.0'",
        "Build hdf5@develop-1.10 and tool@1.2.3.4.5 first.",
        "The @lru_cache decorator holds the store.",
        "matrix a @ b is wrong",
    ],
)
def test_a_version_or_a_decorator_is_not_an_address(text):
    assert clean_text(text) == text


@pytest.mark.parametrize(
    "text", ["a" * 200_000, "a@" + "1." * 99_999 + "1", "<!--" * 50_000]
)
def test_a_long_run_without_a_space_is_cleaned_at_once(text):
    assert clean_text(text) == text


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("seen\n<!-- template\ntext -->\nend", "seen\n\nend"),
        ("<!-- one --> <!-- two -->\n  <!-- three -->  \nend", "end"),
        ("seen <!-- template\ntext --> end", "seen […] end"),
        ("Adds `<!-- prettier-ignore -->`.", "Adds `[…]`."),
        ("- [ ] tested <!-- how? -->\nend", "- [ ] tested […]\nend"),
        ("<!-- a --> x <!-- b -->", "[…] x […]"),
        ("x --> a <!-- b --> c", "x --> a […] c"),
        ("a <!-- <!-- b --> c --> d", "a […] c --> d"),
        ("a <!-- b --> c <!-- d", "a […] c <!-- d"),
    ],
)
def test_a_hidden_comment_is_dropped_and_one_inside_a_sentence_leaves_a_sign(
    text, kept
):
    assert clean_text(text) == kept


@pytest.mark.parametrize("rule_id", sorted(_CORPUS))
def test_a_secret_is_dropped(rule_id):
    text, secret = _CORPUS[rule_id]
    kept = cleaned(f"The token leaked.\n\n{text}")
    assert kept.startswith("The token leaked.\n") and secret not in kept
    assert not is_clean(text)


def test_a_text_that_names_nobody_and_holds_no_secret_is_clean():
    assert is_clean("The token leaked.")
    assert not is_clean("Ask jane@example.com")


def test_cleaning_twice_changes_nothing():
    text = "\n".join([*_PEOPLE, *(t for t, _s in _CORPUS.values()), "x@y.org x"])
    once = cleaned(text)
    assert cleaned(once) == once


def test_a_sentence_is_words_of_the_text():
    text = (
        "# Title\n\nThe lock is kept,\ne.g. for v3.11. It is not blocking!\n"
        "- first item\n- second one. With two\n  parts\n\n```\ncode. Not Prose.\n```\n"
        "1. counted?  Yes"
    )
    found = sentences(text)
    assert found == [
        "The lock is kept, e.g. for v3.11.",
        "It is not blocking!",
        "first item",
        "second one.",
        "With two parts",
        "counted?",
        "Yes",
    ]
    assert all(quoted_in(s, text) for s in found)


@pytest.mark.parametrize(
    "heading",
    [
        "## Decision",
        "# DECISION",
        "  ### Decision ###",
        "## 2. Decision",
        "## 2) decision ##",
    ],
)
def test_a_section_is_what_stands_under_its_heading(heading):
    text = (
        f"# ADR-1\n\nDecision\n\nTo be read.\n\n{heading}\n\nKeep SQLite.\n"
        "It is enough.\n\n### Why\n\nOne machine.\n\n## Decision\n\nAnother one."
    )
    assert section(text, ("decision",)) == "Keep SQLite.\nIt is enough."


def test_a_section_that_is_not_there_is_empty():
    text = "# Plan X\n\nThe decision is late.\n\n## Decisions\n\nNone."
    assert section(text, ("decision",)) == ""
    assert section(text, ("goals", "plan x")) == "The decision is late."
