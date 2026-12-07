"""The scenario runner: try a behaviour from a savestate, many times, and count successes.

A scenario is a starting savestate, a behaviour, a test for success, and a frame
budget. Each repeat idles a different number of frames first, which changes the
game's random numbers, so the repeats are different attempts and not one attempt
run many times. Every attempt is recorded as a replay.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from alttp_bot.bridge import BridgeError
from alttp_bot.emulator import Button, Emulator, EmulatorError
from alttp_bot.replay import InputRecorder, Replay
from alttp_bot.states import StateLibrary, file_sha256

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
    behaviour: Callable[[], Controller]
    """Makes a fresh controller for each attempt."""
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
        saved = []
        for result in self.results:
            if result.success and failures_only:
                continue
            outcome = "ok" if result.success else "fail"
            path = folder / f"{self.scenario.name}-{result.index:03d}-{outcome}.replay.json"
            result.replay.save(path)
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


def run_once(
    emulator: Emulator, library: StateLibrary, scenario: Scenario, index: int = 0, warmup: int = 0
) -> RunResult:
    """One attempt at a scenario, after idling for `warmup` frames."""
    state_path = library.path(scenario.state)
    emulator.load_state(state_path)
    recorder = InputRecorder(emulator)
    recorder.step(Button.NONE, warmup)

    controller = scenario.behaviour()
    success, error = False, ""
    try:
        while True:
            success = scenario.success(recorder)
            if success or recorder.frames - warmup >= scenario.frame_budget:
                break
            recorder.step(controller(recorder))
    except (BridgeError, EmulatorError):
        raise  # the emulator is in trouble, not the behaviour
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"

    note = error or ("" if success else f"not done within {scenario.frame_budget} frames")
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
    return RunResult(index, success, recorder.frames - warmup, replay, error)


def run_scenario(
    emulator: Emulator,
    library: StateLibrary,
    scenario: Scenario,
    repeat: int = 1,
    on_result: Callable[[RunResult], None] | None = None,
) -> ScenarioReport:
    report = ScenarioReport(scenario)
    for index in range(repeat):
        result = run_once(emulator, library, scenario, index, warmup=index * WARMUP_STEP)
        report.results.append(result)
        if on_result:
            on_result(result)
    return report
