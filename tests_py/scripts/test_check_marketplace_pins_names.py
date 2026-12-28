"""What the gate says of the names that an entry of the marketplace gives beside the
commit that is installed (scripts/marketplace_pins_names.py).

A version is announced, and a commit is installed. The latest version beside the commit
of another one passed once, for each of the two was asked apart. The answers come from a
small repository that has commits, branches and tags, and that knows no other question
than those of the gate.
"""

from __future__ import annotations

import sys
import unittest

from tests_py.scripts._marketplace_pins_repository import (
    LATER,
    NEW,
    OLD,
    Names,
    Repository,
    labels,
    said,
)
from tests_py.scripts._marketplace_pins_services import PLUGIN
from tests_py.scripts._marketplace_pins_test_loader import gate

import ci_decisions


class TestTheTagOfTheVersion(Names):
    def test_the_commit_of_the_tag_says_nothing(self):
        at = Repository()
        self.assertEqual(said(at, sha=NEW), [])
        self.assertEqual(
            at.asked,
            [
                "releases",
                "repository",
                f"compare trunk {NEW}",
                f"compare refs/tags/v1.2.0 {NEW}",
            ],
        )

    def test_the_latest_version_with_another_commit_fails(self):
        """Both commits are on the default branch: one is in the history of the tag, and
        the other one came after it."""
        for sha in (OLD, LATER):
            with self.subTest(sha):
                [failure] = self.assert_said(["PIN_NAME_ELSEWHERE"], sha=sha)
                self.assertIn(f"p: the tag v1.2.0 of {PLUGIN} does not", failure)
                self.assertIn(f"commit {sha[:12]}", failure)

    def test_the_tag_is_the_one_of_the_release_whatever_its_text_is(self):
        at = Repository(tags={"1.2.0": NEW}, releases=("1.2.0", "nightly"))
        self.assertEqual(said(at, "v1.2.0", sha=NEW), [])
        self.assertEqual(at.asked[-1], f"compare refs/tags/1.2.0 {NEW}")

    def test_a_version_or_a_commit_that_is_not_there_is_said_once(self):
        self.assert_said(["PIN_VERSION_UNPUBLISHED"], "1.3.0", sha=NEW)
        self.assert_said(["PIN_SHA_UNREACHABLE"], sha="9" * 40)
        self.assert_said(["PIN_SHA_UNREACHABLE"], sha="9" * 40, ref="absent")

    def test_an_old_version_with_its_own_commit_is_behind_and_nothing_else(self):
        self.assert_said(["PIN_BEHIND_RELEASE"], "1.1.0", sha=OLD)

    def test_a_version_alone_asks_for_the_releases_alone(self):
        """Nothing in the entry says which commit is installed then."""
        at = Repository()
        self.assertEqual(said(at), [])
        self.assertEqual(at.asked, ["releases"])


class TestTheRefBesideACommit(Names):
    def test_the_tag_of_the_version_is_asked_once(self):
        at = Repository()
        self.assertEqual(said(at, sha=NEW, ref="v1.2.0"), [])
        self.assertEqual(
            at.asked[3:], [f"compare refs/tags/v1.2.0 {NEW}", "branch v1.2.0"]
        )

    def test_the_tag_of_the_version_that_is_elsewhere_is_said_once(self):
        """The tag of the version and the ref are one name then, with one fault."""
        self.assert_said(["PIN_NAME_ELSEWHERE"], sha=OLD, ref="v1.2.0")

    def test_a_branch_that_has_the_commit_says_nothing(self):
        """A branch goes on after the commit that the marketplace pins."""
        for ref in ("trunk", "at/release"):
            with self.subTest(ref):
                self.assert_said([], sha=NEW, ref=ref)
        at = Repository()
        self.assertEqual(said(at, None, sha=OLD, ref="trunk"), [])
        self.assertNotIn("releases", at.asked)

    def test_a_name_of_another_commit_fails(self):
        """The tag that has the commit in its history is another version, and a branch
        goes before a tag of the same name."""
        for ref, commit, named in (
            ("v1.2.0", OLD, "the tag v1.2.0"),
            ("v1.1.0", NEW, "the tag v1.1.0"),
            ("stopped", NEW, "the branch stopped"),
            ("side", NEW, "the branch side"),
            ("both", NEW, "the branch both"),
        ):
            with self.subTest(ref):
                [failure] = said(Repository(), None, sha=commit, ref=ref)
                self.assertEqual(labels([failure]), ["PIN_NAME_ELSEWHERE"])
                self.assertIn(f"p: {named} of {PLUGIN} does not", failure)

    def test_a_name_that_is_not_there_fails(self):
        """The branch `pages` has no commit in common with the others."""
        for ref in ("absent", "pages"):
            with self.subTest(ref):
                [failure] = self.assert_said(["PIN_NAME_MISSING"], sha=NEW, ref=ref)
                self.assertIn(f"{PLUGIN} has no branch and no tag {ref} ", failure)


class TestTheRefBesideNoCommit(Names):
    """The ref is what is installed: it has to be the commit of the tag."""

    def test_the_commit_of_the_tag_says_nothing(self):
        for ref in ("v1.2.0", "at/release"):
            with self.subTest(ref):
                self.assert_said([], ref=ref)

    def test_another_commit_fails(self):
        for ref in ("v1.1.0", "trunk", "stopped", "side", "both"):
            with self.subTest(ref):
                [failure] = self.assert_said(["PIN_NAME_ELSEWHERE"], ref=ref)
                self.assertIn(f"{ref} of {PLUGIN} does not", failure)
                self.assertIn("the tag v1.2.0", failure)

    def test_a_name_that_is_not_there_fails(self):
        self.assert_said(["PIN_NAME_MISSING"], ref="absent")

    def test_a_ref_alone_pins_nothing(self):
        """A marketplace follows this branch, and says no version of it."""
        at = Repository()
        self.assertEqual(said(at, None, ref="absent"), [])
        self.assertEqual(at.asked, [])


class TestASilence(Names):
    def test_each_question_without_an_answer_is_one_and_is_asked_once(self):
        source = {"sha": NEW, "ref": "trunk"}
        every = Repository()
        self.assertEqual(said(every, **source), [])
        self.assertEqual(len(every.asked), 6)
        for asked in every.asked:
            with self.subTest(asked):
                at = Repository(silent=asked)
                failures = said(at, **source)
                self.assertEqual(labels(failures), ["PIN_UNANSWERED"], failures)
                self.assertIn("no answer (HTTP 503)", failures[0])
                self.assertEqual(at.asked.count(asked), 1)

    def test_an_answer_of_another_form_is_a_failure_and_no_silence(self):
        a_name = f"{{}} of {PLUGIN} names commit"
        for asked, label, unread in (
            ("branch trunk", "PIN_NAME_UNREAD", a_name.format("the ref trunk")),
            (f"compare trunk {NEW}", "PIN_SHA_UNREAD", f"{PLUGIN}@{NEW[:12]} is on"),
            (
                f"compare refs/tags/v1.2.0 {NEW}",
                "PIN_NAME_UNREAD",
                a_name.format("the tag v1.2.0"),
            ),
        ):
            for answer in (b'{"status": "closer"}', b'{"status": ["behind"]}'):
                at = Repository(silent=asked, silence=answer)
                with self.subTest(asked, answer=answer):
                    [failure] = said(at, sha=NEW, ref="trunk")
                    self.assertEqual(labels([failure]), [label])
                    self.assertIn(f"whether {unread}", failure)


class TestWhatIsNoCommitAndNoName(Names):
    def test_a_source_of_another_form_asks_nothing(self):
        """Claude Code takes the 40 small letters and digits of a commit only."""
        shas = ("", "main", NEW[1:], NEW + "2", "A" * 40, 7)
        every = (
            *(({"repo": repo}, "names no repository of GitHub") for repo in ("o", 7)),
            *(({"sha": sha}, "has a sha that is not the 40") for sha in shas),
            *(({"ref": ref}, "has a ref that is no name") for ref in ("", 7, ["a"])),
            ({"sha": NEW, "ref": ""}, "has a ref that is no name"),
        )
        for source, why in every:
            with self.subTest(source):
                at = Repository()
                [failure] = said(at, **source)
                self.assertEqual(labels([failure]), ["UNRECOGNIZED_SOURCE"])
                self.assertIn(f"}} {why}", failure)
                self.assertEqual(at.asked, [])

    def test_a_version_that_is_none_has_no_tag(self):
        """The release `nightly` is no version either, and is not that of the pin."""
        at = Repository(tags={"nightly": NEW}, releases=("v1.2.0", "nightly"))
        self.assertEqual(labels(said(at, "latest", sha=NEW)), ["UNPARSEABLE"])
        self.assertEqual(at.asked, ["releases", "repository", f"compare trunk {NEW}"])


class TestTheTable(unittest.TestCase):
    def test_each_word_of_a_name_has_its_text(self):
        names = sys.modules[gate.check_github_source.__module__]
        lines = ci_decisions.section_of("registry_version", "name").lines
        words = {answer for _, answer in lines}
        self.assertEqual(words - {"pass", "told"}, {*names.SAYS})
        for word, text in names.SAYS.items():
            with self.subTest(word):
                silent = text.startswith("PIN_UNANSWERED: ")
                self.assertTrue(word.startswith("unanswered_" if silent else "fail_"))


if __name__ == "__main__":
    unittest.main()
