"""The tile grid, on tile data built by hand."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button, MemoryRange
from alttp_bot.gamestate import Plane
from alttp_bot.overlay import Overlay, draw_tiles
from alttp_bot.rom import RomError
from alttp_bot.tiles import (
    LOWER,
    ROOM_TILES,
    OverworldTables,
    Terrain,
    TileGrid,
    TileReader,
    area_grid,
    direction,
    read_grid,
    room_grid,
    terrain,
)
from dumps import HOUSE, OUTSIDE_VALUES, state

HOUSE_ROOM = 0x0104
OUTSIDE = state(OUTSIDE_VALUES)


def test_every_tile_type_has_a_terrain() -> None:
    assert [terrain(tile) for tile in (0x00, 0x01, 0x02, 0x08, 0x09, 0x20, 0x27)] == [
        Terrain.FLOOR,
        Terrain.WALL,
        Terrain.WALL,
        Terrain.DEEP_WATER,
        Terrain.SHALLOW_WATER,
        Terrain.PIT,
        Terrain.WALL,
    ]
    assert terrain(0x0D) is Terrain.SPIKES and terrain(0x44) is Terrain.SPIKES
    assert {terrain(tile) for tile in range(0x28, 0x30)} == {Terrain.LEDGE}
    assert {terrain(tile) for tile in range(0x58, 0x5E)} == {Terrain.CHEST}
    assert {terrain(tile) for tile in range(0x68, 0x6C)} == {Terrain.CONVEYOR}
    assert {terrain(tile) for tile in range(0x70, 0x80)} == {Terrain.MOVABLE}
    assert terrain(0x50) is Terrain.LIFTABLE and terrain(0x55) is Terrain.LIFTABLE
    assert terrain(0x80) is Terrain.DOOR and terrain(0x8E) is Terrain.DOOR
    assert terrain(0x82) is Terrain.DOOR and terrain(0x95) is Terrain.DOOR
    assert terrain(0xF0) is Terrain.CLOSED_DOOR and terrain(0xFF).solid
    assert terrain(0x1D) is Terrain.STAIRS and terrain(0x5E) is Terrain.STAIRS
    assert terrain(0x1C) is Terrain.OVERLAY
    assert terrain(0x05) is Terrain.FLOOR  # a type the game does not use
    assert len({terrain(tile).symbol for tile in range(256)}) == len(
        {terrain(tile) for tile in range(256)}
    )


def test_solid_and_safe() -> None:
    solid = {kind for kind in Terrain if kind.solid}
    assert {Terrain.WALL, Terrain.LIFTABLE, Terrain.MOVABLE, Terrain.CHEST, Terrain.SLOPE} <= solid
    assert not solid & {kind for kind in Terrain if kind.safe}
    for kind in (Terrain.FLOOR, Terrain.SHALLOW_WATER, Terrain.GRASS, Terrain.DIGGABLE):
        assert kind.safe
    # Things Link can walk into, but which do something to him.
    for kind in (Terrain.PIT, Terrain.DEEP_WATER, Terrain.LEDGE, Terrain.DOOR, Terrain.STAIRS):
        assert not kind.solid and not kind.safe
    assert not Terrain.OVERLAY.solid and not Terrain.OVERLAY.safe


def test_ledges_and_conveyors_have_a_direction() -> None:
    assert [direction(tile) for tile in (0x28, 0x29, 0x2A, 0x2B)] == [
        (0, -1),
        (0, 1),
        (1, 0),
        (-1, 0),
    ]
    assert [direction(tile) for tile in (0x68, 0x69, 0x6A, 0x6B)] == [
        (0, -1),
        (0, 1),
        (-1, 0),
        (1, 0),
    ]
    assert direction(0x2F) == (1, 1)
    assert direction(0x00) is None and direction(0x01) is None


def room(upper: dict[tuple[int, int], int], lower: dict[tuple[int, int], int]) -> TileGrid:
    """The house's room, floor except for the tiles given by column and row."""
    layers = []
    for tiles, blank in ((upper, 0x00), (lower, 0x1C)):
        data = bytearray([blank]) * (ROOM_TILES * ROOM_TILES)
        for (column, row), tile in tiles.items():
            data[row * ROOM_TILES + column] = tile
        layers.append(bytes(data))
    return room_grid(HOUSE_ROOM, *layers)


def test_a_room_grid_is_in_world_coordinates() -> None:
    grid = room({(0, 0): 0x01, (63, 63): 0x58, (3, 2): 0x20}, {(3, 2): 0x29})
    assert (grid.plane, grid.x, grid.y, grid.width, grid.height) == (
        Plane.UNDERWORLD,
        2048,
        8192,
        64,
        64,
    )
    assert grid.type_at(2048, 8192) == 0x01 and grid.type_at(2055, 8199) == 0x01
    assert grid.type_at(2056, 8192) == 0x00
    assert grid.terrain_at(2048 + 511, 8192 + 511) is Terrain.CHEST
    assert grid.terrain_at(2048 + 3 * 8, 8192 + 2 * 8) is Terrain.PIT
    assert grid.terrain_at(2048 + 3 * 8, 8192 + 2 * 8, LOWER) is Terrain.LEDGE
    assert grid.terrain_at(2100, 8300, LOWER) is Terrain.OVERLAY
    # Anywhere off the grid is wall.
    assert not grid.covers(2047, 8192) and not grid.covers(2048, 8192 + 512)
    assert grid.terrain_at(2047, 8192) is Terrain.WALL and grid.solid_at(0, 0)
    assert grid.solid_at(2048, 8192) and not grid.solid_at(2056, 8192)
    assert grid.safe_at(2056, 8192) and not grid.safe_at(2048 + 24, 8192 + 16)
    assert grid.count(Terrain.CHEST) == 1 and grid.count(Terrain.LEDGE, LOWER) == 1
    assert HOUSE.link.position.room == HOUSE_ROOM and grid.covers(*HOUSE.link.position.xy)


def test_boxes_runs_and_pictures() -> None:
    grid = room({(4, 1): 0x01, (5, 1): 0x02, (6, 1): 0x50, (8, 1): 0x01, (4, 2): 0x20}, {})
    x, y = grid.x, grid.y
    assert grid.box_is_safe((x, y, 64, 8))
    assert not grid.box_is_safe((x, y, 64, 9))  # one pixel into the wall's row
    assert grid.box_is_safe((x, y + 8, 32, 16)) and not grid.box_is_safe((x + 17, y + 8, 16, 16))
    assert grid.box_is_safe(HOUSE.link.body)

    assert grid.runs(lambda kind: kind is Terrain.WALL) == [
        (x + 32, y + 8, 16, 8),
        (x + 64, y + 8, 8, 8),
    ]
    assert grid.runs(lambda kind: kind.solid) == [(x + 32, y + 8, 24, 8), (x + 64, y + 8, 8, 8)]
    view = (x + 36, y + 4, 12, 16)  # touches columns 4 and 5, rows 0 to 2
    assert grid.runs(lambda kind: kind.solid, box=view) == [(x + 32, y + 8, 16, 8)]
    assert list(grid.tiles(box=view)) == [
        (x + 32, y, 0x00),
        (x + 40, y, 0x00),
        (x + 32, y + 8, 0x01),
        (x + 40, y + 8, 0x02),
        (x + 32, y + 16, 0x20),
        (x + 40, y + 16, 0x00),
    ]
    assert grid.render(box=(x, y, 80, 24)) == "..........\n....##b.#.\n....O....."
    assert grid.render(LOWER, (x, y, 16, 8)) == "  "
    assert len(grid.render().splitlines()) == 64

    with pytest.raises(ValueError, match="needs 4096 tiles a layer"):
        room_grid(HOUSE_ROOM, bytes(4096), bytes(10))


def tables(blocks: dict[int, tuple[int, int, int, int]], types: dict[int, int]) -> OverworldTables:
    """ROM tables where the blocks given are made of these tiles, and tiles have these types."""
    block_data = bytearray(mm.ROM_BLOCK_TILES[1])
    for block, tiles in blocks.items():
        for quarter, tile in enumerate(tiles):
            at = (block * 4 + quarter) * 2
            block_data[at : at + 2] = tile.to_bytes(2, "little")
    type_data = bytearray(mm.ROM_TILE_TYPES[1])
    for tile, kind in types.items():
        type_data[tile] = kind
    return OverworldTables(bytes(block_data), bytes(type_data))


TABLES = tables(
    {
        1: (0x0001, 0x0001, 0x0002, 0x0002),  # wall over water
        2: (0x2003, 0x6003, 0x0004, 0x4005),  # a slope, the same slope mirrored, a bush, a ledge
    },
    {0x001: 0x01, 0x002: 0x08, 0x003: 0x10, 0x004: 0x50, 0x005: 0x29},
)
SMALL = (2560, 0x1F0, 2048 // 8, 0x3E)  # the area outside Link's house


def area_map(blocks: dict[tuple[int, int], int]) -> bytes:
    data = bytearray(mm.OVERWORLD_MAP[1])
    for (column, row), block in blocks.items():
        at = row * mm.OVERWORLD_MAP_STRIDE + column * 2
        data[at : at + 2] = block.to_bytes(2, "little")
    return bytes(data)


def test_overworld_blocks_become_tiles() -> None:
    assert TABLES.block_types(0) == bytes(4)
    assert TABLES.block_types(1) == bytes([0x01, 0x01, 0x08, 0x08])
    # The palette and priority bits of a tile do not matter; a mirrored slope leans the other way.
    assert TABLES.block_types(2) == bytes([0x10, 0x11, 0x50, 0x29])
    assert TABLES.block_types(0xFFFF) == bytes([0x01] * 4)  # past the end of the table

    grid = area_grid(
        Plane.LIGHT_WORLD, SMALL, area_map({(0, 0): 1, (31, 31): 2, (2, 1): 2}), TABLES
    )
    assert (grid.plane, grid.x, grid.y, grid.width, grid.height) == (
        Plane.LIGHT_WORLD,
        2048,
        2560,
        64,
        64,
    )
    assert len(grid.layers) == 1
    assert grid.render(box=(2048, 2560, 64, 32)) == "##......\n~~......\n....//..\n....bL.."
    assert grid.terrain_at(2048 + 511, 2560 + 511) is Terrain.LEDGE
    assert grid.terrain_at(2048 + 500, 2560 + 500) is Terrain.SLOPE
    assert grid.terrain_at(2048 + 512, 2560) is Terrain.WALL  # off the area
    assert grid.type_at(2048, 2560, LOWER) == 0x01  # an area has one layer, whichever is asked for

    big = area_grid(
        Plane.LIGHT_WORLD, (1536, 0x3F0, 1536 // 8, 0x7E), area_map({(63, 63): 1}), TABLES
    )
    assert (big.x, big.y, big.width, big.height) == (1536, 1536, 128, 128)
    assert big.terrain_at(1536 + 1023, 1536 + 1023) is Terrain.DEEP_WATER
    assert big.terrain_at(1536 + 1023, 1536 + 1010) is Terrain.WALL


def test_tables_come_from_the_rom_file(tmp_path: Path) -> None:
    rom = bytearray(0x100000)
    start, length = mm.ROM_BLOCK_TILES
    rom[start : start + length] = TABLES.blocks
    start, length = mm.ROM_TILE_TYPES
    rom[start : start + length] = TABLES.types
    assert OverworldTables.from_rom(bytes(rom)) == TABLES

    plain, headered, short = (tmp_path / name for name in ("plain.sfc", "headered.smc", "short"))
    plain.write_bytes(rom)
    headered.write_bytes(bytes(512) + rom)
    short.write_bytes(bytes(0x8000))
    assert OverworldTables.load(plain) == TABLES
    assert OverworldTables.load(headered) == TABLES
    with pytest.raises(RomError, match="too small"):
        OverworldTables.load(short)
    with pytest.raises(RomError, match="not found"):
        OverworldTables.load(tmp_path / "missing.sfc")
    with pytest.raises(ValueError, match="wrong size"):
        OverworldTables(bytes(10), bytes(0x200))


class Memory:
    """An emulator that only answers reads, from blocks of memory given by address."""

    def __init__(self, blocks: dict[int, bytes]) -> None:
        self.blocks = blocks
        self.reads = 0
        self.frame = 0

    def read(self, address: int, length: int) -> bytes:
        for start, data in self.blocks.items():
            if start <= address and address + length <= start + len(data):
                return data[address - start : address - start + length]
        raise AssertionError(f"read of ${address:06X}+{length}, which no test set up")

    def read_many(self, ranges: Sequence[MemoryRange]) -> list[bytes]:
        self.reads += 1
        return [self.read(*block) for block in ranges]

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        raise AssertionError("reading tiles must not run the game")


def house_memory() -> Memory:
    upper = bytearray(0x1000)
    upper[0:64] = bytes([0x01]) * 64
    return Memory({mm.UPPER_TILES[0]: bytes(upper), mm.LOWER_TILES[0]: bytes([0x1C]) * 0x1000})


def outside_memory() -> Memory:
    edges = b"".join(value.to_bytes(2, "little") for value in SMALL)
    return Memory({mm.AREA_TOP.address: edges, mm.OVERWORLD_MAP[0]: area_map({(0, 0): 1})})


def test_reading_the_grid_of_where_link_is() -> None:
    indoors = read_grid(house_memory(), HOUSE)  # type: ignore[arg-type]
    assert (indoors.x, indoors.y, len(indoors.layers)) == (2048, 8192, 2)
    assert indoors.render(box=(2048, 8192, 32, 16)) == "####\n...."
    assert indoors.count(Terrain.OVERLAY, LOWER) == 4096

    assert not OUTSIDE.is_indoors
    outdoors = read_grid(outside_memory(), OUTSIDE, TABLES)  # type: ignore[arg-type]
    assert (outdoors.plane, outdoors.x, outdoors.y) == (Plane.LIGHT_WORLD, 2048, 2560)
    assert outdoors.render(box=(2048, 2560, 24, 16)) == "##.\n~~."
    assert outdoors.covers(*OUTSIDE.link.position.xy)
    with pytest.raises(ValueError, match="needs the ROM's tables"):
        read_grid(outside_memory(), OUTSIDE)  # type: ignore[arg-type]


def test_of_the_map_special_areas_share_only_the_part_in_view_is_read() -> None:
    """Screen 80 holds the Master Sword's grove and the hobo's camp, side by side
    on one map with no way between: the tiles past what the picture scrolls to
    are not where Link is."""
    memory = outside_memory()
    shared = replace(OUTSIDE, location=replace(OUTSIDE.location, screen=mm.SHARED_SCREEN))
    limits = (2560, 2592, 2304, 2304)  # its top edge from 2560 to 2592, its left edge at 2304
    memory.blocks[mm.VIEW_LIMITS[0]] = b"".join(value.to_bytes(2, "little") for value in limits)
    whole = read_grid(outside_memory(), OUTSIDE, TABLES)  # type: ignore[arg-type]
    part = read_grid(memory, shared, TABLES)  # type: ignore[arg-type]
    assert (part.x, part.y, part.width, part.height) == (2304, 2560, 32, 32)
    assert not part.covers(2100, 2600) and part.covers(2400, 2600)
    box = (2304, 2560, 256, 256)
    assert part.render(box=box) == whole.render(box=box)


def test_the_reader_reads_again_only_when_it_should() -> None:
    house, outside = house_memory(), outside_memory()
    reader = TileReader(TABLES, refresh=30)
    first = reader.update(house, HOUSE)  # type: ignore[arg-type]
    assert first is not None and reader.reads == 1
    for _ in range(29):
        assert reader.update(house, HOUSE) is first  # type: ignore[arg-type]
    assert reader.reads == 1
    # Things in a room change, so it looks again now and then; tiles that are the
    # same keep the same grid, so what was worked out from it can be kept too.
    assert reader.update(house, HOUSE) is first  # type: ignore[arg-type]
    assert reader.reads == 2

    reader.invalidate()
    reader.update(house, HOUSE)  # type: ignore[arg-type]
    assert reader.reads == 3

    # No grid while the game shows something else, and a fresh one on arriving.
    assert reader.update(house, state(submode=1)) is None  # type: ignore[arg-type]
    assert reader.grid is None and reader.reads == 3
    arrived = reader.update(outside, OUTSIDE)  # type: ignore[arg-type]
    assert arrived is not None and arrived.plane is Plane.LIGHT_WORLD and reader.reads == 4
    back = reader.update(house, HOUSE)  # type: ignore[arg-type]
    assert back is not None and back.plane is Plane.UNDERWORLD and reader.reads == 5


class Recorder:
    def __init__(self) -> None:
        self.requests: list[list[tuple[object, ...]]] = []

    def request(self, commands: object, timeout: float | None = None) -> list[str]:
        self.requests.append([tuple(command) for command in commands])  # type: ignore[attr-defined]
        return []


def test_overlay_shades_the_tiles_in_the_picture() -> None:
    cx, cy = HOUSE.camera
    column, row = (cx - 2048) // 8 + 4, (cy - 8192) // 8 + 5
    grid = room(
        {
            (column, row): 0x01,
            (column + 1, row): 0x02,
            (column + 3, row): 0x20,
            (column, row + 1): 0x58,
            (column, row + 2): 0x29,
            (column, row + 3): 0x8E,
            (0, 0): 0x01,  # out of the picture
        },
        {(column, row): 0x20},
    )
    drawer = Recorder()
    overlay = Overlay(drawer)
    draw_tiles(overlay, HOUSE, grid)
    overlay.flush()
    boxes = [command for command in drawer.requests[0] if command[0] == "draw_box"]
    left, top = 2048 + column * 8 - cx, 8192 + row * 8 - cy
    assert [command[1:5] for command in boxes] == [
        (left, top, left + 15, top + 7),  # the two wall tiles as one box
        (left + 24, top, left + 31, top + 7),  # the pit
        (left, top + 16, left + 7, top + 23),  # the ledge
        (left, top + 8, left + 7, top + 15),  # the chest
        (left, top + 24, left + 7, top + 31),  # the door
    ]
    assert len({command[5] for command in boxes}) == 5  # each kind in its own colour

    # On the lower layer, Link sees that layer's tiles.
    below = Overlay(drawer)
    draw_tiles(below, state(link_layer=1), grid)
    below.flush()
    assert [c[1:5] for c in drawer.requests[1] if c[0] == "draw_box"] == [
        (left, top, left + 7, top + 7)
    ]

    for quiet, tiles in ((Overlay(drawer, layers=["hitboxes"]), grid), (Overlay(drawer), None)):
        draw_tiles(quiet, HOUSE, tiles)
        quiet.flush()
    assert len(drawer.requests) == 2
