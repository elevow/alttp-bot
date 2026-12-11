"""Going from one room or area to the next in the real game. Run with `pytest --emulator`."""

from collections.abc import Callable

import pytest

from alttp_bot.config import load_config
from alttp_bot.control import step
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import Facing, GameState
from alttp_bot.harness import run_scenario
from alttp_bot.movement import face
from alttp_bot.pathfinding import go_to
from alttp_bot.scenarios import SCENARIOS, Through
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Arrival, Entrances, Exit, ExitKind, survey, take, way_back

pytestmark = pytest.mark.needs_emulator

DOOR, STAIRS, HOLE, EDGE, ENTRANCE = (
    ExitKind.DOOR,
    ExitKind.STAIRS,
    ExitKind.HOLE,
    ExitKind.EDGE,
    ExitKind.ENTRANCE,
)
CASTLE, HOME = "overworld 1B", "overworld 2C"

# A savestate, the exit to take from it, and where that comes out.
CROSSINGS: list[tuple[str, Through]] = [
    ("links_house", Through(DOOR, HOME)),
    ("house_door", Through(ENTRANCE, "room 0104")),
    ("house_door", Through(EDGE, CASTLE, button=Button.UP)),
    ("house_door", Through(EDGE, "overworld 2B", button=Button.LEFT)),
    ("castle_gate", Through(EDGE, HOME, button=Button.DOWN)),  # out of a large area
    ("castle_door", Through(ENTRANCE, "room 0061")),
    ("castle_rampart", Through(ENTRANCE, "room 0060")),
    ("castle_hall", Through(DOOR, CASTLE, slot=2)),
    ("castle_hall", Through(DOOR, "room 0060", slot=0)),  # through a doorway that changes layer
    ("castle_hall", Through(DOOR, "room 0060", slot=3)),  # up a staircase first
    ("castle_hall", Through(STAIRS, "room 0051")),
    ("castle_throne", Through(STAIRS, "room 0061")),
    ("castle_west", Through(DOOR, "room 0061", slot=2)),
    ("castle_west", Through(DOOR, CASTLE, slot=3)),
    ("castle_west", Through(DOOR, "room 0050", slot=0)),  # on the room's other layer
    ("castle_uncle", Through(DOOR, CASTLE, slot=1)),
]


@pytest.fixture(scope="module")
def tables() -> OverworldTables:
    return OverworldTables.load(load_config().rom_path)


@pytest.fixture(scope="module")
def entrances() -> Entrances:
    return Entrances.load(load_config().rom_path)


def exits_here(
    emulator: BizHawkEmulator, tiles: TileReader, entrances: Entrances
) -> tuple[Exit, ...]:
    state = GameState.read(emulator)
    grid = tiles.update(emulator, state)
    assert grid is not None
    return survey(emulator, state, grid, entrances)


def go_through(
    emulator: BizHawkEmulator, tiles: TileReader, entrances: Entrances, leg: Through
) -> Arrival:
    exit_ = leg.choose(exits_here(emulator, tiles, entrances))
    assert exit_ is not None, f"no {leg.kind.value} found"
    return take(emulator, exit_, tiles)


@pytest.mark.parametrize(
    ("name", "leg"), CROSSINGS, ids=[f"{name}-{leg.arrives}" for name, leg in CROSSINGS]
)
def test_link_goes_through_and_is_where_he_should_be(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
    entrances: Entrances,
    name: str,
    leg: Through,
) -> None:
    emulator = emulator_at(name)
    before = GameState.read(emulator)
    tiles = TileReader(tables)
    arrival = go_through(emulator, tiles, entrances, leg)
    assert arrival.arrived, str(arrival)
    assert (arrival.left, arrival.place) == (before.location.name, leg.arrives)
    assert arrival.as_expected
    # The game is ready on the other side: Link can act, and the new place's tiles
    # are read and hold the ground he is standing on.
    after = GameState.read(emulator)
    assert after.can_act and after.location.name == leg.arrives
    grid = tiles.update(emulator, after)
    assert grid is not None
    assert grid.x <= after.link.x < grid.x + grid.width * 8
    assert grid.y <= after.link.y + 8 < grid.y + grid.height * 8
    assert exits_here(emulator, tiles, entrances), "no way out of the new place was found"


@pytest.mark.reference
def test_a_door_between_rooms_says_where_it_leads_and_a_door_outdoors_does_not(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], entrances: Entrances
) -> None:
    emulator = emulator_at("castle_hall")
    exits = exits_here(emulator, TileReader(), entrances)
    doors = {exit_.slot: exit_.leads_to for exit_ in exits if exit_.kind is DOOR}
    assert doors == {0: "room 0060", 1: "room 0062", 2: None, 3: "room 0060"}
    assert [exit_.leads_to for exit_ in exits if exit_.kind is STAIRS] == [None]


def test_out_and_back_in_by_the_same_doorway(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
    entrances: Entrances,
) -> None:
    emulator = emulator_at("links_house")
    tiles = TileReader(tables)
    out = go_through(emulator, tiles, entrances, Through(DOOR, HOME))
    assert out.arrived
    back = way_back(out, exits_here(emulator, tiles, entrances))
    assert back is not None and back.kind is ENTRANCE
    home = take(emulator, back, tiles)
    assert home.arrived and home.place == "room 0104"
    again = way_back(home, exits_here(emulator, tiles, entrances))
    assert again is not None and again.kind is DOOR


@pytest.mark.reference
def test_an_edge_a_guard_will_not_let_link_past_is_reported(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
    entrances: Entrances,
) -> None:
    # In the rain at the start of the game a guard stands on the way east and
    # talks to Link every time he comes near.
    emulator = emulator_at("house_door")
    arrival = go_through(
        emulator, TileReader(tables), entrances, Through(EDGE, "", button=Button.RIGHT)
    )
    assert not arrival.arrived and arrival.place == HOME
    assert arrival.problem is not None and "text box kept coming back" in arrival.problem


def test_a_hole_is_found_once_its_bush_is_lifted_and_link_drops_through(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
    entrances: Entrances,
) -> None:
    emulator = emulator_at("secret_bush")
    tiles = TileReader(tables)
    assert HOLE not in [exit_.kind for exit_ in exits_here(emulator, tiles, entrances)]
    assert go_to(emulator, 2432, 1704, tiles).arrived  # below the bush
    face(emulator, Facing.UP)
    for buttons, frames in ((Button.A, 2), (Button.NONE, 40), (Button.A, 2), (Button.NONE, 40)):
        step(emulator, buttons, frames)
    tiles = TileReader(tables)  # a reader not stepped every frame keeps its last grid a while
    (hole,) = [exit_ for exit_ in exits_here(emulator, tiles, entrances) if exit_.kind is HOLE]
    assert hole.at == (2432, 1696)
    arrival = take(emulator, hole, tiles)
    assert arrival.arrived and arrival.place == "room 0055"
    assert way_back(arrival, exits_here(emulator, tiles, entrances)) is None


@pytest.mark.journey
def test_the_tour_from_the_house_to_the_castle(
    fixtures: StateLibrary, emulator: BizHawkEmulator, library: StateLibrary
) -> None:
    report = run_scenario(emulator, library, SCENARIOS["tour"], repeat=1)
    assert report.success_rate == 1.0, report.summary()
