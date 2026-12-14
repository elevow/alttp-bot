"""The replay format and scenario runner, tested on a made-up game."""

import re
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

import pytest

from alttp_bot.bridge import Command
from alttp_bot.emulator import Button, Emulator, EmulatorError
from alttp_bot.harness import (
    WARMUP_STEP,
    Controller,
    RunResult,
    Scenario,
    run_once,
    run_scenario,
)
from alttp_bot.overlay import Overlay
from alttp_bot.replay import (
    POWER_ON,
    InputRecorder,
    Replay,
    ReplayError,
    play_replay,
    start_replay,
)
from alttp_bot.runlog import Trace, log_path_for, read_log
from alttp_bot.states import StateLibrary
from toy import ToyEmulator, toy_x


@pytest.fixture
def library(tmp_path: Path) -> StateLibrary:
    library = StateLibrary(tmp_path / "states")
    library.save(ToyEmulator(), "start")
    return library


def walk_to(target: int, budget: int, behaviour: Controller | None = None) -> Scenario:
    return Scenario(
        name="walk",
        description="walk right",
        state="start",
        behaviour=lambda trace: behaviour or (lambda emulator: Button.RIGHT),
        success=lambda emulator: toy_x(emulator) >= target,
        frame_budget=budget,
    )


def test_recorder_merges_repeated_inputs() -> None:
    recorder = InputRecorder(ToyEmulator())
    recorder.step(Button.RIGHT)
    recorder.step(Button.RIGHT, 3)
    recorder.step_and_read(Button.RIGHT | Button.B, [(0x7E0022, 2)])
    recorder.step(frames=0)
    recorder.step()
    assert recorder.inputs == [
        (Button.RIGHT, 4),
        (Button.RIGHT | Button.B, 1),
        (Button.NONE, 1),
    ]
    assert recorder.frames == recorder.frame == 6
    with pytest.raises(EmulatorError, match="being recorded"):
        recorder.load_state(Path("anything"))


def test_replay_file_round_trip(tmp_path: Path) -> None:
    replay = Replay(
        state="start",
        state_sha256="ab" * 32,
        inputs=((Button.NONE, 7), (Button.RIGHT | Button.B, 2)),
        final_wram_sha256="cd" * 32,
        scenario="walk",
        success=False,
        note="ran out of time",
    )
    path = tmp_path / "deep" / "one.replay.json"
    replay.save(path)
    assert Replay.load(path) == replay
    assert replay.frames == 9
    assert list(replay.per_frame())[6:8] == [Button.NONE, Button.RIGHT | Button.B]

    (tmp_path / "junk.json").write_text("{}")
    with pytest.raises(ReplayError, match="not a replay"):
        Replay.load(tmp_path / "junk.json")
    with pytest.raises(ReplayError, match="could not read"):
        Replay.load(tmp_path / "absent.json")


def test_a_replay_from_power_on_keeps_its_save_data(tmp_path: Path) -> None:
    replay = Replay(
        state=POWER_ON, state_sha256="", inputs=((Button.START, 3),), save_data=b"\x00\x01files"
    )
    path = tmp_path / "cold.replay.json"
    replay.save(path)
    assert Replay.load(path) == replay


def test_a_replay_from_power_on_needs_the_real_game(library: StateLibrary) -> None:
    replay = Replay(state=POWER_ON, state_sha256="", inputs=())
    with pytest.raises(ReplayError, match="needs the real game"):
        start_replay(ToyEmulator(), library, replay)


def test_a_run_succeeds_and_its_replay_reproduces_it(library: StateLibrary) -> None:
    toy = ToyEmulator()
    result = run_once(toy, library, walk_to(8, budget=50))
    assert result.success
    assert result.frames == 9  # eight steps, plus the one frame that does not move
    assert result.replay.inputs == ((Button.RIGHT, 9),)
    assert result.replay.success is True

    other = ToyEmulator()
    assert play_replay(other, library, result.replay)
    assert (other.frame, other.x) == (toy.frame, toy.x)


def test_a_run_that_exceeds_its_budget_fails(library: StateLibrary) -> None:
    result = run_once(ToyEmulator(), library, walk_to(100, budget=20), warmup=3)
    assert not result.success
    assert result.frames == 20
    assert result.replay.frames == 23
    assert result.replay.inputs[0] == (Button.NONE, 3)
    assert "20 frames" in result.replay.note


def test_a_crashing_behaviour_is_a_failure_with_a_replay(library: StateLibrary) -> None:
    def crash_later(emulator: Emulator) -> Button:
        if emulator.frame == 4:
            raise KeyError("no route")
        return Button.RIGHT

    result = run_once(ToyEmulator(), library, walk_to(100, budget=50, behaviour=crash_later))
    assert not result.success
    assert "KeyError" in result.error
    assert result.replay.frames == 4
    assert "KeyError" in result.replay.note


def test_a_bare_assert_in_a_behaviour_says_where_it_was(library: StateLibrary) -> None:
    def assert_later(emulator: Emulator) -> Button:
        assert emulator.frame < 4
        return Button.RIGHT

    result = run_once(ToyEmulator(), library, walk_to(100, budget=50, behaviour=assert_later))
    assert not result.success
    assert result.error.startswith("AssertionError:")
    assert re.search(r" \(at test_harness\.py:\d+\)$", result.error)


def test_emulator_trouble_is_not_blamed_on_the_behaviour(library: StateLibrary) -> None:
    def broken(emulator: Emulator) -> Button:
        raise EmulatorError("lost the emulator")

    with pytest.raises(EmulatorError):
        run_once(ToyEmulator(), library, walk_to(100, budget=50, behaviour=broken))


def test_repeats_start_on_different_frames_and_report_a_rate(
    library: StateLibrary, tmp_path: Path
) -> None:
    # Fourteen frames is enough from some starting frames and not from others.
    seen: list[RunResult] = []
    report = run_scenario(
        ToyEmulator(), library, walk_to(12, budget=14), repeat=10, on_result=seen.append
    )
    assert seen == report.results
    assert [r.replay.inputs[0] for r in report.results[1:3]] == [
        (Button.NONE, WARMUP_STEP),
        (Button.NONE, 2 * WARMUP_STEP),
    ]
    assert 0 < report.successes < 10
    assert report.success_rate == report.successes / 10
    assert f"{report.successes}/10 succeeded" in report.summary()

    failures = report.save_replays(tmp_path / "runs")
    assert len(failures) == 10 - report.successes
    assert all("-fail.replay.json" in path.name for path in failures)
    for path in failures:
        replay = Replay.load(path)
        assert replay.success is False
        assert play_replay(ToyEmulator(), library, replay)
    assert len(report.save_replays(tmp_path / "all", failures_only=False)) == 10


def test_replay_refuses_a_changed_savestate(library: StateLibrary) -> None:
    result = run_once(ToyEmulator(), library, walk_to(8, budget=50))
    moved = ToyEmulator()
    moved.step(Button.RIGHT, 3)
    library.save(moved, "start")
    with pytest.raises(ReplayError, match="has changed"):
        play_replay(ToyEmulator(), library, result.replay)


def test_replay_notices_a_different_ending(library: StateLibrary) -> None:
    result = run_once(ToyEmulator(), library, walk_to(8, budget=50))
    shorter = Replay(
        state=result.replay.state,
        state_sha256=result.replay.state_sha256,
        inputs=((Button.RIGHT, 7),),
        final_wram_sha256=result.replay.final_wram_sha256,
    )
    assert not play_replay(ToyEmulator(), library, shorter)


def test_every_run_has_a_log_that_lines_up_with_its_replay(
    library: StateLibrary, tmp_path: Path
) -> None:
    def explain(trace: Trace) -> Controller:
        trace.set_goals("cross the room")

        def controller(emulator: Emulator) -> Button:
            trace.decide("walk right")
            if emulator.frame == 6:
                trace.event("halfway")
            return Button.RIGHT

        return controller

    scenario = Scenario("walk", "walk right", "start", explain, lambda e: toy_x(e) >= 8, 50)
    result = run_once(ToyEmulator(), library, scenario, warmup=3)

    first, idle, started, *_, last = result.log
    assert (first["i"], first["goals"], first["decision"]) == (0, [], "")
    assert (idle["i"], idle["decision"]) == (3, "idle, to vary the start frame")
    assert (started["i"], started["buttons"], started["goals"]) == (4, "Right", ["cross the room"])
    assert started["decision"] == "walk right"
    assert last["i"] == result.replay.frames
    assert last["events"][-1] == {"kind": "result", "success": True}
    halfway = next(e for e in result.log if {"kind": "halfway"} in e.get("events", []))
    assert halfway["i"] == 7  # asked for on frame 6, so logged with the frame that followed

    # Playing the replay up to an entry's `i` gives the frame that entry recorded.
    toy = ToyEmulator()
    library.load(toy, "start")
    toy.step(Button.NONE, 3)
    toy.step(Button.RIGHT, halfway["i"] - 3)
    assert toy.frame == halfway["frame"]


def test_failed_runs_save_a_log_beside_the_replay(library: StateLibrary, tmp_path: Path) -> None:
    def crash(emulator: Emulator) -> Button:
        raise KeyError("no route")

    report = run_scenario(ToyEmulator(), library, walk_to(100, budget=20))
    crashed = run_scenario(ToyEmulator(), library, walk_to(100, budget=20, behaviour=crash))
    report.results += crashed.results
    report.results[1] = replace(report.results[1], index=1)

    replays = report.save_replays(tmp_path)
    logs = [read_log(log_path_for(path)) for path in replays]
    assert logs[0][-1]["events"] == [
        {"kind": "result", "success": False, "note": "not done within 20 frames"}
    ]
    assert "KeyError" in logs[1][-1]["events"][0]["note"]


def test_overlay_shows_goals_and_decision_each_frame(library: StateLibrary) -> None:
    class Drawn:
        def __init__(self) -> None:
            self.requests: list[list[Command]] = []

        def request(self, commands: Iterable[Command], timeout: float | None = None) -> list[str]:
            self.requests.append(list(commands))
            return []

    def explain(trace: Trace) -> Controller:
        trace.set_goals("cross the room")

        def controller(emulator: Emulator) -> Button:
            trace.decide("walk right")
            trace.overlay.target(100, 100)
            return Button.RIGHT

        return controller

    drawn = Drawn()
    scenario = Scenario("walk", "walk right", "start", explain, lambda e: toy_x(e) >= 4, 50)
    result = run_once(ToyEmulator(), library, scenario, overlay=Overlay(drawn))
    assert len(drawn.requests) == result.frames
    texts = [command[5] for command in drawn.requests[0] if command[0] == "draw_text"]
    assert texts == ["cross the room", "walk right", "Right"]
    assert sum(command[0] == "draw_line" for command in drawn.requests[0]) == 2
    assert sum(command[0] == "draw_box" for command in drawn.requests[0]) == 1
