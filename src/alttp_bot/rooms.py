"""What is in an indoor room and what has been done there.

The game builds a room from a list of objects, and while it does so it fills in
small tables in memory: where each door is and what kind, where each chest is,
where each pot and block and torch is. This module reads those tables, together
with the room's saved flags, into one `RoomObjects`. Whether a pot or a block is
still where the table says is told by the tile grid, because that is what the
game itself changes when one is lifted or pushed.
"""

import enum
from dataclasses import dataclass

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Emulator
from alttp_bot.gamestate import GameState, Plane, Position
from alttp_bot.tiles import LOWER, TILE, UPPER, Terrain, TileGrid, terrain

_TILEMAP_LOWER = 0x2000  # set in a tilemap position on the room's lower layer
_TILEMAP_FLAG = 0x8000  # a big chest, or a torch that is always lit
_POT_TILE = 0x70  # the tile type of object 0; object 1 is one more, and so on
_TORCH_TILE = 0xC0
_CHEST_TILE = 0x58
_CLOSED_DOOR_TILE = 0xF0


class DoorKind(enum.Enum):
    """What it takes to get through a door."""

    OPEN = "open"  # a plain doorway
    EXIT = "exit"  # a doorway that leads outdoors
    SMALL_KEY = "small key"
    BIG_KEY = "big key"
    SHUTTER = "shutter"  # opens and shuts with what happens in the room
    TRAP = "trap"  # a shutter that only opens from one side
    BOMBABLE = "bombable"
    DASH = "dash wall"
    EXPLODING = "exploding wall"
    CURTAIN = "curtain"
    EYE = "eye door"
    MARKER = "marker"  # not a door: it only tells the game what the next doorway does
    OTHER = "other"


class Side(enum.IntEnum):
    """The wall of the room a door is in."""

    NORTH = 0
    SOUTH = 1
    WEST = 2
    EAST = 3


def _door_kinds() -> dict[int, DoorKind]:
    kinds: dict[int, DoorKind] = {}
    for kind, types in (
        (DoorKind.OPEN, (0x00, 0x02, 0x08, 0x40, 0x46)),
        (DoorKind.EXIT, (0x04, 0x06, 0x0A, 0x0C, 0x0E, 0x10, 0x12)),
        (DoorKind.MARKER, (0x14, 0x16)),
        (DoorKind.SHUTTER, (0x18, 0x42, 0x44)),
        (DoorKind.EYE, (0x1A,)),
        (DoorKind.SMALL_KEY, (0x1C, 0x20, 0x22, 0x24, 0x26)),
        (DoorKind.BIG_KEY, (0x1E, 0x2C)),
        (DoorKind.DASH, (0x28,)),
        (DoorKind.BOMBABLE, (0x2A, 0x2E)),
        (DoorKind.EXPLODING, (0x30,)),
        (DoorKind.CURTAIN, (0x32,)),
        (DoorKind.TRAP, (0x34, 0x36, 0x38, 0x48, 0x4A)),
    ):
        for door_type in types:
            kinds[door_type] = kind
    return kinds


_DOOR_KINDS = _door_kinds()
# Doors the game always draws as a doorway, whatever the room's flags say.
_ALWAYS_OPEN = frozenset({DoorKind.OPEN, DoorKind.EXIT, DoorKind.MARKER})


def door_kind(door_type: int) -> DoorKind:
    """The kind of one of the game's door types."""
    return _DOOR_KINDS.get(door_type & 0xFE, DoorKind.OTHER)


@dataclass(frozen=True)
class Door:
    slot: int
    """Its number in the room, which is also its bit in the room's flags."""
    type: int
    """The game's own door type."""
    side: Side
    layer: int
    position: Position
    """The middle of the door, in world pixels."""
    open: bool

    @property
    def kind(self) -> DoorKind:
        return door_kind(self.type)

    @property
    def passable(self) -> bool:
        """Open, and a real door that leads somewhere."""
        return self.open and self.kind is not DoorKind.MARKER


@dataclass(frozen=True)
class Chest:
    slot: int
    """Its number in the room, which is also its bit in the room's flags."""
    position: Position
    """Its top left corner. A chest is 16 pixels square, a big chest 32 by 24."""
    layer: int
    big: bool
    opened: bool

    @property
    def box(self) -> tuple[int, int, int, int]:
        width, height = (32, 24) if self.big else (16, 16)
        return self.position.x, self.position.y, width, height


class ObjectKind(enum.Enum):
    POT = "pot"
    HEAVY_POT = "heavy pot"  # needs the power glove
    ROCK = "big rock"
    BOMBABLE_FLOOR = "bombable floor"
    PEG = "hammer peg"
    BLOCK = "push block"
    OTHER = "other"


_OBJECT_KINDS = {
    0x10: ObjectKind.HEAVY_POT,
    0x11: ObjectKind.POT,
    0x12: ObjectKind.POT,
    0x20: ObjectKind.ROCK,
    0x21: ObjectKind.ROCK,
    0x22: ObjectKind.ROCK,
    0x23: ObjectKind.ROCK,
    0x30: ObjectKind.BOMBABLE_FLOOR,
    0x31: ObjectKind.BOMBABLE_FLOOR,
    0x32: ObjectKind.BOMBABLE_FLOOR,
    0x33: ObjectKind.BOMBABLE_FLOOR,
    0x40: ObjectKind.PEG,
}
_BLOCK_STATES = 6  # a push block's value is what it is doing, 0 to 5


def object_kind(value: int) -> ObjectKind:
    """The kind of a movable object from the value the game keeps for it."""
    if value < _BLOCK_STATES:
        return ObjectKind.BLOCK
    return _OBJECT_KINDS.get(value & 0xFF, ObjectKind.OTHER)


@dataclass(frozen=True)
class RoomObject:
    """A pot, a push block, or another thing that can be lifted, pushed or broken."""

    slot: int
    kind: ObjectKind
    position: Position
    """Its top left corner where the room put it. These are 16 pixels square."""
    layer: int
    present: bool
    """Still there. False once a pot is lifted or a block pushed away."""

    @property
    def box(self) -> tuple[int, int, int, int]:
        return self.position.x, self.position.y, 16, 16


@dataclass(frozen=True)
class Torch:
    slot: int
    position: Position
    layer: int
    lit: bool

    @property
    def box(self) -> tuple[int, int, int, int]:
        return self.position.x, self.position.y, 16, 16


@dataclass(frozen=True)
class Switch:
    position: Position
    """The top left of the tile."""
    layer: int
    type: int
    """The game's tile type: 23 under a pot, 24 a floor switch, 3A and 3B star tiles."""


@dataclass(frozen=True)
class RoomFlags:
    """A room's word of saved flags: what has been done there, for good."""

    value: int

    @property
    def quadrants(self) -> int:
        """Which quarters of the room Link has been in, as the game's four bits."""
        return self.value & mm.ROOM_FLAG_QUADRANTS

    @property
    def visited(self) -> bool:
        return self.quadrants != 0

    def chest_opened(self, chest: int) -> bool:
        return self.value & mm.chest_bit(chest) != 0

    @property
    def chests_opened(self) -> tuple[int, ...]:
        return tuple(chest for chest in range(6) if self.chest_opened(chest))

    @property
    def key_taken(self) -> bool:
        """The room's key, heart piece or other one-off pickup has been taken."""
        return self.value & mm.ROOM_FLAG_KEY != 0

    @property
    def boss_dead(self) -> bool:
        return self.value & mm.ROOM_FLAG_BOSS != 0

    def door_opened(self, door: int) -> bool:
        """A locked or bombable door (0 to 3) has been opened for good."""
        if not 0 <= door <= 3:
            raise ValueError(f"a room's saved flags cover doors 0 to 3, not {door}")
        return self.value & (0x8000 >> door) != 0

    @property
    def doors_opened(self) -> tuple[int, ...]:
        return tuple(door for door in range(4) if self.door_opened(door))


@dataclass(frozen=True)
class RoomObjects:
    """Everything the bot knows is in the room Link is in."""

    room: int
    doors: tuple[Door, ...]
    chests: tuple[Chest, ...]
    objects: tuple[RoomObject, ...]
    torches: tuple[Torch, ...]
    switches: tuple[Switch, ...]
    flags: RoomFlags

    @property
    def pots(self) -> tuple[RoomObject, ...]:
        """Pots still standing."""
        return tuple(
            thing
            for thing in self.objects
            if thing.present and thing.kind in (ObjectKind.POT, ObjectKind.HEAVY_POT)
        )

    @property
    def blocks(self) -> tuple[RoomObject, ...]:
        return tuple(thing for thing in self.objects if thing.kind is ObjectKind.BLOCK)

    @property
    def unopened_chests(self) -> tuple[Chest, ...]:
        return tuple(chest for chest in self.chests if not chest.opened)

    @property
    def closed_doors(self) -> tuple[Door, ...]:
        return tuple(door for door in self.doors if not door.open)

    def door(self, slot: int) -> Door | None:
        return next((door for door in self.doors if door.slot == slot), None)

    def describe(self) -> str:
        """A few lines for a person to read."""
        lines = [
            f"room     {self.room:04X}, flags {self.flags.value:04X}"
            + (", key taken" if self.flags.key_taken else "")
            + (", boss dead" if self.flags.boss_dead else "")
        ]
        for door in self.doors:
            state = "open" if door.open else "closed"
            lines.append(
                f"door  {door.slot:>2}: {door.kind.value} ({door.type:02X}) in the "
                f"{door.side.name.lower()} wall at ({door.position.x},{door.position.y}), "
                f"layer {door.layer}, {state}"
            )
        for chest in self.chests:
            what = "big chest" if chest.big else "chest"
            state = "opened" if chest.opened else "closed"
            lines.append(
                f"chest {chest.slot:>2}: {what} at ({chest.position.x},{chest.position.y}), {state}"
            )
        for thing in self.objects:
            state = "" if thing.present else ", gone"
            lines.append(
                f"thing {thing.slot:>2}: {thing.kind.value} at "
                f"({thing.position.x},{thing.position.y}){state}"
            )
        for torch in self.torches:
            state = "lit" if torch.lit else "unlit"
            lines.append(
                f"torch {torch.slot:>2}: at ({torch.position.x},{torch.position.y}), {state}"
            )
        for switch in self.switches:
            lines.append(
                f"switch   : tile {switch.type:02X} at ({switch.position.x},{switch.position.y})"
            )
        return "\n".join(lines)


def _words(data: bytes) -> list[int]:
    return [int.from_bytes(data[at : at + 2], "little") for at in range(0, len(data), 2)]


def _place(grid: TileGrid, tilemap: int) -> tuple[Position, int]:
    """The world position and the layer of a tilemap position within the room."""
    tile = (tilemap & 0x1FFF) >> 1
    column, row = tile % grid.width, tile // grid.width
    layer = LOWER if tilemap & _TILEMAP_LOWER else UPPER
    return Position(Plane.UNDERWORLD, grid.x + column * TILE, grid.y + row * TILE), layer


def _wide(grid: TileGrid, corner: Position, layer: int) -> bool:
    """Whether a chest's tiles go on 16 pixels right of its corner, as a big chest's
    do: some seeds leave the big chest's mark off its place in the chest list,
    as the Eastern Palace's. A chest beside it has tiles of another type."""
    below = corner.y + TILE
    here = grid.type_at(corner.x, below, layer)
    return (
        terrain(here) is Terrain.CHEST and grid.type_at(corner.x + 2 * TILE, below, layer) == here
    )


ROOM_RANGES = (
    mm.DOOR_TYPES.range,
    mm.DOOR_TILEMAPS.range,
    mm.DOOR_SIDES.range,
    mm.DOORS_OPEN.range,
    mm.CHEST_COUNT.range,
    mm.CHEST_TILEMAPS.range,
    mm.OBJECT_COUNT.range,
    mm.OBJECT_VALUES.range,
    mm.OBJECT_TILEMAPS.range,
    mm.TORCH_TIMERS.range,
    mm.ROOM_TORCHES,
)


def _torch_list(table: bytes, room: int) -> list[int]:
    """The tilemap positions of a room's torches, from the game's table of every room's."""
    words = _words(table)
    at = 0
    while at < len(words) and words[at] != 0xFFFF:
        end = at + 1
        while end < len(words) and words[end] != 0xFFFF:
            end += 1
        if words[at] == room:
            return words[at + 1 : end]
        at = end + 1
    return []


def read_room(emulator: Emulator, state: GameState, grid: TileGrid) -> RoomObjects:
    """Read what is in the room Link is in. `grid` must be that room's tile grid."""
    if not state.is_indoors:
        raise ValueError("only an indoor room has room objects")
    room = state.location.room
    blocks = emulator.read_many([*ROOM_RANGES, mm.ROOM_FLAGS.at(room).range])
    (
        door_types,
        door_maps,
        door_sides,
        doors_open,
        chest_count,
        chest_maps,
        object_count,
        object_values,
        object_maps,
        torch_timers,
        torch_table,
        flag_word,
    ) = blocks
    flags = RoomFlags(int.from_bytes(flag_word, "little"))

    doors = []
    opened = mm.DOORS_OPEN.decode(doors_open)
    # The list ends at its first empty place. The word beside it that counts the doors
    # is used for other things once the room is up: it reads 0 after Link stands in a
    # doorway or reads a text box, and 1 door fewer after a bomb goes off. Past the
    # empty place are leftovers from rooms before.
    maps = _words(door_maps)
    count = next((slot for slot, tilemap in enumerate(maps) if not tilemap), len(maps))
    for slot, (kind, tilemap, side) in enumerate(
        zip(_words(door_types), _words(door_maps), _words(door_sides), strict=True)
    ):
        if slot >= count or not tilemap:
            continue
        corner, layer = _place(grid, tilemap)
        door_type = kind & 0xFE
        always = door_kind(door_type) in _ALWAYS_OPEN
        doors.append(
            Door(
                slot,
                door_type,
                Side(side & 3),
                layer,
                corner.moved(2 * TILE, 2 * TILE),  # a door's picture is four tiles square
                always or opened & (0x8000 >> slot) != 0,
            )
        )

    chests = []
    count = min(mm.CHEST_COUNT.decode(chest_count) // 2, mm.CHEST_TILEMAPS.count)
    for slot, tilemap in enumerate(_words(chest_maps)[:count]):
        if not tilemap:
            continue
        corner, layer = _place(grid, tilemap)
        chests.append(
            Chest(
                slot,
                corner,
                layer,
                tilemap & _TILEMAP_FLAG != 0 or _wide(grid, corner, layer),
                flags.chest_opened(slot),
            )
        )

    torches = []
    torch_places = set()
    for slot, tilemap in enumerate(_torch_list(torch_table, room)):
        corner, layer = _place(grid, tilemap)
        torch_places.add((corner.xy, layer))
        lit = tilemap & _TILEMAP_FLAG != 0 or (slot < len(torch_timers) and torch_timers[slot] != 0)
        torches.append(Torch(slot, corner, layer, lit))

    things = []
    count = min(mm.OBJECT_COUNT.decode(object_count) // 2, mm.OBJECT_VALUES.count)
    for slot, (value, tilemap) in enumerate(
        zip(_words(object_values)[:count], _words(object_maps)[:count], strict=True)
    ):
        if not tilemap:
            continue
        corner, layer = _place(grid, tilemap)
        if (corner.xy, layer) in torch_places:
            continue  # torches take slots in this table too
        present = grid.type_at(corner.x, corner.y, layer) == _POT_TILE + slot
        things.append(RoomObject(slot, object_kind(value), corner, layer, present))

    switches = [
        Switch(Position(Plane.UNDERWORLD, x, y), layer, tile)
        for layer in (UPPER, LOWER)
        for x, y, tile in grid.tiles(layer)
        if terrain(tile) is Terrain.SWITCH
    ]
    return RoomObjects(
        room,
        tuple(doors),
        tuple(chests),
        tuple(things),
        tuple(torches),
        tuple(switches),
        flags,
    )


@dataclass(frozen=True)
class DungeonItems:
    """What Link holds for one dungeon."""

    dungeon: int
    small_keys: int
    big_key: bool
    map: bool
    compass: bool


def read_dungeon_items(emulator: Emulator, dungeon: int) -> DungeonItems:
    """What Link holds for a dungeon, by the game's dungeon number (always even).

    While Link is in a dungeon the game keeps its key count apart from the saved
    one, and writes it back when he leaves, so the live count is used for that one.
    """
    if dungeon % 2 or not 0 <= dungeon // 2 < mm.DUNGEON_KEYS.count:
        raise ValueError(f"{dungeon:#x} is not one of the game's dungeon numbers")
    keys, current, live_keys, big_keys, maps, compasses = emulator.read_many(
        [
            mm.DUNGEON_KEYS.at(dungeon // 2).range,
            mm.DUNGEON.range,
            mm.KEYS.range,
            mm.BIG_KEYS.range,
            mm.DUNGEON_MAPS.range,
            mm.COMPASSES.range,
        ]
    )
    bit = mm.dungeon_bit(dungeon)
    here = current[0] == dungeon and live_keys[0] != 0xFF
    return DungeonItems(
        dungeon,
        live_keys[0] if here else keys[0],
        mm.BIG_KEYS.decode(big_keys) & bit != 0,
        mm.DUNGEON_MAPS.decode(maps) & bit != 0,
        mm.COMPASSES.decode(compasses) & bit != 0,
    )


def room_events(before: RoomObjects | None, after: RoomObjects | None) -> list[dict[str, object]]:
    """What changed in a room between two readings of it, as events.

    Nothing is reported when either reading is missing or they are of different
    rooms: arriving in a room is not a change to it.
    """
    if before is None or after is None or before.room != after.room:
        return []
    events: list[dict[str, object]] = []
    was_open = {door.slot: door.open for door in before.doors}
    for door in after.doors:
        if door.slot in was_open and door.open != was_open[door.slot]:
            kind = "door_opened" if door.open else "door_closed"
            events.append({"kind": kind, "door": door.slot, "type": door.kind.value})
    was_opened = {chest.slot: chest.opened for chest in before.chests}
    for chest in after.chests:
        if chest.opened and was_opened.get(chest.slot) is False:
            events.append({"kind": "chest_opened", "chest": chest.slot, "big": chest.big})
    was_present = {thing.slot: thing.present for thing in before.objects}
    for thing in after.objects:
        if not thing.present and was_present.get(thing.slot):
            events.append({"kind": "object_gone", "object": thing.slot, "type": thing.kind.value})
    was_lit = {torch.slot: torch.lit for torch in before.torches}
    for torch in after.torches:
        if torch.lit and was_lit.get(torch.slot) is False:
            events.append({"kind": "torch_lit", "torch": torch.slot})
    if after.flags.key_taken and not before.flags.key_taken:
        events.append({"kind": "room_key_taken"})
    if after.flags.boss_dead and not before.flags.boss_dead:
        events.append({"kind": "boss_dead"})
    return events
