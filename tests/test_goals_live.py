"""Goals and the executor against the real game. Run with `pytest --emulator`.

The death and the wrong room are brought about by the tests: one writes
Link's health away, the other gives the chest goal a task that walks out of
the house. Everything after that is the executor's own doing.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.config import load_config
from alttp_bot.control import step
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import GameState
from alttp_bot.goals import (
    Checkpoints,
    Executor,
    Fight,
    Go,
    Goal,
    Kit,
    Look,
    Mend,
    Task,
    fetch,
    go_to,
    open_chest,
    pursue,
)
from alttp_bot.harness import ScenarioReport, run_scenario
from alttp_bot.scenarios import SCENARIOS
from alttp_bot.states import StateLibrary
from alttp_bot.survival import HEART
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import WorldGraph, load_graph
from tiers import bar

pytestmark = pytest.mark.needs_emulator

RUNS = 10
YARD, HOUSE = "overworld 2C", "room 0104"
CHEST = "open chest 0 in Link's house"


@pytest.fixture(scope="module")
def graph() -> WorldGraph:
    return load_graph()


@pytest.fixture
def kit(graph: WorldGraph) -> Kit:
    rom = load_config().rom_path
    return Kit(TileReader(OverworldTables.load(rom)), graph, Entrances.load(rom), vanilla=True)


def events(report: ScenarioReport, run: int, kind: str) -> list[dict[str, Any]]:
    found = [event for entry in report.results[run].log for event in entry.get("events", [])]
    return [event for event in found if event["kind"] == kind]


def kinds(executor: Executor, kind: str) -> list[str]:
    return [text for _, found, text in executor.log if found == kind]


# --- the three steps ---


@pytest.mark.parametrize("name", ["fetch_house_chest", "fetch_house_chest_fault"])
def test_the_three_steps_run_end_to_end_every_time(
    emulator: BizHawkEmulator, library: StateLibrary, name: str
) -> None:
    wanted = bar(RUNS, RUNS)
    report = run_scenario(emulator, library, SCENARIOS[name], repeat=wanted.runs)
    assert report.successes == wanted.runs, [result.error for result in report.results]
    for run in range(wanted.runs):
        started = [event["goal"] for event in events(report, run, "goal")]
        failed = events(report, run, "goal_failed")
        assert (
            started[1] == "go to Link's house" and started[-1] == "go to the yard of Link's house"
        )
        if name.endswith("_fault"):
            # The failure put in the middle: one goal failed, was tried again, and worked.
            assert [(event["goal"], event["handling"]) for event in failed] == [
                (CHEST, "try it again")
            ]
            assert started.count(CHEST) == 2
        else:
            assert failed == [] and started.count(CHEST) == 1
        # The goal stack is in every entry of the log, outermost first.
        stacks = {tuple(entry["goals"]) for entry in report.results[run].log if "goals" in entry}
        assert any(len(stack) == 2 and stack[1] == CHEST for stack in stacks)


def test_what_the_chest_gave_is_read_from_the_game(
    emulator_at: Callable[[str], BizHawkEmulator], kit: Kit, graph: WorldGraph
) -> None:
    emulator = emulator_at("house_door")
    before = set(GameState.read(emulator).inventory.owned)
    executor = pursue(emulator, Executor(fetch(graph, "links_house", "house_yard"), kit))
    assert executor.problem is None
    state = GameState.read(emulator)
    assert state.location.name == YARD
    assert len(set(state.inventory.owned) - before) == 1  # whatever it was: nothing here says


# --- dying, and being somewhere else ---


def die(emulator: BizHawkEmulator) -> None:
    """Take the last of Link's health and start the game's own dying."""
    emulator.poke(mm.HEALTH.address, bytes([0]))
    emulator.poke(mm.SUBMODE.address, bytes([0]))
    emulator.poke(mm.MODE.address, bytes([mm.MODE_GAME_OVER]))


def test_after_dying_on_the_way_back_it_goes_on_without_the_chest(
    emulator_at: Callable[[str], BizHawkEmulator], kit: Kit, graph: WorldGraph
) -> None:
    emulator = emulator_at("house_door")
    killed = [False]

    def kill(buttons: Button, executor: Executor) -> None:
        if not killed[0] and executor.stack[-1] == "go to the yard of Link's house":
            killed[0] = True
            die(emulator)

    executor = pursue(emulator, Executor(fetch(graph, "links_house", "house_yard"), kit), kill)
    assert executor.problem is None
    assert executor.deaths == 1
    assert GameState.read(emulator).location.name == YARD
    assert len(kinds(executor, "replan")) == 1
    assert kinds(executor, "goal").count(CHEST) == 1  # opened before he died, and not again
    assert f"{CHEST}: done before" in kinds(executor, "goal_done")
    assert "go to Link's house: no longer needed" in kinds(executor, "goal_done")


def test_dying_before_the_chest_means_going_for_it_again(
    emulator_at: Callable[[str], BizHawkEmulator], kit: Kit, graph: WorldGraph
) -> None:
    emulator = emulator_at("house_door")
    killed = [False]

    def kill(buttons: Button, executor: Executor) -> None:
        if not killed[0] and executor.stack[-1] == CHEST:
            killed[0] = True
            die(emulator)

    executor = pursue(emulator, Executor(fetch(graph, "links_house", "house_yard"), kit), kill)
    assert executor.problem is None and executor.deaths == 1
    state = GameState.read(emulator)
    assert state.location.name == YARD
    assert executor.achieved == {CHEST}
    assert kinds(executor, "goal").count(CHEST) == 2


class Stray(Go):
    """Walks out of the house when it was meant to be opening the chest."""

    roams = False


def test_ending_up_in_the_wrong_place_means_planning_again(
    emulator_at: Callable[[str], BizHawkEmulator], kit: Kit, graph: WorldGraph
) -> None:
    emulator = emulator_at("house_door")
    chest = open_chest(graph, "links_house")
    made = [0]

    def task(look: Look) -> Task:
        made[0] += 1
        assert chest.task is not None
        return Stray("house_yard") if made[0] == 1 else chest.task(look)

    strays = Goal(chest.name, task=task, met=chest.met, needs=chest.needs, tries=3, lasting=True)
    goal = Goal(
        "fetch",
        parts=(go_to(graph, "links_house"), strays, go_to(graph, "house_yard")),
        budget=9000,
    )
    executor = pursue(emulator, Executor(goal, kit))
    assert executor.problem is None
    assert kinds(executor, "replan") == [
        f"planning again: Link is in {YARD}, and was meant to be in {HOUSE}"
    ]
    assert kinds(executor, "goal").count("go to Link's house") == 2
    assert executor.achieved == {CHEST}
    assert GameState.read(emulator).location.name == YARD


# --- interrupts ---


def test_a_guard_in_the_only_way_is_fought_and_the_journey_goes_on(
    emulator_at: Callable[[str], BizHawkEmulator], kit: Kit, graph: WorldGraph
) -> None:
    done = []
    for run in range(5):
        emulator = emulator_at("castle_west")
        step(emulator, Button.NONE, 1 + run * 7)
        kit.tiles.invalidate()
        executor = pursue(
            emulator, Executor(go_to(graph, "castle_wall_west"), kit, interrupts=[Fight()])
        )
        fights = [text for text in kinds(executor, "interrupt") if text.startswith("fight the")]
        done.append((executor.problem, len(fights), len(kinds(executor, "resume"))))
    assert sum(problem is None for problem, _, _ in done) >= 4, done
    # The guard walks about: on some starts it is in the way, and on others it is not.
    assert sum(fights for _, fights, _ in done) >= 1, done
    assert all(fights == resumes for _, fights, resumes in done), done


def test_with_health_low_the_journey_stops_for_pots_and_goes_on(
    emulator_at: Callable[[str], BizHawkEmulator], kit: Kit, graph: WorldGraph
) -> None:
    emulator = emulator_at("castle_throne")
    before = GameState.read(emulator).link.health
    assert before < 2 * HEART
    goal = Goal(
        "out by the west room",
        parts=(go_to(graph, "castle_west"), go_to(graph, "castle_wall_west")),
        budget=9000,
    )
    executor = pursue(emulator, Executor(goal, kit))
    assert executor.problem is None
    assert "get health back" in kinds(executor, "interrupt")
    assert "after: get health back" in kinds(executor, "resume")
    state = GameState.read(emulator)
    assert state.location.name == "overworld 1B"
    assert state.link.health > before


def test_without_interrupts_nothing_takes_over(
    emulator_at: Callable[[str], BizHawkEmulator], kit: Kit, graph: WorldGraph
) -> None:
    emulator = emulator_at("house_door")
    goal = fetch(graph, "links_house", "house_yard")
    executor = pursue(emulator, Executor(goal, kit, interrupts=[]))
    assert executor.problem is None and executor.interrupted == 0
    assert Mend not in map(type, executor.interrupts)


# --- checkpoints ---


def test_a_checkpoint_carries_on_from_where_a_goal_was_done(
    emulator_at: Callable[[str], BizHawkEmulator], kit: Kit, graph: WorldGraph, tmp_path: Path
) -> None:
    emulator = emulator_at("house_door")
    checkpoints = Checkpoints(StateLibrary(tmp_path), "fetch")
    goal = fetch(graph, "links_house", "house_yard")
    executor = pursue(emulator, Executor(goal, kit, checkpoint=checkpoints))
    assert executor.problem is None
    assert checkpoints.saved == ["fetch_1", "fetch_2", "fetch_3"]
    assert checkpoints.achieved("fetch_1") == set()
    assert checkpoints.achieved("fetch_2") == {CHEST}

    # From the second one Link is at the opened chest, and only the way back is left.
    checkpoints.library.load(emulator, "fetch_2")
    kit.tiles.invalidate()
    assert GameState.read(emulator).location.name == HOUSE
    again = Executor(goal, kit, achieved=checkpoints.achieved("fetch_2"))
    pursue(emulator, again)
    assert again.problem is None
    assert kinds(again, "goal") == [goal.name, "go to the yard of Link's house"]
    assert again.frames < executor.frames / 2
    assert GameState.read(emulator).location.name == YARD
