"""Run chosen tests of a tree, without network, and read one outcome per test.

The tree's own code runs, never an installed copy: the environment holds the
package under test as metadata only. The home and temporary directories are new
and empty for each run.

source: PROTOCOL.md, "What a task is"; unshare(1), ``--net``"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

RUN_SECONDS = 180  # source: PROTOCOL.md, "What a task is", point 5
PASSED = "passed"
_PLUGIN = Path(__file__).resolve().parent / "plugin"
_GIT = {
    "GIT_AUTHOR_NAME": "bench", "GIT_AUTHOR_EMAIL": "bench@localhost",
    "GIT_COMMITTER_NAME": "bench", "GIT_COMMITTER_EMAIL": "bench@localhost",
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
}  # fmt: skip


def scratch(parent: Path | None = None) -> tempfile.TemporaryDirectory:
    """A folder tests may run in: a process one leaves behind can still write there."""
    return tempfile.TemporaryDirectory(
        prefix="hb-", dir=parent, ignore_cleanup_errors=True
    )


class SuiteTimeoutError(Exception):
    """The tests did not end in the time allowed."""


@dataclass(frozen=True)
class Suite:
    """How the tests of one repository are run; the keys of ``repo.json``."""

    env: str
    test_prefix: tuple[str, ...] = ()
    env_vars: Mapping[str, str] = field(default_factory=dict)

    def variables(self, home: Path) -> dict[str, str]:
        """A clean environment; a ``PYTHONPATH`` of the repository is kept."""
        own = dict(self.env_vars)
        paths = [str(_PLUGIN), own.pop("PYTHONPATH", "")]
        return {
            "PATH": f"{self.env}/bin:/usr/local/bin:/usr/bin:/bin",
            "VIRTUAL_ENV": self.env,
            "HOME": str(home),
            "TMPDIR": str(home),
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": os.pathsep.join(filter(None, paths)),
            **_GIT,
            **own,
        }


def run_tests(
    tree: Path, suite: Suite, targets: Sequence[str], seconds: int = RUN_SECONDS
) -> dict[str, str]:
    """Outcome of every test of ``targets`` (files or node ids) in ``tree``."""
    with scratch() as home:
        report = Path(home) / "outcomes.json"
        variables = {**suite.variables(Path(home)), "HISTORY_OUTCOMES": str(report)}
        argv = ["unshare", "-n", "--", f"{suite.env}/bin/python", "-m", "pytest"]
        # a file that cannot be collected must not hide the outcomes of the others
        argv += ["-q", "-p", "history_outcomes", "--continue-on-collection-errors"]
        argv += [*suite.test_prefix, *targets]
        with subprocess.Popen(
            argv, cwd=tree, env=variables, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        ) as process:  # fmt: skip
            try:
                process.wait(seconds)
            except subprocess.TimeoutExpired as late:
                os.killpg(process.pid, 9)
                raise SuiteTimeoutError(f"over {seconds} s") from late
        return json.loads(report.read_text("utf-8")) if report.exists() else {}
