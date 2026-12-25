"""What the gate says when the MCP registry has another version than the repository.

The rule itself is proved (rattle/registry_version, of ai-architect-mcp-codebase).
These tests hold what is asked, what is made of each answer, and that the decision of
the table is the one that comes out.

source: ADR-1147"""

from __future__ import annotations

import http.client
import os
import unittest
from unittest import mock

from tests_py.scripts._marketplace_pins_services import (
    NAME,
    Services,
    Turns,
    check,
    entry,
    refusal,
    runs,
    served,
    tags,
)

VERSION = "4.17.2"
TAG = f"v{VERSION}"
ENDED = ("push", TAG, "completed")


class RegistryRule(unittest.TestCase):
    def fails(self, services: Services, said: str, version: str = VERSION) -> str:
        failures, notices = check(services, version)
        self.assertEqual((len(failures), notices), (1, []), failures)
        self.assertTrue(failures[0].startswith(f"{said}: "), failures[0])
        self.assertIn(NAME, failures[0])
        return failures[0]

    def notes(self, services: Services, *said: str, version: str = VERSION) -> str:
        failures, notices = check(services, version)
        self.assertEqual((failures, len(notices)), ([], 1), failures)
        self.assertTrue(notices[0].startswith("NOTICE: registry: "), notices[0])
        for part in (NAME, *said):
            self.assertIn(part, notices[0])
        return notices[0]


class TestTheSameVersion(RegistryRule):
    def test_it_says_nothing_and_asks_github_for_nothing(self):
        services = Services(registry=served(VERSION))
        self.assertEqual(check(services, VERSION), ([], []))
        self.assertEqual(services.asked(), ["registry"])

    def test_it_is_the_one_that_the_registry_calls_the_latest(self):
        earlier, other = (
            entry("9.0.0", latest=False),
            entry("9.0.0", name=f"{NAME}-viz"),
        )
        listed = served(VERSION)
        listed["servers"][:0] = [earlier, other]
        self.assertEqual(check(Services(registry=listed), VERSION), ([], []))

    def test_a_version_that_nobody_can_compare_is_the_same_when_its_text_is(self):
        self.assertEqual(check(Services(registry=served("2026a")), "2026a"), ([], []))


class TestAnotherVersion(RegistryRule):
    def test_a_newer_one_fails_whatever_the_release_does(self):
        for newer in ("5.0.0", "4.17.10", "4.18.0-rc.1"):
            with self.subTest(newer):
                services = Services(registry=served(newer))
                said = self.fails(services, "REGISTRY_VERSION_AHEAD")
                self.assertIn(newer, said)
                self.assertIn(VERSION, said)
                self.assertEqual(services.asked(), ["registry"])

    def test_another_text_of_the_same_rank_fails(self):
        for registry, version in ((VERSION, f"{VERSION}+b2"), ("1.0.0+a", "1.0.0+b")):
            with self.subTest(registry):
                services = Services(registry=served(registry))
                self.fails(services, "REGISTRY_VERSION_SAME_RANK", version)

    def test_a_version_that_is_no_semantic_version_fails(self):
        for registry, version in (
            ("2026a", VERSION),
            (VERSION, "2026a"),
            ("", VERSION),
        ):
            with self.subTest(registry=registry, version=version):
                services = Services(registry=served(registry))
                self.fails(services, "REGISTRY_VERSION_NOT_COMPARABLE", version)


class TestAnOlderVersion(RegistryRule):
    def test_before_the_tag_it_is_a_notice(self):
        # The names of the tags are asked by their beginning: another one is no answer.
        for there in (tags(), tags(f"{TAG}-rc.1", f"{TAG}0")):
            with self.subTest(there):
                services = Services(registry=served("4.17.1"), tag=there)
                self.notes(services, "4.17.1", f"no tag {TAG}")
                self.assertEqual(services.asked(), ["registry", "tag"])

    def test_a_pre_release_comes_before_its_release(self):
        services = Services(registry=served(f"{VERSION}-rc.1"), tag=tags())
        self.notes(services, f"no tag {TAG}")

    def test_while_the_release_of_the_tag_goes_on_it_is_a_notice(self):
        for status in ("requested", "queued", "pending", "in_progress"):
            with self.subTest(status):
                going = runs(ENDED, ("push", TAG, status))
                services = Services(
                    registry=served("4.17.1"), tag=tags(TAG), runs=going
                )
                self.notes(services, TAG, "waits")

    def test_after_the_release_it_fails(self):
        for said in (
            runs(),
            runs(ENDED),
            runs(("push", "v4.17.1", "in_progress")),
            runs(("workflow_dispatch", TAG, "in_progress")),
            runs(("push", TAG, "a word that nobody knows")),
            # A person has to approve it first, and may never do so.
            runs(("push", TAG, "waiting")),
        ):
            with self.subTest(said):
                services = Services(registry=served("4.17.1"), tag=tags(TAG), runs=said)
                message = self.fails(services, "REGISTRY_VERSION_STALE")
                self.assertIn("4.17.1", message)

    def test_a_registry_without_this_server_is_behind(self):
        nothing = served()
        self.notes(Services(registry=nothing, tag=tags()), f"no tag {TAG}")
        ended = Services(registry=nothing, tag=tags(TAG), runs=runs(ENDED))
        self.fails(ended, "REGISTRY_VERSION_STALE")


class TestTheSecondQuestion(RegistryRule):
    """The registry is behind and no release goes on: it is asked once more."""

    def asked_again(self, second: object, version: str = VERSION) -> Services:
        return Services(
            registry=Turns([served("4.17.1"), second]),
            tag=tags(f"v{version}"),
            runs=runs(("push", f"v{version}", "completed")),
        )

    def test_a_release_that_ends_between_two_questions_passes(self):
        services = self.asked_again(served(VERSION))
        self.assertEqual(check(services, VERSION), ([], []))
        self.assertEqual(services.asked(), ["registry", "tag", "runs", "registry"])

    def test_one_that_is_still_behind_fails_with_what_it_serves_now(self):
        for second, now in ((served("4.17.1-rc.1"), "4.17.1-rc.1"), (served(), "no")):
            with self.subTest(now):
                said = self.fails(self.asked_again(second), "REGISTRY_VERSION_STALE")
                self.assertIn(f"serves {now}", said)

    def test_a_silence_excuses_nothing_and_is_said(self):
        services = self.asked_again(refusal(503))
        said = self.fails(services, "REGISTRY_VERSION_STALE")
        self.assertIn("4.17.1", said)
        self.assertIn("no answer (HTTP 503)", said)

    def test_any_other_answer_is_said_as_it_is(self):
        for second, version, name, words in (
            (served("4.17.3"), VERSION, "REGISTRY_VERSION_AHEAD", "4.17.3"),
            (served(VERSION), f"{VERSION}+b", "REGISTRY_VERSION_SAME_RANK", VERSION),
            (served("2026a"), VERSION, "REGISTRY_VERSION_NOT_COMPARABLE", "2026a"),
            (refusal(404), VERSION, "REGISTRY_NOT_UNDERSTOOD", "HTTP 404"),
        ):
            with self.subTest(name):
                services = self.asked_again(second, version)
                self.assertIn(words, self.fails(services, name, version))


class TestWhatCannotBeRead(RegistryRule):
    SILENCES = (
        refusal(500),
        refusal(503),
        refusal(429),
        TimeoutError("late"),
        ConnectionResetError("cut"),
        http.client.IncompleteRead(b"{"),
    )

    def test_a_registry_that_does_not_answer_is_a_notice(self):
        for silence in self.SILENCES:
            with self.subTest(repr(silence)):
                services = Services(registry=silence)
                self.notes(services, "not verified")
                self.assertEqual(services.asked(), ["registry"])

    def test_a_registry_that_answers_something_else_fails(self):
        two = served("4.17.1", VERSION)
        not_latest = served(VERSION)
        not_latest["servers"][0]["_meta"] = {}
        for answer in (
            refusal(404),
            refusal(410),
            b"<html>",
            b"\xff",
            [],
            {},
            {"servers": None, "metadata": {}},
            served(None),
            two,
            not_latest,
            served(cursor="more"),
        ):
            with self.subTest(repr(answer)):
                services = Services(registry=answer)
                self.fails(services, "REGISTRY_NOT_UNDERSTOOD")
                self.assertEqual(services.asked(), ["registry"])

    def test_a_tag_that_cannot_be_read_excuses_nothing(self):
        for answer in (*self.SILENCES, refusal(403), {}, {"message": "x"}, [{}], b"<"):
            with self.subTest(repr(answer)):
                services = Services(registry=served("4.17.1"), tag=answer)
                said = self.fails(services, "REGISTRY_TAG_UNREAD")
                self.assertRegex(said, r"HTTP 4|HTTP 5|no answer|not a list|not JSON")
                self.assertEqual(services.asked(), ["registry", "tag"])

    def test_a_repository_that_is_not_of_github_has_no_tag_to_read(self):
        for repository in ({}, None, {"url": "https://example.invalid/a/b"}):
            with self.subTest(repository):
                services = Services(registry=served("4.17.1"))
                failures, notices = check(services, VERSION, repository=repository)
                self.assertEqual((len(failures), notices), (1, []))
                self.assertIn("REGISTRY_TAG_UNREAD: ", failures[0])

    def test_runs_that_cannot_be_read_excuse_nothing(self):
        cut = {**runs(ENDED), "total_count": 101}
        nameless = {"total_count": 1, "workflow_runs": [{"event": "push"}]}
        for answer in (*self.SILENCES, refusal(404), [], {}, cut, nameless, b"<"):
            with self.subTest(repr(answer)):
                services = Services(
                    registry=served("4.17.1"), tag=tags(TAG), runs=answer
                )
                said = self.fails(services, "REGISTRY_RUNS_UNREAD")
                self.assertRegex(said, r"HTTP 4|no answer|not a list|one page|not JSON")


class TestTheQuestions(RegistryRule):
    def test_the_token_of_github_goes_to_github_alone(self):
        services = Services(
            registry=served("4.17.1"),
            tag=tags(TAG),
            runs=runs(("push", TAG, "queued")),
        )
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "a-token"}):
            check(services, VERSION)
        for request in services.requests:
            with self.subTest(request.full_url):
                to_github = request.full_url.startswith("https://api.github.com/")
                given = request.get_header("Authorization")
                self.assertEqual(given, "Bearer a-token" if to_github else None)

    def test_the_registry_is_asked_for_the_latest_version_of_this_very_name(self):
        services = Services(registry=served(VERSION))
        check(services, VERSION)
        asked = services.requests[0].full_url
        self.assertIn("search=io.github.cdeust%2Fhypermnesia-mcp&", asked)
        self.assertIn("version=latest", asked)

    def test_the_tag_and_the_runs_are_those_of_the_repository(self):
        services = Services(
            registry=served("4.17.1"), tag=tags(TAG), runs=runs(("push", TAG, "queued"))
        )
        check(services, VERSION, repository={"url": "https://github.com/a/b.git"})
        repository = "https://api.github.com/repos/a/b/"
        self.assertEqual(
            [request.full_url for request in services.requests[1:]],
            [
                f"{repository}git/matching-refs/tags/{TAG}",
                f"{repository}actions/workflows/release.yml/runs"
                f"?event=push&branch={TAG}&per_page=100",
            ],
        )


if __name__ == "__main__":
    unittest.main()
