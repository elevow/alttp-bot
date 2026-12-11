"""The tile grid against the real game, in every fixture. Run with `pytest --emulator`."""

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.config import load_config
from alttp_bot.control import step
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.fixtures import CASTLE, load_route
from alttp_bot.gamestate import GameState, Plane
from alttp_bot.overlay import SCREEN_HEIGHT, SCREEN_WIDTH, Overlay, draw_tiles
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import (
    LOWER,
    UPPER,
    OverworldTables,
    Terrain,
    TileGrid,
    TileReader,
    direction,
    read_grid,
    terrain,
)

pytestmark = [pytest.mark.needs_emulator, pytest.mark.reference]

FIXTURES = (
    "links_house",
    "house_door",
    "castle_gate",
    "secret_bush",
    "secret_passage",
    "castle_uncle",
    "castle_guard",
    "castle_heart",
    "castle_courtyard",
    "castle_door",
    "castle_hall",
    "castle_west",
    "castle_rampart",
    "castle_throne",
)
DIRECTIONS = {
    Button.UP: (0, -1),
    Button.DOWN: (0, 1),
    Button.LEFT: (-1, 0),
    Button.RIGHT: (1, 0),
}
# Solid all the way across the tile, unlike a slope.
BLOCKS = (Terrain.WALL, Terrain.LIFTABLE, Terrain.MOVABLE, Terrain.CHEST, Terrain.TORCH)


@pytest.fixture(scope="module")
def tables() -> OverworldTables:
    return OverworldTables.load(load_config().rom_path)


def at(
    emulator: BizHawkEmulator, fixtures: StateLibrary, tables: OverworldTables, name: str
) -> tuple[GameState, TileGrid]:
    fixtures.load(emulator, name)
    game = GameState.read(emulator)
    return game, read_grid(emulator, game, tables)


def layer_of(game: GameState) -> int:
    return LOWER if game.is_indoors and game.link.layer else UPPER


def seen(game: GameState, grid: TileGrid) -> dict[Terrain, int]:
    """How many tiles of each terrain are in the picture, on Link's layer."""
    counts: dict[Terrain, int] = {}
    view = (*game.camera, SCREEN_WIDTH, SCREEN_HEIGHT)
    for _, _, tile in grid.tiles(layer_of(game), view):
        counts[terrain(tile)] = counts.get(terrain(tile), 0) + 1
    return counts


def test_every_fixture_has_a_grid_under_link(
    emulator: BizHawkEmulator, fixtures: StateLibrary, tables: OverworldTables
) -> None:
    places = set()
    for name in FIXTURES:
        game, grid = at(emulator, fixtures, tables, name)
        places.add(game.location.name)
        assert grid.plane is game.link.position.plane, name
        assert grid.covers(*game.link.position.xy), name
        assert (grid.x % mm.ROOM_SIZE, grid.y % mm.ROOM_SIZE) == (0, 0), name
        assert len(grid.layers) == (2 if game.is_indoors else 1), name
        # Link is never inside something solid, and stands on plain ground or in a doorway.
        x, y, width, height = game.link.body
        under = {
            grid.terrain_at(px, py, layer_of(game))
            for px in (x, x + width - 1)
            for py in (y, y + height - 1)
        }
        assert not any(kind.solid for kind in under), (name, under)
        assert under <= {Terrain.FLOOR, Terrain.DIGGABLE, Terrain.SHALLOW_WATER, Terrain.DOOR}, name
        # No picture is all one thing.
        assert len(seen(game, grid)) >= 4, name
    assert places == {
        "room 0104",
        "overworld 2C",
        "overworld 1B",
        "room 0055",
        "room 0061",
        "room 0060",
        "room 0051",
    }


def test_the_house_matches_what_is_on_screen(
    emulator: BizHawkEmulator, fixtures: StateLibrary, tables: OverworldTables
) -> None:
    # Each count was checked against a picture of the game with the grid drawn over it.
    game, grid = at(emulator, fixtures, tables, "links_house")
    assert (grid.x, grid.y, grid.width, grid.height) == (2048, 8192, 64, 64)
    assert seen(game, grid) == {
        Terrain.WALL: 606,
        Terrain.FLOOR: 268,
        Terrain.MOVABLE: 12,  # three pots, four tiles each
        Terrain.CHEST: 4,
        Terrain.DOOR: 6,
    }
    assert grid.terrain_at(2500, 8630) is Terrain.CHEST  # Link opens it from (2502,8632)
    assert grid.box_is_safe((2502, 8640, 16, 16))
    assert grid.type_at(2432, 8700) == 0x8E  # the way out, an entrance door
    assert grid.count(Terrain.OVERLAY, LOWER) == 64 * 64  # the house has no lower layer


def test_overworld_screens_match_what_is_on_screen(
    emulator: BizHawkEmulator, fixtures: StateLibrary, tables: OverworldTables
) -> None:
    door, small = at(emulator, fixtures, tables, "house_door")
    assert (small.plane, small.x, small.y, small.width, small.height) == (
        Plane.LIGHT_WORLD,
        2048,
        2560,
        64,
        64,
    )
    counts = seen(door, small)
    assert counts[Terrain.LEDGE] == 63 and counts[Terrain.LIFTABLE] == 72
    assert counts[Terrain.SLOPE] == 20
    # Ledges face every way around the house's hill; most in the picture face south or west.
    view = (*door.camera, SCREEN_WIDTH, SCREEN_HEIGHT)
    ways = [direction(tile) for _, _, tile in small.tiles(box=view) if direction(tile)]
    assert ways.count((0, 1)) == 18 and ways.count((-1, 0)) == 20
    assert set(ways) >= {(0, 1), (0, -1), (1, 0), (-1, 0)}

    gate, big = at(emulator, fixtures, tables, "castle_gate")
    assert (big.x, big.y, big.width, big.height) == (1536, 1536, 128, 128)
    counts = seen(gate, big)
    assert counts[Terrain.DEEP_WATER] == 51  # the moat either side of the bridge
    assert counts[Terrain.LEDGE] == 17 and counts[Terrain.LIFTABLE] == 16
    guard = gate.visible_sprites[0]
    assert guard.name == "tutorial guard"
    assert big.terrain_at(*guard.centre.xy) is Terrain.FLOOR  # he blocks the gate; no tile does
    # The bridge is floor with water to the left and right of it, below the bottom of the picture.
    assert big.terrain_at(2088, 2380) is Terrain.FLOOR
    assert big.terrain_at(1960, 2380) is Terrain.DEEP_WATER
    assert big.terrain_at(2200, 2380) is Terrain.DEEP_WATER

    # The same area seen from four more places is the same grid, bar the bushes Link moved.
    for name in ("secret_bush", "castle_courtyard", "castle_door", "castle_rampart"):
        _, again = at(emulator, fixtures, tables, name)
        assert (again.x, again.y, again.width) == (big.x, big.y, big.width)
        changed = sum(a != b for a, b in zip(again.layers[0], big.layers[0], strict=True))
        assert changed <= 16, name


def test_two_layer_rooms(
    emulator: BizHawkEmulator, fixtures: StateLibrary, tables: OverworldTables
) -> None:
    # The room west of the hall: a walkway on the upper layer around a sunken floor on the lower.
    west, grid = at(emulator, fixtures, tables, "castle_west")
    assert west.link.layer == 0 and west.location.room == 0x0060
    sunken = (grid.x + 46 * 8, grid.y + 30 * 8)
    assert grid.terrain_at(*sunken, UPPER) is Terrain.OVERLAY
    assert grid.terrain_at(*sunken, LOWER) is Terrain.FLOOR
    walkway = (grid.x + 38 * 8, grid.y + 30 * 8)
    assert grid.terrain_at(*walkway, UPPER) is Terrain.FLOOR
    assert grid.count(Terrain.LEDGE, UPPER) == 90 and grid.count(Terrain.LEDGE, LOWER) == 78
    assert grid.count(Terrain.MOVABLE) == 8  # two pots

    # The throne room, where Link comes up the stairs onto the lower layer.
    throne, grid = at(emulator, fixtures, tables, "castle_throne")
    assert throne.link.layer == 1 and throne.location.room == 0x0051
    x, y = throne.link.position.xy
    assert grid.box_is_safe(throne.link.body, LOWER)
    assert grid.terrain_at(x, y + 16, UPPER) is Terrain.OVERLAY
    assert grid.count(Terrain.STAIRS, LOWER) == 8

    # The secret passage has a lower layer too, though Link stays on the upper one.
    uncle, grid = at(emulator, fixtures, tables, "castle_uncle")
    assert uncle.link.layer == 0
    assert grid.count(Terrain.FLOOR, LOWER) == 228 and grid.count(Terrain.OVERLAY, LOWER) == 3080
    assert grid.count(Terrain.SHALLOW_WATER) == 80 and grid.count(Terrain.CHEST) == 4


def walk(
    emulator: BizHawkEmulator, grid: TileGrid, start: GameState, button: Button, frames: int
) -> tuple[list[GameState], bool]:
    """Hold a direction. Stops early if the game takes Link somewhere or out of his hands."""
    states: list[GameState] = []
    for _ in range(frames):
        game = step(emulator, button)
        if (
            game.location != start.location
            or not game.can_act
            or game.link.layer != start.link.layer
            or game.link.health != start.link.health
        ):
            return states, False
        states.append(game)
    return states, True


def test_link_is_stopped_by_what_the_grid_calls_solid(
    emulator: BizHawkEmulator, fixtures: StateLibrary, tables: OverworldTables
) -> None:
    walked = stopped = 0
    for name in FIXTURES:
        for button, (dx, dy) in DIRECTIONS.items():
            start, grid = at(emulator, fixtures, tables, name)
            layer = layer_of(start)
            states, finished = walk(emulator, grid, start, button, 100)
            for game in states:
                walked += 1
                x, y, width, height = game.link.body
                corners = [(x, y), (x + width - 1, y), (x, y + height - 1), (x + 15, y + 15)]
                inside = [grid.terrain_at(px, py, layer) for px, py in corners]
                assert not any(kind in BLOCKS for kind in inside), (name, button, game.link)
            if not finished or len(states) < 20:
                continue
            if len({game.link.position for game in states[-10:]}) > 1:
                continue  # still walking
            # He stopped with the button held: something that is not open ground is just ahead.
            stopped += 1
            x, y, width, height = states[-1].link.body
            ahead = {
                grid.terrain_at(
                    (x - 1 if dx < 0 else x + width if dx > 0 else x + along),
                    (y - 1 if dy < 0 else y + height if dy > 0 else y + along),
                    layer,
                )
                for along in (0, 8, 15)
            }
            assert any(not kind.safe for kind in ahead), (name, button, states[-1].link, ahead)
    assert walked > 3000 and stopped >= 25


def test_lifting_a_bush_changes_the_grid(
    emulator: BizHawkEmulator, fixtures: StateLibrary, tables: OverworldTables
) -> None:
    start, before = at(emulator, fixtures, tables, "secret_bush")
    reader = TileReader(tables, refresh=30)
    assert reader.update(emulator, start) == before
    after = before
    for buttons in load_route(CASTLE).between("secret_bush", "secret_passage"):
        game = step(emulator, buttons)
        if game.is_indoors:
            break
        grid = reader.update(emulator, game)
        if grid is not None and game.location == start.location:
            after = grid
    assert before.count(Terrain.LIFTABLE) - after.count(Terrain.LIFTABLE) == 4  # one bush
    gone = [
        (x, y)
        for (x, y, was), (_, _, now) in zip(before.tiles(), after.tiles(), strict=True)
        if was != now
    ]
    assert len(gone) == 4
    # Under it is the hole Link falls down, which is not safe to stand on.
    assert {after.terrain_at(x, y) for x, y in gone} == {Terrain.PIT}
    assert reader.reads < 40  # it looked every half second, not every frame

    # In the passage the reader has a room, not the area.
    landed = GameState.read(emulator)
    for _ in range(200):
        if landed.can_act:
            break
        landed = step(emulator)
    room = reader.update(emulator, landed)
    assert (
        room is not None
        and room.plane is Plane.UNDERWORLD
        and room.covers(*landed.link.position.xy)
    )


def test_the_overlay_draws_on_the_real_game(
    emulator: BizHawkEmulator, fixtures: StateLibrary, tables: OverworldTables
) -> None:
    for name in ("castle_gate", "castle_west"):
        game, grid = at(emulator, fixtures, tables, name)
        overlay = Overlay(emulator.bridge, ["collision"])
        plain = emulator.screenshot(overlay=True)
        draw_tiles(overlay, game, grid)
        overlay.flush()
        shaded = emulator.screenshot(overlay=True)
        overlay.clear()
        assert shaded != plain, name
        assert emulator.screenshot(overlay=True) == plain, name
