"""Room objects against the real game, in the indoor fixtures. Run with `pytest --emulator`."""

import itertools

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.control import step, wait_for_control
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.fixtures import CASTLE, load_route
from alttp_bot.gamestate import GameState
from alttp_bot.overlay import Overlay, draw_room
from alttp_bot.rooms import (
    DoorKind,
    ObjectKind,
    RoomObjects,
    Side,
    read_dungeon_items,
    read_room,
    room_events,
)
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import Terrain, TileGrid, read_grid
from alttp_bot.watch import events_in

pytestmark = [pytest.mark.needs_emulator, pytest.mark.reference]

INDOORS = (
    "links_house",
    "secret_passage",
    "castle_uncle",
    "castle_guard",
    "castle_heart",
    "castle_hall",
    "castle_west",
    "castle_throne",
)


def look(emulator: BizHawkEmulator) -> tuple[GameState, TileGrid, RoomObjects]:
    game = GameState.read(emulator)
    grid = read_grid(emulator, game)
    return game, grid, read_room(emulator, game, grid)


def at(
    emulator: BizHawkEmulator, fixtures: StateLibrary, name: str
) -> tuple[GameState, TileGrid, RoomObjects]:
    fixtures.load(emulator, name)
    return look(emulator)


def hold(emulator: BizHawkEmulator, buttons: Button, frames: int) -> list[GameState]:
    return [step(emulator, buttons) for _ in range(frames)]


def doors(room: RoomObjects) -> list[tuple[int, DoorKind, Side, int, tuple[int, int]]]:
    return [(d.slot, d.kind, d.side, d.layer, d.position.xy) for d in room.doors]


def test_everything_listed_is_where_the_tiles_say(
    emulator: BizHawkEmulator, fixtures: StateLibrary
) -> None:
    for name in INDOORS:
        game, grid, room = at(emulator, fixtures, name)
        assert room.room == game.location.room and room.flags.visited, name
        assert room.doors, name
        for door in room.doors:
            assert grid.covers(*door.position.xy), name
            # The middle of every door is doorway, and nothing in these rooms is shut.
            assert grid.terrain_at(*door.position.xy, door.layer) is Terrain.DOOR, (name, door)
            assert door.open and door.passable, (name, door)
        for chest in room.chests:
            x, y, width, height = chest.box
            corners = {
                grid.terrain_at(px, py, chest.layer)
                for px in (x, x + width - 1)
                for py in (y, y + height - 1)
            }
            assert corners == {Terrain.CHEST}, (name, chest)
            assert not chest.opened
        for thing in room.objects:
            assert thing.present and thing.kind is ObjectKind.POT, (name, thing)
            x, y, _, _ = thing.box
            assert grid.terrain_at(x, y, thing.layer) is Terrain.MOVABLE, (name, thing)
            assert grid.terrain_at(x + 15, y + 15, thing.layer) is Terrain.MOVABLE, (name, thing)
        for torch in room.torches:
            x, y, _, _ = torch.box
            assert grid.terrain_at(x, y, torch.layer) is Terrain.TORCH, (name, torch)
        # Nothing is missed: every chest, pot and torch tile belongs to something listed.
        for kind, count in (
            (Terrain.CHEST, 4 * len(room.chests)),
            (Terrain.MOVABLE, 4 * len(room.objects)),
            (Terrain.TORCH, 4 * len(room.torches)),
        ):
            assert grid.count(kind) + grid.count(kind, 1) == count, (name, kind)


def test_each_room_lists_what_is_in_it(emulator: BizHawkEmulator, fixtures: StateLibrary) -> None:
    # Checked against pictures of the game and the text picture of each room's tiles.
    _, _, house = at(emulator, fixtures, "links_house")
    assert doors(house) == [(0, DoorKind.OPEN, Side.SOUTH, 0, (2432, 8672))]
    assert [(c.slot, c.big, c.position.xy) for c in house.chests] == [(0, False, (2496, 8624))]
    assert [pot.position.xy for pot in house.pots] == [(2344, 8536), (2344, 8552), (2344, 8568)]
    assert house.torches == () and house.switches == () and house.blocks == ()

    _, _, passage = at(emulator, fixtures, "castle_heart")
    assert doors(passage) == [
        (0, DoorKind.OPEN, Side.NORTH, 0, (2688, 2888)),
        (1, DoorKind.OPEN, Side.SOUTH, 0, (2688, 3040)),
    ]
    assert [(c.slot, c.big, c.position.xy) for c in passage.chests] == [(0, False, (2944, 2912))]
    assert [pot.position.xy for pot in passage.pots] == [(2968, 2952), (2968, 2968)]
    assert [(t.slot, t.position.xy, t.lit) for t in passage.torches] == [(0, (2880, 2944), False)]
    # The same room from three other savestates reads the same, but for the quarters of
    # it Link has been in: he lands in the north half and works his way south.
    quarters = []
    for name in ("secret_passage", "castle_uncle", "castle_guard"):
        earlier = at(emulator, fixtures, name)[2]
        assert (earlier.doors, earlier.chests, earlier.objects, earlier.torches) == (
            passage.doors,
            passage.chests,
            passage.objects,
            passage.torches,
        ), name
        quarters.append(earlier.flags.quadrants)
    assert quarters == [0xC, 0xC, 0xF] and passage.flags.quadrants == 0xF

    _, _, hall = at(emulator, fixtures, "castle_hall")
    assert doors(hall) == [
        (0, DoorKind.OPEN, Side.WEST, 0, (568, 3336)),
        (1, DoorKind.OPEN, Side.EAST, 0, (968, 3336)),
        (2, DoorKind.OPEN, Side.SOUTH, 0, (768, 3528)),
        (3, DoorKind.OPEN, Side.WEST, 0, (544, 3208)),
    ]
    assert hall.chests == () and hall.objects == () and hall.torches == ()

    _, _, west = at(emulator, fixtures, "castle_west")
    assert doors(west) == [
        (0, DoorKind.OPEN, Side.NORTH, 1, (384, 3144)),
        (1, DoorKind.OPEN, Side.EAST, 1, (456, 3336)),
        (2, DoorKind.OPEN, Side.EAST, 0, (480, 3208)),
        (3, DoorKind.OPEN, Side.SOUTH, 0, (384, 3552)),
    ]
    assert [pot.position.xy for pot in west.pots] == [(448, 3136), (304, 3136)]

    _, _, throne = at(emulator, fixtures, "castle_throne")
    assert doors(throne) == [(0, DoorKind.OPEN, Side.NORTH, 0, (768, 2608))]


def test_opening_the_chest_is_tracked(emulator: BizHawkEmulator, fixtures: StateLibrary) -> None:
    _, grid, before = at(emulator, fixtures, "links_house")
    chest = before.chests[0]
    assert not chest.opened and before.unopened_chests == (chest,)
    assert before.flags.chests_opened == ()

    states = hold(emulator, Button.DOWN, 70) + hold(emulator, Button.RIGHT, 50)
    states += hold(emulator, Button.UP, 30)
    game, _, there = look(emulator)
    assert there == before  # walking about changes nothing in the room
    # Link is right under the chest, facing it.
    assert game.link.position.x - chest.position.x == 6 and game.link.body[1] == chest.box[1] + 16

    readings = [there]
    for buttons in [Button.A] * 2 + [Button.NONE] * 10:
        states.append(step(emulator, buttons))
        readings.append(look(emulator)[2])
    events = [e for a, b in itertools.pairwise(readings) for e in room_events(a, b)]
    assert events == [{"kind": "chest_opened", "chest": 0, "big": False}]
    _, grid, after = look(emulator)
    assert after.chests[0].opened and after.unopened_chests == ()
    assert after.flags.chests_opened == (0,)
    assert grid.count(Terrain.CHEST) == 0 and grid.solid_at(*chest.position.xy)  # still in the way
    assert after.doors == before.doors and after.objects == before.objects

    # What came out of it is read from the inventory, not assumed.
    states.append(wait_for_control(emulator))
    items = [e for e in events_in(states) if e["kind"] == "item"]
    assert len(items) == 1 and items[0]["item"] == "lamp"
    assert look(emulator)[2] == after


def test_lifting_a_pot_is_tracked(emulator: BizHawkEmulator, fixtures: StateLibrary) -> None:
    _, grid, before = at(emulator, fixtures, "links_house")
    assert len(before.pots) == 3
    hold(emulator, Button.DOWN, 40)
    hold(emulator, Button.LEFT, 70)
    hold(emulator, Button.UP, 40)
    game, _, there = look(emulator)
    bottom = there.pots[2]
    assert there == before
    assert game.link.position.x == bottom.position.x and game.link.body[1] == bottom.box[1] + 16

    hold(emulator, Button.A, 2)
    carrying = hold(emulator, Button.NONE, 40)[-1]
    assert [s.name for s in carrying.sprites if s.state == mm.SPRITE_CARRIED] == ["thrown item"]
    _, grid, lifted = look(emulator)
    assert room_events(there, lifted) == [{"kind": "object_gone", "object": 2, "type": "pot"}]
    assert [pot.slot for pot in lifted.pots] == [0, 1]
    assert [(t.slot, t.present) for t in lifted.objects] == [(0, True), (1, True), (2, False)]
    assert grid.box_is_safe(bottom.box)  # where it stood is floor now
    assert lifted.chests == before.chests and lifted.flags == before.flags


def test_a_door_leads_to_the_room_on_that_side(
    emulator: BizHawkEmulator, fixtures: StateLibrary
) -> None:
    hall_game, _, hall = at(emulator, fixtures, "castle_hall")
    door = hall.door(3)
    assert door is not None and door.side is Side.WEST and door.kind is DoorKind.OPEN
    nearest = [hall_game.link.position.distance_to(door.position)]
    for buttons in load_route(CASTLE).between("castle_hall", "castle_west"):
        game = step(emulator, buttons)
        if game.location.room == hall.room and game.in_play:
            nearest.append(game.link.position.distance_to(door.position))
    # Link went through that door: he passed within a few pixels of its middle.
    assert min(nearest) < 24
    game, _, west = look(emulator)
    assert game.location.room == hall.room - 1  # the room to the west
    # He came out of the door in the east wall of the next room, on the same layer.
    arrived = min(west.doors, key=lambda d: d.position.distance_to(game.link.position))
    assert (arrived.slot, arrived.side, arrived.layer) == (2, Side.EAST, game.link.layer)
    assert arrived.position.distance_to(game.link.position) < 32
    assert arrived.position.y == door.position.y  # the two halves of one doorway line up


def test_dungeon_items_in_the_castle(emulator: BizHawkEmulator, fixtures: StateLibrary) -> None:
    game, _, _ = at(emulator, fixtures, "castle_hall")
    assert game.location.dungeon == mm.DUNGEON_HYRULE_CASTLE
    held = read_dungeon_items(emulator, mm.DUNGEON_HYRULE_CASTLE)
    assert (held.small_keys, held.big_key, held.map, held.compass) == (0, False, False, False)
    assert held.small_keys == game.inventory.keys
    assert read_dungeon_items(emulator, mm.DUNGEON_EASTERN_PALACE).small_keys == 0


def test_the_room_overlay_draws_on_the_real_game(
    emulator: BizHawkEmulator, fixtures: StateLibrary
) -> None:
    game, _, room = at(emulator, fixtures, "castle_heart")
    overlay = Overlay(emulator.bridge, ["hitboxes"])
    plain = emulator.screenshot(overlay=True)
    draw_room(overlay, game, room)
    overlay.flush()
    assert emulator.screenshot(overlay=True) != plain
    overlay.clear()
    assert emulator.screenshot(overlay=True) == plain
