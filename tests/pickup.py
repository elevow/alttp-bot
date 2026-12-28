"""Starting a long run at the test the last one did not reach.

The nightly run uses it, through `--pick-up-from`. The file lists the tests the run has
still to finish, in order, and is kept up to date as each one finishes, so it is right
however the run ends. The next run starts at the first of them, goes on to the last test,
and then goes back to the first test of all, until every one has been run.
"""

from pathlib import Path

import pytest


def read_left(path: Path) -> list[str]:
    """The tests the last run did not finish, in order: none if it finished them all."""
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def write_left(path: Path, left: list[str]) -> None:
    path.write_text("".join(f"{test}\n" for test in left), encoding="utf-8")


class PickUp:
    """The pytest plugin."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.left: list[str] = []

    # Last, so that it turns round the order the tests would have been run in.
    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, items: list[pytest.Item]) -> None:
        places = {item.nodeid: place for place, item in enumerate(items)}
        # A test renamed or taken away since is passed over for the next one listed.
        start = next((places[test] for test in read_left(self.path) if test in places), 0)
        items[:] = items[start:] + items[:start]
        self.left = [item.nodeid for item in items]
        write_left(self.path, self.left)

    def pytest_report_collectionfinish(self) -> str:
        return f"starting at {self.left[0]}" if self.left else "no tests to start at"

    def pytest_runtest_logfinish(self, nodeid: str) -> None:
        if nodeid in self.left:
            self.left.remove(nodeid)
            write_left(self.path, self.left)
