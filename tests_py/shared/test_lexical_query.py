"""One content word is enough, on both stores (ADR-1149), and one rule says which words
a memory holds (ADR-1155)."""

import sqlite3

import pytest

from mcp_server.shared.code_tokenize import augment_content
from mcp_server.shared.lexical_query import (
    content_words,
    fts5_any_word,
    fts5_any_word_or_part,
    tsquery_any_word,
    words_held,
)

_MEMORY = (
    "Decision: the marketplace catalog version must equal the published release, "
    "otherwise the plugin marketplace serves the old version after a release."
)


@pytest.fixture
def index():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE VIRTUAL TABLE t USING fts5(content)")
    conn.execute("INSERT INTO t VALUES (?)", (_MEMORY,))
    yield lambda match: conn.execute(
        "SELECT count(*) FROM t WHERE t MATCH ?", (match,)
    ).fetchone()[0]
    conn.close()


def test_the_words_kept_carry_meaning_once_each_in_order():
    assert content_words("The plugin, the PLUGIN and a plugin!") == ["plugin", "PLUGIN"]
    assert content_words("what is it, a b c?") == []
    assert content_words("après la mise à jour") == ["après", "la", "mise", "jour"]


@pytest.mark.parametrize("build", [fts5_any_word, fts5_any_word_or_part])
@pytest.mark.parametrize(
    "prompt",
    [
        "The plugin marketplace still serves the old version after a release",
        "Can you find out why the marketplace is stale and fix it?",
        "Pourquoi la marketplace sert-elle encore l'ancienne version ?",
        'marketplace" OR NEAR(x) AND *',
    ],
)
def test_a_word_the_memory_lacks_does_not_silence_it(index, build, prompt):
    assert index(build(prompt)) == 1


@pytest.mark.parametrize("build", [fts5_any_word, fts5_any_word_or_part])
def test_a_prompt_that_shares_no_word_finds_nothing(index, build):
    assert index(build("quantum entanglement laboratory protocol")) == 0


@pytest.mark.parametrize(
    "build", [fts5_any_word, fts5_any_word_or_part, tsquery_any_word]
)
@pytest.mark.parametrize("prompt", ["", "!!!", "the and of", "a b"])
def test_a_prompt_without_a_content_word_makes_no_query(build, prompt):
    assert build(prompt) == ""


def test_an_identifier_also_matches_by_its_parts():
    query = fts5_any_word_or_part("normalizePaymentAmount snake_case_id")
    assert query == (
        '"normalizepaymentamount" OR "normalize" OR "payment" OR "amount" OR '
        '"snake_case_id" OR "snake" OR "case" OR "id"'
    )


def test_a_part_that_is_empty_or_one_letter_makes_no_term():
    assert fts5_any_word_or_part("read_the_xAxis") == (
        '"read_the_xaxis" OR "read" OR "axis"'
    )


def test_both_stores_ask_for_the_same_words():
    prompt = "Why does the hook's query miss it | & ! <-> :* \\ 'quoted'?"
    words = tsquery_any_word(prompt).split(" | ")
    assert fts5_any_word(prompt) == " OR ".join(f'"{w}"' for w in words)
    assert all(w.isalnum() for w in words)


_TEXTS = [
    "normalizePaymentAmount rejects negative values",
    "see hooks/auto_recall.py: the recall is auto",
    "the recall of auto parts, then auto_recall",
    "recall auto",
    "HTTPServer2 answers on the caf\u00e9's port; re\u0301sume\u0301 \u00c9COLE",
    "__init__ and __",
    "the Stra\u00dfe is closed",
    "\u041f\u0440\u0438\u0432\u0435\u0442 \u65e5\u672c na\u00efve",
    "",
]
_ASKED = (
    "normalizepaymentamount payment amount values value auto_recall recall auto py "
    "http server httpserver2 2 cafe caf\u00e9 resume r\u00e9sum\u00e9 \u00e9cole ecole "
    "strasse stra\u00dfe "
    "__init__ init __ \u043f\u0440\u0438\u0432\u0435\u0442 \u65e5\u672c naive"
).split()


@pytest.mark.parametrize("text", _TEXTS)
def test_a_memory_holds_the_words_that_sqlite_finds_in_it(text):
    """Asked of FTS5 itself, on the text that the store indexes."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE VIRTUAL TABLE t USING fts5(content)")
    conn.execute("INSERT INTO t VALUES (?)", (augment_content(text),))
    found = {
        word
        for word in _ASKED
        if conn.execute("SELECT 1 FROM t WHERE t MATCH ?", (f'"{word}"',)).fetchall()
    }
    conn.close()
    assert words_held(_ASKED, text) == found


def test_the_words_held_are_those_of_the_text():
    """Written out, so that the rule does not rest on FTS5 alone."""
    asked = ["payment", "normalizepaymentamount", "pay", "auto_recall", "cafe", "__"]
    assert words_held(asked, "normalizePaymentAmount") == {
        "payment",
        "normalizepaymentamount",
    }
    assert words_held(asked, "Auto_Recall of the Caf\u00e9") == {"auto_recall", "cafe"}
    assert words_held(asked, "recall, auto") == set()
