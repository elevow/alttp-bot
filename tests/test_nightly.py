"""The nightly run stops after a few new failures, keeps the reason for each, and picks up
where the last one stopped."""

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from newfailures import KNOWN, read_known
from pickup import read_left, write_left

TESTS = Path(__file__).parent
SAMPLE = """
import pytest

@pytest.fixture
def broken():
    yield
    raise RuntimeError("clean-up broke")

def test_known(): assert "known" == "reason"
def test_one(broken): assert "first" == "reason"
def test_fine(): pass
def test_two(): assert "second" == "reason"
def test_three(): assert "third" == "reason"
def test_never_reached(): pass
"""
PLUGIN = """
from pathlib import Path
from newfailures import NewFailures

def pytest_configure(config):
    config.pluginmanager.register(
        NewFailures(frozenset(KNOWN), LIMIT, Path("failures.txt"))
    )
"""


def run_sample(
    folder: Path, limit: int, sample: str = SAMPLE, known: tuple[str, ...] = ("test_known",)
) -> tuple[int, list[str], list[str]]:
    """The exit code, the output and failures.txt of a run of its own of `sample`."""
    (folder / "test_sample.py").write_text(sample, encoding="utf-8")
    ids = [f"test_sample.py::{name}" for name in known]
    (folder / "conftest.py").write_text(f"KNOWN = {ids}\nLIMIT = {limit}\n{PLUGIN}")
    # Quoted: the path may have a space in it, and pytest splits this setting at spaces.
    (folder / "pytest.ini").write_text(f'[pytest]\npythonpath = "{TESTS.as_posix()}"\n')
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-v"], cwd=folder, capture_output=True, text=True
    )
    failures = (folder / "failures.txt").read_text(encoding="utf-8").splitlines()
    return done.returncode, done.stdout.splitlines(), failures


@pytest.fixture(scope="module")
def nightly() -> ModuleType:
    spec = importlib.util.spec_from_file_location("nightly", TESTS.parent / "scripts/nightly.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_stops_at_the_third_new_failure_and_keeps_every_reason(
    tmp_path: Path, nightly: ModuleType
) -> None:
    code, output, failures = run_sample(tmp_path, limit=3)
    assert code == 1
    assert not any("test_never_reached" in line for line in output)
    named = [line.split(" failed in ")[0] for line in failures if not line.startswith(" ")]
    assert named == [
        "KNOWN test_sample.py::test_known",
        "NEW test_sample.py::test_one",
        "NEW test_sample.py::test_one",  # its clean-up: not a second failure
        "NEW test_sample.py::test_two",
        "NEW test_sample.py::test_three",
        "STOPPED after 3 new failures",
    ]
    text = "\n".join(failures)
    assert all(why in text for why in ("known", "first", "clean-up broke", "second", "third"))

    verdict, listed = nightly.describe(output, failures, code, False)
    assert verdict.startswith("STOPPED EARLY after 3 new failures  4 failed, 1 passed, 1 error")
    assert len(listed) == 6


def test_known_failures_alone_never_stop_it(tmp_path: Path, nightly: ModuleType) -> None:
    sample = "def test_a(): assert 0\ndef test_b(): assert 0\ndef test_c(): pass\n"
    code, output, failures = run_sample(tmp_path, 1, sample, ("test_a", "test_b", "test_c"))
    assert any("test_c PASSED" in line for line in output)
    assert "FIXED test_sample.py::test_c passed: take it off known_failures.txt" in failures
    verdict, _ = nightly.describe(output, failures, code, False)
    assert verdict.startswith("FAILED, known failures only  2 failed, 1 passed")


def test_a_run_that_pytest_did_not_finish_still_names_its_failures(nightly: ModuleType) -> None:
    lines = ["tests/test_a.py::test_x FAILED [ 1%]", "tests/test_a.py::test_y "]
    failures = ["NEW tests/test_a.py::test_x failed in call at 03:00:00", "    assert 0"]
    verdict, listed = nightly.describe(lines, failures, 1, False)
    assert verdict.startswith("CUT SHORT by pytest ending with code 1, 1 tests run  last: ")
    assert listed == failures[:1]


def test_the_known_failures_are_tests_that_exist() -> None:
    for test in read_known():
        file, name = test.split("::")
        assert f"def {name.split('[')[0]}(" in (KNOWN.parent.parent / file).read_text("utf-8")


ROUND = """
import os, pytest

@pytest.mark.parametrize("n", range(5))
def test_n(n):
    if os.environ.get("CUT") == str(n):
        os._exit(9)  # as when the nightly is killed at its time limit
"""


def run_round(folder: Path, cut: str = "") -> list[int]:
    """The tests a run of ROUND finished, in order, picking up from left.txt."""
    (folder / "test_round.py").write_text(ROUND, encoding="utf-8")
    (folder / "conftest.py").write_text(
        "from pathlib import Path\nfrom pickup import PickUp\n"
        "def pytest_configure(config):\n"
        "    config.pluginmanager.register(PickUp(Path('left.txt')))\n"
    )
    (folder / "pytest.ini").write_text(f'[pytest]\npythonpath = "{TESTS.as_posix()}"\n')
    done = subprocess.run(
        [sys.executable, "-u", "-m", "pytest", "-v"],
        cwd=folder,
        capture_output=True,
        text=True,
        env={**os.environ, "CUT": cut},
    )
    return [int(n) for n in re.findall(r"test_n\[(\d)\] PASSED", done.stdout)]


def ids(*numbers: int) -> list[str]:
    return [f"test_round.py::test_n[{n}]" for n in numbers]


def test_each_run_starts_where_the_last_stopped_and_goes_round(tmp_path: Path) -> None:
    left = tmp_path / "left.txt"
    assert run_round(tmp_path, cut="3") == [0, 1, 2]
    assert read_left(left) == ids(3, 4)
    assert run_round(tmp_path, cut="1") == [3, 4, 0]  # on to the end, then round
    assert read_left(left) == ids(1, 2)
    assert run_round(tmp_path) == [1, 2, 3, 4, 0]  # every test, once each
    assert read_left(left) == []
    assert run_round(tmp_path) == [0, 1, 2, 3, 4]


def test_a_test_that_is_gone_is_passed_over(tmp_path: Path) -> None:
    write_left(tmp_path / "left.txt", ["test_round.py::test_renamed", *ids(2, 3, 4)])
    assert run_round(tmp_path) == [2, 3, 4, 0, 1]


def test_the_report_says_where_the_next_night_starts(tmp_path: Path, nightly: ModuleType) -> None:
    left = tmp_path / "left.txt"
    write_left(left, ids(3, 4))
    lines = [f"starting at {ids(1)[0]}", f"{ids(1)[0]} PASSED [ 20%]"]
    said = nightly.move_on(left, lines, True)
    assert said == f"{lines[0]}; 2 tests not reached, the next starts at {ids(3)[0]}"
    assert read_left(left) == ids(3, 4)
    # A test that took the whole night is not the first again.
    assert nightly.move_on(left, lines[:1], True).endswith(f"the next starts at {ids(4)[0]}")
    assert read_left(left) == ids(4, 3)
    write_left(left, [])
    assert "every test was run" in nightly.move_on(left, lines, False)
