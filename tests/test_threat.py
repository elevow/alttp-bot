"""Threats: what is dangerous, the danger field, and stepping out of the way."""

import itertools
from dataclasses import replace

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.catalogue import Category
from alttp_bot.emulator import Button
from alttp_bot.gamestate import GameState
from alttp_bot.pathfinding import NavGrid, Navigator, sprite_boxes
from alttp_bot.threat import (  # the crossing's own helpers
    _WALL_CHECK,
    FAR,
    NEAR,
    Shelter,
    Threat,
    Wary,
    _path_safe,
    _walked,
    body,
    bounce_path,
    clearance,
    danger,
    dodge,
    gap,
    nearest,
    threats,
)
from alttp_bot.tracking import SpriteTracker
from dumps import GUARD_VALUES, KNIFE_GUARD, memory, sprite
from fightgame import ARROW, SHAPE, Enemy, FightGame
from test_combat import ARENA, MIDDLE
from test_pathfinding import X0, Y0, FixedTiles, at, place, room, walls_of

BLUE_GUARD = 0x41
X, Y = MIDDLE


def test_an_anti_fairy_is_foreseen_bouncing_off_the_walls() -> None:
    """Issue 29: anti-fairies hit Link in the Eastern Palace as he waited for them
    to go by on a straight line that the wall turned them off."""
    grid = room(ARENA)
    wall = X0 + 8 * 39  # the right-hand wall of the arena
    fairy = Threat(0, "antifairy", (wall - 24, Y0 + 80, 16, 16), 1.0, 1.0)
    path = bounce_path(fairy, grid, 0, 40)
    xs = [box[0] for box in path]
    left, _, across, _ = _WALL_CHECK
    assert max(xs) + left + across <= wall  # what the game tries against the tiles never goes in
    turn = xs.index(max(xs))
    assert 0 < turn < 40 and xs[-1] < max(xs)  # it comes back off it
    assert all(b[1] > a[1] for a, b in itertools.pairwise(path))  # still going down
    assert replace(fairy, path=path).at(turn) == path[turn]
    assert fairy.at(turn + 4)[0] > max(xs)  # on a straight line it would be in the wall


def test_an_anti_fairy_goes_the_way_the_game_has_it_going() -> None:
    """What is measured lags a bounce; the game's own speed does not. One out of
    the picture keeps its speed and stays put, and is taken as still."""
    grid = room(ARENA)
    wary = Wary()
    antifairy = 0x15
    # Measured going down and right, it has just turned up off something.
    for step in range(3):
        wary.look(game(sprite(0, antifairy, X + 40 + step, Y + step, speed=(16, -16))), grid)
    (fairy,) = wary.threats
    assert (fairy.dx, fairy.dy) == (1.0, -1.0) and fairy.path
    assert fairy.path[4][1] < fairy.path[0][1]  # going up
    frozen = Wary()
    for _ in range(3):
        frozen.look(game(sprite(0, antifairy, X + 40, Y, speed=(16, 16))), grid)
    (still,) = frozen.threats
    assert still.speed == 0 and not still.path


def game(*sprites: dict[mm.Entry, int], **more: int) -> GameState:
    values = {**GUARD_VALUES, mm.LINK_X: X, mm.LINK_Y: Y}
    for slot in range(3):
        values.update(sprite(slot, 0, 0, 0, state=0))
    for each in sprites:
        values.update(each)
    values.update({mm.ENTRIES[name]: value for name, value in more.items()})
    return GameState.parse(memory(values))


def guard(slot: int, dx: int, dy: int, kind: int = KNIFE_GUARD) -> dict[mm.Entry, int]:
    return sprite(slot, kind, X + dx, Y + dy, health=4, shape=SHAPE)


def still(dx: int, dy: int, slot: int = 0) -> Threat:
    box = game(guard(slot, dx, dy)).enemies[0].box
    return Threat(slot, "guard", box, 0.0, 0.0)


# --- what is a threat ---


def test_a_guards_probe_is_not_an_enemy() -> None:
    probe = {**guard(1, 40, 0, BLUE_GUARD), mm.SPRITE_PROBE.at(1): 1}
    state = game(guard(0, 80, 0, BLUE_GUARD), probe)
    real, sent = state.sprites
    assert not real.probe and real.hostile and real.name == "blue guard"
    assert sent.probe and not sent.hostile and sent.category is Category.NEUTRAL
    assert sent.name == "guard's probe"
    assert state.enemies == (real,)
    assert len(sprite_boxes(state)) == 1  # a walk keeps clear of the guard, not of its probe
    # Only a guard's sprite uses that byte so.
    other = {**guard(0, 40, 0), mm.SPRITE_PROBE.at(0): 1}
    assert not game(other).sprites[0].probe


def test_threats_are_the_enemies_on_links_layer_with_how_they_move() -> None:
    tracker = SpriteTracker()
    for frame in range(6):
        state = game(guard(0, 80 - 2 * frame, 0), guard(1, 0, -90), frame_counter=frame)
        tracker.update(state)
    coming, standing = threats(state, tracker)
    assert (coming.slot, coming.name, coming.box) == (0, "green knife guard", state.enemies[0].box)
    assert (coming.dx, coming.dy) == (-2.0, 0.0) and coming.charging and not coming.projectile
    assert (standing.dx, standing.dy) == (0.0, 0.0) and not standing.charging
    assert coming.at(10)[0] == coming.box[0] - 20 and coming.at(10)[2:] == coming.box[2:]
    assert [threat.slot for threat in threats(state, tracker, ignore=[0])] == [1]
    arrow = game(sprite(0, ARROW, X + 60, Y, shape=SHAPE))
    tracker.update(arrow)
    assert threats(arrow, tracker)[0].projectile
    upstairs = game({**guard(0, 60, 0), mm.SPRITE_LAYER.at(0): 1})
    tracker.update(upstairs)
    assert threats(upstairs, tracker) == ()
    assert threats(game(), tracker) == ()


def test_gaps_and_the_nearest_threat() -> None:
    assert body(100, 200) == (100, 208, 16, 16)
    assert gap((0, 0, 10, 10), (14, 3, 5, 5)) == 4
    state = game()
    near, far = still(40, 0, 0), still(0, -100, 1)
    found = nearest(state, [far, near])
    assert found is not None and found[0] is near and found[1] == gap(body(X, Y), near.box)
    assert nearest(state, []) is None


# --- the danger field ---


def test_each_threat_gives_a_near_box_inside_a_far_one() -> None:
    threat = still(60, 0)
    (far_box, far_cost), (near_box, near_cost) = danger([threat])
    assert (far_cost, near_cost) == (FAR, NEAR) and NEAR > FAR > 16
    x, y, width, height = threat.box
    assert near_box == (x - 10, y - 10, width + 20, height + 20)
    assert far_box == (x - 28, y - 28, width + 56, height + 56)
    assert danger([]) == ()


def test_the_field_reaches_ahead_of_something_moving() -> None:
    x, y, width, height = still(60, 0).box
    walker = Threat(0, "guard", (x, y, width, height), -1.0, 0.0)
    (far_box, _), (near_box, _) = danger([walker])
    assert near_box[0] == x - 20 - 10 and near_box[0] + near_box[2] == x + width + 10
    assert far_box[0] == x - 50 - 28
    # A thrown thing's boxes run the length of its flight, and keep to its line:
    # it cannot turn, so ground a pixel or two beside it is safe.
    arrow = Threat(0, "arrow", (x, y, width, height), -3.0, 0.0, projectile=True)
    (lane, _), (strike, _) = danger([arrow])
    assert lane[0] == x - 450 - 9 and lane[3] == height + 2
    assert strike[0] == x - 180 - 10 and strike[3] == height + 2


CORRIDOR = """
##########################
#........................#
#........................#
#........................#
##########################
"""


def test_the_path_finder_goes_round_danger_where_it_can_and_through_where_it_must() -> None:
    grid = room(ARENA)
    start, goal = (X - 96, Y, 0), (X + 96, Y)
    plain = NavGrid(grid).plan(start, goal)
    assert plain is not None and all(y == Y for _, y in plain.waypoints)  # straight across
    threat = still(0, 4)
    field = danger([threat])
    wary = NavGrid(grid, danger=field).plan(start, goal)
    assert wary is not None and wary.frames > plain.frames
    inner = field[1][0]
    last = (start[0], start[1])
    for point in wary.waypoints:
        for step in range(0, 101, 5):
            x = last[0] + (point[0] - last[0]) * step // 100
            y = last[1] + (point[1] - last[1]) * step // 100
            assert gap(body(x, y), inner) > 0, (x, y)
        last = point
    # In a corridor one body wide there is no way round, and the way goes through.
    narrow = room(CORRIDOR)
    left, right = place(1, 1), at(22, 1)
    middle = at(12, 1)
    block = Threat(0, "guard", (middle[0], middle[1] + 8, 16, 16), 0.0, 0.0)
    through = NavGrid(narrow, danger=danger([block])).plan(left, right)
    open_ = NavGrid(narrow).plan(left, right)
    assert through is not None and open_ is not None and through.frames > 3 * open_.frames


def test_a_walk_given_danger_keeps_its_distance() -> None:
    grid = room(ARENA)
    walls = walls_of(grid, NavGrid(grid))
    closest = {}
    for name, use in (("plain", False), ("wary", True)):
        enemy = Enemy(0, X, Y + 6, speed=0)
        game_ = FightGame([enemy], walls, (X - 96, Y))
        navigator, wary = Navigator((X + 96, Y)), Wary()
        nearest_ = 1000
        state = GameState.read(game_)
        for _ in range(600):
            wary.look(state)
            buttons = navigator.update(state, grid, (), wary.field if use else ())
            if navigator.done:
                break
            game_.step(buttons)
            state = GameState.read(game_)
            nearest_ = min(nearest_, gap(body(state.link.x, state.link.y), enemy.box))
        assert navigator.outcome is not None and navigator.outcome.name == "ARRIVED", name
        closest[name] = (nearest_, game_.touched)
    assert closest["plain"][1] >= 1  # straight across, he walks into it
    assert closest["wary"] == (closest["wary"][0], 0) and closest["wary"][0] >= 10


# --- crossing from refuge to refuge ---


def test_a_way_is_safe_only_out_of_the_line_of_what_is_coming() -> None:
    """Issue 29: in the Eastern Palace's hall two lines of balls roll down side
    by side. Walking up beside a ball's line is safe; walking up in it is not."""
    ball = Threat(0, "cannonball", (X + 2, Y - 120, 12, 14), 0.0, 1.5, projectile=True)
    walk = _walked((X, Y), [(X, Y - 60)])
    assert len(walk) == 41 and walk[-1] == (X, Y - 60)  # a pixel and a half a frame
    assert not _path_safe(walk, [ball])
    beside = _walked((X + 16, Y), [(X + 16, Y - 60)])
    assert _path_safe(beside, [ball])
    # On a diagonal he goes a pixel on each axis a frame.
    assert _walked((0, 0), [(4, 4)])[1:] == [(1, 1), (2, 2), (3, 3), (4, 4)]
    # Far enough ahead of it, the way up is safe too.
    far = Threat(0, "cannonball", (X + 2, Y - 400, 12, 14), 0.0, 1.5, projectile=True)
    assert _path_safe(walk, [far])


def test_a_refuge_is_reached_straight_or_up_the_lane_out_of_the_line() -> None:
    """Issue 29: from refuge to refuge Link goes the shortest way that nothing
    coming will touch, straight there or up a lane and across."""
    state, grid = game(), room(ARENA)
    shelter = Shelter([(X - 40, Y), (X, Y - 60)], lanes=[X, X + 32])
    spot = (X, Y - 60)
    assert shelter._way(state, grid, spot) == [spot]
    ball = Threat(0, "cannonball", (X + 2, Y - 120, 12, 14), 0.0, 1.5, projectile=True)
    shelter.wary.threats = (ball,)
    assert shelter._way(state, grid, spot) == [(X + 32, Y), (X + 32, Y - 60), spot]
    # With a ball down each lane, no way is safe yet.
    other = Threat(1, "cannonball", (X + 34, Y - 120, 12, 14), 0.0, 1.5, projectile=True)
    shelter.wary.threats = (ball, other)
    assert shelter._way(state, grid, spot) is None


# --- stepping out of the way ---


def test_nothing_is_dodged_until_something_is_about_to_touch() -> None:
    state, grid = game(), room(ARENA)
    far = still(80, 0)
    assert clearance(state.link, (0, 0), [far]) == gap(body(X, Y), far.box)
    assert dodge(state, grid, [far]) is None
    assert dodge(state, grid, []) is None
    # Walking at it is another matter.
    close = still(40, 0)
    assert dodge(state, grid, [close]) is None
    assert dodge(state, grid, [close], Button.RIGHT) is not None


def test_link_steps_out_of_the_line_of_something_coming_at_him() -> None:
    state, grid = game(), room(ARENA)
    x, y, width, height = still(50, 0).box
    arrow = Threat(0, "arrow", (x, y, width, height), -3.0, 0.0, projectile=True)
    away = dodge(state, grid, [arrow])
    assert away is not None and (Button.UP in away or Button.DOWN in away)
    # Of two ways as good as each other, he takes the one nearer to where he was
    # going; and walking up or down out of its line already, he goes on as he was.
    level = Threat(0, "arrow", (x, Y + 8, width, 16), -3.0, 0.0, projectile=True)
    assert dodge(state, grid, [level], Button.LEFT) in (Button.UP, Button.DOWN)
    assert dodge(state, grid, [level], Button.UP) is None
    assert dodge(state, grid, [level], Button.DOWN) is None
    # Walking alongside its line, with a pixel or two between, is safe too.
    beside = Threat(0, "arrow", (X + 16 + 2, Y - 60, 16, 16), 0.0, 3.0, projectile=True)
    assert dodge(state, grid, [beside], Button.UP) is None
    # From above, he steps to a side.
    x, y, width, height = still(0, -60).box
    falling = Threat(0, "arrow", (x, y, width, height), 0.0, 3.0, projectile=True)
    aside = dodge(state, grid, [falling])
    assert aside is not None and (Button.LEFT in aside or Button.RIGHT in aside)


def test_a_dodge_never_takes_link_into_a_wall() -> None:
    grid = room(ARENA)
    corner = at(1, 1)
    state = game(link_x=corner[0], link_y=corner[1])
    box = (corner[0] + 50, corner[1] + 8, 12, 16)
    arrow = Threat(0, "arrow", box, -3.0, 0.0, projectile=True)
    away = dodge(state, grid, [arrow])
    assert away is not None and Button.UP not in away and Button.LEFT not in away
    assert Button.DOWN in away


def test_wary_steers_a_walk_and_leaves_other_presses_alone() -> None:
    grid = room(ARENA)
    wary = Wary()
    for frame in range(6):
        state = game(sprite(0, ARROW, X + 70 - 3 * frame, Y, shape=SHAPE), frame_counter=frame)
        wary.look(state)
    assert len(wary.threats) == 1 and wary.threats[0].dx == -3.0 and len(wary.field) == 2
    steered = wary.steer(state, grid, Button.RIGHT)
    assert steered != Button.RIGHT and wary.dodges == 1 and wary.dodging is wary.threats[0]
    assert wary.steer(state, grid, Button.B) == Button.B  # a swing is not a walk
    assert wary.steer(state, None, Button.RIGHT) == Button.RIGHT  # nothing to judge the ground by
    calm = Wary()
    calm.look(game())
    assert calm.steer(game(), grid, Button.RIGHT) == Button.RIGHT and calm.dodges == 0


def test_link_is_not_held_still_by_something_that_keeps_still(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A resting keese ahead, and every way off to the side no better than
    # standing still: waiting for it to move would be waiting for ever.
    grid, state = room(ARENA), game()
    resting = still(40, 0)
    wary = Wary()
    wary.threats = (resting,)
    monkeypatch.setattr("alttp_bot.threat.dodge", lambda *args: Button.NONE)
    # He waits a second first: a guard keeps still a moment before it strikes.
    held = [wary.steer(state, grid, Button.RIGHT) for _ in range(61)]
    assert held == [Button.NONE] * 60 + [Button.RIGHT]
    # Something on the move is another matter: standing still may let it go by.
    x, y, width, height = resting.box
    wary.threats = (Threat(0, "rat", (x, y, width, height), -1.0, 0.0),)
    assert all(wary.steer(state, grid, Button.RIGHT) == Button.NONE for _ in range(100))


def test_an_arrow_across_the_way_is_dodged_on_the_made_up_game() -> None:
    grid = room(ARENA)
    walls = walls_of(grid, NavGrid(grid))
    touched = {}
    for name, use in (("plain", False), ("wary", True)):
        # Link walks right. The arrow flies left along the line he walks.
        arrow = Enemy(0, X + 140, Y, kind=ARROW, fly=(-3.0, 0.0))
        game_ = FightGame([arrow], walls, (X - 60, Y))
        navigator, wary = Navigator((X + 120, Y)), Wary()
        state = GameState.read(game_)
        for _ in range(400):
            wary.look(state)
            buttons = navigator.update(state, FixedTiles(grid).fixed, (), wary.field if use else ())
            if navigator.done:
                break
            if use:
                buttons = wary.steer(state, grid, buttons)
            game_.step(buttons)
            state = GameState.read(game_)
        touched[name] = (game_.touched, navigator.outcome is not None)
    assert touched["plain"][0] == 1
    assert touched["wary"] == (0, True)


def test_a_fire_bar_is_four_balls_going_round() -> None:
    """Issue 68: at 256 it points straight up, and the clockwise one turns two of
    512 parts a frame."""
    bar = {
        **sprite(0, 0x7E, X, Y),
        mm.SPRITE_ANGLE_LOW.at(0): 0,
        mm.SPRITE_ANGLE_HIGH.at(0): 1,
    }
    state = game(bar)
    tracker = SpriteTracker()
    tracker.update(state)
    balls = threats(state, tracker)
    assert len(balls) == 4
    boxes = [ball.at(0) for ball in balls]
    assert [box[0] for box in boxes] == [X + 2] * 4
    assert [Y + 2 - box[1] for box in boxes] == [16, 32, 48, 64]
    later = balls[3].at(64 - 4)  # nearly a quarter of a turn on
    assert later[0] > X + 50 and later[1] > Y - 20
