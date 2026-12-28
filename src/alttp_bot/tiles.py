"""What the ground is made of: the game's own tile data, as a grid of 8-pixel tiles.

Indoors the game keeps one byte per tile for each of a room's two layers, and that
byte is the tile's type. Outdoors it keeps the picture of the area as 16-pixel
blocks, and looks each quarter of a block up in two tables in the ROM to get the
same kind of type. Both end up here as a `TileGrid`, which answers "what is at this
point?" in the world coordinates every `Position` uses.
"""

import enum
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Emulator
from alttp_bot.gamestate import GameState, Plane
from alttp_bot.rom import RomError, read_rom

TILE = 8
ROOM_TILES = mm.ROOM_SIZE // TILE  # a room is 64 tiles each way
WALL_TYPE = 0x01
UPPER, LOWER = 0, 1


class Terrain(enum.Enum):
    """What a tile is, as far as moving over it goes."""

    FLOOR = "floor"
    WALL = "wall"
    SLOPE = "slope"  # a wall cut diagonally across the tile
    DEEP_WATER = "deep water"
    SHALLOW_WATER = "shallow water"
    WATER_LADDER = "water ladder"
    PIT = "pit"
    SPIKES = "spikes"
    ICE = "ice"
    LEDGE = "ledge"
    STAIRS = "stairs"
    DOOR = "door"
    CLOSED_DOOR = "closed door"  # locked, shut or not yet bombed open
    GRASS = "thick grass"
    DIGGABLE = "diggable ground"
    LIFTABLE = "liftable"  # bushes, rocks and signs
    MOVABLE = "pot or block"  # a pot, a hammer peg or a push block; the type does not say which
    BREAKABLE = "breakable"  # rocks to dash into
    CHEST = "chest"
    CONVEYOR = "conveyor"
    SWITCH = "switch"
    WARP = "warp"
    PEG_DOWN = "lowered peg"
    PEG_UP = "raised peg"
    TORCH = "torch"
    CRACKED_FLOOR = "cracked floor"
    RUPEES = "rupees"
    OVERLAY = "other layer"  # nothing on this layer here; the room's other layer has the tile
    RAIL = "somaria rail"
    OTHER = "other"

    @property
    def solid(self) -> bool:
        """Link cannot walk into it."""
        return self in _SOLID

    @property
    def safe(self) -> bool:
        """Link can stand on it and nothing happens to him."""
        return self in _SAFE

    @property
    def symbol(self) -> str:
        """One character for text pictures of a grid."""
        return _SYMBOLS[self]


_SOLID = frozenset(
    {
        Terrain.WALL,
        Terrain.SLOPE,
        Terrain.LIFTABLE,
        Terrain.MOVABLE,
        Terrain.BREAKABLE,
        Terrain.CHEST,
        Terrain.PEG_UP,
        Terrain.TORCH,
        Terrain.CLOSED_DOOR,
    }
)
_SAFE = frozenset(
    {
        Terrain.FLOOR,
        Terrain.SHALLOW_WATER,
        Terrain.GRASS,
        Terrain.DIGGABLE,
        Terrain.PEG_DOWN,
        Terrain.CRACKED_FLOOR,
        Terrain.RUPEES,
        Terrain.RAIL,
    }
)
_SYMBOLS = {
    Terrain.FLOOR: ".",
    Terrain.WALL: "#",
    Terrain.SLOPE: "/",
    Terrain.DEEP_WATER: "~",
    Terrain.SHALLOW_WATER: ",",
    Terrain.WATER_LADDER: "H",
    Terrain.PIT: "O",
    Terrain.SPIKES: "^",
    Terrain.ICE: "i",
    Terrain.LEDGE: "L",
    Terrain.STAIRS: "=",
    Terrain.DOOR: "D",
    Terrain.CLOSED_DOOR: "X",
    Terrain.GRASS: '"',
    Terrain.DIGGABLE: ":",
    Terrain.LIFTABLE: "b",
    Terrain.MOVABLE: "p",
    Terrain.BREAKABLE: "k",
    Terrain.CHEST: "C",
    Terrain.CONVEYOR: "c",
    Terrain.SWITCH: "s",
    Terrain.WARP: "w",
    Terrain.PEG_DOWN: "_",
    Terrain.PEG_UP: "I",
    Terrain.TORCH: "t",
    Terrain.CRACKED_FLOOR: "x",
    Terrain.RUPEES: "$",
    Terrain.OVERLAY: " ",
    Terrain.RAIL: "r",
    Terrain.OTHER: "?",
}


def _terrain_table() -> tuple[Terrain, ...]:
    """Every tile type's terrain, from the disassembly's list of tile types."""
    table = [Terrain.FLOOR] * 256  # the types the game does not use behave as floor

    def mark(terrain: Terrain, *types: int | range) -> None:
        for item in types:
            for tile in [item] if isinstance(item, int) else item:
                table[tile] = terrain

    mark(Terrain.WALL, 0x01, 0x02, 0x03, 0x04, 0x0B, 0x26, 0x27, 0x42, 0x43, 0x46, 0x4E, 0x4F)
    mark(Terrain.DEEP_WATER, 0x08)
    mark(Terrain.SHALLOW_WATER, 0x09)
    mark(Terrain.WATER_LADDER, 0x0A)
    mark(Terrain.SPIKES, 0x0D, 0x44)
    mark(Terrain.ICE, 0x0E, 0x0F)
    mark(Terrain.SLOPE, range(0x10, 0x14), range(0x18, 0x1C))
    mark(Terrain.OVERLAY, 0x0C, 0x1C)
    mark(Terrain.STAIRS, range(0x1D, 0x20), 0x22, range(0x30, 0x3A), range(0x3D, 0x40), 0x5E, 0x5F)
    mark(Terrain.PIT, 0x20)
    mark(Terrain.SWITCH, 0x23, 0x24, 0x3A, 0x3B)
    mark(Terrain.LEDGE, range(0x28, 0x30))
    mark(Terrain.GRASS, 0x40)
    mark(Terrain.DIGGABLE, 0x48, 0x4A)
    mark(Terrain.WARP, 0x4B)
    mark(Terrain.LIFTABLE, range(0x50, 0x57))
    mark(Terrain.BREAKABLE, 0x57)
    mark(Terrain.CHEST, range(0x58, 0x5E), 0x63)
    mark(Terrain.RUPEES, 0x60)
    mark(Terrain.CRACKED_FLOOR, 0x62)
    mark(Terrain.PEG_DOWN, 0x66)
    mark(Terrain.PEG_UP, 0x67)
    mark(Terrain.CONVEYOR, range(0x68, 0x6C))
    mark(Terrain.OTHER, range(0x6C, 0x70), 0xBE)
    mark(Terrain.MOVABLE, range(0x70, 0x80))
    # Doorways of every kind, including those that change Link's layer or the dungeon.
    mark(Terrain.DOOR, range(0x80, 0xA6), range(0xA8, 0xB0))
    # A door that is not open is made of these, one type for each door of the room.
    mark(Terrain.CLOSED_DOOR, range(0xF0, 0x100))
    mark(Terrain.RAIL, range(0xB0, 0xBE))
    mark(Terrain.TORCH, range(0xC0, 0xD0))
    return tuple(table)


_TERRAIN = _terrain_table()

BUSHES = (0x50, 0x51)
"""The liftable tiles the sword cuts: bushes, and not rocks or signs."""

_DIRECTIONS: dict[int, tuple[int, int]] = {
    0x28: (0, -1),
    0x29: (0, 1),
    0x2A: (1, 0),
    0x2B: (-1, 0),
    0x2C: (-1, -1),
    0x2D: (-1, 1),
    0x2E: (1, -1),
    0x2F: (1, 1),
    0x68: (0, -1),
    0x69: (0, 1),
    0x6A: (-1, 0),
    0x6B: (1, 0),
}


def terrain(tile: int) -> Terrain:
    """The terrain of one of the game's tile types."""
    return _TERRAIN[tile]


def direction(tile: int) -> tuple[int, int] | None:
    """Which way a ledge is jumped off or a conveyor carries, as steps right and down.

    For a ledge this holds outdoors. Indoors the game uses only two of the ledge
    types, one for an edge running east to west and one for an edge running north
    to south, so the direction does not say which side is the high one.
    """
    return _DIRECTIONS.get(tile)


@dataclass(frozen=True)
class TileGrid:
    """The tiles of one room, or of one overworld area.

    `layers` holds one byte per tile, row by row from the top left. A room has two
    layers, upper then lower; an overworld area has one.
    """

    plane: Plane
    x: int
    """World X of the left edge."""
    y: int
    width: int
    """How many tiles across."""
    height: int
    layers: tuple[bytes, ...]

    def __post_init__(self) -> None:
        for layer in self.layers:
            if len(layer) != self.width * self.height:
                raise ValueError(
                    f"a {self.width} by {self.height} grid needs {self.width * self.height} "
                    f"tiles a layer, got {len(layer)}"
                )

    def covers(self, x: int, y: int) -> bool:
        return (
            self.x <= x < self.x + self.width * TILE and self.y <= y < self.y + self.height * TILE
        )

    def type_at(self, x: int, y: int, layer: int = UPPER) -> int:
        """The game's tile type at a point in world pixels. Off the grid is wall."""
        if not self.covers(x, y):
            return WALL_TYPE
        column, row = (x - self.x) // TILE, (y - self.y) // TILE
        return self.layers[min(layer, len(self.layers) - 1)][row * self.width + column]

    def terrain_at(self, x: int, y: int, layer: int = UPPER) -> Terrain:
        return _TERRAIN[self.type_at(x, y, layer)]

    def solid_at(self, x: int, y: int, layer: int = UPPER) -> bool:
        return self.terrain_at(x, y, layer).solid

    def safe_at(self, x: int, y: int, layer: int = UPPER) -> bool:
        return self.terrain_at(x, y, layer).safe

    def box_is_safe(self, box: tuple[int, int, int, int], layer: int = UPPER) -> bool:
        """Whether every tile under a box (x, y, width, height) is safe to stand on."""
        x, y, width, height = box
        return all(
            self.safe_at(tx, ty, layer)
            for ty in _tile_steps(y, height)
            for tx in _tile_steps(x, width)
        )

    def tiles(
        self, layer: int = UPPER, box: tuple[int, int, int, int] | None = None
    ) -> Iterator[tuple[int, int, int]]:
        """Each tile as (world x, world y, type), within a box of world pixels if given."""
        left, top, right, bottom = self._span(box)
        data = self.layers[min(layer, len(self.layers) - 1)]
        for row in range(top, bottom):
            for column in range(left, right):
                yield (
                    self.x + column * TILE,
                    self.y + row * TILE,
                    data[row * self.width + column],
                )

    def runs(
        self,
        wanted: Callable[[Terrain], bool],
        layer: int = UPPER,
        box: tuple[int, int, int, int] | None = None,
    ) -> list[tuple[int, int, int, int]]:
        """Rectangles (x, y, width, height), one tile high, covering the tiles wanted."""
        left, top, right, bottom = self._span(box)
        data = self.layers[min(layer, len(self.layers) - 1)]
        found: list[tuple[int, int, int, int]] = []
        for row in range(top, bottom):
            start: int | None = None
            for column in range(left, right + 1):
                hit = column < right and wanted(_TERRAIN[data[row * self.width + column]])
                if hit and start is None:
                    start = column
                elif not hit and start is not None:
                    found.append(
                        (
                            self.x + start * TILE,
                            self.y + row * TILE,
                            (column - start) * TILE,
                            TILE,
                        )
                    )
                    start = None
        return found

    def count(self, wanted: Terrain, layer: int = UPPER) -> int:
        data = self.layers[min(layer, len(self.layers) - 1)]
        return sum(1 for tile in data if _TERRAIN[tile] is wanted)

    def render(self, layer: int = UPPER, box: tuple[int, int, int, int] | None = None) -> str:
        """A text picture, one character a tile. See `Terrain.symbol`."""
        left, top, right, bottom = self._span(box)
        data = self.layers[min(layer, len(self.layers) - 1)]
        return "\n".join(
            "".join(
                _TERRAIN[data[row * self.width + column]].symbol for column in range(left, right)
            )
            for row in range(top, bottom)
        )

    def _span(self, box: tuple[int, int, int, int] | None) -> tuple[int, int, int, int]:
        """Columns and rows (left, top, right, bottom) of the tiles a box touches."""
        if box is None:
            return 0, 0, self.width, self.height
        x, y, width, height = box
        return (
            max(0, (x - self.x) // TILE),
            max(0, (y - self.y) // TILE),
            min(self.width, -(-(x + width - self.x) // TILE)),
            min(self.height, -(-(y + height - self.y) // TILE)),
        )


def _tile_steps(start: int, length: int) -> range:
    """One point in each tile that a span of pixels touches."""
    first = start - start % TILE
    return range(first, start + length, TILE)


def room_grid(room: int, upper: bytes, lower: bytes) -> TileGrid:
    """The grid of an indoor room from its two tile maps."""
    return TileGrid(
        Plane.UNDERWORLD,
        (room % mm.ROOMS_PER_ROW) * mm.ROOM_SIZE,
        (room // mm.ROOMS_PER_ROW) * mm.ROOM_SIZE,
        ROOM_TILES,
        ROOM_TILES,
        (bytes(upper), bytes(lower)),
    )


@dataclass(frozen=True)
class OverworldTables:
    """The two ROM tables that turn the overworld's 16-pixel blocks into tile types."""

    blocks: bytes
    """Four 16-bit tiles for each block: top left, top right, bottom left, bottom right."""
    types: bytes
    """The tile type of each of the 512 overworld tiles."""
    _cache: dict[int, bytes] = field(default_factory=dict, compare=False, repr=False)

    def __post_init__(self) -> None:
        if len(self.blocks) != mm.ROM_BLOCK_TILES[1] or len(self.types) != mm.ROM_TILE_TYPES[1]:
            raise ValueError("the overworld tables are the wrong size")

    @classmethod
    def from_rom(cls, rom: bytes) -> "OverworldTables":
        """Cut the tables out of the game's ROM, without any copier header."""
        blocks, types = (rom[start : start + length] for start, length in _ROM_TABLES)
        return cls(blocks, types)

    @classmethod
    def load(cls, path: Path) -> "OverworldTables":
        rom = read_rom(path)
        if len(rom) < mm.ROM_TILE_TYPES[0] + mm.ROM_TILE_TYPES[1]:
            raise RomError(f"{path.name} is too small to be the game")
        return cls.from_rom(rom)

    def block_types(self, block: int) -> bytes:
        """The four tile types of a 16-pixel block, in the order of `blocks`."""
        known = self._cache.get(block)
        if known is None:
            known = bytes(self._quarter(block, quarter) for quarter in range(4))
            self._cache[block] = known
        return known

    def _quarter(self, block: int, quarter: int) -> int:
        at = (block * 4 + quarter) * 2
        if at + 2 > len(self.blocks):
            return WALL_TYPE
        tile = int.from_bytes(self.blocks[at : at + 2], "little")
        kind = self.types[tile & 0x1FF]
        # A slope drawn mirrored left to right leans the other way.
        if 0x10 <= kind < 0x1C and tile & 0x4000:
            kind |= 1
        return kind


_ROM_TABLES = (mm.ROM_BLOCK_TILES, mm.ROM_TILE_TYPES)


def area_grid(
    plane: Plane, bounds: tuple[int, int, int, int], blocks: bytes, tables: OverworldTables
) -> TileGrid:
    """The grid of an overworld area.

    `bounds` is what the game keeps beside the map: the area's top edge in
    pixels, a mask for Y, its left edge in tiles, and a mask for X. `blocks` is
    the game's map of the area, a 16-bit block number for each 16 pixels.
    """
    top, y_mask, left_tiles, x_mask = bounds
    across, down = (x_mask >> 1) + 1, (y_mask >> 4) + 1  # in blocks
    width = across * 2
    rows = [bytearray(width) for _ in range(down * 2)]
    for row in range(down):
        for column in range(across):
            at = row * mm.OVERWORLD_MAP_STRIDE + column * 2
            block = int.from_bytes(blocks[at : at + 2], "little")
            kinds = tables.block_types(block)
            rows[row * 2][column * 2 : column * 2 + 2] = kinds[:2]
            rows[row * 2 + 1][column * 2 : column * 2 + 2] = kinds[2:]
    return TileGrid(plane, left_tiles * TILE, top, width, down * 2, (b"".join(rows),))


def read_grid(
    emulator: Emulator, state: GameState, tables: OverworldTables | None = None
) -> TileGrid:
    """Read the grid of where Link is. Outdoors this needs the ROM's tables."""
    if state.is_indoors:
        upper, lower = emulator.read_many([mm.UPPER_TILES, mm.LOWER_TILES])
        return room_grid(state.location.room, upper, lower)
    if tables is None:
        raise ValueError("reading the overworld's tiles needs the ROM's tables")
    area = [mm.AREA_TOP, mm.AREA_Y_MASK, mm.AREA_LEFT, mm.AREA_X_MASK]
    *edges, blocks = emulator.read_many([*(entry.range for entry in area), mm.OVERWORLD_MAP])
    top, y_mask, left, x_mask = (
        entry.decode(data) for entry, data in zip(area, edges, strict=True)
    )
    grid = area_grid(state.location.plane, (top, y_mask, left, x_mask), blocks, tables)
    if state.location.screen != mm.SHARED_SCREEN:
        return grid
    limits = emulator.read_many([mm.VIEW_LIMITS])[0]
    up, down, west, east = (int.from_bytes(limits[at : at + 2], "little") for at in (0, 2, 4, 6))
    return cropped(grid, (west, up, east - west + 256, down - up + 224))


def cropped(grid: TileGrid, box: tuple[int, int, int, int]) -> TileGrid:
    """The part of a grid inside a box (x, y, width, height) of world pixels."""
    left, top, right, bottom = grid._span(box)
    return TileGrid(
        grid.plane,
        grid.x + left * TILE,
        grid.y + top * TILE,
        right - left,
        bottom - top,
        tuple(
            b"".join(
                layer[row * grid.width + left : row * grid.width + right]
                for row in range(top, bottom)
            )
            for layer in grid.layers
        ),
    )


class TileReader:
    """Keeps the grid of the place Link is in, reading it again when it may have changed.

    The grid is read when Link arrives somewhere, and again every `refresh`
    frames, because the tiles change as he plays: a lifted bush leaves floor
    behind, a door opens, a block moves. While the game is busy loading a place
    there is no grid.
    """

    def __init__(self, tables: OverworldTables | None = None, refresh: int = 30) -> None:
        self.tables = tables
        self.refresh = refresh
        self.grid: TileGrid | None = None
        self.reads = 0
        self._place: tuple[bool, int] | None = None
        self._age = 0

    def invalidate(self) -> None:
        """Make the next update read the grid again."""
        self._age = self.refresh

    def update(self, emulator: Emulator, state: GameState) -> TileGrid | None:
        """Call once a frame. Gives the grid for `state`, or None while there is none."""
        if not state.in_play:
            self.grid, self._place = None, None
            return None
        location = state.location
        place = (location.indoors, location.room if location.indoors else location.screen)
        self._age += 1
        if self.grid is None or place != self._place or self._age >= self.refresh:
            grid = read_grid(emulator, state, self.tables)
            if grid != self.grid:  # the same tiles keep the same grid (`plain_grid`)
                self.grid = grid
            self._place, self._age = place, 0
            self.reads += 1
        return self.grid
