"""Cited files, from the write to the next recall, through the tools (ADR-1153).

The scenarios are the defects seen on the installed plugin 4.24.0."""

from __future__ import annotations

import os
from datetime import datetime, timezone

import pytest

from mcp_server.core.cited_files import GONE
from mcp_server.handlers import recall, remember, remember_helpers, validate_memory
from mcp_server.handlers import cited_files_check
from mcp_server.handlers.cited_files_check import (
    all_statuses_today,
    observe_cited_files,
    tell_changed_files,
)
from mcp_server.hooks.auto_recall import _format_injection, _mark_changed
from mcp_server.infrastructure.cited_files import cited_files_of
from mcp_server.infrastructure.memory_store import get_shared_store
from mcp_server.observability import silent_failure
from mcp_server.shared.cited_file_types import Seen

_TTL = "The cache TTL of `config/settings.py` is 30 seconds since the outage."


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "shop"
    (root / "config").mkdir(parents=True)
    (root / "config" / "settings.py").write_text("TTL = 30\n")
    return root


async def _write(content: str, root) -> int:
    answer = await remember.handler(
        {"content": content, "directory": str(root), "force": True}
    )
    return answer["memory_id"]


async def _told(memory_id: int) -> dict | None:
    answer = await recall.handler({"memory_id": memory_id})
    return answer["memories"][0].get("cited_files")


async def _report(memory_id: int, **args) -> dict:
    answer = await validate_memory.handler({"memory_id": memory_id, **args})
    return answer["reports"][0]


@pytest.mark.asyncio
async def test_a_changed_file_is_told_at_recall_and_never_hides_the_memory(repo):
    memory = await _write(_TTL, repo)
    assert await _told(memory) is None
    (repo / "config" / "settings.py").write_text("TTL = 9999\n")
    assert await _told(memory) == {"changed": ["config/settings.py"]}
    found = await recall.handler({"query": "cache TTL", "directory": str(repo)})
    assert [(m["memory_id"], m["cited_files"]) for m in found["memories"]] == [
        (memory, {"changed": ["config/settings.py"]})
    ]
    report = await _report(memory)
    assert report["changed_refs"] == ["config/settings.py"]
    assert report["provenance_grade"] == "verifiable"
    row = get_shared_store().get_memory(memory)
    assert not row["is_stale"]
    assert "prov:verifiable" in row["tags"]
    assert "prov:verified" not in row["tags"]


@pytest.mark.asyncio
async def test_a_file_that_went_is_told_then_hides_the_memory_on_validation(repo):
    memory = await _write(_TTL, repo)
    (repo / "config" / "settings.py").unlink()
    assert await _told(memory) == {"gone": ["config/settings.py"]}
    assert (await _report(memory))["is_stale"] is True


@pytest.mark.asyncio
async def test_a_memory_about_a_removal_stays_in_recall(repo):
    """Defect 2: the decision to remove a file disappeared with the file."""
    memory = await _write("`scripts/gate.sh` let red builds through: removed.", repo)
    report = await _report(memory)
    assert (report["is_stale"], report["missing_refs"]) == (False, ["scripts/gate.sh"])
    assert not get_shared_store().get_memory(memory)["is_stale"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "We delete `config/settings.py` next week.",
        "We moved the limits into `config/settings.py`.",
    ],
)
async def test_a_removal_word_keeps_the_memory_and_the_reader_is_told(repo, text):
    """The word may speak of something else: silence would hide a real loss."""
    memory = await _write(text, repo)
    (repo / "config" / "settings.py").unlink()
    assert await _told(memory) == {"gone": ["config/settings.py"]}
    assert (await _report(memory))["is_stale"] is False


@pytest.mark.asyncio
async def test_every_page_of_a_memory_tells_what_changed(repo):
    memory = await _write(_TTL + " More of the story." * 20, repo)
    (repo / "config" / "settings.py").write_text("TTL = 9999\n")
    answer = await recall.handler({"memory_id": memory, "content_offset": 100})
    assert (answer["count"], answer["intent"]) == (1, "general")
    page = answer["memories"][0]
    assert "settings" not in page["content"]
    assert page["cited_files"] == {"changed": ["config/settings.py"]}


@pytest.mark.asyncio
async def test_a_fetch_of_no_memory_answers_in_the_same_shape(repo):
    memory = await _write(_TTL, repo)
    answer = await recall.handler({"memory_id": memory + 1})
    assert (answer["memories"], answer["count"]) == ([], 0)
    assert answer["intent"] == "general"


@pytest.mark.asyncio
async def test_a_merge_records_the_files_it_adds_and_keeps_the_older_state(
    repo, monkeypatch
):
    memory = await _write(_TTL, repo)
    store = get_shared_store()
    before = cited_files_of(store, [memory])[memory]["config/settings.py"]
    (repo / "config" / "settings.py").write_text("TTL = 9999\n")
    (repo / "config" / "workers.py").write_text("SIZE = 10\n")
    monkeypatch.setattr(remember, "try_curation", lambda *_: ("merge", memory))
    added = "`config/workers.py` bounds the pool, as `config/settings.py` does the TTL."
    silent_failure.reset()
    answer = await remember.handler({"content": added, "directory": str(repo)})
    assert answer["memory_id"] == memory
    assert "remember_helpers.cited_files" not in silent_failure.status()
    now = cited_files_of(store, [memory])[memory]
    assert sorted(now) == ["config/settings.py", "config/workers.py"]
    assert now["config/settings.py"] == before
    assert now["config/workers.py"].seen.present


@pytest.mark.asyncio
async def test_the_check_reads_the_memory_project_not_the_current_folder(
    repo, tmp_path, monkeypatch
):
    """Defect 5: run from elsewhere, every relative path looked missing."""
    memory = await _write(_TTL, repo)
    monkeypatch.chdir(tmp_path)
    assert (await _report(memory))["provenance_grade"] == "verified"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert (await _report(memory, base_dir=str(empty)))["is_stale"] is True


@pytest.mark.asyncio
async def test_a_memory_written_before_the_record_is_read_in_its_directory(
    repo, tmp_path, monkeypatch
):
    store = get_shared_store()
    row = {"content": _TTL, "source": "user", "directory_context": str(repo)}
    memory = store.insert_memory(row)
    monkeypatch.chdir(tmp_path)
    report = await _report(memory)
    assert report["reason"] == "not_compared: config/settings.py"
    assert report["provenance_grade"] == "verifiable"


@pytest.mark.asyncio
async def test_a_checkout_that_is_not_here_says_nothing(repo):
    memory = await _write(_TTL, repo)
    repo.rename(repo.with_name("moved"))
    assert await _told(memory) is None
    report = await _report(memory)
    assert report["is_stale"] is False
    assert report["reason"] == "project_not_on_this_machine: config/settings.py"


@pytest.mark.asyncio
async def test_a_state_that_cannot_be_kept_never_loses_the_memory(repo, monkeypatch):
    def refuse(*_args):
        raise OSError("disk")

    monkeypatch.setattr(remember_helpers, "keep_cited_files", refuse)
    silent_failure.reset()
    memory = await _write(_TTL, repo)
    told = silent_failure.status()["remember_helpers.cited_files"]
    assert "disk" in str(told)
    store = get_shared_store()
    assert store.get_memory(memory)["content"] == _TTL
    assert cited_files_of(store, [memory]) == {}


def test_what_was_not_seen_is_not_recorded(repo, monkeypatch):
    text = "config/settings.py and config/none.py"
    seen = observe_cited_files(text, str(repo))
    assert seen["config/none.py"].seen == Seen(False)
    assert seen["config/settings.py"].seen.digest
    assert {cited.root for cited in seen.values()} == {str(repo)}
    assert observe_cited_files(text, str(repo / "absent")) == {}
    monkeypatch.chdir(repo)
    assert observe_cited_files(text, "")["config/settings.py"].root == os.getcwd()


@pytest.mark.asyncio
async def test_a_file_that_two_memories_cite_is_read_once(repo, monkeypatch):
    ids = [await _write(_TTL, repo), await _write(f"Again: {_TTL}", repo)]
    looked = []

    def look(path, root):
        looked.append((path, root))
        return Seen(False)

    monkeypatch.setattr(cited_files_check, "look_at", look)
    store = get_shared_store()
    found = all_statuses_today([store.get_memory(i) for i in ids], store, base_dir="")
    assert found == {i: {"config/settings.py": GONE} for i in ids}
    assert looked == [("config/settings.py", str(repo))]


def test_recall_asks_the_store_only_about_memories_that_cite_a_file():
    class Store:
        """Fails on any use."""

    found = [{"memory_id": 1, "content": "We chose the smaller index."}]
    tell_changed_files(found, Store())
    assert found == [{"memory_id": 1, "content": "We chose the smaller index."}]
    with pytest.raises(AttributeError):
        tell_changed_files([{"memory_id": 2, "content": "See src/a.py."}], Store())


@pytest.mark.asyncio
async def test_the_prompt_hook_names_the_file_that_changed(repo):
    memory = await _write(_TTL, repo)
    (repo / "config" / "settings.py").write_text("TTL = 9999\n")
    shown = {"id": memory, "content": _TTL}
    with get_shared_store().acquire_interactive() as conn:
        _mark_changed(conn, [shown, {"id": memory + 1, "content": "other"}])
    text, _ = _format_injection([shown], datetime.now(timezone.utc))
    assert "⚠changed since: config/settings.py" in text


def test_the_prompt_hook_shows_the_memories_when_the_files_cannot_be_compared(capsys):
    class _OldStore:
        def execute(self, *_args):
            raise RuntimeError("no such table: memory_cited_files")

    shown = [{"id": 1, "content": "kept"}]
    _mark_changed(_OldStore(), shown)
    assert shown == [{"id": 1, "content": "kept"}]
    assert "cited files not compared" in capsys.readouterr().err
