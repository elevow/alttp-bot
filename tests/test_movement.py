"""Walking and turning, on a made-up game that moves as the real one was measured to."""

import math

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing, GameState
from alttp_bot.harness import Controller
from alttp_bot.movement import (
    FacingFailed,
    Mover,
    Outcome,
    Turner,
    clear_line,
    face,
    follow,
    move_to,
    pace,
    steer,
)
from alttp_bot.runlog import Trace
from alttp_bot.scenarios import (
    HOUSE_CHEST_PATH,
    HOUSE_LAP,
    SCENARIOS,
    Press,
    in_turn,
    link_within,
)
from alttp_bot.tiles import ROOM_TILES, TileGrid, room_grid
from dumps import CHEST_TEXT_VALUES, state
from walkgame import START, WalkGame

X, Y = START
U, D, L, R = Button.UP, Button.DOWN, Button.LEFT, Button.RIGHT


def test_pace_is_the_games_own_speed_for_each_way_of_walking() -> None:
    assert (pace(state().link), pace(state().link, diagonal=True)) == (1.5, 1.0)
    wading = state(wading=1).link
    carrying = state(link_speed=mm.SPEED_CARRYING).link
    assert pace(wading) == pace(carrying) == 1.25
    assert pace(wading, diagonal=True) == 0.8125
    both = state(link_speed=mm.SPEED_CARRYING, wading=2).link
    assert (pace(both), pace(both, diagonal=True)) == (1.0, 0.5)
    assert pace(state(stair_drag=1).link) == pace(state(link_speed=mm.SPEED_STAIRS).link) == 0.6875
    assert pace(state(link_speed=mm.SPEED_DASH).link) == 4.0
    swimming = state(link_state=mm.LINK_SWIMMING).link
    assert swimming.swimming and not state().link.swimming
    assert (pace(swimming), pace(swimming, diagonal=True)) == (1.0, 0.6875)


def test_the_state_carries_what_sets_links_speed() -> None:
    link = state(link_speed=0x0C, wading=1, stair_drag=3).link
    assert (link.speed_mode, link.wading, link.stair_drag) == (0x0C, True, True)
    link = state().link
    assert (link.speed_mode, link.wading, link.stair_drag) == (0, False, False)


def test_steer_picks_one_of_eight_directions() -> None:
    here = (100, 100)
    assert steer(here, (150, 100), here) == R
    assert steer(here, (100, 60), here) == U
    assert steer(here, (60, 140), here) == D | L
    assert steer(here, here, here) is Button.NONE
    # On a line of another slope, the move that stays nearest the line.
    assert steer(here, (200, 120), here) == R
    assert steer((103, 100), (200, 120), here) == D | R


def test_steer_leaves_a_last_pixel_to_a_diagonal_frame() -> None:
    # A straight frame can cover 2 pixels; a diagonal one covers exactly 1 on each axis.
    assert steer((100, 100), (101, 140), (100, 100)) in (D, D | R)
    assert steer((100, 139), (101, 140), (100, 100)) == D | R
    assert steer((100, 100), (101, 100), (100, 100)) == R


def test_steer_keeps_off_a_blocked_axis() -> None:
    here = (100, 100)
    assert steer(here, (150, 130), here, blocked=(True, False)) == D
    assert steer(here, (150, 130), here, blocked=(False, True)) == R
    assert steer(here, (150, 130), here, blocked=(True, True)) is Button.NONE
    assert steer(here, (150, 100), here, blocked=(True, False)) is Button.NONE


TARGETS = [
    (dx, dy)
    for dx in (-97, -40, -3, -2, -1, 0, 1, 2, 3, 17, 64)
    for dy in (-88, -31, -2, -1, 0, 1, 2, 5, 50)
    if (dx, dy) != (0, 0)
]


@pytest.mark.parametrize("tolerance", [0, 1, 2])
def test_move_to_lands_within_the_tolerance_whatever_the_direction(tolerance: int) -> None:
    for dx, dy in TARGETS:
        game = WalkGame()
        result = move_to(game, X + dx, Y + dy, tolerance)
        assert result.arrived, f"{dx},{dy}: {result}"
        assert max(abs(result.offset[0]), abs(result.offset[1])) <= tolerance, (dx, dy)
        assert (result.state.link.x, result.state.link.y) == (game.px, game.py)
        assert result.frames == game.frame + 1


def test_move_to_presses_nothing_when_already_there() -> None:
    game = WalkGame()
    result = move_to(game, X + 1, Y - 1)
    assert result.arrived and game.frame == 0
    assert "arrived after 1 frames at (2400,8600), going to (2401,8599)" in str(result)


def test_a_walk_takes_about_as_long_as_the_distance_allows() -> None:
    game = WalkGame()
    assert move_to(game, X + 150, Y).arrived
    assert game.frame <= 101  # 1.5 pixels a frame
    game = WalkGame()
    assert move_to(game, X + 80, Y + 80).arrived
    assert game.frame <= 81  # 1 pixel a frame on each axis


def off_line(point: tuple[int, int], a: tuple[int, int], b: tuple[int, int]) -> float:
    length = math.hypot(b[0] - a[0], b[1] - a[1])
    return abs((point[0] - a[0]) * (b[1] - a[1]) - (point[1] - a[1]) * (b[0] - a[0])) / length


@pytest.mark.parametrize("target", [(120, 30), (-45, 110), (130, -129), (-20, -90), (77, 5)])
def test_link_keeps_to_the_straight_line(target: tuple[int, int]) -> None:
    game = WalkGame()
    end = (X + target[0], Y + target[1])
    assert move_to(game, *end, 0).arrived
    assert max(off_line(point, START, end) for point in game.path) <= 2


def test_follow_passes_waypoints_without_stopping() -> None:
    game = WalkGame()
    waypoints = [(X + 60, Y + 10), (X + 60, Y + 70), (X - 30, Y + 90), (X - 30, Y)]
    result = follow(game, waypoints, 0)
    assert result.arrived and (game.px, game.py) == waypoints[-1]
    assert result.target == waypoints[-1]
    for point in waypoints[:-1]:
        assert min(max(abs(x - point[0]), abs(y - point[1])) for x, y in game.path) <= 3
    # No frame stood still until the last few pixels.
    idle = [index for index, held in enumerate(game.held) if held is Button.NONE]
    assert all(index >= len(game.held) - 8 for index in idle)
    # And no slower than walking each leg straight would be.
    assert game.frame <= (61 + 60 + 91 + 90) / 1.5 + 12


def test_a_waypoint_gone_past_counts_as_passed() -> None:
    game = WalkGame()
    mover = Mover([(X + 20, Y), (X + 20, Y + 40)], pass_radius=0)
    for _ in range(200):
        game.step(mover.update(GameState.read(game)))
        if mover.done:
            break
    assert mover.outcome is Outcome.ARRIVED


def test_on_frame_sees_every_frame() -> None:
    game = WalkGame()
    seen: list[tuple[int, Button]] = []
    follow(
        game,
        [(X + 30, Y)],
        on_frame=lambda game_state, held: seen.append((game_state.link.x, held)),
    )
    assert [held for _, held in seen] == game.held
    assert seen[0] == (X, R)


def test_a_wall_in_the_way_ends_the_walk_as_blocked() -> None:
    game = WalkGame(walls=[(X + 40, Y - 100, 8, 300)])
    result = move_to(game, X + 100, Y)
    assert result.outcome is Outcome.BLOCKED and not result.arrived
    assert game.px == X + 24  # up against the wall
    assert result.frames < 150
    assert result.offset == (-76, 0)


def test_link_slides_along_a_wall_that_crosses_his_line() -> None:
    # The wall ends above the target, so leaning on it gets Link past its end.
    game = WalkGame(walls=[(X + 50, Y - 100, 10, 130)])
    result = move_to(game, X + 70, Y + 60, 0)
    assert result.arrived, str(result)
    assert any(x == X + 34 and y > Y + 5 for x, y in game.path)  # he went down the wall's face


def test_a_text_box_interrupts_the_walk() -> None:
    game = WalkGame()
    mover = Mover([(X + 200, Y)])
    for _ in range(10):
        game.step(mover.update(GameState.read(game)))
    game.values = dict(CHEST_TEXT_VALUES)
    assert mover.update(GameState.read(game)) is Button.NONE
    assert mover.outcome is Outcome.INTERRUPTED and mover.reason == "a text box opened"


def test_leaving_the_room_interrupts_the_walk() -> None:
    game = WalkGame()
    mover = Mover([(X + 200, Y)])
    game.step(mover.update(GameState.read(game)))
    game.values = {mm.ROOM: 0x0055}
    assert mover.update(GameState.read(game)) is Button.NONE
    assert mover.outcome is Outcome.INTERRUPTED and mover.reason == "left room 0104 for room 0055"
    assert mover.update(GameState.read(game)) is Button.NONE


def test_the_walk_waits_while_link_is_out_of_the_players_hands() -> None:
    game = WalkGame()
    mover = Mover([(X + 60, Y)], patience=20)
    for _ in range(5):
        game.step(mover.update(GameState.read(game)))
    game.frozen = 50  # longer than the mover's patience with a wall
    while not mover.done:
        game.step(mover.update(GameState.read(game)))
    assert mover.outcome is Outcome.ARRIVED
    assert game.held.count(Button.NONE) >= 49


def test_the_walk_gives_up_after_its_timeout() -> None:
    game = WalkGame()
    result = follow(game, [(X + 300, Y)], timeout=30)
    assert result.outcome is Outcome.TIMED_OUT and result.frames == 30
    assert X + 40 <= game.px <= X + 46


def test_a_walk_needs_a_waypoint_and_a_tolerance_that_makes_sense() -> None:
    with pytest.raises(ValueError, match="at least one waypoint"):
        Mover([])
    with pytest.raises(ValueError, match="negative"):
        Mover([(1, 1)], tolerance=-1)


@pytest.mark.parametrize("facing", list(Facing))
def test_face_turns_link_and_puts_him_back_on_his_pixel(facing: Facing) -> None:
    game = WalkGame()
    game.facing = mm.FACING_DOWN if facing is not Facing.DOWN else mm.FACING_LEFT
    after = face(game, facing)
    assert after.link.facing is facing
    assert (game.px, game.py) == START
    assert game.frame == 5  # two back, two forward, one still
    assert game.held[-1] is Button.NONE


def test_face_does_nothing_when_link_already_faces_that_way() -> None:
    game = WalkGame()
    assert face(game, Facing.DOWN).link.facing is Facing.DOWN
    assert game.frame == 0


def test_face_without_exact_takes_one_step_forward() -> None:
    game = WalkGame()
    assert face(game, Facing.LEFT, exact=False).link.facing is Facing.LEFT
    assert (game.px, game.py, game.frame) == (X - 2, Y, 2)


def test_face_against_something_solid_does_not_move_link() -> None:
    chest = (X, Y - 8, 16, 16)  # touching the top of Link's body
    game = WalkGame(walls=[chest])
    assert face(game, Facing.UP, exact=False).link.facing is Facing.UP
    assert (game.px, game.py) == START
    game = WalkGame(walls=[chest, (X, Y + 24, 16, 16)])  # and boxed in from below too
    assert face(game, Facing.UP).link.facing is Facing.UP
    assert (game.px, game.py) == START


def test_face_with_a_wall_behind_ends_a_step_forward() -> None:
    game = WalkGame(walls=[(X, Y - 8, 16, 16)])
    assert face(game, Facing.DOWN if game.facing != mm.FACING_DOWN else Facing.LEFT)
    game = WalkGame(walls=[(X + 16, Y, 8, 32)])  # a wall on his right
    assert face(game, Facing.LEFT).link.facing is Facing.LEFT
    assert (game.px, game.py) == (X - 2, Y)


def test_face_fails_when_link_cannot_act() -> None:
    game = WalkGame()
    game.frozen = 100
    with pytest.raises(FacingFailed, match="facing DOWN, not UP") as caught:
        face(game, Facing.UP)
    assert caught.value.state.link.facing is Facing.DOWN
    assert game.frame == 0


def house_grid(walls: dict[tuple[int, int], int]) -> TileGrid:
    data = bytearray(ROOM_TILES * ROOM_TILES)
    for (column, row), tile in walls.items():
        data[row * ROOM_TILES + column] = tile
    return room_grid(0x0104, bytes(data), bytes(ROOM_TILES * ROOM_TILES))


def test_clear_line_sweeps_links_body_along_the_line() -> None:
    grid = house_grid({(20, 20): 0x01, (30, 10): 0x20})
    wall_x, wall_y = grid.x + 160, grid.y + 160
    left, right = (wall_x - 60, wall_y - 8), (wall_x + 60, wall_y - 8)
    assert not clear_line(grid, left, right)  # the body crosses the wall tile
    assert clear_line(grid, (left[0], left[1] - 40), (right[0], right[1] - 40))
    # Passing with the body just touching the tile needs the margin given up.
    above = wall_y - 24
    assert not clear_line(grid, (left[0], above), (right[0], above))
    assert clear_line(grid, (left[0], above), (right[0], above), margin=0)
    # A pit is not a wall, but it is not safe either.
    pit_x, pit_y = grid.x + 240, grid.y + 80
    assert not clear_line(grid, (pit_x - 40, pit_y - 8), (pit_x + 40, pit_y - 8))
    assert clear_line(grid, left, left)


def run(game: WalkGame, controller: Controller, frames: int) -> None:
    for _ in range(frames):
        game.step(controller(game))


def test_in_turn_does_each_step_and_reports_it() -> None:
    game = WalkGame()
    trace = Trace()
    controller = in_turn(
        trace,
        [Mover([(X + 30, Y)]), Turner(Facing.UP), Press(Button.A, 2, "open the chest")],
    )
    decisions = []
    for _ in range(40):
        game.step(controller(game))
        decisions.append(trace.decision)
    assert f"walking to ({X + 30},{Y})" in decisions
    assert "turning to face up" in decisions
    assert decisions.count("open the chest") == 2 and game.held.count(Button.A) == 2
    assert decisions[-1] == "finished; waiting"
    assert game.facing == mm.FACING_UP and abs(game.px - (X + 30)) <= 1
    assert link_within(X + 30, Y, 1)(game) and not link_within(X, Y, 2)(game)


def test_in_turn_raises_when_a_walk_does_not_arrive() -> None:
    game = WalkGame(walls=[(X + 40, Y - 100, 8, 300)])
    controller = in_turn(Trace(), [Mover([(X + 100, Y)])])
    with pytest.raises(RuntimeError, match="the walk ended early: no nearer"):
        run(game, controller, 300)


def test_the_house_scenarios_are_registered_with_sensible_paths() -> None:
    assert {"walk_house", "walk_to_house_chest"} <= set(SCENARIOS)
    assert len(HOUSE_LAP) == 7 and HOUSE_CHEST_PATH[-1] == (2496, 8632)
    # The lap must not cross its own end before the end, or it would pass at once.
    end = HOUSE_LAP[-1]
    for a, b in zip(((2431, 8540), *HOUSE_LAP[:-2]), HOUSE_LAP[:-1], strict=True):
        steps = max(abs(b[0] - a[0]), abs(b[1] - a[1]))
        for index in range(steps + 1):
            x = a[0] + (b[0] - a[0]) * index // steps
            y = a[1] + (b[1] - a[1]) * index // steps
            assert max(abs(x - end[0]), abs(y - end[1])) > 8
