"""Whole runs from power-on, with no savestate and no help: the milestone runs.

A run resets the console and plays one goal to its end, the way a person would
play it: make a file, get the sword, and go on from there. Each run is recorded
as a replay from power-on, with the save data it started from, and a log, and
measured: how long it took in the game, how often Link died and how much harm
he took. Runs differ by how long the bot waits on the file select screen, which
changes the game's random numbers.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from alttp_bot import memory_map as mm
from alttp_bot.bridge import BridgeError
from alttp_bot.castle import escape, free_zelda
from alttp_bot.collect import Collecting, Progress, all_targets, collect
from alttp_bot.control import step
from alttp_bot.emulator import BizHawkEmulator, Button, EmulatorError
from alttp_bot.gamestate import HEART, GameState
from alttp_bot.goals import Executor, Goal, Kit
from alttp_bot.itemlogic import load_logic
from alttp_bot.locations import load_locations
from alttp_bot.opening import Find, Finds, first_sword, resume_goals
from alttp_bot.overlay import Overlay
from alttp_bot.replay import POWER_ON, InputRecorder, Replay, rom_text
from alttp_bot.runlog import Entry, RunLog, Trace, describe_error
from alttp_bot.screens import Boot, in_game
from alttp_bot.world import WorldGraph

FRAME_RATE = 60.0988
"""Frames a second on an NTSC console. The game keeps no clock, so time is counted in frames."""

IDLE_STEP = 37
"""Frames more on the file select screen for each run after the first."""

LIVES = 5
"""Deaths a run comes back from before it gives up. The game itself has no limit."""

REPLANS = 12


@dataclass(frozen=True)
class Run:
    name: str
    description: str
    goal: Callable[[WorldGraph, Boot, Finds, Trace], Goal]
    success: Callable[[GameState], bool]


def _escape(graph: WorldGraph, boot: Boot, finds: Finds, trace: Trace) -> Goal:
    """Every chest on the way is opened: with the randomizer any may hold what is
    needed further on, and the way back to one is not always open."""
    return Goal(
        "escape Hyrule Castle from power-on",
        parts=(
            first_sword(graph, boot, finds, trace=trace),
            free_zelda(graph, finds, every_chest=True, trace=trace),
            escape(graph, finds, every_chest=True, trace=trace),
        ),
        budget=200_000,
        tries=1,
        anywhere=True,
    )


def collecting(store: Path | None = None, seed: str = "", *, fresh: bool = False) -> Run:
    """The collect loop from power-on: the sword, then every check chosen by the
    item logic, the walk and what it is worth, until none is left that can be
    reached. It ends when the loop does, so it succeeds when nothing is left.

    With a `store`, what is known is kept there after every check. If it names
    a file of the game, the run goes on with that file, unless `fresh`.
    """

    def goal(graph: WorldGraph, boot: Boot, finds: Finds, trace: Trace) -> Goal:
        locations = load_locations()
        progress = Progress(seed)
        if store is not None and not fresh:
            progress = Progress.load(store, seed)
        work = Collecting(
            load_logic(),
            graph,
            all_targets(locations),
            {location.name: location for location in locations},
            progress,
            store=store,
            finds=finds,
            trace=trace,
            boot=boot,
        )
        if progress.slot is not None:
            boot.slot, boot.made = progress.slot, True
            start: tuple[Goal, ...] = resume_goals(boot)
            name = f"go on collecting in file {progress.slot + 1}"
        else:
            start = (first_sword(graph, boot, finds, trace=trace),)
            name = "collect from power-on"
        return Goal(name, parts=(*start, collect(work)), budget=400_000, tries=1, anywhere=True)

    return Run(
        "collect",
        "from power-on: the sword, then the collect loop until nothing it can reach is left",
        goal,
        lambda state: True,
    )


def _escaped(state: GameState) -> bool:
    return state.progress >= mm.PROGRESS_ZELDA_RESCUED


RUNS = {
    run.name: run
    for run in (
        Run(
            "escape",
            "from power-on: a new file, the sword, Zelda freed and taken to the sanctuary",
            _escape,
            _escaped,
        ),
        collecting(),
    )
}


@dataclass(frozen=True)
class Outcome:
    """How one run went."""

    index: int
    success: bool
    problem: str | None
    failing: tuple[str, ...]
    """The goals in hand when the run gave up, outermost first. Empty for a success."""
    frames: int
    deaths: int
    replans: int
    damage: int
    """Health lost, in eighths of a heart, as the game counts it."""
    finds: tuple[Find, ...]
    """What each check gave, in the order they were made."""
    replay: Replay
    log: list[Entry] = field(default_factory=list)

    @property
    def seconds(self) -> float:
        return self.frames / FRAME_RATE

    @property
    def hearts_lost(self) -> float:
        return self.damage / HEART

    def line(self) -> str:
        outcome = "ok  " if self.success else "FAIL"
        text = (
            f"{self.index + 1:>3}  {outcome}  {clock(self.seconds)}  {self.frames:>7} frames  "
            f"{self.deaths} deaths  {self.hearts_lost:>5.2f} hearts lost  {self.replans} replans"
        )
        if not self.success:
            text += f"\n       {self.problem}"
            if self.failing:
                text += f"\n       while: {' > '.join(self.failing)}"
        return text


def clock(seconds: float) -> str:
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes:>2}:{rest:02}"


def play(
    emulator: BizHawkEmulator,
    kit: Kit,
    run: Run,
    index: int = 0,
    overlay: Overlay | None = None,
) -> Outcome:
    """Reset the console and play the run to its end, as attempt `index`."""
    if kit.graph is None:
        raise ValueError("a run needs a world graph to find its way")
    save = emulator.read_save()
    rom = rom_text(*emulator.rom())
    emulator.reset()
    recorder = InputRecorder(emulator)
    trace, log = Trace(overlay), RunLog()
    boot, finds = Boot(idle=index * IDLE_STEP), Finds()
    executor = Executor(
        run.goal(kit.graph, boot, finds, trace), kit, trace=trace, lives=LIVES, replans=REPLANS
    )

    state = GameState.read(recorder)
    log.record(0, recorder.frame, Button.NONE, trace, state, force=True)
    failing: tuple[str, ...] = ()
    damage, problem = 0, None
    try:
        while True:
            buttons = executor.update(recorder, state)
            if executor.done:
                problem = executor.problem
                break
            failing = executor.stack
            before = state
            state = step(recorder, buttons)
            if in_game(before) and in_game(state) and state.link.health < before.link.health:
                damage += before.link.health - state.link.health
            log.record(recorder.frames, recorder.frame, buttons, trace, state)
    except (BridgeError, EmulatorError):
        raise  # the emulator is in trouble, not the bot
    except Exception as exc:
        problem = describe_error(exc)

    state = GameState.read(recorder)
    success = problem is None and run.success(state)
    if problem is None and not success:
        problem = "the goal was met but the game does not say so"
    outcome: Entry = {"kind": "result", "success": success}
    if problem:
        outcome["note"] = problem
    log.record(recorder.frames, recorder.frame, Button.NONE, trace, state, [outcome], True)
    replay = recorder.finish(
        Replay(
            state=POWER_ON,
            state_sha256="",
            inputs=(),
            scenario=run.name,
            success=success,
            note=problem or "",
            save_data=save,
            rom=rom,
        )
    )
    return Outcome(
        index=index,
        success=success,
        problem=problem,
        failing=() if success else failing,
        frames=recorder.frames,
        deaths=executor.deaths,
        replans=executor.replans,
        damage=damage,
        finds=tuple(finds.made),
        replay=replay,
        log=log.entries,
    )


@dataclass
class Report:
    run: Run
    outcomes: list[Outcome] = field(default_factory=list)

    def summary(self) -> str:
        done = [outcome for outcome in self.outcomes if outcome.success]
        lines = [f"{self.run.name}: {len(done)} of {len(self.outcomes)} reached the end"]
        if done:
            times = sorted(outcome.seconds for outcome in done)
            middle = times[len(times) // 2]
            lines.append(
                f"  time      {clock(times[0])} to {clock(times[-1])}, middle {clock(middle)}"
            )
            lines.append(f"  deaths    {sum(outcome.deaths for outcome in done)} in all")
            hearts = [outcome.hearts_lost for outcome in done]
            lines.append(
                f"  harm      {min(hearts):.2f} to {max(hearts):.2f} hearts lost, "
                f"{sum(hearts) / len(hearts):.2f} on average"
            )
        return "\n".join(lines)
