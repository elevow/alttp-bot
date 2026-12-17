"""Whole runs from power-on: what is measured and how it is reported."""

from types import SimpleNamespace

import pytest

from alttp_bot.castle import escape, free_zelda
from alttp_bot.cli import main
from alttp_bot.emulator import Button
from alttp_bot.fullrun import RUNS, Outcome, Report, clock
from alttp_bot.opening import Finds, first_sword
from alttp_bot.replay import POWER_ON, Replay
from alttp_bot.runlog import Trace
from alttp_bot.screens import Boot
from alttp_bot.world import load_graph


def outcome(index: int, success: bool, frames: int, deaths: int = 0, damage: int = 0) -> Outcome:
    return Outcome(
        index=index,
        success=success,
        problem=None if success else "Link died 6 times",
        failing=() if success else ("escape Hyrule Castle from power-on", "free Zelda"),
        frames=frames,
        deaths=deaths,
        replans=0,
        damage=damage,
        finds=(),
        replay=Replay(state=POWER_ON, state_sha256="", inputs=((Button.NONE, frames),)),
    )


def test_the_escape_run_goes_from_the_sword_to_zelda_to_the_sanctuary() -> None:
    graph = load_graph()
    goal = RUNS["escape"].goal(graph, Boot(), Finds(), Trace())
    assert goal.parts is not None and not callable(goal.parts)
    names = [part.name for part in goal.parts]
    assert names == [
        first_sword(graph).name,
        free_zelda(graph).name,
        escape(graph).name,
    ]


def test_the_escape_run_is_done_when_the_game_says_zelda_is_rescued() -> None:
    done = RUNS["escape"].success
    assert done(SimpleNamespace(progress=2))  # type: ignore[arg-type]
    assert not done(SimpleNamespace(progress=1))  # type: ignore[arg-type]


def test_time_is_counted_from_frames() -> None:
    assert clock(0) == " 0:00"
    assert clock(605.4) == "10:05"
    run = outcome(0, True, 36059)
    assert run.seconds == pytest.approx(600, abs=0.1)


def test_a_failure_says_what_went_wrong_and_what_was_being_done() -> None:
    line = outcome(2, False, 1000).line()
    assert "FAIL" in line and "Link died 6 times" in line
    assert "while: escape Hyrule Castle from power-on > free Zelda" in line
    assert "while" not in outcome(0, True, 1000).line()


def test_the_summary_counts_successes_and_measures_them() -> None:
    report = Report(RUNS["escape"])
    report.outcomes += [
        outcome(0, True, 60 * 600, deaths=1, damage=16),
        outcome(1, False, 60 * 100, deaths=6, damage=80),
        outcome(2, True, 60 * 720, damage=4),
    ]
    summary = report.summary()
    assert "2 of 3 reached the end" in summary
    assert "deaths    1 in all" in summary
    assert "0.50 to 2.00 hearts lost, 1.25 on average" in summary


def test_an_unknown_run_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "nowhere"]) == 1
    assert "no run named 'nowhere' (have: escape, collect)" in capsys.readouterr().err
