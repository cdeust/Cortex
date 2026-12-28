"""Tests of what surrounds the rule of scripts/marketplace_pins_registry.py:
server.json, the order of two versions, and the last line of the gate. The rule has
its own file.
"""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from tests_py.scripts._marketplace_pins_services import (
    NAME,
    Services,
    check,
    refusal,
    served,
    tags,
)
from tests_py.scripts._marketplace_pins_test_loader import gate

import ci_decisions  # noqa: E402  # isort: skip  (the gate puts scripts/ on the path)


class TestRegistrySurface(unittest.TestCase):
    def test_a_repository_without_server_json_fails(self):
        """The registry is not asked, so nothing says that it is current."""
        with TemporaryDirectory() as d:
            failures, notices = gate.check_registry_surface(Path(d), "1.0.0")
        self.assertEqual((len(failures), notices), (1, []))
        self.assertIn("REGISTRY_NAME_MISSING", failures[0])

    def test_a_server_without_a_name_fails_beside_its_schema(self):
        """Nothing can be asked of the registry for it, now or in a later run."""
        for description, others in (("A valid description.", 0), ("", 1)):
            with self.subTest(description), TemporaryDirectory() as d:
                root = Path(d)
                (root / "server.json").write_text(
                    json.dumps({"version": "1.0.0", "description": description})
                )
                failures, notices = gate.check_registry_surface(root, "1.0.0")
                self.assertEqual((len(failures), notices), (others + 1, []))
                self.assertIn("REGISTRY_NAME_MISSING", failures[-1])

    def test_a_server_json_that_nobody_can_read_has_no_name(self):
        for held in ("", "[]", '"text"'):
            with self.subTest(held), TemporaryDirectory() as d:
                (Path(d) / "server.json").write_text(held)
                failures, notices = gate.check_registry_surface(Path(d), "1.0.0")
                self.assertEqual((len(failures), notices), (1, []))
                self.assertIn("REGISTRY_NAME_MISSING", failures[0])

    def test_a_repository_in_another_form_is_named(self):
        """The registry refuses such a server.json, whatever version it serves now."""
        url = "https://github.com/o/r"
        for repository in (url, [url], 1, {}, {"url": url}, {"url": 1, "source": "x"}):
            with self.subTest(repository):
                current = Services(registry=served("1.0.0"))
                failures, notices = check(current, "1.0.0", repository=repository)
                self.assertEqual((len(failures), notices), (1, []))
                self.assertIn("SERVER_JSON_REPOSITORY_INVALID", failures[0])

    def test_nothing_excuses_a_registry_that_is_behind_a_repository_without_an_address(
        self,
    ):
        for repository in ("https://github.com/o/r", {}, None):
            with self.subTest(repository):
                behind = Services(registry=served("0.9.0"))
                failures, notices = check(behind, "1.0.0", repository=repository)
                self.assertEqual((len(failures), notices), (2, []))
                self.assertIn("REGISTRY_TAG_UNREAD", failures[1])
                self.assertIn("names no repository of GitHub", failures[1])

    def test_a_description_that_is_no_text_is_an_empty_one(self):
        current = Services(registry=served("1.0.0"))
        failures, _ = check(current, "1.0.0", description=None)
        self.assertEqual(len(failures), 1)
        self.assertIn("SERVER_JSON_DESCRIPTION_TOO_SHORT", failures[0])


class TestOrderOfVersions(unittest.TestCase):
    # source: https://semver.org/spec/v2.0.0.html, the examples of items 11.2 and 11.4
    ORDER = (
        "1.0.0-alpha",
        "1.0.0-alpha.1",
        "1.0.0-alpha.beta",
        "1.0.0-beta",
        "1.0.0-beta.2",
        "1.0.0-beta.11",
        "1.0.0-rc.1",
        "1.0.0",
        "2.0.0",
        "2.1.0",
        "2.1.1",
        "2.1.10",
    )

    def test_the_examples_of_the_specification(self):
        for (i, one), (j, other) in itertools.product(enumerate(self.ORDER), repeat=2):
            with self.subTest(one=one, other=other):
                self.assertEqual(gate.compare_versions(one, other), (i > j) - (i < j))

    def test_a_number_can_have_any_length(self):
        """Python reads no number of more than 4300 digits, and stops."""
        # source: https://docs.python.org/3/library/stdtypes.html#int-max-str-digits
        long = "1" + "0" * 4300
        for one, other in (("1.{}.0", "1.9.0"), ("1.0.0-{}", "1.0.0-9")):
            with self.subTest(one):
                self.assertEqual(gate.compare_versions(one.format(long), other), 1)
                self.assertEqual(gate.compare_versions(other, one.format(long)), -1)
        self.assertGreater(
            gate.parse_semver(f"v{long}.0.0"), gate.parse_semver("9.0.0")
        )

    def test_a_build_has_no_part_in_the_order(self):
        for one, other in (("1.0.0+a", "1.0.0"), ("1.0.0-rc.1+a.b", "1.0.0-rc.1+0")):
            with self.subTest(one):
                self.assertEqual(gate.compare_versions(one, other), 0)

    def test_what_is_no_semantic_version_has_no_order(self):
        for text in (
            "",
            "v1.0.0",
            "1.0",
            "1.0.0.0",
            "01.0.0",
            "1.0.0-01",
            "1.0.0-",
            "1.0.0+",
            "1.0.0 ",
            "1.0.0\n",
            "1١.0.0",
        ):
            with self.subTest(text):
                self.assertIsNone(gate.compare_versions(text, "1.0.0"))
                self.assertIsNone(gate.compare_versions("1.0.0", text))


class TestTheWordsOfTheTable(unittest.TestCase):
    """The table says by the beginning of a word whether it is a notice, a failure, or
    one for want of an answer."""

    ASK = {"behind", "ask_again"}

    def test_each_word_asks_or_ends_the_check_and_has_its_text(self):
        registry = sys.modules[gate.check_registry_version.__module__]
        words = {
            answer
            for name in ("served", "release", "again")
            for _, answer in ci_decisions.section_of("registry_version", name).lines
        }
        self.assertEqual(words - {"pass", *self.ASK}, {*registry.SAYS})
        for word, text in registry.SAYS.items():
            with self.subTest(word):
                label = text.partition(": ")[0]
                known = {"NOTICE": "notice_", "REGISTRY_UNANSWERED": "unanswered_"}
                self.assertTrue(word.startswith(known.get(label, "fail_")))


class TestTheLastLine(unittest.TestCase):
    def said(self, failures: list[str], notices: list[str]) -> tuple[int, str]:
        with contextlib.redirect_stdout(io.StringIO()) as text:
            code = gate._report(failures, notices)
        return code, text.getvalue()

    def test_it_says_current_only_when_everything_was_verified(self):
        self.assertEqual(self.said([], []), (0, "All marketplace pins current.\n"))
        code, text = self.said([], ["NOTICE: one"])
        self.assertEqual(code, 0)
        self.assertNotIn("current", text)
        self.assertTrue(text.startswith("NOTICE: one\nNo stale pin found."), text)

    def test_a_failure_is_counted_and_its_notices_are_still_said(self):
        code, text = self.said(["ONE", "TWO"], ["NOTICE: three"])
        self.assertEqual(code, 1)
        self.assertTrue(
            text.startswith("NOTICE: three\nONE\nTWO\n\n2 failure(s)."), text
        )

    def test_the_word_of_a_silence_ends_what_failed_for_that_alone(self):
        """For it the job is started again, which would not cure a pin that is stale."""
        silence, stale = "REGISTRY_UNANSWERED: one", "REGISTRY_VERSION_STALE: two"
        pin, behind = "PIN_UNANSWERED: one", "PIN_BEHIND_RELEASE: two"
        for failures, asked in (
            ([silence], True),
            ([pin], True),
            ([silence, pin], True),
            ([stale], False),
            ([behind], False),
            ([silence, stale], False),
            ([behind, pin], False),
        ):
            with self.subTest(failures):
                code, text = self.said(failures, ["NOTICE: three"])
                self.assertEqual(code, 1)
                self.assertEqual(text.splitlines()[-1] == gate.SILENCE, asked, text)
                self.assertEqual(text.count("::"), 2 * asked)
        self.assertNotIn(gate.SILENCE, self.said([], ["NOTICE: one"])[1])


class TestTheWholeProgram(unittest.TestCase):
    def run_it(self, entry: dict, server: dict | None, services: Services):
        """The exit code and the lines of the program for this repository."""
        with TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as t:
            marketplace = Path(d) / ".claude-plugin/marketplace.json"
            marketplace.parent.mkdir()
            marketplace.write_text(json.dumps({"plugins": [entry]}))
            (Path(d) / "manifest.json").write_text(json.dumps({"version": "1.2.0"}))
            if server:
                (Path(d) / "server.json").write_text(json.dumps(server))
            with (
                mock.patch.object(gate, "MARKETPLACE", marketplace),
                mock.patch("urllib.request.urlopen", services.open),
            ):
                return gate.main(), t.getvalue().splitlines()

    def test_all_is_current_only_once_the_registry_was_compared(self):
        own = {"name": "p", "source": "./"}
        server = {"name": NAME, "version": "1.2.0", "description": "A description."}
        services = Services(registry=served("1.2.0"))
        current = (0, ["All marketplace pins current."])
        self.assertEqual(
            self.run_it({**own, "version": "1.2.0"}, server, services), current
        )
        for entry, there, said in (
            ({**own, "version": "1.2.0"}, None, "REGISTRY_NAME_MISSING: "),
            (own, server, "OWN_PIN_MISSING: "),
        ):
            with self.subTest(said):
                code, lines = self.run_it(entry, there, Services())
                self.assertEqual(code, 1)
                self.assertTrue(any(line.startswith(said) for line in lines), lines)
                self.assertNotIn(current[1][0], lines)

    def test_no_difference_is_a_success_but_one_before_the_tag(self):
        """The cases of issue 665 of ai-architect-mcp-codebase, by the exit code that a
        job ends with."""
        entry = {"name": "p", "source": "./", "version": "1.2.0"}
        server = {
            "name": NAME,
            "version": "1.2.0",
            "description": "A description.",
            "repository": {"url": "https://github.com/a/b", "source": "github"},
        }
        older, tagged = served("1.1.0"), tags("v1.2.0")
        for name, answers, code, last in (
            ("the same", {"registry": served("1.2.0")}, 0, "All marketplace pins"),
            ("no tag", {"registry": older, "tag": tags()}, 0, "No stale pin found."),
            ("tagged", {"registry": older, "tag": tagged}, 1, "1 failure(s)."),
            ("ahead", {"registry": served("1.3.0")}, 1, "1 failure(s)."),
            ("no form", {"registry": older, "tag": {}}, 1, "1 failure(s)."),
            ("silent tag", {"registry": older, "tag": refusal(503)}, 1, gate.SILENCE),
            ("silent", {"registry": refusal(503)}, 1, gate.SILENCE),
        ):
            with self.subTest(name):
                ended, lines = self.run_it(entry, server, Services(**answers))
                self.assertEqual(ended, code, lines)
                self.assertTrue(lines[-1].startswith(last), lines)


if __name__ == "__main__":
    unittest.main()
