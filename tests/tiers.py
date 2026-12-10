"""How many times the live tests repeat a scenario.

The issues set their bars over many runs: 19 in 20, 9 in 10. Measuring those
takes hours, so by default a live test runs a scenario a few times, which is
enough to catch a behaviour that has broken. `pytest --emulator --reliability`
runs the full counts against the issues' bars.
"""

from dataclasses import dataclass

QUICK = 3
"""Runs of a repeated scenario in the quick tier."""

_reliability = False


def set_reliability(on: bool) -> None:
    global _reliability
    _reliability = on


def reliability() -> bool:
    return _reliability


@dataclass(frozen=True)
class Bar:
    runs: int
    needed: int


def bar(runs: int, needed: int) -> Bar:
    """The issue's bar with --reliability; otherwise a few runs, all but one to succeed.

    A bar that needs every run needs every quick run too.
    """
    if _reliability or runs <= QUICK:
        return Bar(runs, needed)
    if needed >= runs:
        return Bar(QUICK, QUICK)
    return Bar(QUICK, QUICK - 1)
