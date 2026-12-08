"""Drawings on top of the game picture that show what the bot is thinking.

Shapes are collected during a frame and sent together by `flush`, which replaces
whatever was drawn before. Each shape belongs to a layer, and layers that are
switched off cost nothing. An overlay made with no bridge draws nothing at all, so
behaviours can draw unconditionally.
"""

import itertools
from collections.abc import Iterable, Sequence
from typing import Protocol

from alttp_bot.bridge import Command
from alttp_bot.catalogue import Category
from alttp_bot.gamestate import GameState
from alttp_bot.rooms import RoomObjects
from alttp_bot.tiles import LOWER, UPPER, Terrain, TileGrid

SCREEN_WIDTH = 256
SCREEN_HEIGHT = 224

LAYERS = ("goals", "path", "target", "hitboxes", "collision")

WHITE = 0xFFFFFFFF
YELLOW = 0xFFFFE040
GREEN = 0xFF40FF60
RED = 0xFFFF4040
CYAN = 0xFF40E0FF
_SHADE = 0xB0000000
_COLLISION_FILL = 0x50FF4040
_DANGER_FILL = 0x603060FF
_LEDGE_FILL = 0x60FFE040
_OBJECT_FILL = 0x6040FF60
_PASSAGE_FILL = 0x6040E0FF

_LINE_HEIGHT = 8  # of BizHawk's small pixel font


class Drawer(Protocol):
    """Anything that can take bridge commands. `Bridge` is one."""

    def request(self, commands: Iterable[Command], timeout: float | None = None) -> list[str]: ...


def parse_layers(text: str) -> frozenset[str]:
    """Turn "goals,path" or "all" into a set of layer names."""
    if text == "all":
        return frozenset(LAYERS)
    layers = frozenset(part.strip() for part in text.split(",") if part.strip())
    unknown = sorted(layers - set(LAYERS))
    if unknown:
        raise ValueError(
            f"unknown overlay layer(s): {', '.join(unknown)} (have: {', '.join(LAYERS)})"
        )
    return layers


def _hex(colour: int | None) -> str:
    return "" if colour is None else f"{colour:08X}"


class Overlay:
    def __init__(self, drawer: Drawer | None = None, layers: Iterable[str] = LAYERS) -> None:
        self._drawer = drawer
        self.layers = frozenset(layers) if drawer else frozenset()
        self._camera = (0, 0)
        self._commands: list[Command] = []
        self._drawn = False

    @property
    def active(self) -> bool:
        return bool(self.layers)

    def set_camera(self, x: int, y: int) -> None:
        """Where the top-left of the screen is in the game's own coordinates."""
        self._camera = (x, y)

    def _on_screen(self, x1: int, y1: int, x2: int, y2: int) -> bool:
        return (
            max(x1, x2) >= 0
            and min(x1, x2) < SCREEN_WIDTH
            and max(y1, y2) >= 0
            and min(y1, y2) < SCREEN_HEIGHT
        )

    def _box(self, x1: int, y1: int, x2: int, y2: int, colour: int, fill: int | None) -> None:
        if self._on_screen(x1, y1, x2, y2):
            self._commands.append(("draw_box", x1, y1, x2, y2, _hex(colour), _hex(fill)))

    def _line(self, x1: int, y1: int, x2: int, y2: int, colour: int) -> None:
        if self._on_screen(x1, y1, x2, y2):
            self._commands.append(("draw_line", x1, y1, x2, y2, _hex(colour)))

    def text(self, x: int, y: int, text: str, colour: int = WHITE, layer: str = "goals") -> None:
        """Text at a screen position, on a dark background."""
        if layer in self.layers:
            clean = text.replace("\t", " ").replace("\n", " ")
            self._commands.append(("draw_text", x, y, _hex(colour), _hex(_SHADE), clean))

    def hud(self, goals: Sequence[str], decision: str = "", buttons: str = "") -> None:
        """The goal stack, outermost first, then the current decision and buttons."""
        y = 1
        for depth, goal in enumerate(goals):
            self.text(1 + 4 * depth, y, goal, YELLOW)
            y += _LINE_HEIGHT
        if decision:
            self.text(1, y, decision, WHITE)
            y += _LINE_HEIGHT
        if buttons:
            self.text(1, y, buttons, CYAN)

    def box(
        self, x: int, y: int, width: int, height: int, colour: int = RED, layer: str = "hitboxes"
    ) -> None:
        """A rectangle in game coordinates, such as a hitbox."""
        if layer in self.layers:
            left, top = x - self._camera[0], y - self._camera[1]
            self._box(left, top, left + width - 1, top + height - 1, colour, None)

    def label(
        self, x: int, y: int, text: str, colour: int = WHITE, layer: str = "hitboxes"
    ) -> None:
        """Text at a point in game coordinates, such as a name over a hitbox."""
        sx, sy = x - self._camera[0], y - self._camera[1]
        if 0 <= sx < SCREEN_WIDTH and 0 <= sy < SCREEN_HEIGHT:
            self.text(sx, sy, text, colour, layer)

    def path(self, points: Sequence[tuple[int, int]], colour: int = GREEN) -> None:
        """A planned route through points in game coordinates."""
        if "path" not in self.layers:
            return
        cx, cy = self._camera
        for (x1, y1), (x2, y2) in itertools.pairwise(points):
            self._line(x1 - cx, y1 - cy, x2 - cx, y2 - cy, colour)

    def target(self, x: int, y: int, colour: int = YELLOW) -> None:
        """A cross on the point the bot is heading for, in game coordinates."""
        if "target" not in self.layers:
            return
        sx, sy = x - self._camera[0], y - self._camera[1]
        self._line(sx - 4, sy, sx + 4, sy, colour)
        self._line(sx, sy - 4, sx, sy + 4, colour)

    def collision(self, cells: Iterable[tuple[int, int]], size: int = 8) -> None:
        """Shade blocked cells. Each cell is its top-left corner in game coordinates."""
        if "collision" not in self.layers:
            return
        cx, cy = self._camera
        for x, y in cells:
            left, top = x - cx, y - cy
            self._box(left, top, left + size - 1, top + size - 1, _COLLISION_FILL, _COLLISION_FILL)

    def shade(self, x: int, y: int, width: int, height: int, fill: int = _COLLISION_FILL) -> None:
        """Fill a rectangle in game coordinates, on the collision layer."""
        if "collision" in self.layers:
            left, top = x - self._camera[0], y - self._camera[1]
            self._box(left, top, left + width - 1, top + height - 1, fill, fill)

    def flush(self) -> None:
        """Show this frame's shapes in place of the last frame's."""
        if self._drawer and (self._commands or self._drawn):
            self._drawer.request([("draw_clear",), *self._commands])
        self._drawn = bool(self._commands)
        self._commands = []

    def clear(self) -> None:
        self._commands = []
        self.flush()


_CATEGORY_COLOURS = {
    Category.HOSTILE: RED,
    Category.PICKUP: GREEN,
    Category.INTERACTIVE: YELLOW,
    Category.NEUTRAL: CYAN,
    Category.UNKNOWN: WHITE,
}


def draw_world(overlay: Overlay, state: GameState) -> None:
    """Draw Link's hitbox, and every sprite's with its name, on the hitboxes layer.

    Hostile sprites are red, pickups green, things to push or lift yellow, and
    harmless ones cyan. Ancillae are marked with a small white box.
    """
    if "hitboxes" not in overlay.layers:
        return
    overlay.set_camera(*state.camera)
    overlay.box(*state.link.body, colour=WHITE)
    for sprite in state.visible_sprites:
        colour = _CATEGORY_COLOURS[sprite.category]
        x, y, width, height = sprite.box
        overlay.box(x, y, width, height, colour)
        overlay.label(x, y + height + 1, sprite.name, colour)
    for ancilla in state.ancillae:
        overlay.box(ancilla.position.x, ancilla.position.y, 8, 8, WHITE)


_TILE_FILLS = {
    Terrain.PIT: _DANGER_FILL,
    Terrain.DEEP_WATER: _DANGER_FILL,
    Terrain.SPIKES: _DANGER_FILL,
    Terrain.LEDGE: _LEDGE_FILL,
    Terrain.LIFTABLE: _OBJECT_FILL,
    Terrain.MOVABLE: _OBJECT_FILL,
    Terrain.CHEST: _OBJECT_FILL,
    Terrain.BREAKABLE: _OBJECT_FILL,
    Terrain.DOOR: _PASSAGE_FILL,
    Terrain.STAIRS: _PASSAGE_FILL,
    Terrain.WARP: _PASSAGE_FILL,
}


def _tile_fill(terrain: Terrain) -> int | None:
    fill = _TILE_FILLS.get(terrain)
    return fill if fill else (_COLLISION_FILL if terrain.solid else None)


def draw_tiles(overlay: Overlay, state: GameState, grid: TileGrid | None) -> None:
    """Shade the tiles in the picture by what they are, on the collision layer.

    Walls are red; pits, deep water and spikes blue; ledges yellow; things to lift,
    push or open green; doors and stairs cyan. Floor is left clear. Indoors it
    shows the layer Link is on.
    """
    if grid is None or "collision" not in overlay.layers:
        return
    overlay.set_camera(*state.camera)
    layer = LOWER if state.is_indoors and state.link.layer else UPPER
    view = (state.camera[0], state.camera[1], SCREEN_WIDTH, SCREEN_HEIGHT)
    for fill in dict.fromkeys([_COLLISION_FILL, *_TILE_FILLS.values()]):

        def wanted(terrain: Terrain, fill: int = fill) -> bool:
            return _tile_fill(terrain) == fill

        for x, y, width, height in grid.runs(wanted, layer, view):
            overlay.shade(x, y, width, height, fill)


def draw_room(overlay: Overlay, state: GameState, room: RoomObjects | None) -> None:
    """Mark the room's doors, chests, pots, blocks and torches, on the hitboxes layer.

    Things still to be dealt with are yellow: a closed door, an unopened chest, a
    pot. Open doors are cyan. Opened chests and unlit torches are white.
    """
    if room is None or "hitboxes" not in overlay.layers:
        return
    overlay.set_camera(*state.camera)
    for door in room.doors:
        colour = CYAN if door.open else YELLOW
        x, y = door.position.xy
        overlay.box(x - 16, y - 16, 32, 32, colour)
        overlay.label(x - 16, y - 4, f"door {door.slot} {door.kind.value}", colour)
    for chest in room.chests:
        colour = WHITE if chest.opened else YELLOW
        overlay.box(*chest.box, colour=colour)
        overlay.label(chest.position.x, chest.position.y - 8, f"chest {chest.slot}", colour)
    for thing in room.objects:
        if thing.present:
            overlay.box(*thing.box, colour=YELLOW)
    for torch in room.torches:
        overlay.box(*torch.box, colour=YELLOW if torch.lit else WHITE)
