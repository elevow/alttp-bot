"""Finding exits on rooms drawn by hand, and going through one on the made-up walking game."""

from collections.abc import Sequence

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button
from alttp_bot.gamestate import GameState, Plane, Position
from alttp_bot.pathfinding import SWIMMING, NavGrid, Reach
from alttp_bot.rooms import Door, RoomFlags, RoomObjects, Side
from alttp_bot.scenarios import CASTLE_TOUR, SCENARIOS, TOUR, Through
from alttp_bot.tiles import ROOM_TILES, Terrain, TileGrid, room_grid
from alttp_bot.transitions import (
    Arrival,
    Crossing,
    Entrances,
    Exit,
    ExitKind,
    find_exits,
    way_back,
    whirlpool,
)
from alttp_bot.world import Clear
from dumps import OUTSIDE_VALUES, state
from walkgame import WalkGame

ROOM = 0x0104
X0, Y0 = 2048, 8192  # the room's top left corner
WALL, FLOOR, PIT, DOORWAY, WAY_OUT = 0x01, 0x00, 0x20, 0x80, 0x8E


def at(column: int, row: int) -> tuple[int, int]:
    """Link's position with his body's top left on a tile."""
    return X0 + 8 * column, Y0 + 8 * row - 8


def carve(tiles: bytearray, columns: range, rows: range, tile: int) -> None:
    for row in rows:
        for column in columns:
            tiles[row * ROOM_TILES + column] = tile


def the_room() -> tuple[TileGrid, RoomObjects]:
    """A room with a door outdoors, a door to the next room, an inner door, stairs and a pit."""
    tiles = bytearray([WALL]) * (ROOM_TILES * ROOM_TILES)
    carve(tiles, range(8, 44), range(40, 59), FLOOR)
    carve(tiles, range(31, 33), range(59, 64), WAY_OUT)  # south, to outdoors
    carve(tiles, range(8), range(49, 51), DOORWAY)  # west, to the next room
    carve(tiles, range(31, 33), range(36, 40), DOORWAY)  # north, to a back room
    carve(tiles, range(28, 36), range(30, 36), FLOOR)  # the back room, part of this room
    carve(tiles, range(20, 22), range(38, 39), 0x38)  # a staircase in the north wall
    carve(tiles, range(20, 22), range(39, 40), 0x30)
    carve(tiles, range(40, 42), range(50, 52), PIT)
    grid = room_grid(ROOM, bytes(tiles), bytes([0x1C]) * len(tiles))

    def position(x: int, y: int) -> Position:
        return Position(Plane.UNDERWORLD, X0 + x, Y0 + y)

    doors = (
        Door(0, 0x00, Side.SOUTH, 0, position(256, 480), True),
        Door(1, 0x00, Side.WEST, 0, position(56, 400), True),
        Door(2, 0x00, Side.NORTH, 0, position(256, 320), True),
    )
    return grid, RoomObjects(ROOM, doors, (), (), (), (), RoomFlags(0))


def reach_from(grid: TileGrid, column: int, row: int) -> Reach:
    return NavGrid(grid).reach((*at(column, row), 0))


def rom_with(doors: Sequence[tuple[int, int]]) -> bytes:
    """A ROM that is blank but for some doorways, each an area and the game's index."""
    rom = bytearray(mm.ROM_ENTRANCE_BLOCKS[0] + mm.ROM_ENTRANCE_BLOCKS[1])
    areas, blocks = mm.ROM_ENTRANCE_AREAS, mm.ROM_ENTRANCE_BLOCKS
    # An area no test uses, so the blank entries are in nobody's way.
    rom[areas[0] : areas[0] + areas[1]] = b"\x7f\x00" * (areas[1] // 2)
    for index, (area, where) in enumerate(doors):
        rom[areas[0] + index * 2 : areas[0] + index * 2 + 2] = area.to_bytes(2, "little")
        rom[blocks[0] + index * 2 : blocks[0] + index * 2 + 2] = where.to_bytes(2, "little")
    return bytes(rom)


def test_the_rom_table_gives_each_doorway_a_place() -> None:
    entrances = Entrances.from_rom(rom_with([(0x2C, 0x0796), (0x1B, 0x07BE)]))
    assert len(entrances.doors) == 129
    house = TileGrid(Plane.LIGHT_WORLD, 2048, 2560, 64, 64, (bytes(64 * 64),))
    castle = TileGrid(Plane.LIGHT_WORLD, 1536, 1536, 128, 128, (bytes(128 * 128),))
    # These are where the game has them: the door of Link's house and the castle's front door.
    assert entrances.doors_in(0x2C, house) == [(2224, 2800)]
    assert entrances.doors_in(0x1B, castle) == [(2032, 1776)]
    assert entrances.doors_in(0x3A, castle) == []


def test_a_room_gives_up_its_doors_stairs_and_pits() -> None:
    grid, room = the_room()
    exits = find_exits(reach_from(grid, 25, 45), state(), room)
    by_kind = {(exit_.kind, exit_.slot): exit_ for exit_ in exits}
    assert len(exits) == len(by_kind) == 4
    assert [exit_.frames for exit_ in exits] == sorted(exit_.frames for exit_ in exits)

    outdoors = by_kind[ExitKind.DOOR, 0]
    assert (outdoors.spot, outdoors.button) == (at(31, 57), Button.DOWN)
    assert outdoors.leads_to is None  # its floor says outdoors, and where is not known

    west = by_kind[ExitKind.DOOR, 1]
    assert (west.spot, west.button, west.leads_to) == (at(8, 49), Button.LEFT, "room 0103")
    assert str(west) == f"door to room 0103 at ({X0 + 56},{Y0 + 400})"

    stairs = by_kind[ExitKind.STAIRS, None]
    assert (stairs.spot, stairs.button) == (at(20, 40), Button.UP)
    assert stairs.at == (X0 + 160, Y0 + 304) and stairs.leads_to is None

    hole = by_kind[ExitKind.HOLE, None]
    assert hole.at == (X0 + 320, Y0 + 400)
    assert hole.spot in (at(38, 50), at(38, 51)) and hole.button is Button.RIGHT


def test_a_door_in_the_middle_of_a_room_is_not_an_exit() -> None:
    grid, room = the_room()
    reach = reach_from(grid, 25, 45)
    assert [door.slot for door, _ in reach.things(room).doors] == [0, 1, 2]
    assert 2 not in [exit_.slot for exit_ in find_exits(reach, state(), room)]


def test_only_exits_that_can_be_reached_are_listed() -> None:
    grid, room = the_room()
    back_room = find_exits(reach_from(grid, 30, 31), state(), room)
    assert len(back_room) == 4  # the inner door joins the two parts
    walled = bytearray(grid.layers[0])
    carve(walled, range(31, 33), range(36, 40), WALL)
    shut_in = room_grid(ROOM, bytes(walled), grid.layers[1])
    assert find_exits(reach_from(shut_in, 30, 31), state(), room) == ()


def test_doors_are_left_out_when_the_room_is_not_given() -> None:
    grid, _ = the_room()
    exits = find_exits(reach_from(grid, 25, 45), state())
    assert sorted(exit_.kind.value for exit_ in exits) == ["hole", "stairs"]


def the_area() -> TileGrid:
    """Open ground that runs off the top of an area, with a hut and a hole in it."""
    tiles = bytearray([WALL]) * (64 * 64)
    carve(tiles, range(10, 31), range(31), FLOOR)
    carve(tiles, range(18, 24), range(8, 12), WALL)  # the hut; its door is blocks (10, 5)
    carve(tiles, range(26, 28), range(20, 22), PIT)
    return TileGrid(Plane.LIGHT_WORLD, X0, Y0, 64, 64, (bytes(tiles),))


def test_an_area_gives_up_its_edges_doorways_and_holes() -> None:
    grid, outside = the_area(), state(OUTSIDE_VALUES)
    entrances = Entrances.from_rom(rom_with([(0x2C, 5 * 0x80 + 10 * 2), (0x2C, 0x1F00)]))
    exits = find_exits(reach_from(grid, 12, 20), outside, None, entrances)
    by_kind = {exit_.kind: exit_ for exit_ in exits}
    assert len(exits) == 3  # the second doorway is in the rock, out of reach

    edge = by_kind[ExitKind.EDGE]
    assert edge.button is Button.UP and edge.spot[1] == Y0 - 8
    assert X0 + 80 <= edge.spot[0] <= X0 + 232

    door = by_kind[ExitKind.ENTRANCE]
    assert (door.at, door.spot, door.button) == (
        (X0 + 160, Y0 + 80),
        (X0 + 168, Y0 + 88),
        Button.UP,
    )
    assert door.leads_to is None

    assert by_kind[ExitKind.HOLE].at == (X0 + 208, Y0 + 160)
    # Without the ROM's tables the doorway is not known.
    kinds = [exit_.kind for exit_ in find_exits(reach_from(grid, 12, 20), outside)]
    assert sorted(kind.value for kind in kinds) == ["edge", "hole"]


def test_a_doorway_at_the_foot_of_an_alley_is_walked_down_into() -> None:
    # The tavern's back door: an alley runs into the building from the north,
    # and there is nowhere below the doorway to stand.
    tiles = bytearray(the_area().layers[0])
    carve(tiles, range(18, 25), range(6, 15), WALL)
    carve(tiles, range(19, 21), range(6, 11), FLOOR)
    grid = TileGrid(Plane.LIGHT_WORLD, X0, Y0, 64, 64, (bytes(tiles),))
    entrances = Entrances.from_rom(rom_with([(0x2C, 4 * 0x80 + 9 * 2)]))
    exits = find_exits(reach_from(grid, 12, 20), state(OUTSIDE_VALUES), None, entrances)
    (door,) = [exit_ for exit_ in exits if exit_.kind is ExitKind.ENTRANCE]
    assert (door.at, door.spot, door.button) == (
        (X0 + 144, Y0 + 64),
        (X0 + 152, Y0 + 64),
        Button.DOWN,
    )


def test_a_hole_below_a_ledge_is_jumped_into() -> None:
    # Kakariko's well: the hole is at the foot of a cliff, walled round, and
    # Link jumps off the ledge at the top into it.
    tiles = bytearray(the_area().layers[0])
    carve(tiles, range(10, 31), range(22, 31), WALL)
    carve(tiles, range(12, 14), range(22, 23), 0x29)  # a ledge jumped off southward
    carve(tiles, range(12, 14), range(27, 29), PIT)
    grid = TileGrid(Plane.LIGHT_WORLD, X0, Y0, 64, 64, (bytes(tiles),))
    exits = find_exits(reach_from(grid, 12, 10), state(OUTSIDE_VALUES))
    well = (X0 + 96, Y0 + 216)
    (hole,) = [exit_ for exit_ in exits if exit_.kind is ExitKind.HOLE and exit_.at == well]
    assert (hole.spot, hole.button) == (at(12, 20), Button.DOWN)
    # A ledge that is jumped off the other way does not lead into it.
    carve(tiles, range(12, 14), range(22, 23), 0x28)
    grid = TileGrid(Plane.LIGHT_WORLD, X0, Y0, 64, 64, (bytes(tiles),))
    exits = find_exits(reach_from(grid, 12, 10), state(OUTSIDE_VALUES))
    assert well not in [exit_.at for exit_ in exits if exit_.kind is ExitKind.HOLE]


def test_an_edge_split_by_rock_is_two_exits() -> None:
    tiles = bytearray(the_area().layers[0])
    carve(tiles, range(19, 23), range(4), WALL)
    grid = TileGrid(Plane.LIGHT_WORLD, X0, Y0, 64, 64, (bytes(tiles),))
    exits = find_exits(reach_from(grid, 12, 20), state(OUTSIDE_VALUES))
    edges = [exit_ for exit_ in exits if exit_.kind is ExitKind.EDGE]
    assert len(edges) == 2 and all(exit_.button is Button.UP for exit_ in edges)
    assert edges[0].at[0] < X0 + 152 < X0 + 184 <= edges[1].at[0] or edges[1].at[0] < edges[0].at[0]


# --- going through, on the made-up game ---

OPEN_ROOM = range(1, 9)


def small_room() -> tuple[TileGrid, list[tuple[int, int, int, int]]]:
    tiles = bytearray([WALL]) * (ROOM_TILES * ROOM_TILES)
    carve(tiles, OPEN_ROOM, OPEN_ROOM, FLOOR)
    grid = room_grid(ROOM, bytes(tiles), bytes([0x1C]) * len(tiles))
    walls = [
        (X0 + 8 * (index % ROOM_TILES), Y0 + 8 * (index // ROOM_TILES), 8, 8)
        for index, tile in enumerate(tiles)
        if tile == WALL and index // ROOM_TILES < 12 and index % ROOM_TILES < 12
    ]
    return grid, walls


def door_down(leads_to: str | None = None) -> Exit:
    return Exit(ExitKind.DOOR, at(4, 5), 0, Button.DOWN, 20, (X0 + 40, Y0 + 80), leads_to, 0)


def test_a_crossing_walks_to_the_exit_pushes_through_and_waits_for_the_new_room() -> None:
    grid, walls = small_room()
    game = WalkGame(walls, start=at(1, 1))
    crossing = Crossing(door_down("room 0114"))
    held: list[Button] = []
    through = 0
    for _ in range(400):
        if game.py > at(4, 5)[1] + 4 and not through:
            through = game.frame
            game.values[mm.ROOM] = 0x0114  # the game has taken Link into the next room
            game.frozen = 30
        buttons = crossing.update(GameState.read(game), grid if game.frozen < 10 else None)
        if crossing.done:
            break
        held.append(buttons)
        game.step(buttons)
    arrival = crossing.arrival(GameState.read(game))
    assert arrival.arrived and arrival.as_expected and arrival.problem is None
    assert (arrival.left, arrival.place) == ("room 0104", "room 0114")
    assert held[through - 1] is Button.DOWN  # it was pushing through when the room changed
    assert set(held[through:]) == {Button.NONE}  # and let go while the new room came in
    assert game.frame >= through + 30  # it waited until Link could be moved again
    assert "room 0104 to room 0114 by the door" in str(arrival)


def test_arriving_somewhere_other_than_expected_is_told_apart() -> None:
    there = state(room=0x0001)
    arrival = Arrival(door_down("room 0114"), "room 0104", there, 100)
    assert arrival.arrived and not arrival.as_expected
    assert Arrival(door_down(), "room 0104", there, 100).as_expected  # nothing was expected


def test_a_crossing_gives_up_when_pushing_does_nothing() -> None:
    grid, walls = small_room()
    game = WalkGame(walls, start=at(4, 5))
    crossing = Crossing(door_down())
    for _ in range(600):
        game.step(crossing.update(GameState.read(game), grid))
        if crossing.done:
            break
    arrival = crossing.arrival(GameState.read(game))
    assert not arrival.arrived and not arrival.as_expected
    assert arrival.problem == "pushed at it for 300 frames and nothing happened"
    assert str(arrival).startswith("did not get through the door at")


def test_a_crossing_reports_an_exit_it_cannot_walk_to() -> None:
    grid, walls = small_room()
    game = WalkGame(walls, start=at(1, 1))
    far = Exit(ExitKind.STAIRS, at(30, 30), 0, Button.UP, 0, (0, 0))
    crossing = Crossing(far)
    game.step(crossing.update(GameState.read(game), grid))
    assert crossing.done and crossing.problem is not None
    assert crossing.problem.startswith("could not get to it")


def test_an_exit_in_deep_water_is_swum_to_only_when_the_costs_allow_it() -> None:
    grid, walls = small_room()
    tiles = bytearray(grid.layers[0])
    carve(tiles, range(1, 10), range(4, 10), 0x08)
    grid = room_grid(ROOM, bytes(tiles), bytes([0x1C]) * len(tiles))
    assert grid.terrain_at(*at(4, 6)) is Terrain.DEEP_WATER
    afloat = Exit(ExitKind.EDGE, at(4, 6), 0, Button.DOWN, 20, at(4, 6))
    dry = Crossing(afloat)
    dry.update(GameState.read(WalkGame(walls, start=at(1, 1))), grid)
    assert dry.done and (dry.problem or "").startswith("could not get to it")
    game = WalkGame(walls, start=at(1, 1))
    wet = Crossing(afloat, costs=SWIMMING)
    for _ in range(200):
        buttons = wet.update(GameState.read(game), grid)
        if wet.done or wet.reason.startswith("going through"):
            break
        game.step(buttons)
    assert not wet.done
    # It need not be on the pixel, where he drifts.
    assert max(abs(game.px - afloat.spot[0]), abs(game.py - afloat.spot[1])) <= 6


class SwimGame(WalkGame):
    """Water, where Link gathers way slowly and drifts on for some 20 pixels."""

    def __init__(self, start: tuple[int, int], way: tuple[float, float] = (0, 0)) -> None:
        super().__init__(start=start)
        self.fx, self.fy = map(float, start)
        self.way = way

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        for _ in range(frames):
            super().step(Button.NONE)
            h = (Button.RIGHT in buttons) - (Button.LEFT in buttons)
            v = (Button.DOWN in buttons) - (Button.UP in buttons)
            self.way = (self.way[0] * 0.95 + h * 0.05, self.way[1] * 0.95 + v * 0.05)
            self.fx, self.fy = self.fx + self.way[0], self.fy + self.way[1]
            self.px, self.py = round(self.fx), round(self.fy)


def test_link_steers_into_a_whirlpool_though_he_drifts() -> None:
    grid = room_grid(ROOM, bytes([0x08]) * ROOM_TILES**2, bytes([0x1C]) * ROOM_TILES**2)
    x, y = at(30, 30)
    pool = (x + 2, y + 14)
    assert whirlpool(pool, NavGrid(grid).reach((*at(10, 30), 0))) is None  # no way but to swim
    found = whirlpool(pool, NavGrid(grid, SWIMMING).reach((*at(10, 30), 0)))
    assert found is not None and (found.spot, found.at) == ((x, y), pool)
    # He comes at it fast from each side, and has to end up over it and stay there.
    for way in ((1.0, 0.0), (-1.0, 0.7), (0.0, 1.0), (0.7, -0.7)):
        game = SwimGame((round(x - 40 * way[0]), round(y - 40 * way[1])), way)
        crossing = Crossing(found, costs=SWIMMING)
        # The whirlpool itself is in the boxes to avoid, and does not put him off.
        own = [(pool[0] - 4, pool[1] - 8, 20, 20)]
        off = []
        for _ in range(400):
            game.step(crossing.update(GameState.read(game), grid, own))
            if crossing.reason.startswith("going through"):
                off.append(max(abs(game.px - x), abs(game.py - y)))
        assert len(off) > 200 and max(off[60:200]) <= 5, way
    assert way_back(Arrival(found, "overworld 35", state(), 100), [found]) is None


def test_the_mirrors_portal_is_stepped_off_and_onto_again() -> None:
    """The mirror puts Link down on it, and it takes him only once he has been off it."""
    grid, walls = small_room()
    game = WalkGame(walls, start=at(5, 5))
    spot = at(5, 5)
    crossing = Crossing(Exit(ExitKind.PORTAL, spot, 0, Button.NONE, 0, spot))
    away = []
    for _ in range(280):
        game.step(crossing.update(GameState.read(game), grid, [(*spot, 16, 24)]))
        away.append(max(abs(game.px - spot[0]), abs(game.py - spot[1])))
    assert max(away[:35]) <= 1 and max(away) >= 16  # it waits on it, then goes well off
    off = away.index(max(away))
    assert min(away[off:]) <= 1  # and comes back
    assert way_back(Arrival(crossing.exit, "overworld 1B", state(), 100), [crossing.exit]) is None


def test_link_stops_on_a_warp_tile_and_walks_on_to_any_other_exit() -> None:
    """At a walk he was over the desert's warp tile and off it, and it did nothing."""
    for tile, stops in ((0x4B, True), (FLOOR, False)):
        tiles = bytearray([WALL]) * (ROOM_TILES * ROOM_TILES)
        carve(tiles, OPEN_ROOM, OPEN_ROOM, tile)
        grid = room_grid(ROOM, bytes(tiles), bytes([0x1C]) * len(tiles))
        game = WalkGame(small_room()[1], start=at(5, 5))
        crossing = Crossing(Exit(ExitKind.PASSAGE, at(5, 5), 0, Button.RIGHT, 0, at(5, 5)))
        pressed = [crossing.update(GameState.read(game), grid) for _ in range(5)]
        assert pressed[-1] is (Button.NONE if stops else Button.RIGHT), tile


def test_a_text_box_is_pressed_past_and_one_that_keeps_coming_back_ends_it() -> None:
    grid, walls = small_room()
    game = WalkGame(walls, start=at(1, 1))
    game.values.update({mm.MODE: mm.MODE_TEXT, mm.SUBMODE: 2})
    crossing = Crossing(door_down())
    held = [crossing.update(GameState.read(game), grid) for _ in range(16)]
    assert held[:8] == [Button.A, Button.A, *[Button.NONE] * 6] and held[8:] == held[:8]
    for _ in range(700):
        crossing.update(GameState.read(game), grid)
    assert crossing.done and crossing.problem is not None and "text box" in crossing.problem

    silent = Crossing(door_down(), talk=False)
    assert silent.update(GameState.read(game), grid) is Button.NONE
    # Told not to talk, it stops and says a text box is in the way.
    assert silent.done and silent.problem is not None and "could not get to it" in silent.problem


def test_the_way_back_is_the_near_exit_facing_the_other_way() -> None:
    came_by = Exit(ExitKind.DOOR, (0, 0), 0, Button.LEFT, 0, (0, 0))
    arrival = Arrival(came_by, "room 0104", state(), 100)
    near = Exit(ExitKind.DOOR, (0, 0), 0, Button.RIGHT, 16, (0, 0), slot=2)
    far = Exit(ExitKind.DOOR, (0, 0), 0, Button.RIGHT, 400, (0, 0), slot=1)
    other = Exit(ExitKind.DOOR, (0, 0), 0, Button.UP, 5, (0, 0), slot=0)
    assert way_back(arrival, [other, near, far]) is near
    assert way_back(arrival, [other, far]) is None
    # Out of a building is down, whichever way its door outdoors was entered.
    entered = Arrival(Exit(ExitKind.ENTRANCE, (0, 0), 0, Button.UP, 0, (0, 0)), "x", state(), 1)
    down = Exit(ExitKind.DOOR, (0, 0), 0, Button.DOWN, 20, (0, 0))
    assert way_back(entered, [near, down]) is down
    fell = Arrival(Exit(ExitKind.HOLE, (0, 0), 0, Button.UP, 0, (0, 0)), "x", state(), 1)
    assert way_back(fell, [near, down, other]) is None


def test_a_tour_leg_picks_its_exit_by_kind_door_number_or_direction() -> None:
    grid, room = the_room()
    exits = find_exits(reach_from(grid, 25, 45), state(), room)
    west = Through(ExitKind.DOOR, "room 0103", slot=1).choose(exits)
    assert west is not None and west.slot == 1
    down = Through(ExitKind.DOOR, "overworld 2C", button=Button.DOWN).choose(exits)
    assert down is not None and down.slot == 0
    assert Through(ExitKind.STAIRS, "room 0051").choose(exits) is not None
    assert Through(ExitKind.EDGE, "overworld 1B").choose(exits) is None
    assert Through(ExitKind.DOOR, "room 0105", slot=7).choose(exits) is None
    here = Through(ExitKind.DOOR, "room 0103", at=(X0 + 56, Y0 + 400)).choose(exits)
    assert here is west
    assert Through(ExitKind.DOOR, "room 0103", at=(0, 0)).choose(exits) is None


def test_the_tours_are_ten_exits_or_more_with_stairs_and_a_way_in_from_outdoors() -> None:
    legs = [leg for leg in TOUR if isinstance(leg, Through)]
    assert len(legs) == 12 and len(TOUR) == 14  # and two bushes to clear
    # Every kind of exit but a passage, the mirror, its portal and a whirlpool, which only the
    # world graph knows of.
    unseen = {ExitKind.PASSAGE, ExitKind.MIRROR, ExitKind.PORTAL, ExitKind.WHIRLPOOL}
    assert {leg.kind for leg in legs} == set(ExitKind) - unseen
    assert len({"room 0104", *(leg.arrives for leg in legs)}) == 8  # places it is in
    assert sum(isinstance(leg, Clear) for leg in TOUR) == 2
    assert SCENARIOS["tour"].state == "links_house"
    kinds = [leg.kind for leg in CASTLE_TOUR]
    assert len(CASTLE_TOUR) >= 10
    assert ExitKind.STAIRS in kinds and kinds[0] is ExitKind.ENTRANCE
    assert SCENARIOS["tour_castle"].state == "castle_door"


def test_a_passage_off_the_edge_of_a_room_with_no_door_is_an_exit() -> None:
    tiles = bytearray([WALL]) * (ROOM_TILES * ROOM_TILES)
    carve(tiles, range(8, 44), range(40, 56), FLOOR)
    carve(tiles, range(20, 24), range(56, 64), FLOOR)  # a corridor running off the bottom
    grid = room_grid(ROOM, bytes(tiles), bytes([0x1C]) * len(tiles))
    exits = find_exits(reach_from(grid, 30, 45), state())
    edges = [exit_ for exit_ in exits if exit_.kind is ExitKind.EDGE]
    assert len(edges) == 1 and edges[0].button is Button.DOWN
    assert 20 * 8 <= edges[0].at[0] - X0 < 24 * 8


def test_a_doorway_at_the_edge_of_a_room_is_not_taken_for_a_passage() -> None:
    grid, room = the_room()
    exits = find_exits(reach_from(grid, 30, 45), state(), room)
    assert not [exit_ for exit_ in exits if exit_.kind is ExitKind.EDGE]


def test_the_mirror_is_used_where_the_edge_says_until_link_is_taken_out() -> None:
    grid, walls = small_room()
    game = WalkGame(walls, start=at(1, 1))
    spot = at(4, 5)
    crossing = Crossing(Exit(ExitKind.MIRROR, spot, 0, Button.Y, 20, spot, "room 0114", 0))
    pressed = 0
    for _ in range(600):
        buttons = crossing.update(GameState.read(game), grid if game.frozen < 10 else None)
        if crossing.done:
            break
        if buttons is Button.Y:
            pressed += 1
            assert max(abs(game.px - spot[0]), abs(game.py - spot[1])) <= 8
            if pressed == 3:  # the first press was lost, as to a hit; this is the second
                game.values[mm.ROOM] = 0x0114
                game.frozen = 30
        game.step(buttons)
    arrival = crossing.arrival(GameState.read(game))
    assert arrival.arrived and arrival.as_expected and pressed == 3
