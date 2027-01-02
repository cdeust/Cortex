"""The ledger is one reading, whole, or an error: never a mixture (ADR-1148)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from mcp_server.infrastructure import history_ledger as ledger
from mcp_server.shared import gated_files
from scripts.secret_corpus import samples

_MANIFEST = {"rev": "a" * 40, "companions": {}}


def _facts(name: str, count: int = 250) -> list[str]:
    return [f"{name} fact {n}: “naïve” \\n text" for n in range(count)]


def _tickets(name: str) -> list[dict]:
    return [{"kind": "issue", "ref": "1", "body": f"{name} ticket\nwith two lines"}]


def _write(folder: Path, name: str, count: int = 250) -> dict[str, int]:
    return ledger.write_ledger(folder, _facts(name, count), _tickets(name), _MANIFEST)


def _bytes(folder: Path) -> dict[str, bytes]:
    return {file.name: file.read_bytes() for file in folder.iterdir()}


def test_what_is_written_is_read_back_in_order(tmp_path):
    assert ledger.read_ledger(tmp_path) is None
    assert _write(tmp_path, "one") == {"facts": 0, "tickets": 0}
    facts, tickets, manifest = ledger.read_ledger(tmp_path)
    assert (facts, tickets) == (_facts("one"), _tickets("one"))
    assert manifest["rev"] == _MANIFEST["rev"]


def test_the_words_are_written_as_they_are_read(tmp_path):
    """The redaction gate reads the file: an escaped letter would hide a word."""
    _write(tmp_path, "one", 1)
    (facts,) = tmp_path.glob("facts-*.jsonl")
    assert "“naïve”" in facts.read_text("utf-8")


def test_the_same_reading_gives_the_same_bytes(tmp_path):
    _write(tmp_path / "a", "one")
    _write(tmp_path / "b", "two")
    _write(tmp_path / "b", "one")
    _write(tmp_path / "b", "one")
    assert _bytes(tmp_path / "a") == _bytes(tmp_path / "b")


def test_an_interrupted_rewrite_leaves_the_old_ledger(tmp_path, monkeypatch):
    """Stopped at each write in turn: the old reading, then the new one, whole."""
    _write(tmp_path, "old")
    real, done = gated_files._atomic_write, []

    def stop_at(limit: int):
        def write(path, *args, **more):
            if len(done) == limit:
                raise KeyboardInterrupt
            done.append(path)
            return real(path, *args, **more)

        return write

    for limit in range(5):  # three files of facts, one of tickets, the manifest
        done.clear()
        monkeypatch.setattr(gated_files, "_atomic_write", stop_at(limit))
        with pytest.raises(KeyboardInterrupt):
            _write(tmp_path, "new")
        assert len(done) == limit
        facts, tickets, _manifest = ledger.read_ledger(tmp_path)
        assert (facts, tickets) == (_facts("old"), _tickets("old"))
    monkeypatch.setattr(gated_files, "_atomic_write", real)
    _write(tmp_path, "new")
    assert ledger.read_ledger(tmp_path)[0] == _facts("new")
    assert len(list(tmp_path.iterdir())) == 5  # nothing is left of the others


def test_a_rewrite_stopped_while_it_cleans_up_is_the_new_ledger(tmp_path, monkeypatch):
    _write(tmp_path, "old")

    real = Path.unlink

    def stop(path, missing_ok=False):
        if path.suffix == ".jsonl":
            raise KeyboardInterrupt
        real(path, missing_ok)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "unlink", stop)
        with pytest.raises(KeyboardInterrupt):
            _write(tmp_path, "new")
    facts, tickets, _manifest = ledger.read_ledger(tmp_path)
    assert (facts, tickets) == (_facts("new"), _tickets("new"))


@pytest.mark.parametrize("kind", ["facts", "tickets"])
def test_a_lost_or_cut_file_is_an_error_not_a_shorter_ledger(tmp_path, kind):
    """Emptied, cut in a line, and cut at the end of each line."""
    _write(tmp_path, "one")
    part = min(tmp_path.glob(f"{kind}-*.jsonl"))
    whole = part.read_bytes()
    ends = [found.end() for found in re.finditer(b"\n", whole[:-1])]
    for cut in (0, len(whole) // 2, *ends):
        part.write_bytes(whole[:cut])
        with pytest.raises(ValueError, match="is not the file that was written"):
            ledger.read_ledger(tmp_path)
    part.write_bytes(whole)
    assert ledger.read_ledger(tmp_path)[0] == _facts("one")
    part.unlink()
    with pytest.raises(FileNotFoundError):
        ledger.read_ledger(tmp_path)


def test_a_rewrite_changes_the_stamp(tmp_path):
    _write(tmp_path, "one")
    before = ledger.ledger_stamp(tmp_path)
    _write(tmp_path, "two")
    assert ledger.ledger_stamp(tmp_path) != before


def test_a_secret_that_got_this_far_is_kept_out_and_the_others_are_not(tmp_path):
    """Events are cleaned long before; the write is a second gate. It reads JSON,
    where an escaped quotation mark hides the shapes that need one."""
    corpus = [pair for pair in samples().values() if '"' not in pair[0]]
    facts = [*_facts("plain", 30), *(text for text, _secret in corpus)]
    left_out = ledger.write_ledger(tmp_path, facts, [], _MANIFEST)
    stored = b"".join(_bytes(tmp_path).values()).decode()
    assert not [secret for _text, secret in corpus if secret in stored]
    kept = ledger.read_ledger(tmp_path)[0]
    assert kept[:30] == _facts("plain", 30)
    assert left_out["facts"] == len(facts) - len(kept) > 0


@pytest.mark.parametrize(
    "line", ['password=os.environ["X"]', 'conn = "postgres://u:p@h/db?password=abc"']
)
def test_a_record_the_gate_would_break_is_left_out_and_counted(tmp_path, line):
    """`password=…"` in JSON reads as a password up to the end of the string."""
    facts = [*_facts("plain", 5), line, *_facts("more", 5)]
    left_out = ledger.write_ledger(tmp_path, facts, [], _MANIFEST)
    kept, _tickets_read, manifest = ledger.read_ledger(tmp_path)
    assert kept == [*_facts("plain", 5), *_facts("more", 5)]
    assert left_out == manifest["left_out"] == {"facts": 1, "tickets": 0}
    # The files that hold what was kept are still told apart by their kind.
    names = manifest["files"]["facts"]
    assert names and all(name.startswith("facts-") for name in names)


def test_every_record_left_out_is_counted_whatever_file_it_was_meant_for(tmp_path):
    broken = 'password=os.environ["X"]'
    facts = [broken, *_facts("plain", 150), broken]  # more than one file holds
    left_out = ledger.write_ledger(tmp_path, facts, [], _MANIFEST)
    assert left_out == {"facts": 2, "tickets": 0}
    assert ledger.read_ledger(tmp_path)[0] == _facts("plain", 150)


def test_an_event_the_agent_read_and_kept_nothing_of_is_there(tmp_path):
    rows = [{"source": "commit:a", "facts": ["f"]}, {"source": "commit:b", "facts": []}]
    file = tmp_path / "facts.jsonl"
    file.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    assert ledger.read_facts(file) == {"commit:a": ["f"], "commit:b": []}


def test_a_file_is_named_by_its_kind_its_content_and_its_suffix(tmp_path):
    """Also when a record is left out, and its neighbours are written by halves."""
    secret = "ghp_" + "a1B2c3D4e5F6" * 3
    names, less = ledger.write_parts(
        tmp_path, "kind", ["a\n", f"{secret}\n", "b\n"], ".txt"
    )
    assert (len(names), less) == (2, 1)
    assert all(re.fullmatch(r"kind-[0-9a-f]{16}\.txt", name) for name in names)
    assert [(tmp_path / name).read_text("utf-8") for name in names] == ["a\n", "b\n"]
