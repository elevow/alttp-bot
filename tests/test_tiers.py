"""The live tests' two tiers: a few runs for feedback, the issues' bars with --reliability."""

from collections.abc import Iterator

import pytest

from tiers import QUICK, Bar, bar, reliability, set_reliability


@pytest.fixture
def quick() -> Iterator[None]:
    """The quick tier for the test, and afterwards whichever tier the session asked for."""
    asked = reliability()
    set_reliability(False)
    yield
    set_reliability(asked)


def test_the_quick_tier_runs_a_few_times_and_allows_one_miss(quick: None) -> None:
    assert bar(20, 19) == Bar(QUICK, QUICK - 1)
    assert bar(10, 9) == Bar(QUICK, QUICK - 1)


def test_a_bar_that_needs_every_run_needs_every_quick_run(quick: None) -> None:
    assert bar(20, 20) == Bar(QUICK, QUICK)


def test_a_short_count_is_kept(quick: None) -> None:
    assert bar(2, 2) == Bar(2, 2)


def test_reliability_runs_the_issues_bars(quick: None) -> None:
    set_reliability(True)
    assert bar(20, 19) == Bar(20, 19)
