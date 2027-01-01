"""The memories of a project that hold a word of a prompt, and how rare each word is."""

import pytest

from mcp_server.hooks.auto_recall import _recall_memories
from mcp_server.infrastructure.memory_config import get_memory_settings
from mcp_server.infrastructure.memory_store import get_shared_store
from mcp_server.infrastructure.pg_prompt_search import count_words, memories_holding
from mcp_server.shared.lexical_query import content_words

_HERE = ["/repo/orchid"]


@pytest.fixture
def conn():
    settings = get_memory_settings()
    store = get_shared_store(settings.DB_PATH, settings.EMBEDDING_DIM)
    if type(store).__name__ != "PgMemoryStore":
        pytest.skip("PostgreSQL backend required")
    for content, project, benchmark in (
        ("the freight router retries a delivery", "/repo/orchid", False),
        ("the delivery notes are in the wiki", "/repo/orchid", False),
        ("tomatoes grow slowly in the shade", "/repo/orchid", False),
        ("another freight delivery", "/repo/other", False),
        ("a freight delivery of the benchmark", "/repo/orchid", True),
    ):
        store.insert_memory(
            {
                "content": content,
                "heat": 0.9,
                "directory_context": project,
                "is_benchmark": benchmark,
            }
        )
    return store._conn


def test_words_are_counted_in_the_project_only(conn):
    held, total = count_words(conn, ["freight", "delivery", "quantum"], _HERE)
    assert held == {"freight": 1, "delivery": 2, "quantum": 0}
    assert total == 3


def test_the_memories_read_are_those_of_the_project(conn):
    def read(words, limit=50):
        rows = memories_holding(conn, words, _HERE, 0.15, limit)
        return [r["content"] for r in rows]

    assert sorted(read(["freight", "delivery"])) == [
        "the delivery notes are in the wiki",
        "the freight router retries a delivery",
    ]
    assert read(["quantum"]) == []
    assert len(read(["delivery"], limit=1)) == 1


def test_the_hook_shows_the_close_memory_and_is_silent_otherwise(conn):
    def shown(prompt):
        return [m["content"] for m in _recall_memories(conn, prompt, _HERE[0])]

    assert shown("why does the freight router drop a delivery?") == [
        "the freight router retries a delivery"
    ]
    assert shown("write the delivery code of the payment module") == []


def test_every_word_postgresql_drops_is_an_empty_word(conn):
    """A word that no row can hold would weigh as the rarest of all (ADR-1149)."""
    psycopg = pytest.importorskip("psycopg")
    try:
        listed = conn.execute(
            "SELECT pg_read_file(setting || '/tsearch_data/english.stop') AS words "
            "FROM pg_config WHERE name = 'SHAREDIR'"
        ).fetchone()["words"]
    except psycopg.errors.InsufficientPrivilege:
        conn.rollback()
        pytest.skip("this role may not read the server's list")
    assert content_words(listed) == []
