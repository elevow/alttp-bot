"""Room objects, on memory built by hand from values the real game held."""

from collections.abc import Sequence

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button, MemoryRange
from alttp_bot.overlay import CYAN, WHITE, YELLOW, Overlay, draw_room
from alttp_bot.rooms import (
    ROOM_RANGES,
    DoorKind,
    ObjectKind,
    RoomFlags,
    Side,
    door_kind,
    object_kind,
    read_dungeon_items,
    read_room,
    room_events,
)
from alttp_bot.tiles import LOWER, ROOM_TILES, UPPER, TileGrid, room_grid
from dumps import HOUSE, OUTSIDE_VALUES, state

HOUSE_ROOM = 0x0104
X, Y = 2048, 8192  # the top left of the house's room


class Memory:
    """An emulator that only answers reads, from values given by address."""

    def __init__(self) -> None:
        self.data: dict[int, int] = {}

    def put(self, address: int, data: bytes) -> None:
        for offset, byte in enumerate(data):
            self.data[address + offset] = byte

    def words(self, entry: mm.Entry, *values: int) -> None:
        for index, value in enumerate(values):
            self.put(entry.address + index * entry.size, value.to_bytes(entry.size, "little"))

    def read(self, address: int, length: int) -> bytes:
        return bytes(self.data.get(address + offset, 0) for offset in range(length))

    def read_many(self, ranges: Sequence[MemoryRange]) -> list[bytes]:
        return [self.read(*block) for block in ranges]

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        raise AssertionError("reading a room must not run the game")


def tilemap(column: int, row: int, lower: bool = False, flag: bool = False) -> int:
    return (row * 64 + column) * 2 | (0x2000 if lower else 0) | (0x8000 if flag else 0)


def torch_table(*rooms: tuple[int, tuple[int, ...]]) -> bytes:
    words: list[int] = []
    for room, places in rooms:
        words += [room, *places, 0xFFFF]
    words.append(0xFFFF)
    return b"".join(word.to_bytes(2, "little") for word in words)


def house_memory() -> Memory:
    """Link's house as the game holds it: a door, a chest and three pots."""
    memory = Memory()
    memory.words(mm.DOOR_COUNT, 2)
    memory.words(mm.DOOR_TYPES, 0x0000)
    memory.words(mm.DOOR_TILEMAPS, 0x1D5C)
    memory.words(mm.DOOR_SIDES, 1)
    memory.words(mm.DOORS_OPEN, 0x0F00)
    memory.words(mm.CHEST_COUNT, 2)
    memory.words(mm.CHEST_TILEMAPS, 0x1B70)
    memory.words(mm.OBJECT_COUNT, 6)
    memory.words(mm.OBJECT_VALUES, 0x1111, 0x1111, 0x1111)
    memory.words(mm.OBJECT_TILEMAPS, 0x15CA, 0x16CA, 0x17CA)
    memory.put(mm.ROOM_TORCHES[0], torch_table((0x0043, (0x03AA, 0x03B6))))
    memory.words(mm.ROOM_FLAGS.at(HOUSE_ROOM), 0x0002)
    return memory


def grid(
    upper: dict[tuple[int, int], int], lower: dict[tuple[int, int], int] | None = None
) -> TileGrid:
    layers = []
    for tiles in (upper, lower or {}):
        data = bytearray(ROOM_TILES * ROOM_TILES)
        for (column, row), tile in tiles.items():
            data[row * ROOM_TILES + column] = tile
        layers.append(bytes(data))
    return room_grid(HOUSE_ROOM, *layers)


HOUSE_GRID = grid({(37, 43): 0x70, (37, 45): 0x71, (37, 47): 0x72, (56, 54): 0x58})


def test_door_types_have_kinds() -> None:
    assert [door_kind(kind) for kind in (0x00, 0x02, 0x40)] == [DoorKind.OPEN] * 3
    assert door_kind(0x0A) is DoorKind.EXIT and door_kind(0x12) is DoorKind.EXIT
    assert door_kind(0x1C) is DoorKind.SMALL_KEY and door_kind(0x22) is DoorKind.SMALL_KEY
    assert door_kind(0x1E) is DoorKind.BIG_KEY
    assert door_kind(0x18) is DoorKind.SHUTTER and door_kind(0x44) is DoorKind.SHUTTER
    assert door_kind(0x36) is DoorKind.TRAP and door_kind(0x38) is DoorKind.TRAP
    assert door_kind(0x2E) is DoorKind.BOMBABLE
    assert door_kind(0x16) is DoorKind.MARKER
    assert door_kind(0x1D) is DoorKind.SMALL_KEY  # the lowest bit is not part of the type
    assert door_kind(0x66) is DoorKind.OTHER


def test_object_values_have_kinds() -> None:
    assert object_kind(0x1111) is ObjectKind.POT and object_kind(0x1212) is ObjectKind.POT
    assert object_kind(0x1010) is ObjectKind.HEAVY_POT
    assert [object_kind(value) for value in range(6)] == [ObjectKind.BLOCK] * 6
    assert object_kind(0x2020) is ObjectKind.ROCK
    assert object_kind(0x4040) is ObjectKind.PEG
    assert object_kind(0x3333) is ObjectKind.BOMBABLE_FLOOR
    assert object_kind(0x9999) is ObjectKind.OTHER


def test_the_doors_are_read_when_the_count_has_been_used_for_something_else() -> None:
    memory = house_memory()
    memory.words(mm.DOOR_COUNT, 0)  # as after Link has stood in a doorway or read a text box
    room = read_room(memory, HOUSE, HOUSE_GRID)  # type: ignore[arg-type]
    assert [door.slot for door in room.doors] == [0]


def test_reading_links_house() -> None:
    room = read_room(house_memory(), HOUSE, HOUSE_GRID)  # type: ignore[arg-type]
    assert room.room == HOUSE_ROOM and room.flags.value == 0x0002

    (door,) = room.doors
    assert (door.slot, door.type, door.kind, door.side, door.layer) == (
        0,
        0x00,
        DoorKind.OPEN,
        Side.SOUTH,
        UPPER,
    )
    assert door.position.xy == (X + 48 * 8, Y + 60 * 8)  # the middle of its four tiles
    assert door.open and door.passable and room.door(0) is door and room.door(1) is None
    assert room.closed_doors == ()

    (chest,) = room.chests
    assert (chest.slot, chest.big, chest.opened) == (0, False, False)
    assert chest.box == (X + 56 * 8, Y + 54 * 8, 16, 16)
    assert room.unopened_chests == (chest,)

    assert [(pot.slot, pot.kind, pot.position.xy) for pot in room.pots] == [
        (0, ObjectKind.POT, (X + 37 * 8, Y + 43 * 8)),
        (1, ObjectKind.POT, (X + 37 * 8, Y + 45 * 8)),
        (2, ObjectKind.POT, (X + 37 * 8, Y + 47 * 8)),
    ]
    assert room.blocks == () and room.torches == () and room.switches == ()
    assert room.describe().splitlines() == [
        "room     0104, flags 0002",
        "door   0: open (00) in the south wall at (2432,8672), layer 0, open",
        "chest  0: chest at (2496,8624), closed",
        "thing  0: pot at (2344,8536)",
        "thing  1: pot at (2344,8552)",
        "thing  2: pot at (2344,8568)",
    ]
    with pytest.raises(ValueError, match="only an indoor room"):
        read_room(house_memory(), state(OUTSIDE_VALUES), HOUSE_GRID)  # type: ignore[arg-type]


def test_opening_the_chest_and_lifting_a_pot() -> None:
    memory = house_memory()
    before = read_room(memory, HOUSE, HOUSE_GRID)  # type: ignore[arg-type]

    # The chest: the room's flag is set. (The game also changes its tiles to 27.)
    memory.words(mm.ROOM_FLAGS.at(HOUSE_ROOM), 0x0012)
    opened = read_room(memory, HOUSE, HOUSE_GRID)  # type: ignore[arg-type]
    assert opened.chests[0].opened and opened.unopened_chests == ()
    assert opened.flags.chests_opened == (0,)
    assert room_events(before, opened) == [{"kind": "chest_opened", "chest": 0, "big": False}]

    # The bottom pot: its tile turns to floor, and the table still lists it.
    lifted_grid = grid({(37, 43): 0x70, (37, 45): 0x71, (56, 54): 0x27})
    lifted = read_room(memory, HOUSE, lifted_grid)  # type: ignore[arg-type]
    assert [pot.slot for pot in lifted.pots] == [0, 1]
    assert [(thing.slot, thing.present) for thing in lifted.objects] == [
        (0, True),
        (1, True),
        (2, False),
    ]
    assert room_events(opened, lifted) == [{"kind": "object_gone", "object": 2, "type": "pot"}]
    assert "thing  2: pot at (2344,8568), gone" in lifted.describe()
    assert room_events(lifted, lifted) == []


def dungeon_room() -> tuple[Memory, TileGrid]:
    """A made-up room with one of everything the house lacks."""
    memory = Memory()
    memory.words(mm.DOOR_COUNT, 2)  # used for other things by now: not to be trusted
    # The list ends at its first empty place; 6 is left over from a room before.
    memory.words(mm.DOOR_TYPES, 0x001C, 0x0118, 0x021E, 0x0340, 0x0416, 0, 0x0502)
    memory.words(
        mm.DOOR_TILEMAPS,
        tilemap(30, 4),
        tilemap(2, 31),
        tilemap(58, 15),
        tilemap(30, 55, lower=True),
        tilemap(10, 10),
        0,
        tilemap(20, 20),
    )
    memory.words(mm.DOOR_SIDES, 0, 2, 3, 1, 0, 0, 0)
    memory.words(mm.DOORS_OPEN, 0x4000)  # only door 1, the shutter
    memory.words(mm.CHEST_COUNT, 4)
    memory.words(mm.CHEST_TILEMAPS, tilemap(10, 20), tilemap(40, 20, flag=True), tilemap(1, 1))
    memory.words(mm.OBJECT_COUNT, 8)
    memory.words(mm.OBJECT_VALUES, 0x1010, 0x0000, 0x0000, 0x0003)
    memory.words(
        mm.OBJECT_TILEMAPS, tilemap(12, 30), tilemap(20, 30), tilemap(40, 48), tilemap(22, 34)
    )
    memory.put(
        mm.ROOM_TORCHES[0],
        torch_table(
            (0x0043, (0x03AA,)),
            (HOUSE_ROOM, (tilemap(40, 48), tilemap(44, 48, flag=True), tilemap(48, 48))),
        ),
    )
    memory.words(mm.TORCH_TIMERS.at(2), 0x40)
    memory.words(mm.ROOM_FLAGS.at(HOUSE_ROOM), 0x8C1F)
    tiles = {(12, 30): 0x70, (20, 30): 0x71, (22, 34): 0x00, (30, 40): 0x24, (8, 8): 0x3A}
    return memory, grid(tiles, {(5, 5): 0x23})


def test_reading_a_room_with_everything() -> None:
    memory, tiles = dungeon_room()
    room = read_room(memory, HOUSE, tiles)  # type: ignore[arg-type]

    assert [(d.slot, d.kind, d.side, d.layer, d.open) for d in room.doors] == [
        (0, DoorKind.SMALL_KEY, Side.NORTH, UPPER, False),
        (1, DoorKind.SHUTTER, Side.WEST, UPPER, True),
        (2, DoorKind.BIG_KEY, Side.EAST, UPPER, False),
        (3, DoorKind.OPEN, Side.SOUTH, LOWER, True),  # a plain doorway needs no flag
        (4, DoorKind.MARKER, Side.NORTH, UPPER, True),
    ]
    assert [door.slot for door in room.closed_doors] == [0, 2]
    assert not room.doors[4].passable and room.doors[3].passable

    assert [(c.slot, c.big, c.opened, c.box[2:]) for c in room.chests] == [
        (0, False, True, (16, 16)),
        (1, True, False, (32, 24)),
    ]
    assert [chest.slot for chest in room.unopened_chests] == [1]

    # Slot 2 of the object table is the first torch, so it is not listed as an object.
    assert [(t.slot, t.kind, t.present) for t in room.objects] == [
        (0, ObjectKind.HEAVY_POT, True),
        (1, ObjectKind.BLOCK, True),
        (3, ObjectKind.BLOCK, False),  # pushed away from where the room put it
    ]
    assert [pot.slot for pot in room.pots] == [0]
    assert [block.slot for block in room.blocks] == [1, 3]
    assert [(t.slot, t.lit, t.position.xy) for t in room.torches] == [
        (0, False, (X + 320, Y + 384)),
        (1, True, (X + 352, Y + 384)),  # always lit
        (2, True, (X + 384, Y + 384)),  # lit by Link, burning down
    ]
    assert sorted((s.type, s.layer, s.position.xy) for s in room.switches) == [
        (0x23, LOWER, (X + 40, Y + 40)),
        (0x24, UPPER, (X + 240, Y + 320)),
        (0x3A, UPPER, (X + 64, Y + 64)),
    ]
    text = room.describe()
    assert "room     0104, flags 8C1F, key taken, boss dead" in text
    assert "door   0: small key (1C) in the north wall at (2304,8240), layer 0, closed" in text
    assert "chest  1: big chest at (2368,8352), closed" in text
    assert "torch  1: at (2400,8576), lit" in text
    assert "switch   : tile 24 at (2288,8512)" in text


def test_a_big_chest_is_known_by_its_tiles_without_its_mark() -> None:
    """Issue 29: the Eastern Palace's big chest has no mark in the chest list on
    some seeds. Its tiles go on 16 pixels right of its corner; a small chest's
    neighbour, if any, is a chest of another slot, with tiles of another type."""
    memory, _ = dungeon_room()
    wide = {(10 + dx, 20 + dy): 0x58 for dx in range(4) for dy in range(3)}
    room = read_room(memory, HOUSE, grid(wide))  # type: ignore[arg-type]
    assert next((c.slot, c.big, c.box[2:]) for c in room.chests) == (0, True, (32, 24))
    beside = {(10, 20): 0x58, (10, 21): 0x58, (12, 20): 0x59, (12, 21): 0x59}
    room = read_room(memory, HOUSE, grid(beside))  # type: ignore[arg-type]
    assert next((c.slot, c.big) for c in room.chests) == (0, False)


def test_room_flags() -> None:
    flags = RoomFlags(0x8C2F)
    assert flags.quadrants == 0xF and flags.visited
    assert flags.chests_opened == (1,) and flags.chest_opened(1) and not flags.chest_opened(0)
    assert flags.key_taken and flags.boss_dead
    assert flags.doors_opened == (0,) and flags.door_opened(0) and not flags.door_opened(3)
    with pytest.raises(ValueError, match="doors 0 to 3"):
        flags.door_opened(4)
    blank = RoomFlags(0)
    assert not blank.visited and not blank.key_taken and not blank.boss_dead
    assert blank.chests_opened == () and blank.doors_opened == ()


def test_events_for_doors_torches_and_flags() -> None:
    memory, tiles = dungeon_room()
    before = read_room(memory, HOUSE, tiles)  # type: ignore[arg-type]

    memory.words(mm.DOORS_OPEN, 0x8000)  # the key door opens, the shutter comes down
    memory.words(mm.TORCH_TIMERS.at(0), 0xFF)
    memory.words(mm.ROOM_FLAGS.at(HOUSE_ROOM), 0x8C3F)
    after = read_room(memory, HOUSE, tiles)  # type: ignore[arg-type]
    assert room_events(before, after) == [
        {"kind": "door_opened", "door": 0, "type": "small key"},
        {"kind": "door_closed", "door": 1, "type": "shutter"},
        {"kind": "chest_opened", "chest": 1, "big": True},
        {"kind": "torch_lit", "torch": 0},
    ]
    memory.words(mm.ROOM_FLAGS.at(HOUSE_ROOM), 0x001F)
    earlier = read_room(memory, HOUSE, tiles)  # type: ignore[arg-type]
    assert room_events(earlier, after) == [
        {"kind": "chest_opened", "chest": 1, "big": True},
        {"kind": "room_key_taken"},
        {"kind": "boss_dead"},
    ]

    # Arriving somewhere is not a change to it.
    house = read_room(house_memory(), HOUSE, HOUSE_GRID)  # type: ignore[arg-type]
    elsewhere = read_room(house_memory(), state(room=0x0055), HOUSE_GRID)  # type: ignore[arg-type]
    assert room_events(house, elsewhere) == []
    assert room_events(None, house) == [] and room_events(house, None) == []


def test_dungeon_items() -> None:
    memory = Memory()
    eastern = mm.DUNGEON_EASTERN_PALACE
    memory.words(mm.DUNGEON_KEYS.at(eastern // 2), 2)
    memory.words(mm.BIG_KEYS, mm.dungeon_bit(eastern))
    memory.words(mm.COMPASSES, mm.dungeon_bit(eastern) | mm.dungeon_bit(mm.DUNGEON_HYRULE_CASTLE))
    memory.words(mm.DUNGEON, mm.NO_DUNGEON)
    memory.words(mm.KEYS, 0xFF)
    held = read_dungeon_items(memory, eastern)  # type: ignore[arg-type]
    assert (held.small_keys, held.big_key, held.map, held.compass) == (2, True, False, True)
    castle = read_dungeon_items(memory, mm.DUNGEON_HYRULE_CASTLE)  # type: ignore[arg-type]
    assert (castle.small_keys, castle.big_key, castle.map, castle.compass) == (
        0,
        False,
        False,
        True,
    )

    # Inside the dungeon, the live key count is the true one.
    memory.words(mm.DUNGEON, eastern)
    memory.words(mm.KEYS, 1)
    assert read_dungeon_items(memory, eastern).small_keys == 1  # type: ignore[arg-type]
    assert read_dungeon_items(memory, mm.DUNGEON_HYRULE_CASTLE).small_keys == 0  # type: ignore[arg-type]
    for bad in (3, 0x1C, -2):
        with pytest.raises(ValueError, match="not one of the game's dungeon numbers"):
            read_dungeon_items(memory, bad)  # type: ignore[arg-type]


def test_ranges_are_read_in_one_batch() -> None:
    assert len(ROOM_RANGES) == 11
    assert sum(length for _, length in ROOM_RANGES) < 1024


class Recorder:
    def __init__(self) -> None:
        self.requests: list[list[tuple[object, ...]]] = []

    def request(self, commands: object, timeout: float | None = None) -> list[str]:
        self.requests.append([tuple(command) for command in commands])  # type: ignore[attr-defined]
        return []


def test_overlay_marks_room_objects() -> None:
    cx, cy = HOUSE.camera
    room = read_room(house_memory(), HOUSE, HOUSE_GRID)  # type: ignore[arg-type]
    drawer = Recorder()
    overlay = Overlay(drawer)
    draw_room(overlay, HOUSE, room)
    overlay.flush()
    drawn = drawer.requests[0][1:]
    boxes = [command for command in drawn if command[0] == "draw_box"]
    texts = [command for command in drawn if command[0] == "draw_text"]
    yellow, cyan = f"{YELLOW:08X}", f"{CYAN:08X}"
    chest_left, chest_top = 2496 - cx, 8624 - cy
    assert (chest_left, chest_top, chest_left + 15, chest_top + 15, yellow, "") in [
        b[1:] for b in boxes
    ]
    assert [b[5] for b in boxes].count(yellow) == 4  # the chest and three pots
    assert [b[5] for b in boxes].count(cyan) == 1  # the open door
    assert sorted(str(t[5]) for t in texts) == ["chest 0", "door 0 open"]

    memory = house_memory()
    memory.words(mm.ROOM_FLAGS.at(HOUSE_ROOM), 0x0012)
    opened = read_room(memory, HOUSE, HOUSE_GRID)  # type: ignore[arg-type]
    draw_room(overlay, HOUSE, opened)
    overlay.flush()
    assert f"{WHITE:08X}" in [c[5] for c in drawer.requests[1] if c[0] == "draw_box"]

    for quiet, what in ((Overlay(drawer, layers=["collision"]), room), (Overlay(drawer), None)):
        draw_room(quiet, HOUSE, what)
        quiet.flush()
    assert len(drawer.requests) == 2
