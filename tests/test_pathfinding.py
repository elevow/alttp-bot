"""Path-finding on rooms drawn by hand, and the navigator on the made-up walking game."""

from collections.abc import Sequence

import pytest

from alttp_bot import memory_map as mm
from alttp_bot import pathfinding
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing, GameState, Plane, Position
from alttp_bot.movement import Outcome
from alttp_bot.pathfinding import (
    SWIMMING,
    Costs,
    LegKind,
    NavGrid,
    Navigator,
    Route,
    _off_ledges,
    go_to,
    sprite_boxes,
)
from alttp_bot.rooms import (
    Chest,
    Door,
    ObjectKind,
    RoomFlags,
    RoomObject,
    RoomObjects,
    Side,
)
from alttp_bot.runlog import Trace
from alttp_bot.scenarios import SCENARIOS, finding
from alttp_bot.tiles import ROOM_TILES, TileGrid, TileReader, room_grid
from dumps import HOUSE_VALUES, KNIFE_GUARD, sprite, state
from walkgame import WalkGame

ROOM = 0x0104
X0, Y0 = 2048, 8192  # the room's top left corner
TILES = {
    ".": 0x00,
    "#": 0x01,
    "O": 0x20,  # pit
    "~": 0x08,  # deep water
    ",": 0x09,  # shallow water
    "^": 0x0D,  # spikes
    "i": 0x0E,  # ice
    "x": 0x23,  # floor switch
    "D": 0x8E,  # doorway
    "S": 0x1E,  # stairs that swap layers
    "s": 0x1D,  # stairs that keep the layer
    "=": 0x22,  # stairs Link walks himself
    " ": 0x1C,  # nothing on this layer
    "v": 0x29,  # ledge to jump off southward
    "n": 0x28,  # ledge to jump off northward
    ">": 0x6B,  # conveyor carrying right
    "p": 0x70,  # pot
    "C": 0x58,  # chest
}


def tiles_of(picture: str, width: int, height: int) -> bytes:
    """A layer of tiles from a picture, one character a tile, walled in everywhere else."""
    data = bytearray([0x01]) * (width * height)
    for row, line in enumerate(picture.strip("\n").splitlines()):
        for column, character in enumerate(line):
            data[row * width + column] = TILES[character]
    return bytes(data)


def room(upper: str, lower: str | None = None) -> TileGrid:
    blank = bytes([0x1C]) * (ROOM_TILES * ROOM_TILES)
    return room_grid(
        ROOM,
        tiles_of(upper, ROOM_TILES, ROOM_TILES),
        tiles_of(lower, ROOM_TILES, ROOM_TILES) if lower else blank,
    )


def outdoors(picture: str) -> TileGrid:
    return TileGrid(Plane.LIGHT_WORLD, X0, Y0, 64, 64, (tiles_of(picture, 64, 64),))


def at(column: int, row: int) -> tuple[int, int]:
    """Link's position with his body's top left on a tile."""
    return X0 + 8 * column, Y0 + 8 * row - 8


def place(column: int, row: int, layer: int = 0) -> tuple[int, int, int]:
    return (*at(column, row), layer)


def walls_of(grid: TileGrid, nav: NavGrid) -> list[tuple[int, int, int, int]]:
    """Boxes for the made-up game: every tile the search will not walk on."""
    table = nav.costs.table()
    return [
        (grid.x + 8 * (index % grid.width), grid.y + 8 * (index // grid.width), 8, 8)
        for index, tile in enumerate(grid.layers[0])
        if not table[tile]
    ]


def kinds(route: Route | None) -> list[LegKind]:
    assert route is not None
    return [leg.kind for leg in route.legs]


OPEN = """
##########
#........#
#........#
#........#
#........#
#........#
#........#
##########
"""


def test_a_straight_walk_is_one_waypoint_and_costs_its_time() -> None:
    nav = NavGrid(room(OPEN))
    route = nav.plan(place(1, 1), at(7, 1))
    assert route is not None and route.waypoints == (at(7, 1),)
    assert route.frames == pytest.approx(48 / 1.5)
    assert route.start == place(1, 1) and route.goal == at(7, 1) and route.layer == 0
    diagonal = nav.plan(place(1, 1), at(5, 5))
    assert diagonal is not None and diagonal.waypoints == (at(5, 5),)
    assert diagonal.frames == pytest.approx(32)  # one pixel a frame on each axis
    assert "32 frames: walk to" in str(diagonal)


def test_a_route_to_where_link_is_has_no_legs() -> None:
    route = NavGrid(room(OPEN)).plan(place(3, 3), at(3, 3))
    assert route is not None and route.legs == () and route.frames == 0
    assert str(route) == "0 frames: already there"


def test_start_and_goal_need_not_be_on_the_tile_grid() -> None:
    nav = NavGrid(room(OPEN))
    x, y = at(2, 2)
    route = nav.plan((x + 3, y + 5, 0), (x + 30, y + 13))
    assert route is not None and route.waypoints[-1] == (x + 30, y + 13)
    assert route.frames < 30


WALLED = """
############
#....#.....#
#....#.....#
#....#.....#
#....#.....#
#..........#
#..........#
############
"""


def test_the_route_goes_round_a_wall_in_few_waypoints() -> None:
    grid = room(WALLED)
    nav = NavGrid(grid)
    route = nav.plan(place(1, 1), at(9, 1))
    assert route is not None
    assert 2 <= len(route.waypoints) <= 6  # of the 14 tiles it crosses
    assert route.waypoints[-1] == at(9, 1)
    # Every stretch keeps Link's body off the wall.
    here = at(1, 1)
    for point in route.waypoints:
        steps = max(abs(point[0] - here[0]), abs(point[1] - here[1]))
        for index in range(steps + 1):
            x = here[0] + (point[0] - here[0]) * index // steps
            y = here[1] + (point[1] - here[1]) * index // steps
            assert nav.standable(x, y), (x, y)
        here = point


GAPS = """
###########
#...#.#...#
#...#.#...#
#...###...#
#.........#
#.........#
#...#..#..#
#...#..#..#
###########
"""


def test_link_needs_two_tiles_of_width() -> None:
    nav = NavGrid(room(GAPS))
    reach = nav.reach(place(1, 1))
    assert not nav.standable(*at(5, 1))  # a slot one tile wide
    assert not reach.can_reach(*at(5, 1))
    assert reach.can_reach(*at(5, 6))  # a slot two tiles wide
    assert nav.plan(place(1, 1), at(5, 1)) is None


CORNER = """
#######
#..####
#..####
###..##
###..##
#######
"""


def test_no_cutting_between_two_corners() -> None:
    # The two floors touch only at a corner, which Link's body cannot pass.
    nav = NavGrid(room(CORNER))
    assert nav.plan(place(1, 1), at(3, 3)) is None
    assert len(nav.reach(place(1, 1))) == 1


HAZARDS = """
##############
#....OO......#
#....OO......#
#....~~......#
#....~~......#
#....^^......#
#....^^......#
#....,,......#
#....,,......#
##############
"""


def test_pits_and_deep_water_are_never_crossed_and_spikes_only_if_allowed() -> None:
    grid = room(HAZARDS)
    route = NavGrid(grid).plan(place(1, 1), at(11, 1))
    assert route is not None
    # The only way is through the shallow water at the bottom.
    assert max(y for _, y in route.waypoints) >= at(0, 7)[1]
    assert not NavGrid(grid).standable(*at(5, 5))
    spiky = NavGrid(grid, Costs(spikes=1.0)).plan(place(1, 5), at(11, 5))
    assert spiky is not None and spiky.waypoints == (at(11, 5),)
    careful = NavGrid(grid, Costs(spikes=20.0)).plan(place(1, 5), at(11, 5))
    assert careful is not None and careful.frames > spiky.frames


def test_shallow_water_costs_its_slower_walk() -> None:
    nav = NavGrid(room(HAZARDS))
    wet = nav.plan(place(1, 7), at(11, 7))
    assert wet is not None
    dry = 80 / 1.5
    assert dry < wet.frames < dry * 1.3


def test_switches_are_walked_round_when_there_is_room() -> None:
    picture = """
########
#......#
#......#
#..xx..#
#..xx..#
#......#
#......#
########
"""
    nav = NavGrid(room(picture))
    route = nav.plan(place(1, 3), at(5, 3))
    assert route is not None and len(route.waypoints) > 1
    assert NavGrid(room(picture), Costs(switches=None)).standable(*at(3, 3)) is False
    straight = NavGrid(room(picture), Costs(switches=1.0)).plan(place(1, 3), at(5, 3))
    assert straight is not None and straight.waypoints == (at(5, 3),)


def test_a_conveyor_is_cheap_one_way_and_dear_the_other() -> None:
    picture = """
############
#..>>>>>>..#
#..>>>>>>..#
############
"""
    nav = NavGrid(room(picture))
    east = nav.plan(place(1, 1), at(9, 1))
    west = nav.plan(place(9, 1), at(1, 1))
    assert east is not None and west is not None
    assert east.frames < 64 / 1.5 < west.frames
    assert NavGrid(room(picture), Costs(against_conveyor=None)).plan(place(9, 1), at(1, 1)) is None


TWO_FLOORS_UPPER = """
########
#......#
#......#
###..###
###SS###
###SS###
#      #
#      #
#      #
########
"""
TWO_FLOORS_LOWER = """
########
#      #
#      #
#      #
###SS###
###SS###
###..###
#......#
#......#
########
"""


def test_stairs_join_the_two_layers() -> None:
    nav = NavGrid(room(TWO_FLOORS_UPPER, TWO_FLOORS_LOWER))
    # Link starts down the stairs from one tile clear of them, and comes out one tile clear.
    down = nav.plan(place(1, 1, 0), at(5, 7), 1)
    assert kinds(down) == [LegKind.WALK, LegKind.STAIRS, LegKind.WALK]
    assert down is not None and down.layer == 1
    walk, stairs, _ = down.legs
    assert walk.points[-1] == at(3, 1)
    assert (stairs.button, stairs.layer, stairs.points) == (Button.DOWN, 1, (at(3, 7),))
    up = nav.plan(place(5, 7, 1), at(1, 1), 0)
    assert kinds(up)[1] is LegKind.STAIRS and up is not None and up.legs[1].button is Button.UP
    # Without naming a layer, the goal is wherever the position can be stood on.
    assert nav.plan(place(1, 1, 0), at(5, 7)) is not None
    # The lower floor is not reachable by asking for it on the upper layer.
    assert nav.plan(place(1, 1, 0), at(5, 7), 0) is None
    reach = nav.reach(place(1, 1, 0))
    assert reach.can_reach(*at(5, 7), 1) and not reach.can_reach(*at(5, 7), 0)
    assert len(list(reach.points(0))) > 0 and len(list(reach.points(1))) > 0
    # What is within a while of walking is the points with their times, cut off there.
    for layer in (0, 1):
        timed = {point: reach.frames_to(*point, layer) for point in reach.points(layer)}
        for limit in (10, 40, 1000):
            near = dict(reach.within(limit, layer))
            assert near == {p: t for p, t in timed.items() if t is not None and t <= limit}
            assert limit < 1000 or len(near) == len(timed)


def test_a_limit_cuts_off_a_plan_or_a_reach_that_goes_further() -> None:
    nav = NavGrid(room(TWO_FLOORS_UPPER, TWO_FLOORS_LOWER))
    start, goal = place(1, 1, 0), at(5, 7)
    whole = nav.plan(start, goal, 1)
    assert whole is not None
    assert nav.plan(start, goal, 1, limit=whole.frames) == whole
    assert nav.plan(start, goal, 1, limit=whole.frames - 1) is None
    # A limited reach is the whole reach cut off there, with the same times.
    full = nav.reach(start)
    for limit in (5, 20, 60):
        near = nav.reach(start, limit=limit)
        for layer in (0, 1):
            assert dict(near.within(1000, layer)) == dict(full.within(limit, layer))


def test_stairs_that_keep_the_layer() -> None:
    picture = """
########
#......#
#......#
###..###
###ss###
###ss###
###..###
#......#
#......#
########
"""
    nav = NavGrid(room(picture, picture.replace(".", " ")))
    route = nav.plan(place(1, 7), at(5, 1))
    assert kinds(route) == [LegKind.WALK, LegKind.STAIRS, LegKind.WALK]
    assert route is not None and route.layer == 0


def test_stairs_link_walks_himself_are_just_slow_floor() -> None:
    picture = """
######
#....#
#....#
#====#
#====#
#....#
#....#
######
"""
    route = NavGrid(room(picture)).plan(place(1, 1), at(1, 5))
    assert kinds(route) == [LegKind.WALK]
    assert route is not None and route.frames > 32 / 1.5 * 1.3


LEDGE = """
##########
#........#
#........#
#vvvvvv..#
#######..#
#######..#
#........#
#........#
##########
"""


def test_an_outdoor_ledge_is_a_one_way_hop() -> None:
    nav = NavGrid(outdoors(LEDGE))
    down = nav.plan(place(2, 1), at(2, 6))
    assert kinds(down) == [LegKind.HOP]
    assert down is not None and down.legs[0].button is Button.DOWN
    assert down.legs[0].points == (at(2, 6),)
    # Going back up has to take the long way round, and never hops.
    up = nav.plan(place(2, 6), at(2, 1))
    assert kinds(up) == [LegKind.WALK] and up is not None and up.frames > 60
    # A ledge that faces the other way is a wall from this side.
    other = NavGrid(outdoors(LEDGE.replace("v", "n").replace("#..#", "####")))
    assert other.plan(place(2, 1), at(2, 6)) is None


RIVER = """
##########
#........#
#........#
#vvvvvv..#
#######..#
#~~~~~~..#
#######..#
#........#
#........#
##########
"""


def test_a_ledge_above_deep_water_is_not_hopped() -> None:
    # As above the river east of the castle: Link would come down in the water.
    nav = NavGrid(outdoors(RIVER))
    down = nav.plan(place(2, 1), at(2, 7))
    assert kinds(down) == [LegKind.WALK]
    assert down is not None and down.frames > 60


def test_with_the_flippers_deep_water_is_swum_and_dropped_into() -> None:
    pool = outdoors(RIVER.replace("#######..#", "#~~~~~~..#"))
    down = NavGrid(pool, SWIMMING).plan(place(2, 1), at(2, 4))  # off the ledge, into the water
    assert kinds(down) == [LegKind.HOP]
    assert NavGrid(pool).plan(place(2, 1), at(2, 4)) is None
    lake = outdoors(RIVER.replace("#vvvvvv..#", "#~~~~~~..#").replace("#######", "#~~~~~~"))
    across = NavGrid(lake, SWIMMING).plan(place(2, 1), at(2, 7))
    assert across is not None and across.waypoints == (at(2, 7),)
    assert across.frames > 48 / 1.5  # slower than a walk
    round_it = NavGrid(lake).plan(place(2, 1), at(2, 7))  # without them, the bank
    assert round_it is not None and round_it.frames > across.frames


def test_a_ledge_above_a_pit_is_not_hopped() -> None:
    # Issue 88: off the side of the stairs below the Eastern Palace's big key door,
    # Link dropped into a pit on the way down, and fell to the floor below.
    nav = NavGrid(outdoors(RIVER.replace("~", "O")))
    down = nav.plan(place(2, 1), at(2, 7))
    assert kinds(down) == [LegKind.WALK]
    assert down is not None and down.frames > 60


def test_an_indoor_ledge_with_a_wall_past_it_is_hopped_from_its_side() -> None:
    # Indoors the tile says only that the edge runs east to west, so either type
    # is jumped off southward; the wall past it says which side is the high one.
    for ledge in ("v", "n"):
        nav = NavGrid(room(LEDGE.replace("v", ledge).replace("#..#", "####")))
        down = nav.plan(place(2, 1), at(2, 6))
        assert kinds(down) == [LegKind.HOP]
        assert down is not None and down.legs[0].button is Button.DOWN
        assert nav.plan(place(2, 6), at(2, 1)) is None


SHELF = """
##########
#........#
#........#
#vvvvvvvv#
#........#
#........#
##########
"""


def test_an_indoor_ledge_with_floor_past_it_is_not_crossed() -> None:
    # Which side is high cannot be told, so neither way is taken.
    nav = NavGrid(room(SHELF))
    assert nav.plan(place(2, 1), at(2, 5)) is None
    assert nav.plan(place(2, 5), at(2, 1)) is None


TOP = """
##########
#........#
#........#
#vvvvvvvv#
#        #
#        #
#        #
##########
"""

BELOW = """
##########
#........#
#........#
#vvvvvvvv#
#........#
#........#
#........#
##########
"""


def test_an_indoor_ledge_with_the_other_layer_past_it_lands_on_that_layer() -> None:
    # Off the top of the thieves' hideout: past the ledge this layer shows
    # nothing, and the floor there is the other layer's. There is no way back up.
    nav = NavGrid(room(TOP, BELOW))
    down = nav.plan(place(2, 1, 0), at(2, 4))
    assert kinds(down) == [LegKind.HOP]
    assert down is not None and down.legs[0].button is Button.DOWN and down.layer == 1
    assert down.legs[0].points == (at(2, 4),)
    assert nav.plan(place(2, 5, 1), at(2, 1), 0) is None


UNDER = """
##########
#        #
#        #
#vvvvvvvv#
#........#
#........#
#........#
##########
"""

RAISED = """
##########
#........#
#........#
##########
#........#
#........#
#........#
##########
"""


def test_an_indoor_ledge_with_the_other_layer_north_of_it_is_not_hopped_up() -> None:
    # Below a walkway in the castle: the edge seen from beneath is no way up.
    nav = NavGrid(room(UNDER, RAISED))
    assert nav.plan(place(2, 5, 0), at(2, 1), 1) is None


DOORS = """
####DD####
####DD####
#........#
#........#
#...pp...#
#...pp...#
#.....CC.#
#.....CC.#
#........#
#........#
DD......##
DD......##
##########
"""


def doors_room() -> RoomObjects:
    def position(x: int, y: int) -> Position:
        return Position(Plane.UNDERWORLD, X0 + x, Y0 + y)

    return RoomObjects(
        room=ROOM,
        doors=(
            Door(0, 0x00, Side.NORTH, 0, position(40, 8), True),
            Door(1, 0x00, Side.WEST, 0, position(8, 88), True),
            Door(2, 0x1C, Side.EAST, 0, position(72, 40), False),
        ),
        chests=(Chest(0, position(48, 48), 0, False, False),),
        objects=(
            RoomObject(0, ObjectKind.POT, position(32, 32), 0, True),
            RoomObject(1, ObjectKind.POT, position(200, 200), 0, True),
            RoomObject(2, ObjectKind.POT, position(32, 32), 0, False),
        ),
        torches=(),
        switches=(),
        flags=RoomFlags(0),
    )


def test_reach_lists_what_can_be_got_to_and_where_to_stand() -> None:
    nav = NavGrid(room(DOORS))
    reach = nav.reach(place(1, 2))
    things = reach.things(doors_room())
    north, west = things.doors
    assert (north[0].slot, north[1].point, north[1].facing) == (0, at(4, 2), Facing.UP)
    assert (west[0].slot, west[1].point, west[1].facing) == (1, at(2, 10), Facing.LEFT)
    assert [door.slot for door, _ in things.doors] == [0, 1]  # door 2 is shut
    ((chest, spot),) = things.chests
    assert (chest.slot, spot.point, spot.facing) == (0, at(6, 8), Facing.UP)
    shifted = reach.chest_spot(chest, shift=-8)
    assert shifted is not None and shifted.point == (spot.point[0] - 8, spot.point[1])
    # Only the pot that is still standing and inside the room.
    ((pot, beside),) = things.objects
    assert pot.slot == 0 and beside.facing in (Facing.UP, Facing.DOWN, Facing.LEFT, Facing.RIGHT)
    assert beside.frames == min(
        reach.frames_to(*point) or 1e9 for point in (at(4, 6), at(4, 2), at(2, 4), at(6, 4))
    )
    assert spot.frames == reach.frames_to(*spot.point)
    assert reach.frames_to(*at(4, 4)) is None  # inside the pot


def test_a_doorway_is_walked_out_of_but_is_no_short_cut() -> None:
    nav = NavGrid(room(DOORS))
    assert nav.standable(*at(4, 0))
    out = nav.plan(place(4, 0), at(1, 8))
    assert out is not None and kinds(out) == [LegKind.WALK]
    assert nav.plan(place(1, 2), at(7, 2)).frames == pytest.approx(48 / 1.5)  # type: ignore[union-attr]


def test_obstacles_block_and_boxes_to_avoid_only_cost() -> None:
    grid = room(OPEN)
    box = (X0 + 32, Y0 + 8, 16, 24)  # across the top of the room
    hard = NavGrid(grid, obstacles=[box])
    assert not hard.standable(*at(4, 1)) and hard.standable(*at(4, 5))
    round_it = hard.plan(place(1, 1), at(7, 1))
    assert round_it is not None and len(round_it.waypoints) > 1
    soft = NavGrid(grid, avoid=[box])
    assert soft.standable(*at(4, 1))
    avoided = soft.plan(place(1, 1), at(7, 1))
    assert avoided is not None and len(avoided.waypoints) > 1
    # A box that fills the whole way is walked through when it is only to be avoided.
    wall = (X0 + 32, Y0, 16, 64)
    assert NavGrid(grid, obstacles=[wall]).plan(place(1, 1), at(7, 1)) is None
    through = NavGrid(grid, avoid=[wall]).plan(place(1, 1), at(7, 1))
    assert through is not None and through.frames > 100


def test_sprite_boxes_leave_out_pickups_and_the_dead() -> None:
    game = state(
        {
            **HOUSE_VALUES,
            **sprite(0, KNIFE_GUARD, 2400, 8600, shape=0x12),
            **sprite(1, 0xD8, 2500, 8600),  # a heart
            **sprite(2, KNIFE_GUARD, 2300, 8600, state=0, shape=0x12),
        }
    )
    (box,) = sprite_boxes(game, margin=2)
    x, y, width, height = game.sprites[0].box
    assert box == (x - 2, y - 2, width + 4, height + 4)


def test_a_whirlpool_is_kept_clear_of_by_more_than_the_ground_it_draws_link_in_from() -> None:
    # Measured in the game: with Link from 8 to its left to 4 right, and 20 to 8 above.
    game = state({**HOUSE_VALUES, **sprite(0, 0xBA, 1200, 400, shape=0)})
    x, y, width, height = sprite_boxes(game, margin=0)[-1]
    clear_x, clear_y = (x - 16, x + width), (y - 24, y + height - 8)  # where his body misses it
    assert clear_x == (1200 - 18, 1200 + 14) and clear_y == (400 - 30, 400 + 2)


def test_the_lumberjacks_are_kept_clear_of_where_they_stop_link_not_only_their_hitbox() -> None:
    # As measured in their clearing: the sprite at (1224, 304), and Link's body
    # stopped from 1190 to 1273 across and from 310 to 332 down.
    game = state({**HOUSE_VALUES, **sprite(0, 0x2C, 1224, 304, shape=7)})
    hitbox, barrier = sprite_boxes(game, margin=0)
    assert hitbox == game.sprites[0].box == (1216, 288, 32, 40)
    assert barrier == (1190, 310, 83, 22)

    # Link where he was stopped in the run on the seed: inside the barrier, clear of the hitbox.
    def touch(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
        return (
            a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
        )

    def body(x: int, y: int) -> tuple[int, int, int, int]:
        return x, y + 8, 16, 16

    assert not touch(body(1184, 324), hitbox) and touch(body(1184, 323), barrier)
    assert not touch(body(1174, 300), barrier) and touch(body(1175, 300), barrier)
    assert not touch(body(1273, 316), barrier) and touch(body(1272, 316), barrier)


def test_planning_is_quick_enough_to_do_often() -> None:
    import time

    grid = outdoors("\n".join("." * 64 for _ in range(64)))
    started = time.perf_counter()
    nav = NavGrid(grid)
    route = nav.plan(place(1, 1), at(60, 60))
    assert route is not None and time.perf_counter() - started < 0.5


# --- the navigator, on the made-up game ---


def run(
    game: WalkGame,
    navigator: Navigator,
    grid: TileGrid,
    avoid: Sequence[tuple[int, int, int, int]] = (),
    frames: int = 2000,
) -> None:
    for _ in range(frames):
        buttons = navigator.update(GameState.read(game), grid, avoid)
        if navigator.done:
            return
        game.step(buttons)
    raise AssertionError("the navigator never finished")


def test_the_navigator_walks_round_a_wall() -> None:
    grid = room(WALLED)
    game = WalkGame(walls_of(grid, NavGrid(grid)), start=at(1, 1))
    navigator = Navigator(at(9, 1))
    run(game, navigator, grid)
    assert navigator.outcome is Outcome.ARRIVED and navigator.plans == 1
    assert max(abs(game.px - at(9, 1)[0]), abs(game.py - at(9, 1)[1])) <= 1
    assert navigator.route is not None
    assert game.frame <= navigator.route.frames * 1.15 + 5
    assert navigator.path == ()


SWITCHED = "\n".join(
    ["", "##############", "#.....xx.....#", "#.....xx.....#"]
    + ["#..########..#"] * 20
    + ["#............#", "#............#", "##############", ""]
)


def on_switch(grid: TileGrid, path: Sequence[tuple[int, int]]) -> bool:
    """Whether Link's feet came onto a switch tile anywhere on a walk."""
    switch = 0x23
    return any(
        grid.type_at(x + dx, y + dy, 0) == switch
        for x, y in path
        for dx in (0, 15)
        for dy in (8, 15)
    )


def test_the_navigator_goes_the_long_way_round_a_switch() -> None:
    """Issue 29: a plan that turned aside for anti-fairies crossed the dark room's
    switch, which shut the shutters the last press had opened."""
    grid = room(SWITCHED)
    plain = NavGrid(grid).plan(place(1, 1), at(11, 1))
    assert plain is not None and plain.waypoints == (at(11, 1),)  # the cost alone: straight over
    game = WalkGame(walls_of(grid, NavGrid(grid)), start=at(1, 1))
    navigator = Navigator(at(11, 1))
    run(game, navigator, grid)
    assert navigator.outcome is Outcome.ARRIVED
    assert not on_switch(grid, game.path)
    assert max(y for _, y in game.path) > at(0, 22)[1]  # down and round the bottom


def test_the_navigator_crosses_a_switch_that_is_the_only_way() -> None:
    picture = """
##############
#.....xx.....#
#.....xx.....#
##############
"""
    grid = room(picture)
    game = WalkGame(walls_of(grid, NavGrid(grid)), start=at(1, 1))
    navigator = Navigator(at(11, 1))
    run(game, navigator, grid)
    assert navigator.outcome is Outcome.ARRIVED and on_switch(grid, game.path)


def test_the_navigator_reports_a_goal_with_no_way_to_it() -> None:
    grid = room(GAPS)
    game = WalkGame(walls_of(grid, NavGrid(grid)), start=at(1, 1))
    navigator = Navigator(at(5, 1))
    assert navigator.update(GameState.read(game), grid) is Button.NONE
    assert navigator.outcome is Outcome.UNREACHABLE
    assert "no way from" in navigator.reason and game.frame == 0


def test_the_navigator_plans_again_when_the_tiles_change() -> None:
    grid = room(OPEN)
    game = WalkGame(walls_of(grid, NavGrid(grid)), start=at(1, 1))
    navigator = Navigator(at(7, 1))
    for _ in range(5):
        game.step(navigator.update(GameState.read(game), grid))
    # A wall comes down across the top of the room, in the game and on the grid.
    changed = room(OPEN.replace("#........#", "#...#....#", 4))
    game.walls = walls_of(changed, NavGrid(changed))
    run(game, navigator, changed)
    assert navigator.outcome is Outcome.ARRIVED and navigator.plans == 2
    assert max(y for _, y in game.path) > at(0, 4)[1]  # he went round underneath


def test_the_same_tiles_in_a_new_grid_do_not_cause_a_new_plan() -> None:
    grid = room(WALLED)
    game = WalkGame(walls_of(grid, NavGrid(grid)), start=at(1, 1))
    navigator = Navigator(at(9, 1))
    for _ in range(300):
        buttons = navigator.update(GameState.read(game), room(WALLED))
        if navigator.done:
            break
        game.step(buttons)
    assert navigator.outcome is Outcome.ARRIVED and navigator.plans == 1


def test_the_navigator_plans_again_when_something_moves_onto_the_way() -> None:
    grid = room(OPEN)
    game = WalkGame(walls_of(grid, NavGrid(grid)), start=at(1, 1))
    navigator = Navigator(at(7, 1))
    far = [(X0 + 40, Y0 + 48, 8, 8)]
    for _ in range(3):
        game.step(navigator.update(GameState.read(game), grid, far))
    assert navigator.plans == 1
    near = [(X0 + 40, Y0 + 8, 12, 17)]  # now standing on the line
    run(game, navigator, grid, near)
    assert navigator.outcome is Outcome.ARRIVED and navigator.plans == 2
    # He keeps out of it, give or take the pixel or two he wobbles.
    assert not any(
        x < X0 + 49 and x + 16 > X0 + 43 and y + 8 < Y0 + 22 and y + 24 > Y0 + 11
        for x, y in game.path
    )


def test_something_that_stops_link_is_taken_as_solid() -> None:
    grid = room(OPEN)
    # Something right across the room that the tiles know nothing of. As a box
    # to avoid it is walked into. Once it has stopped Link it counts as solid,
    # and then there is no way until it moves. It never does.
    across = (X0 + 40, Y0, 8, 64)
    game = WalkGame([*walls_of(grid, NavGrid(grid)), across], start=at(1, 1))
    navigator = Navigator(at(7, 1))
    run(game, navigator, grid, [across])
    assert navigator.outcome is Outcome.BLOCKED
    assert "standing in the only way" in navigator.reason
    assert game.px <= X0 + 24  # never through it


def test_the_navigator_gives_up_on_a_wall_it_cannot_see() -> None:
    grid = room(OPEN)
    unseen = (X0 + 40, Y0, 8, 64)
    game = WalkGame([*walls_of(grid, NavGrid(grid)), unseen], start=at(1, 1))
    navigator = Navigator(at(7, 1), max_failures=2)
    run(game, navigator, grid)
    assert navigator.outcome is Outcome.BLOCKED and "gave up after 3 tries" in navigator.reason


LANDED = """
##############
#............#
#............#
#............#
#............#
#............#
#...##.......#
#............#
##############
"""


def test_off_the_tiles_and_unable_to_step_where_they_say_link_tries_the_next_way() -> None:
    """Issue 50: a drop off a ledge left Link half on the edge of the fortune teller's
    roof, where the tiles say he does not fit. The ground they said was just above
    him was not there in the game; the way out was beside him."""
    grid = room(LANDED)
    game_tiles = room(
        LANDED.replace("#...##.......#", "###..........#").replace(
            "#............#\n##############", "###..........#\n##############"
        )
    )
    shut = (X0 + 8, Y0 + 32, 56, 8)  # between him and the ground above, unseen
    game = WalkGame([*walls_of(game_tiles, NavGrid(game_tiles)), shut], start=at(4, 5))
    assert not NavGrid(grid)._body_cost(0, *at(4, 5))  # the tiles say he does not fit
    navigator = Navigator(at(2, 2), tolerance=0)
    run(game, navigator, grid, frames=3000)
    assert navigator.outcome is Outcome.ARRIVED, navigator.reason
    assert any("could not step to it" in str(each) for each in navigator.recoveries)
    assert max(x for x, _ in game.path) >= at(8, 0)[0]  # round by the right


def test_the_navigator_plans_from_where_a_hit_leaves_link() -> None:
    grid = room(OPEN)
    game = WalkGame(walls_of(grid, NavGrid(grid)), start=at(1, 1))
    navigator = Navigator(at(7, 5), tolerance=0)
    for _ in range(6):
        game.step(navigator.update(GameState.read(game), grid))
    game.frozen = 10
    game.px, game.py = at(2, 5)  # knocked across the room
    run(game, navigator, grid)
    assert navigator.outcome is Outcome.ARRIVED and navigator.plans == 2
    assert (game.px, game.py) == at(7, 5)


def test_stairs_the_game_never_takes_link_down_are_not_leaned_on_past_their_foot() -> None:
    # In Kakariko's well the tiles say the game carries Link down the stairs, but
    # he walks them himself. Leaning on, he walked out of the room's doorway.
    picture = """
########
#......#
#......#
###..###
###ss###
###ss###
###..###
#......#
#......#
#......#
#......#
########
"""
    grid = room(picture)
    floor = room(picture.replace("s", "."))
    game = WalkGame(walls_of(floor, NavGrid(floor)), start=at(3, 1))
    navigator = Navigator(at(5, 7), tolerance=0)
    run(game, navigator, grid)
    assert navigator.outcome is Outcome.ARRIVED and navigator.plans == 2
    assert max(y for _, y in game.path) <= at(5, 7)[1] + 2


CLIFF = """
##############
#............#
#............#
#vvvvvvvvvv..#
###########..#
###########..#
#............#
#............#
##############
"""


@pytest.mark.parametrize("nudge", [0, 1, 2, 3])
def test_link_walks_to_the_exact_pixel_he_hops_from(nudge: int) -> None:
    """Issue 53: in the woods north of Kakariko, Link hopped a pixel to the right of
    where the plan said. That pixel put his body over a bush, the game carried him on
    down, and he came down wedged against the roof of a house, unable to move."""
    grid = outdoors(CLIFF)
    x, y = at(6, 1)
    game = WalkGame(walls_of(grid, NavGrid(grid)), start=(x + nudge, y))
    navigator = Navigator(at(1, 6))
    for _ in range(300):
        buttons = navigator.update(GameState.read(game), grid)
        if navigator.reason.startswith("taking the hop"):
            break
        game.step(buttons)
    else:
        raise AssertionError(f"never came to the ledge: {navigator.reason}")
    assert (game.px, game.py) == at(1, 1)


def test_a_slant_along_a_ledge_does_not_lean_into_it() -> None:
    """By the ice rod's cave Link was two pixels off a slanting way beside a ledge. He
    leant into it until he hopped off, onto ground with no way back to the cave."""
    grid = outdoors("....\n....\nv...\nv...\n....\n....\n")
    x, y = X0 + 8, Y0 + 16 - 8  # his body is beside the ledge on his left
    link = state(HOUSE_VALUES, link_x=x, link_y=y).link
    assert _off_ledges(grid, link, Button.UP | Button.LEFT) == Button.UP
    assert _off_ledges(grid, link, Button.UP | Button.RIGHT) == Button.UP | Button.RIGHT
    assert _off_ledges(grid, link, Button.LEFT) == Button.LEFT  # a hop, or not his to say
    clear = state(HOUSE_VALUES, link_x=x + 1, link_y=y).link
    assert _off_ledges(grid, clear, Button.UP | Button.LEFT) == Button.UP | Button.LEFT


def test_the_navigator_waits_when_there_is_no_grid() -> None:
    grid = room(OPEN)
    game = WalkGame(walls_of(grid, NavGrid(grid)), start=at(1, 1))
    navigator = Navigator(at(7, 1))
    assert navigator.update(GameState.read(game), None) is Button.NONE
    assert navigator.reason == "waiting until Link can move" and not navigator.done
    run(game, navigator, grid)
    assert navigator.outcome is Outcome.ARRIVED


def test_leaving_the_room_interrupts_the_navigator() -> None:
    from alttp_bot import memory_map as mm

    grid = room(OPEN)
    game = WalkGame(start=at(1, 1))
    navigator = Navigator(at(7, 1))
    game.step(navigator.update(GameState.read(game), grid))
    game.values = {mm.ROOM: 0x0055}
    assert navigator.update(GameState.read(game), grid) is Button.NONE
    assert navigator.outcome is Outcome.INTERRUPTED


class FixedTiles(TileReader):
    """A tile reader that always gives the same grid."""

    def __init__(self, grid: TileGrid) -> None:
        super().__init__()
        self.fixed = grid

    def update(self, emulator: object, state: GameState) -> TileGrid | None:
        return self.fixed


def test_go_to_steps_the_game_until_link_is_there() -> None:
    grid = room(WALLED)
    game = WalkGame(walls_of(grid, NavGrid(grid)), start=at(1, 1))
    seen: list[int] = []
    result = go_to(
        game,
        *at(9, 1),
        FixedTiles(grid),
        on_frame=lambda game_state, held, nav: seen.append(nav.plans),
    )
    assert result.arrived and result.target == at(9, 1)
    assert len(seen) == game.frame and set(seen) == {1}
    nowhere = go_to(
        WalkGame(walls_of(room(GAPS), NavGrid(room(GAPS))), start=at(1, 1)),
        *at(5, 1),
        FixedTiles(room(GAPS)),
    )
    assert nowhere.outcome is Outcome.UNREACHABLE and not nowhere.arrived


def test_the_path_finding_scenarios_are_registered() -> None:
    assert {"find_house_chest", "cross_castle_west", "climb_to_hall_landing"} <= set(SCENARIOS)
    assert callable(finding(Trace(), lambda reach, things: None))


PIT_BELOW_WALL = """
##############
#....####....#
#....####....#
#....OOOO....#
#............#
##############
"""

PIT_ABOVE_WALL = """
##############
#............#
#....OOOO....#
#....####....#
#....####....#
##############
"""


def test_the_top_of_the_body_may_pass_over_a_pits_edge_and_the_feet_may_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue 45: in the cave on the lake's south shore Link walks below its pits
    with his head over them, and falls in walking above them. Only rooms like it
    allow it: elsewhere a hit there throws him in."""
    assert 0x0123 in pathfinding.PIT_EDGE_ROOMS and ROOM not in pathfinding.PIT_EDGE_ROOMS
    below = room(PIT_BELOW_WALL)
    assert NavGrid(below).plan(place(1, 3), at(11, 3)) is None
    monkeypatch.setattr(pathfinding, "PIT_EDGE_ROOMS", frozenset({ROOM}))
    route = NavGrid(below).plan(place(1, 3), at(11, 3))
    assert route is not None and route.waypoints[-1] == at(11, 3)
    assert NavGrid(below, Costs(pit_edge=None)).plan(place(1, 3), at(11, 3)) is None
    straight = NavGrid(room(PIT_BELOW_WALL.replace("OOOO", "...."))).plan(place(1, 3), at(11, 3))
    assert straight is not None and route.frames > straight.frames
    assert NavGrid(room(PIT_ABOVE_WALL)).plan(place(1, 1), at(11, 1)) is None


HOLE_IN_THE_FLOOR = """
##############
#............#
#............#
#............#
#....OOOO....#
#....OOOO....#
#....OOOO....#
#....OOOO....#
#............#
#............#
#............#
##############
"""


@pytest.mark.parametrize(
    ("column", "way", "back", "goal"),
    [
        (6, Button.DOWN, Button.UP, (11, 9)),  # right into it: step back
        (4, Button.DOWN | Button.RIGHT, Button.UP | Button.LEFT, (11, 9)),
        (6, Button.RIGHT, Button.RIGHT, (11, 9)),  # along its edge: walk on
        (6, Button.DOWN, Button.DOWN, (6, 4)),  # it is where he is to go
    ],
)
def test_a_pits_edge_is_walked_along_but_not_over(
    column: int, way: Button, back: Button, goal: tuple[int, int]
) -> None:
    """After Moldorm, on the way to the crystal, Link walked on into the hole in its floor."""
    grid = room(HOLE_IN_THE_FLOOR)
    nav = Navigator(at(*goal), 0)
    x, y = at(column, 2)
    nav._walking = way
    caught = state(link_x=x, link_y=y, link_state=mm.LINK_PIT, pit_fall=1)
    assert nav.update(caught, grid) == back
    assert nav.update(caught, grid) == back  # and goes on that way


def test_the_plain_grid_is_built_once_for_each_grid() -> None:
    grid = room(HAZARDS)
    nav = pathfinding.plain_grid(grid)
    assert pathfinding.plain_grid(grid) is nav
    other = room(HAZARDS.replace("OO", ".."))
    assert pathfinding.plain_grid(other) is not nav
    assert nav.plan(place(1, 7), at(11, 7)) == NavGrid(grid).plan(place(1, 7), at(11, 7))


def test_where_a_hit_left_link_over_a_pits_edge_is_near_what_he_can_reach() -> None:
    """Issue 45: thrown against a pit, Link stands with part of his body over it,
    where the search never walks; the ways from there are still his."""
    nav = NavGrid(room(HAZARDS))
    x, y = at(3, 1)[0] + 4, at(3, 1)[1]  # his right edge over the pit's left column
    assert not nav.standable(x, y)
    reach = nav.reach(place(1, 7))
    assert not reach.can_reach(x, y) and reach.comes_near(x, y)


def test_the_lightning_at_the_towers_door_is_walked_through_in_the_cape() -> None:
    lightning = sprite(0, 0x40, 2040, 1628)
    assert len(sprite_boxes(state({**HOUSE_VALUES, **lightning}))) == 1
    assert sprite_boxes(state({**HOUSE_VALUES, **lightning}, cloaked=1)) == ()


def test_from_where_he_cannot_stand_link_goes_to_the_nearest_ground() -> None:
    """Thrown part way over deep water, he is out of it by the shortest way, not
    by the one that is a little shorter in all and falls in."""
    nav = NavGrid(room(HAZARDS))
    x, y = at(3, 1)[0] + 4, at(3, 1)[1]
    assert not nav.standable(x, y)
    apart = []
    for node, cost in nav._near(x, y, 0):
        px, py = nav._point(node)
        apart.append((cost, max(abs(px - x), abs(py - y))))
    assert min(apart)[1] == min(far for _, far in apart)  # the nearest is the cheapest
    assert all(cost >= 8 * far for cost, far in apart)  # and going further costs dear
    route = nav.plan((x, y, 0), at(11, 7))
    assert route is not None
