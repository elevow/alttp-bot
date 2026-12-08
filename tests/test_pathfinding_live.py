"""Path-finding in the real game's rooms. Run with `pytest --emulator`."""

import itertools
import time
from collections.abc import Callable

import pytest

from alttp_bot.config import load_config
from alttp_bot.control import step
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import Facing, GameState
from alttp_bot.harness import run_scenario
from alttp_bot.movement import Outcome, face
from alttp_bot.pathfinding import LegKind, NavGrid, Reach, go_to
from alttp_bot.rooms import RoomObjects, read_room
from alttp_bot.scenarios import SCENARIOS
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import OverworldTables, TileGrid, TileReader, read_grid

pytestmark = pytest.mark.needs_emulator

# Each indoor fixture, and the doors that can be walked to from where Link stands.
ROOMS: dict[str, tuple[int, ...]] = {
    "links_house": (0,),
    "castle_uncle": (0, 1),
    "castle_heart": (0, 1),  # door 1 is down a staircase
    "castle_hall": (0, 1, 2, 3),  # door 3 is on a landing up a staircase
    "castle_west": (0, 1, 2, 3),  # doors 0 and 1 are on the room's other layer
    "castle_throne": (0,),
}
OUTDOORS = ("house_door", "castle_gate", "castle_courtyard", "castle_rampart")


@pytest.fixture(scope="module")
def tables() -> OverworldTables:
    return OverworldTables.load(load_config().rom_path)


def survey(
    emulator: BizHawkEmulator, tables: OverworldTables | None = None
) -> tuple[GameState, TileGrid, NavGrid, Reach]:
    state = GameState.read(emulator)
    grid = read_grid(emulator, state, tables)
    nav = NavGrid(grid)
    return state, grid, nav, nav.reach((state.link.x, state.link.y, state.link.layer))


def room_of(emulator: BizHawkEmulator, state: GameState, grid: TileGrid) -> RoomObjects:
    return read_room(emulator, state, grid)


@pytest.mark.parametrize("name", list(ROOMS))
def test_every_door_is_found_and_joined_to_every_other(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], name: str
) -> None:
    emulator = emulator_at(name)
    state, grid, nav, reach = survey(emulator)
    things = reach.things(room_of(emulator, state, grid))
    assert tuple(door.slot for door, _ in things.doors) == ROOMS[name]
    for (_, a), (_, b) in itertools.permutations(things.doors, 2):
        route = nav.plan((*a.point, a.layer), b.point, b.layer)
        assert route is not None, f"no way from {a.point} to {b.point}"
        assert route.waypoints[-1] == b.point and route.layer == b.layer


@pytest.mark.parametrize(
    ("name", "slot"), [(name, slot) for name, slots in ROOMS.items() for slot in slots]
)
def test_link_walks_to_each_door(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    name: str,
    slot: int,
) -> None:
    emulator = emulator_at(name)
    state, grid, _, reach = survey(emulator)
    spot = dict(
        (door.slot, spot) for door, spot in reach.things(room_of(emulator, state, grid)).doors
    )[slot]
    result = go_to(emulator, *spot.point, TileReader(), spot.layer)
    if name == "castle_throne":
        # The mantle stands in front of this door. The tiles do not know it, so a
        # way is planned; Link walks into it, waits for it to move, and reports it.
        assert result.outcome is Outcome.BLOCKED and result.frames < 900
        return
    assert result.arrived, str(result)
    assert max(abs(result.offset[0]), abs(result.offset[1])) <= 1
    assert min(result.state.link.layer, 1) == spot.layer
    assert result.state.location.name == state.location.name
    # The plan's guess at the time is about right, unless guards got in the way.
    if not state.sprites:
        assert result.frames <= spot.frames * 1.2 + 10


def test_chests_and_pots_are_found_with_a_place_to_stand(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator]
) -> None:
    emulator = emulator_at("castle_heart")
    state, grid, _, reach = survey(emulator)
    things = reach.things(room_of(emulator, state, grid))
    ((chest, spot),) = things.chests
    assert (spot.point, spot.facing) == ((chest.position.x, chest.position.y + 8), Facing.UP)
    assert len(things.objects) == 2
    result = go_to(emulator, *spot.point, TileReader(), spot.layer)
    assert result.arrived
    face(emulator, Facing.UP)
    step(emulator, Button.A, 2)
    step(emulator, Button.NONE, 30)
    after = GameState.read(emulator)
    assert room_of(emulator, after, read_grid(emulator, after)).chests[0].opened


def test_stairs_take_link_to_the_other_layer_and_back(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator]
) -> None:
    emulator = emulator_at("castle_west")
    state, _, nav, _ = survey(emulator)
    start = (state.link.x, state.link.y, state.link.layer)
    down = nav.plan(start, (376, 3144), 1)
    assert down is not None
    assert [leg.kind for leg in down.legs] == [LegKind.WALK, LegKind.STAIRS, LegKind.WALK]
    foot = down.legs[1].points[0]
    seen: list[tuple[int, int, int, bool]] = []
    result = go_to(
        emulator,
        376,
        3144,
        TileReader(),
        1,
        on_frame=lambda game, held, navigator: seen.append(
            (game.link.x, game.link.y, game.link.layer, game.can_act)
        ),
    )
    assert result.arrived and result.state.link.layer == 1
    # Where the game let go of Link at the far end is where the plan said, to the pixel or two.
    landed = next(
        (x, y)
        for (_, _, _, could), (x, y, layer, can) in itertools.pairwise(seen)
        if layer == 1 and can and not could
    )
    assert max(abs(landed[0] - foot[0]), abs(landed[1] - foot[1])) <= 3
    back = go_to(emulator, 456, 3192, TileReader(), 0)
    assert back.arrived and back.state.link.layer == 0
    assert back.state.location.name == "room 0060"


def test_a_ledge_is_hopped_and_link_lands_where_planned(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
) -> None:
    emulator = emulator_at("house_door")
    state, _, nav, _ = survey(emulator, tables)
    start = (state.link.x, state.link.y, 0)
    # Straight down from the door of Link's house, below the ledge.
    route = nav.plan(start, (2232, 2936))
    assert route is not None and [leg.kind for leg in route.legs] == [LegKind.WALK, LegKind.HOP]
    result = go_to(emulator, 2232, 2936, TileReader(tables))
    assert result.arrived and result.offset == (0, 0)
    assert result.frames <= route.frames * 1.2
    # There is no way back up it: the route home goes round.
    _, _, below, _ = survey(emulator, tables)
    home = below.plan((2232, 2936, 0), (start[0], start[1]))
    assert home is None or (
        home.frames > route.frames and LegKind.HOP not in [leg.kind for leg in home.legs[:1]]
    )


def test_a_long_way_across_the_overworld(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
) -> None:
    emulator = emulator_at("castle_rampart")
    _state, _, _, reach = survey(emulator, tables)
    # The farthest place within 400 frames. Farther off are the guards at the
    # castle gate, who stop Link to talk.
    times = {point: reach.frames_to(*point) or 0 for point in reach.points()}
    far = max((point for point, frames in times.items() if frames <= 400), key=times.__getitem__)
    frames = times[far]
    assert frames > 300
    result = go_to(emulator, *far, TileReader(tables), avoid_sprites=False)
    assert result.arrived, str(result)
    assert result.frames <= frames * 1.2 + 10


def test_a_place_walled_off_is_reported_unreachable(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
) -> None:
    # The castle's garden is shut in by bushes until one is cut.
    outside = GameState.read(emulator_at("castle_door")).link
    front_door = (outside.x, outside.y)  # on the castle's steps, outside the garden
    emulator = emulator_at("castle_courtyard")
    state, _, nav, reach = survey(emulator, tables)
    assert nav.standable(*front_door)
    assert not reach.can_reach(*front_door)
    assert nav.plan((state.link.x, state.link.y, 0), front_door) is None
    result = go_to(emulator, *front_door, TileReader(tables))
    assert result.outcome is Outcome.UNREACHABLE and result.frames <= 1
    assert (result.state.link.x, result.state.link.y) == (state.link.x, state.link.y)
    assert len(reach) < 100


def test_a_lifted_pot_opens_the_ground_it_stood_on(emulator: BizHawkEmulator) -> None:
    state, grid, nav, reach = survey(emulator)
    pot, spot = reach.things(room_of(emulator, state, grid)).objects[0]
    where = (pot.position.x, pot.position.y - 8)  # Link standing where the pot is
    assert not nav.standable(*where)
    blocked = go_to(emulator, *where, TileReader())
    assert blocked.outcome is Outcome.UNREACHABLE
    assert go_to(emulator, *spot.point, TileReader()).arrived
    face(emulator, spot.facing)
    step(emulator, Button.A, 2)
    step(emulator, Button.NONE, 40)
    step(emulator, Button.A, 2)  # throw it
    step(emulator, Button.NONE, 40)
    result = go_to(emulator, *where, TileReader())
    assert result.arrived, str(result)


@pytest.mark.parametrize("name", [*ROOMS, *OUTDOORS])
def test_planning_is_fast(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
    name: str,
) -> None:
    emulator = emulator_at(name)
    state = GameState.read(emulator)
    grid = read_grid(emulator, state, tables)
    link = state.link
    started = time.perf_counter()
    nav = NavGrid(grid)
    reach = nav.reach((link.x, link.y, link.layer))
    far = max(
        reach.points(min(link.layer, 1)),
        key=lambda point: reach.frames_to(point[0], point[1], link.layer) or 0,
    )
    assert nav.plan((link.x, link.y, link.layer), far, link.layer) is not None
    assert time.perf_counter() - started < 0.25  # build, flood and plan the longest way


@pytest.mark.parametrize("name", ["find_house_chest", "cross_castle_west", "climb_to_hall_landing"])
def test_the_path_finding_scenarios_succeed_from_varied_starts(
    fixtures: StateLibrary, emulator: BizHawkEmulator, library: StateLibrary, name: str
) -> None:
    report = run_scenario(emulator, library, SCENARIOS[name], repeat=3)
    assert report.success_rate == 1.0, report.summary()
