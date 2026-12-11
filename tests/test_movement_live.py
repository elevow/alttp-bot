"""Walking and turning in the real game. Run with `pytest --emulator`."""

import itertools
import random
from collections.abc import Callable

import pytest

from alttp_bot.config import load_config
from alttp_bot.control import step, wait_for_control
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import Facing, GameState
from alttp_bot.harness import run_scenario
from alttp_bot.movement import Outcome, Point, clear_line, face, follow, move_to, pace
from alttp_bot.scenarios import HOUSE_CHEST_PATH, HOUSE_LAP, SCENARIOS
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import OverworldTables, TileGrid, read_grid

pytestmark = pytest.mark.needs_emulator

HOUSE_START = (2431, 8540)
# Open places of different kinds, and buttons that first take Link out of a doorway.
PLACES: dict[str, tuple[Button, int]] = {
    "links_house": (Button.NONE, 1),  # a room with furniture
    "secret_passage": (Button.NONE, 1),  # shallow water
    "castle_west": (Button.LEFT, 30),  # a walkway in a room with two layers
    "castle_rampart": (Button.NONE, 1),  # outdoors
}


@pytest.fixture(scope="module")
def tables() -> OverworldTables:
    return OverworldTables.load(load_config().rom_path)


def roomy(grid: TileGrid, point: Point, layer: int) -> bool:
    return grid.box_is_safe((point[0] - 1, point[1] + 7, 18, 18), layer)


def random_walks(
    emulator: BizHawkEmulator, grid: TileGrid, count: int, tolerance: int, seed: int
) -> list[tuple[Point, Point, str]]:
    """Walk to `count` random points in a row, each in a clear straight line from the last.

    Gives the walks that did not end within the tolerance of their point.
    """
    rng = random.Random(seed)
    state = GameState.read(emulator)
    layer = state.link.layer
    failures = []
    done = 0
    while done < count:
        start = (state.link.x, state.link.y)
        margin = 1 if roomy(grid, start, layer) else 0
        for _ in range(5000):
            point = (start[0] + rng.randint(-150, 150), start[1] + rng.randint(-130, 130))
            if (
                point != start
                and roomy(grid, point, layer)
                and clear_line(grid, start, point, layer, margin)
            ):
                break
        else:
            pytest.fail(f"no clear point found from {start}")
        result = move_to(emulator, *point, tolerance)
        if result.outcome is Outcome.INTERRUPTED:  # a text box: not the walk's doing
            state = wait_for_control(emulator)
            continue
        done += 1
        state = result.state
        if not result.arrived or max(abs(result.offset[0]), abs(result.offset[1])) > tolerance:
            failures.append((start, point, str(result)))
    return failures


@pytest.mark.parametrize("name", list(PLACES))
def test_link_reaches_25_random_points_in_each_place(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
    name: str,
) -> None:
    emulator = emulator_at(name)
    state = step(emulator, *PLACES[name])
    grid = read_grid(emulator, state, tables)
    assert random_walks(emulator, grid, 25, tolerance=1, seed=13) == []


@pytest.mark.parametrize("name", list(PLACES))
def test_link_lands_on_the_exact_pixel_when_asked(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
    name: str,
) -> None:
    emulator = emulator_at(name)
    state = step(emulator, *PLACES[name])
    grid = read_grid(emulator, state, tables)
    assert random_walks(emulator, grid, 10, tolerance=0, seed=7) == []


def test_follow_walks_the_house_lap_without_stopping(emulator: BizHawkEmulator) -> None:
    grid = read_grid(emulator, GameState.read(emulator))
    points = (HOUSE_START, *HOUSE_LAP)
    assert all(clear_line(grid, a, b) for a, b in itertools.pairwise(points))
    trail: list[tuple[int, int, Button]] = []
    result = follow(
        emulator,
        HOUSE_LAP,
        0,
        on_frame=lambda game, held: trail.append((game.link.x, game.link.y, held)),
    )
    assert result.arrived and result.offset == (0, 0)
    for x, y in HOUSE_LAP[:-1]:
        assert min(max(abs(px - x), abs(py - y)) for px, py, _ in trail) <= 3
    idle = [index for index, (_, _, held) in enumerate(trail) if held is Button.NONE]
    assert all(index >= len(trail) - 8 for index in idle)
    # The lap is about 420 pixels: no slower than a fifth over walking it at full speed.
    length = sum(
        max(abs(bx - ax), abs(by - ay)) for (ax, ay), (bx, by) in itertools.pairwise(points)
    )
    assert result.frames <= length / 1.5 * 1.2


def test_a_wall_ends_the_walk_as_blocked(emulator: BizHawkEmulator) -> None:
    result = move_to(emulator, HOUSE_START[0], HOUSE_START[1] - 200)
    assert result.outcome is Outcome.BLOCKED
    assert result.state.link.y == 8528  # against the north wall
    assert result.frames < 120


@pytest.mark.reference
def test_the_game_slides_link_into_a_gap_one_body_wide(emulator: BizHawkEmulator) -> None:
    # East of the start the way is 16 pixels wide, 4 pixels higher than Link stands.
    grid = read_grid(emulator, GameState.read(emulator))
    assert not clear_line(grid, HOUSE_START, (2475, 8536), margin=0)
    result = move_to(emulator, 2475, 8536)
    assert result.arrived, str(result)


@pytest.mark.reference
@pytest.mark.parametrize("facing", list(Facing))
def test_face_turns_link_on_the_spot(emulator: BizHawkEmulator, facing: Facing) -> None:
    before = GameState.read(emulator)
    after = face(emulator, facing)
    assert after.link.facing is facing
    assert (after.link.x, after.link.y) == (before.link.x, before.link.y)
    assert after.frame_counter - before.frame_counter in (0, 5)
    assert after.can_act


def test_face_against_the_chest_then_open_it(emulator: BizHawkEmulator) -> None:
    assert follow(emulator, HOUSE_CHEST_PATH[:2]).arrived
    assert face(emulator, Facing.LEFT).link.facing is Facing.LEFT
    result = move_to(emulator, *HOUSE_CHEST_PATH[2], 0)
    assert result.arrived
    after = face(emulator, Facing.UP)
    assert (after.link.x, after.link.y) == HOUSE_CHEST_PATH[2]  # the chest stops the step
    step(emulator, Button.A, 2)
    assert SCENARIOS["walk_to_house_chest"].success(emulator)


def measured(emulator: BizHawkEmulator, buttons: Button, frames: int) -> tuple[float, GameState]:
    """Pixels a frame on the faster axis over a stretch of holding buttons."""
    before = step(emulator, buttons, 4)
    after = step(emulator, buttons, frames)
    moved = max(abs(after.link.x - before.link.x), abs(after.link.y - before.link.y))
    return moved / frames, after


@pytest.mark.reference
def test_pace_matches_plain_walking(emulator: BizHawkEmulator) -> None:
    speed, after = measured(emulator, Button.DOWN, 40)
    assert speed == pytest.approx(pace(after.link), abs=0.03) and pace(after.link) == 1.5
    speed, after = measured(emulator, Button.UP | Button.LEFT, 8)
    assert speed == pace(after.link, diagonal=True) == 1.0


@pytest.mark.reference
def test_pace_matches_wading(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator]
) -> None:
    emulator = emulator_at("secret_passage")
    speed, after = measured(emulator, Button.LEFT, 16)
    assert after.link.wading
    assert speed == pytest.approx(pace(after.link), abs=0.07) and pace(after.link) == 1.25


@pytest.mark.reference
def test_pace_matches_carrying_a_pot(emulator: BizHawkEmulator) -> None:
    # To just below the southmost pot, then up against it.
    assert follow(emulator, [(2431, 8590), (2344, 8590), (2344, 8576)], 0).arrived
    face(emulator, Facing.UP)
    step(emulator, Button.A, 2)
    state = step(emulator, Button.NONE, 40)
    assert state.link.speed_mode == 0x0C and state.can_act
    speed, after = measured(emulator, Button.RIGHT, 32)
    assert speed == pytest.approx(pace(after.link), abs=0.04) and pace(after.link) == 1.25
    result = move_to(emulator, after.link.x - 20, after.link.y + 17, 0)
    assert result.arrived and result.offset == (0, 0)


@pytest.mark.reference
def test_pace_matches_stairs_inside_a_room(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator]
) -> None:
    emulator = emulator_at("castle_heart")
    # Round the torches to the foot of the stairs that lead up to the chest.
    foot = follow(emulator, [(2896, 2893), (2896, 2952), (2944, 2952)], 0)
    assert foot.arrived, str(foot)
    step(emulator, Button.UP, 8)  # onto the stairs
    speed, after = measured(emulator, Button.UP, 15)
    assert after.link.stair_drag
    assert speed == pytest.approx(pace(after.link), abs=0.08) and pace(after.link) == 0.6875
    # And the mover copes with the slow stretch both ways.
    assert move_to(emulator, 2944, 2952, 0).arrived
    assert move_to(emulator, 2946, 2921, 0).arrived


@pytest.mark.parametrize("name", ["walk_house", "walk_to_house_chest"])
def test_the_walking_scenarios_succeed_from_varied_starts(
    emulator: BizHawkEmulator, library: StateLibrary, name: str
) -> None:
    report = run_scenario(emulator, library, SCENARIOS[name], repeat=5)
    assert report.success_rate == 1.0, report.summary()
