"""Stopping a long run after a few new failures, and keeping each one as it happens.

The nightly run uses both, through `--stop-after-new` and `--failures-to`. A failure is
new unless its test is listed in known_failures.txt. The file has a line for each failed
test, with the reason indented below it, written at once: pytest itself prints the
reasons only at the end, which a run cut short never reaches.
"""

from datetime import datetime
from pathlib import Path

import pytest

KNOWN = Path(__file__).with_name("known_failures.txt")


def read_known(path: Path = KNOWN) -> frozenset[str]:
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return frozenset(line for line in lines if line and not line.startswith("#"))


class NewFailures:
    """The pytest plugin. `limit` 0 never stops the run; `path` None keeps no file."""

    def __init__(self, known: frozenset[str], limit: int = 0, path: Path | None = None) -> None:
        self.known = known
        self.limit = limit
        self.path = path
        self.failed: set[str] = set()
        self.session: pytest.Session | None = None
        if path is not None:
            path.write_text("", encoding="utf-8")

    def write(self, line: str, detail: str = "") -> None:
        if self.path is None:
            return
        with self.path.open("a", encoding="utf-8", errors="backslashreplace") as out:
            out.write(line + "\n")
            out.writelines(f"    {text}\n" for text in detail.splitlines())

    def pytest_sessionstart(self, session: pytest.Session) -> None:
        self.session = session

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if report.failed:
            self.note(report)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.failed:
            self.note(report)
        elif report.when == "call" and report.passed and report.nodeid in self.known:
            self.write(f"FIXED {report.nodeid} passed: take it off {KNOWN.name}")

    def note(self, report: pytest.CollectReport | pytest.TestReport) -> None:
        kind = "KNOWN" if report.nodeid in self.known else "NEW"
        printed = [f"--- {title} ---\n{text}" for title, text in report.sections]
        self.write(
            f"{kind} {report.nodeid} failed in {report.when} at {datetime.now():%H:%M:%S}",
            "\n".join([report.longreprtext, *printed]),
        )
        # A test that fails and then fails to clean up is one failure.
        self.failed.add(report.nodeid)
        new = len(self.failed - self.known)
        if self.limit and new >= self.limit and self.session and not self.session.shouldfail:
            # As --maxfail does it: this test is cleaned up after, and no other started.
            self.session.shouldfail = f"stopping after {new} new failures"
            self.write(f"STOPPED after {new} new failures")
