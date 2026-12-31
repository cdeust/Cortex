"""The public history ends at the cut, and the archives are what the sums say."""

import json

import pytest

from benchmarks.history.tasks import freeze, trees
from benchmarks.history.tasks.mine import find_candidates
from tests_py.benchmarks.history_tasks_repo import CUT, commit, git, make_shop


@pytest.fixture
def shop(tmp_path):
    return tmp_path / "shop", make_shop(tmp_path / "shop")


def test_the_history_ends_at_the_cut(shop, tmp_path):
    clone, done = shop
    git(clone, "tag", "v1", done["fix"])
    target = tmp_path / "history.git"

    freeze.cut_history(clone, done["cut"], target)

    assert freeze.check_history(target, done["cut"], CUT) == 2
    assert git(target, "for-each-ref", "--format=%(refname)") == "refs/heads/main"


def test_a_ref_an_object_or_a_date_too_many_is_refused(shop, tmp_path):
    clone, done = shop
    target = tmp_path / "history.git"
    freeze.cut_history(clone, done["cut"], target)

    with pytest.raises(freeze.UncleanHistoryError, match="dated after"):
        freeze.check_history(target, done["cut"], "2026-06-28T00:00:00+00:00")
    git(clone, "push", "-q", str(target), f"{done['fix']}:refs/heads/other")
    with pytest.raises(freeze.UncleanHistoryError, match="another ref"):
        freeze.check_history(target, done["cut"], CUT)
    git(target, "update-ref", "-d", "refs/heads/other")
    with pytest.raises(freeze.UncleanHistoryError, match="an object"):
        freeze.check_history(target, done["cut"], CUT)


def _frozen(shop, repo):
    clone, done = shop
    found, _ = find_candidates(clone, done["cut"], CUT, "HEAD")
    config = {
        "name": "shop", "url": "u", "cut_date": CUT, "cut_sha": done["cut"],
        "python": "3", "install": [], "test_prefix": [], "env_vars": {}, "env": "e",
        "clone": str(clone),
    }  # fmt: skip
    settled = {
        "statement": "s", "fail_to_pass": ["t"], "pass_to_pass": [],
        "origin": "written", "names": [],
    }  # fmt: skip
    repo.mkdir()
    freeze.write_repository(repo, config, [(found[0], settled)])
    return done


def test_the_archives_hold_the_parent_the_tests_and_the_source_patch(shop, tmp_path):
    done = _frozen(shop, tmp_path / "one")
    task = json.loads((tmp_path / "one/hidden/tasks.jsonl").read_text("utf-8"))
    folder = tmp_path / "one/hidden" / task["id"]

    assert task["id"] == f"shop-{done['fix'][:8]}"
    assert task["base"] == done["docs"]
    trees.unpack(folder / "base.tar", tmp_path / "tree")
    assert "+ 1" in (tmp_path / "tree/shop/cart.py").read_text("utf-8")
    trees.unpack(folder / "tests.tar", tmp_path / "tests")
    assert [p.name for p in (tmp_path / "tests").rglob("*.*")] == ["test_cart.py"]
    patch = (folder / "fix.patch").read_text("utf-8")
    assert "shop/cart.py" in patch
    assert "README" not in patch


def test_the_seal_is_the_same_twice_and_says_nothing_hidden(shop, tmp_path):
    _frozen(shop, tmp_path / "one")
    _frozen(shop, tmp_path / "two")

    first, second = freeze.seal(tmp_path / "one"), freeze.seal(tmp_path / "two")

    assert first == second
    assert (first["tasks"], first["commits"]) == (1, 2)
    assert list(first["archives_sha256"]) == [
        "1/base.tar",
        "1/tests.tar",
        "1/fix.patch",
    ]
    text = json.dumps(first)
    assert not [word for word in ("statement", "shop-", "cart") if word in text]


def test_a_tree_keeps_the_files_an_archive_would_leave_out(tmp_path):
    root = tmp_path / "shop"
    make_shop(root)
    sha = commit(
        root,
        "chore",
        "2026-07-06T00:00:00Z",
        {".gitattributes": "tests export-ignore\n"},
    )

    trees.write_tree(root, sha, tmp_path / "tree")

    assert (tmp_path / "tree/tests/test_cart.py").exists()
