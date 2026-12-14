"""The scenario runner: try a behaviour from a savestate, many times, and count successes.

A scenario is a starting savestate, a behaviour, a test for success, and a frame
budget. Each repeat idles a different number of frames first, which changes the
game's random numbers, so the repeats are different attempts and not one attempt
run many times. Every attempt is recorded as a replay and a log.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from alttp_bot.bridge import BridgeError
from alttp_bot.emulator import Button, Emulator, EmulatorError
from alttp_bot.gamestate import STATE_RANGES, GameState
from alttp_bot.overlay import Overlay, draw_room, draw_tiles, draw_world
from alttp_bot.replay import InputRecorder, Replay
from alttp_bot.rooms import read_room
from alttp_bot.runlog import (
    Entry,
    RunLog,
    Trace,
    button_names,
    describe_error,
    log_path_for,
    write_log,
)
from alttp_bot.states import StateLibrary, file_sha256
from alttp_bot.tiles import TileReader

type Controller = Callable[[Emulator], Button]
"""Called once per frame: look at the game, return the buttons to hold next."""

# Idle frames added per repeat. Any step works; this one is not a multiple of the
# game's short animation cycles, so repeats do not line up with them.
WARMUP_STEP = 7


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    state: str
    """Name of the savestate to start from."""
    behaviour: Callable[[Trace], Controller]
    """Makes a fresh controller for each attempt. It reports what it is doing to the trace."""
    success: Callable[[Emulator], bool]
    frame_budget: int
    """Frames the behaviour gets, not counting the idle frames before it starts."""


@dataclass(frozen=True)
class RunResult:
    index: int
    success: bool
    frames: int
    """Frames the behaviour used."""
    replay: Replay
    error: str = ""
    log: list[Entry] = field(default_factory=list)


@dataclass
class ScenarioReport:
    scenario: Scenario
    results: list[RunResult] = field(default_factory=list)

    @property
    def successes(self) -> int:
        return sum(result.success for result in self.results)

    @property
    def success_rate(self) -> float:
        return self.successes / len(self.results) if self.results else 0.0

    def save_replays(self, folder: Path, failures_only: bool = True) -> list[Path]:
        """Save each attempt's replay, with its log beside it. Returns the replay files."""
        saved = []
        for result in self.results:
            if result.success and failures_only:
                continue
            outcome = "ok" if result.success else "fail"
            path = folder / f"{self.scenario.name}-{result.index:03d}-{outcome}.replay.json"
            result.replay.save(path)
            write_log(log_path_for(path), result.log)
            saved.append(path)
        return saved

    def summary(self) -> str:
        total = len(self.results)
        line = f"{self.scenario.name}: {self.successes}/{total} succeeded"
        if total:
            line += f" ({self.success_rate:.0%})"
        wins = [result.frames for result in self.results if result.success]
        if wins:
            line += f"; frames to succeed: min {min(wins)}, max {max(wins)}"
        return line


def draw_surroundings(
    overlay: Overlay, emulator: Emulator, state: GameState, tiles: TileReader | None
) -> None:
    """Shade the tiles on the collision layer and mark the room's objects on hitboxes."""
    if tiles is None:
        return
    grid = tiles.update(emulator, state)
    draw_tiles(overlay, state, grid)
    if grid is not None and state.is_indoors and "hitboxes" in overlay.layers:
        draw_room(overlay, state, read_room(emulator, state, grid))


def _draw(
    overlay: Overlay,
    trace: Trace,
    state: GameState,
    buttons: Button,
    emulator: Emulator,
    tiles: TileReader | None,
) -> None:
    if not overlay.active:
        return
    overlay.hud(trace.goals, trace.decision, button_names(buttons))
    draw_surroundings(overlay, emulator, state, tiles)
    draw_world(overlay, state)
    overlay.flush()


def run_once(
    emulator: Emulator,
    library: StateLibrary,
    scenario: Scenario,
    index: int = 0,
    warmup: int = 0,
    overlay: Overlay | None = None,
    tiles: TileReader | None = None,
) -> RunResult:
    """One attempt at a scenario, after idling for `warmup` frames."""
    state_path = library.path(scenario.state)
    emulator.load_state(state_path)
    recorder = InputRecorder(emulator)
    trace = Trace(overlay)
    log = RunLog()

    state = GameState.read(recorder)
    trace.overlay.set_camera(*state.camera)
    log.record(0, recorder.frame, Button.NONE, trace, state, force=True)
    if warmup:
        trace.decide("idle, to vary the start frame")
        state = GameState.from_blocks(recorder.step_and_read(Button.NONE, STATE_RANGES, warmup))
        log.record(recorder.frames, recorder.frame, Button.NONE, trace, state)
        trace.decide("")

    success, error = False, ""
    try:
        controller = scenario.behaviour(trace)
        while True:
            success = scenario.success(recorder)
            if success or recorder.frames - warmup >= scenario.frame_budget:
                break
            buttons = controller(recorder)
            state = GameState.from_blocks(recorder.step_and_read(buttons, STATE_RANGES))
            log.record(recorder.frames, recorder.frame, buttons, trace, state)
            _draw(trace.overlay, trace, state, buttons, recorder, tiles)
    except (BridgeError, EmulatorError):
        raise  # the emulator is in trouble, not the behaviour
    except Exception as exc:
        error = describe_error(exc)

    note = error or ("" if success else f"not done within {scenario.frame_budget} frames")
    outcome: Entry = {"kind": "result", "success": success}
    if note:
        outcome["note"] = note
    log.record(
        recorder.frames,
        recorder.frame,
        Button.NONE,
        trace,
        GameState.read(recorder),
        [outcome],
        True,
    )
    replay = recorder.finish(
        Replay(
            state=scenario.state,
            state_sha256=file_sha256(state_path),
            inputs=(),
            scenario=scenario.name,
            success=success,
            note=note,
        )
    )
    return RunResult(index, success, recorder.frames - warmup, replay, error, log.entries)


def run_scenario(
    emulator: Emulator,
    library: StateLibrary,
    scenario: Scenario,
    repeat: int = 1,
    on_result: Callable[[RunResult], None] | None = None,
    overlay: Overlay | None = None,
    tiles: TileReader | None = None,
) -> ScenarioReport:
    report = ScenarioReport(scenario)
    for index in range(repeat):
        result = run_once(emulator, library, scenario, index, index * WARMUP_STEP, overlay, tiles)
        report.results.append(result)
        if on_result:
            on_result(result)
    return report
