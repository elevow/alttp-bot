"""Staying alive in the real game. Run with `pytest --emulator`."""

from collections.abc import Callable

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.config import load_config
from alttp_bot.control import step
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import Facing, GameState, Screen
from alttp_bot.harness import run_scenario
from alttp_bot.pathfinding import NavGrid
from alttp_bot.rooms import read_room
from alttp_bot.scenarios import SCENARIOS
from alttp_bot.states import StateLibrary
from alttp_bot.survival import (
    Careful,
    Choice,
    Continue,
    Forager,
    Persistent,
    Retreat,
    take_carefully,
)
from alttp_bot.threat import Wary
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Arrival, Entrances, Exit, find_exits
from alttp_bot.world import load_graph

pytestmark = pytest.mark.needs_emulator

HALL_STAIRS = (760, 3104)  # at the far end of the hall from the front door
WEST_SOUTH_DOOR = (384, 3552)
GARDEN_DOORWAY = (2240, 1744)
type At = Callable[[str], BizHawkEmulator]


@pytest.fixture(scope="module")
def tables() -> OverworldTables:
    return OverworldTables.load(load_config().rom_path)


@pytest.fixture(scope="module")
def entrances() -> Entrances:
    return Entrances.load(load_config().rom_path)


def exit_at(
    emulator: BizHawkEmulator, tiles: TileReader, entrances: Entrances, at: tuple[int, int]
) -> Exit:
    state = GameState.read(emulator)
    grid = tiles.update(emulator, state)
    assert grid is not None
    reach = NavGrid(grid).reach((state.link.x, state.link.y, state.link.layer))
    room = read_room(emulator, state, grid) if state.is_indoors else None
    return next(each for each in find_exits(reach, state, room, entrances) if each.at == at)


def crossings(
    emulator_at: At,
    tables: OverworldTables,
    entrances: Entrances,
    name: str,
    at: tuple[int, int],
    count: int,
    *,
    health: int | None = None,
    fight: bool = True,
) -> list[tuple[Arrival, Careful, int, list[Button]]]:
    """Take an exit carefully a number of times, each started on a different frame.

    Each result has the arrival, the crossing, the most health Link was down
    by, and every set of buttons pressed.
    """
    results = []
    for run in range(count):
        emulator = emulator_at(name)
        emulator.step(Button.NONE, 1 + run * 7)
        if health is not None:
            emulator.poke(mm.HEALTH.address, bytes([health]))  # a test's way to be hurt
        tiles = TileReader(tables)
        start = GameState.read(emulator).link.health
        lowest = [start]
        pressed: list[Button] = []

        def watch(
            state: GameState,
            held: Button,
            careful: Careful,
            lowest: list[int] = lowest,
            pressed: list[Button] = pressed,
        ) -> None:
            lowest[0] = min(lowest[0], state.link.health)
            pressed.append(held)

        arrival, careful = take_carefully(
            emulator, exit_at(emulator, tiles, entrances, at), tiles, fight=fight, on_frame=watch
        )
        results.append((arrival, careful, start - lowest[0], pressed))
    return results


@pytest.mark.reference
def test_a_guards_probe_is_told_from_the_guard(fixtures: StateLibrary, emulator_at: At) -> None:
    emulator = emulator_at("castle_west")
    emulator.step(Button.NONE, 2)
    state = GameState.read(emulator)
    guard, probe = state.sprite(0), state.sprite(10)
    assert guard is not None and probe is not None
    assert (guard.name, guard.probe, guard.hostile) == ("blue guard", False, True)
    assert (probe.name, probe.probe, probe.hostile) == ("guard's probe", True, False)
    assert state.enemies == (guard,)


@pytest.mark.reference
def test_a_guards_pose_draws_it_facing_the_way_it_faces(
    fixtures: StateLibrary, emulator_at: At
) -> None:
    emulator = emulator_at("castle_west")
    poses = {Facing.DOWN: range(4), Facing.LEFT: range(4, 7), Facing.UP: range(7, 11)}
    poses[Facing.RIGHT] = range(11, 14)
    seen = set()
    for _ in range(240):
        emulator.step(Button.NONE)
        guard = GameState.read(emulator).sprite(0)
        assert guard is not None and guard.facing is not None
        assert guard.pose in poses[guard.facing], (guard.facing, guard.pose)
        seen.add(guard.pose)
    assert len(seen) >= 2  # it walks, so its drawing changes


def test_the_hall_is_crossed_past_three_soldiers_without_fighting(
    fixtures: StateLibrary, emulator_at: At, tables: OverworldTables, entrances: Entrances
) -> None:
    assert len(GameState.read(emulator_at("castle_hall")).enemies) == 3
    results = crossings(emulator_at, tables, entrances, "castle_hall", HALL_STAIRS, 6, fight=False)
    for arrival, careful, lost, pressed in results:
        assert arrival.arrived and arrival.place == "room 0051", arrival
        assert careful.fights == 0 and careful.swings == 0
        assert not any(Button.B in buttons for buttons in pressed)
        assert lost <= 4
    assert sum(lost for _, _, lost, _ in results) <= 8  # a heart in all, over six crossings


def test_the_courtyard_is_crossed_past_three_soldiers(
    fixtures: StateLibrary, emulator_at: At, tables: OverworldTables, entrances: Entrances
) -> None:
    results = crossings(emulator_at, tables, entrances, "castle_door", GARDEN_DOORWAY, 5)
    assert all(arrival.arrived for arrival, _, _, _ in results)
    assert sum(lost for _, _, lost, _ in results) <= 12


def test_a_guard_on_the_only_way_is_fought(
    fixtures: StateLibrary, emulator_at: At, tables: OverworldTables, entrances: Entrances
) -> None:
    results = crossings(emulator_at, tables, entrances, "castle_west", WEST_SOUTH_DOOR, 4)
    for arrival, careful, lost, _ in results:
        assert arrival.arrived and arrival.place == "overworld 1B", arrival
        assert careful.fights == 1 and 3 <= careful.swings <= 8
        assert [(choice, why) for _, choice, why in careful.log] == [
            (Choice.FIGHT, "the blue guard is standing in the only way")
        ]
        assert lost <= 4
    assert sum(lost for _, _, lost, _ in results) <= 4


def test_with_health_low_the_pots_are_lifted_for_hearts_first(
    fixtures: StateLibrary, emulator_at: At, tables: OverworldTables, entrances: Entrances
) -> None:
    results = crossings(emulator_at, tables, entrances, "castle_west", WEST_SOUTH_DOOR, 3, health=8)
    for arrival, careful, lost, _ in results:
        assert arrival.arrived, arrival
        assert (
            careful.log[0][1] is Choice.HEAL and careful.log[0][2] == "health is down to 1 hearts"
        )
        assert careful.gained == 16  # a heart under each of the room's two pots
        assert arrival.state.link.health >= 16 and lost == 0
        assert careful.log[1][1] is Choice.FIGHT  # and only then the guard


def test_a_heart_on_the_floor_is_picked_up(
    fixtures: StateLibrary, emulator_at: At, tables: OverworldTables
) -> None:
    emulator = emulator_at("castle_heart")
    emulator.poke(mm.HEALTH.address, bytes([8]))
    tiles = TileReader(tables)
    forager = Forager()
    state = GameState.read(emulator)
    assert state.link.health == 8
    for _ in range(600):
        buttons = forager.update(state, tiles.update(emulator, state), None)
        if forager.done or forager.gained:
            break
        state = step(emulator, buttons)
    assert forager.gained == 8 and state.link.health == 16
    assert forager.lifted == 0 and state.can_act


def dies_standing(emulator: BizHawkEmulator) -> int:
    """Stand still until Link is dead. Gives how many frames it took."""
    for frame in range(1200):
        state = GameState.read(emulator)
        if state.screen in (Screen.DYING, Screen.GAME_OVER):
            return frame
        emulator.step(Button.NONE)
    raise AssertionError("nothing killed Link in 1200 frames")


@pytest.mark.reference
def test_the_game_over_menu_puts_link_back_at_the_castle_door(
    fixtures: StateLibrary, emulator_at: At
) -> None:
    emulator = emulator_at("castle_throne")
    assert dies_standing(emulator) < 400
    again = Continue()
    state = GameState.read(emulator)
    while not again.done:
        state = step(emulator, again.update(state))
    assert again.problem is None and again.frames < 1000
    assert state.location.name == "room 0061" and state.can_act
    assert state.link.health == state.link.max_health == 24


def test_a_journey_carries_on_after_a_death(
    fixtures: StateLibrary, emulator_at: At, tables: OverworldTables, entrances: Entrances
) -> None:
    emulator = emulator_at("castle_throne")
    journey = Persistent(load_graph(), "castle_west", TileReader(tables), entrances, vanilla=True)
    for _ in range(4000):
        buttons = journey.update(emulator)
        if journey.done:
            break
        # Until he has died once, Link is held still: the guards do the rest.
        emulator.step(buttons if journey.deaths else Button.NONE)
    state = GameState.read(emulator)
    assert journey.done and journey.problem is None and journey.deaths == 1
    assert state.location.name == "room 0060" and state.can_act


def test_a_journey_gives_up_after_too_many_deaths(
    fixtures: StateLibrary, emulator_at: At, tables: OverworldTables, entrances: Entrances
) -> None:
    emulator = emulator_at("castle_throne")
    journey = Persistent(
        load_graph(), "castle_west", TileReader(tables), entrances, vanilla=True, lives=0
    )
    for _ in range(600):
        journey.update(emulator)
        if journey.done:
            break
        emulator.step(Button.NONE)
    assert journey.problem == "Link died 1 times on the way to castle_west"


def test_getting_clear_keeps_link_alive_where_standing_does_not(
    fixtures: StateLibrary, emulator_at: At, tables: OverworldTables
) -> None:
    assert dies_standing(emulator_at("castle_throne")) < 300
    alive = 0
    for run in range(4):
        emulator = emulator_at("castle_throne")
        emulator.step(Button.NONE, 1 + run * 7)
        tiles, wary = TileReader(tables), Wary()
        retreat = Retreat(wary)
        state = GameState.read(emulator)
        for _ in range(400):
            wary.look(state)
            state = step(emulator, retreat.update(state, tiles.update(emulator, state)))
            if state.screen is not Screen.PLAY:
                break
        alive += state.screen is Screen.PLAY and state.link.health > 0
    assert alive >= 3


@pytest.mark.parametrize(
    ("name", "events"),
    [
        ("sneak_through_hall", []),
        ("careful_through_west", ["choice"]),
        ("recover_on_the_way", ["choice", "recovered"]),
        ("continue_after_death", ["died", "continued"]),
    ],
)
def test_the_survival_scenarios(
    fixtures: StateLibrary,
    emulator: BizHawkEmulator,
    library: StateLibrary,
    name: str,
    events: list[str],
) -> None:
    report = run_scenario(emulator, library, SCENARIOS[name], repeat=3)
    assert report.successes == 3, [result.error for result in report.results]
    logged = [event for entry in report.results[0].log for event in entry.get("events", [])]
    kinds = {event["kind"] for event in logged}
    assert set(events) <= kinds, kinds
    if name == "sneak_through_hall":
        assert "choice" not in kinds  # nothing was fought and nothing needed
    if name == "recover_on_the_way":
        recovered = next(event for event in logged if event["kind"] == "recovered")
        assert recovered["gained"] >= 8 and recovered["pots"] >= 1
