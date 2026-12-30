"""Leave one room or overworld area for the next, and know where Link ended up.

`find_exits` lists the ways out of where Link is that he can reach: doors,
staircases and holes indoors; edges, doorways and holes outdoors. `take` walks
to one, goes through, waits for the game to finish changing the place, and
gives an `Arrival` that says where Link now is.

Where an exit leads is known beforehand only for a plain door between two
rooms, where the game's grid of rooms gives it. Everything else is found out
by going. That is deliberate: in a randomized game a doorway may lead anywhere.
"""

import enum
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from alttp_bot import memory_map as mm
from alttp_bot.control import step
from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import GameState, Location, Screen
from alttp_bot.movement import BUTTON, OPPOSITE, Outcome, Point
from alttp_bot.pathfinding import Box, Costs, NavGrid, Navigator, Reach, sprite_boxes
from alttp_bot.recovery import Recovery
from alttp_bot.rom import RomError, read_rom
from alttp_bot.rooms import DoorKind, RoomObjects, read_room
from alttp_bot.threat import Wary
from alttp_bot.tiles import TILE, Terrain, TileGrid, TileReader, direction, terrain

BLOCK = 16  # outdoors the game places things on 16-pixel blocks
_DOOR_TO_EDGE = 128  # a door this near the room's edge leads out of the room
_ROOM_STAIRS = frozenset({*range(0x30, 0x3A), 0x5E, 0x5F})  # staircases to another room
_DOOR_NEAR = 32  # pixels round a room's edge looked over for a doorway
_ROOM_SLACK = 8  # pixels short of a room's bottom edge that Link's reach stops
_PIT = 0x20
_WAY_OUT = frozenset({0x8E, 0x8F})  # the floor of a doorway that leads outdoors
_LEAN = 300  # frames to push at an exit before giving up
_SETTLE = 900  # frames to wait for the new place to be ready
_MIRROR_TRY = 60  # frames between presses of Y for the mirror
_PORTAL_OFF = 40
"""Frames to walk off a portal and as many to wait on it. The mirror puts Link down on
it, and it takes him only once he has been off it."""
_TALK = 600  # frames of text boxes on the way to an exit before giving up
_TAP = (2, 6)  # a text box wants A pressed for 2 frames, then let go for 6
_AFLOAT = 6
"""Pixels off its spot an exit in deep water may be taken from: Link drifts there,
and to stop him on the pixel took twice as long."""
_POOL = (-2, -14)
"""Where Link is over the middle of a whirlpool, from its own position. It has him
within about 6 pixels of that, each way."""
_IN_POOL = 2  # pixels off that before he steers back
_CARRY = 16
"""Frames ahead he looks when he steers for it. Let go, he drifts on some 20 pixels,
and without this he swam to and fro across it."""
_PACE = 4  # frames his speed is measured over


class ExitKind(enum.Enum):
    DOOR = "door"  # a door in a room's wall
    STAIRS = "stairs"  # a staircase to another room
    HOLE = "hole"  # a pit Link drops through
    EDGE = "edge"  # the edge of an overworld area
    ENTRANCE = "entrance"  # a doorway outdoors, into a building or cave
    PASSAGE = "passage"  # a place inside an area that leads out of it, as under a bridge
    MIRROR = "mirror"  # the magic mirror, out of the Dark World where Link stands
    PORTAL = "portal"  # what the mirror leaves in the Light World, back to where it was used
    WHIRLPOOL = "whirlpool"  # one that draws Link in and lets him out of its partner


@dataclass(frozen=True)
class Exit:
    kind: ExitKind
    spot: Point
    """Where Link stands to use it."""
    layer: int
    button: Button
    """The direction to walk from the spot to go through."""
    frames: float
    """About how long it takes to walk to the spot."""
    at: Point
    """Where the exit itself is: the middle of the door, or the corner of the tile."""
    leads_to: str | None = None
    """The name of the place beyond, when it can be known without going."""
    slot: int | None = None
    """For a door, its number in the room."""

    def __str__(self) -> str:
        beyond = f" to {self.leads_to}" if self.leads_to else ""
        return f"{self.kind.value}{beyond} at ({self.at[0]},{self.at[1]})"


@dataclass(frozen=True)
class Entrances:
    """Where the overworld's doorways are, from a table in the ROM.

    Each is an area number and a position in 16-pixel blocks from the area's
    top left. The table says where a way in is, which no randomizer moves.
    Where it leads is not read: that is found out by going in.

    Holes are not read from the ROM. One that is open shows in the tiles as a
    pit, and one under a bush is not known until the bush is lifted.
    """

    doors: tuple[tuple[int, int, int], ...]

    @classmethod
    def from_rom(cls, rom: bytes) -> "Entrances":
        areas, blocks = mm.ROM_ENTRANCE_AREAS[0], mm.ROM_ENTRANCE_BLOCKS[0]
        found = []
        for index in range(mm.ROM_ENTRANCE_AREAS[1] // 2):
            area = int.from_bytes(rom[areas + index * 2 :][:2], "little")
            where = int.from_bytes(rom[blocks + index * 2 :][:2], "little")
            # The game's index counts 2 for each block across and 128 for each down.
            found.append((area, (where & 0x7F) // 2, where >> 7))
        return cls(tuple(found))

    @classmethod
    def load(cls, path: Path) -> "Entrances":
        rom = read_rom(path)
        if len(rom) < mm.ROM_ENTRANCE_BLOCKS[0] + mm.ROM_ENTRANCE_BLOCKS[1]:
            raise RomError(f"{path.name} is too small to be the game")
        return cls.from_rom(rom)

    def doors_in(self, area: int, grid: TileGrid) -> list[Point]:
        """The top left corner of each doorway in an area, in world pixels."""
        found: list[Point] = []
        for where, column, row in self.doors:
            point = (grid.x + column * BLOCK, grid.y + row * BLOCK)
            if where == area and point not in found:
                found.append(point)
        return found


def _nearest(reach: Reach, layer: int, spots: Sequence[Point]) -> tuple[Point, float] | None:
    """The quickest of some spots to get to, with its time, if any can be reached."""
    timed = [(reach.frames_to(x, y, layer), (x, y)) for x, y in spots]
    known = [(frames, spot) for frames, spot in timed if frames is not None]
    if not known:
        return None
    frames, spot = min(known)
    return spot, frames


def _blocks(grid: TileGrid, layer: int, wanted: Callable[[int], bool]) -> Iterator[Box]:
    """Each rectangle of touching tiles of some kinds, as a box in world pixels."""
    raw, width, height = grid.layers[layer], grid.width, grid.height
    seen: set[int] = set()
    for index, tile in enumerate(raw):
        if index in seen or not wanted(tile):
            continue
        column, top = index % width, index // width
        right = column
        while right + 1 < width and wanted(raw[top * width + right + 1]):
            right += 1
        bottom = top
        while bottom + 1 < height and all(
            wanted(raw[(bottom + 1) * width + c]) for c in range(column, right + 1)
        ):
            bottom += 1
        seen.update(r * width + c for r in range(top, bottom + 1) for c in range(column, right + 1))
        yield (
            grid.x + column * TILE,
            grid.y + top * TILE,
            (right - column + 1) * TILE,
            (bottom - top + 1) * TILE,
        )


def beside(box: Box, button: Button, gap: int = 0) -> list[Point]:
    """Link's positions touching one side of a box, walking into it with `button`.

    `gap` leaves that many pixels between Link's body and the box.
    """
    x, y, width, height = box
    if button is Button.UP:  # below it
        return [(px, y + height + gap - 8) for px in range(x, x + width - 15, TILE)]
    if button is Button.DOWN:  # above it
        return [(px, y - 24 - gap) for px in range(x, x + width - 15, TILE)]
    if button is Button.LEFT:  # to its right
        return [(x + width + gap, py - 8) for py in range(y, y + height - 15, TILE)]
    return [(x - 16 - gap, py - 8) for py in range(y, y + height - 15, TILE)]


def _leads_outdoors(grid: TileGrid, layer: int, x: int, y: int) -> bool:
    """Whether the doorway at a position has the floor the game uses for a way outdoors."""
    column, row = (x - grid.x) // TILE, (y - grid.y) // TILE
    return any(
        grid.layers[layer][r * grid.width + c] in _WAY_OUT
        for r in range(max(row - 2, 0), min(row + 2, grid.height))
        for c in range(max(column - 2, 0), min(column + 2, grid.width))
    )


def _door_exits(reach: Reach, location: Location, room: RoomObjects) -> Iterator[Exit]:
    grid = reach.nav.grid
    left = (location.room % mm.ROOMS_PER_ROW) * mm.ROOM_SIZE
    top = (location.room // mm.ROOMS_PER_ROW) * mm.ROOM_SIZE
    steps = {Button.UP: -mm.ROOMS_PER_ROW, Button.DOWN: mm.ROOMS_PER_ROW, Button.LEFT: -1}
    for door, spot in reach.things(room).doors:
        button = BUTTON[spot.facing]
        x, y = door.position.x - left, door.position.y - top
        to_edge = {
            Button.UP: y,
            Button.DOWN: mm.ROOM_SIZE - y,
            Button.LEFT: x,
            Button.RIGHT: mm.ROOM_SIZE - x,
        }[button]
        if to_edge > _DOOR_TO_EDGE:
            continue  # a doorway between two parts of this room
        beyond = None
        outdoors = _leads_outdoors(grid, door.layer, door.position.x, door.position.y)
        if door.kind is DoorKind.OPEN and not outdoors:
            beyond = f"room {location.room + steps.get(button, 1):04X}"
        yield Exit(
            ExitKind.DOOR,
            spot.point,
            spot.layer,
            button,
            spot.frames,
            (door.position.x, door.position.y),
            beyond,
            door.slot,
        )


def _tile_exits(
    reach: Reach, grid: TileGrid, kind: ExitKind, wanted: Callable[[int], bool], gap: int
) -> Iterator[Exit]:
    """An exit for each block of tiles of some kinds that Link can get beside."""
    for layer in range(len(grid.layers)):
        for box in _blocks(grid, layer, wanted):
            ways = []
            for button in (Button.UP, Button.DOWN, Button.LEFT, Button.RIGHT):
                found = _nearest(reach, layer, beside(box, button, gap))
                if found:
                    ways.append((found[1], found[0], button))
            if not ways and kind is ExitKind.HOLE:
                ways = _drops_into(reach, grid, layer, box)
            if ways:
                frames, spot, button = min(ways)
                yield Exit(kind, spot, layer, button, frames, (box[0], box[1]))


_DROP = 120  # pixels above a pit to look for a ledge Link can jump off into it


def _drops_into(
    reach: Reach, grid: TileGrid, layer: int, box: Box
) -> list[tuple[float, Point, Button]]:
    """A place above a pit Link cannot get beside, at the top of a ledge he jumps
    off into it: Kakariko's well is reached so, from the cliff above."""
    x, top = box[0], box[1]
    raw = grid.layers[layer]
    for y in range(top - 24 - TILE, top - 24 - _DROP, -TILE):
        row = (y + 24 - grid.y) // TILE
        columns = ((x - grid.x) // TILE, (x - grid.x) // TILE + 1)
        if not 0 <= row < grid.height or not all(0 <= c < grid.width for c in columns):
            break
        tiles = [raw[row * grid.width + c] for c in columns]
        if all(terrain(tile) is Terrain.LEDGE and direction(tile) == (0, 1) for tile in tiles):
            frames = reach.frames_to(x, y, layer)
            return [] if frames is None else [(frames, (x, y), Button.DOWN)]
    return []


def _edge_exits(reach: Reach, grid: TileGrid, layer: int = 0, slack: int = 0) -> Iterator[Exit]:
    """One exit for each stretch of an area's edge that Link can walk off.

    Indoors it is the edge of the room, where a passage runs on into the next
    one with no door. Link's reach stops `slack` pixels short of the bottom there.
    """
    right, bottom = grid.x + grid.width * TILE - 16, grid.y + grid.height * TILE - 24 - slack
    lines: dict[Button, list[Point]] = {button: [] for button in BUTTON.values()}
    for x, y in reach.points(layer):
        if y <= grid.y - 8:
            lines[Button.UP].append((x, y))
        if y >= bottom:
            lines[Button.DOWN].append((x, y))
        if x <= grid.x:
            lines[Button.LEFT].append((x, y))
        if x >= right:
            lines[Button.RIGHT].append((x, y))
    for button, points in lines.items():
        if points:
            # Only the outermost line of positions: one exit for a passage, not one a row.
            far = {Button.UP: min, Button.LEFT: min}.get(button, max)
            along = 1 if button in (Button.UP, Button.DOWN) else 0
            edge = far(point[along] for point in points)
            points = [point for point in points if point[along] == edge]
        points.sort()
        run: list[Point] = []
        for point in [*points, None]:
            joined = (
                point is not None
                and run
                and abs(point[0] - run[-1][0]) + abs(point[1] - run[-1][1]) == TILE
            )
            if run and not joined:
                found = _nearest(reach, layer, run)
                assert found is not None
                middle = run[len(run) // 2]
                if not (slack and _by_a_door(grid, layer, middle)):
                    yield Exit(ExitKind.EDGE, found[0], layer, button, found[1], middle)
                run = []
            if point is not None:
                run.append(point)


def _by_a_door(grid: TileGrid, layer: int, point: Point) -> bool:
    """Whether a room's edge is a doorway there, which the room's doors already cover."""
    x, y = point
    return any(
        grid.covers(x + dx, y + dy) and grid.terrain_at(x + dx, y + dy, layer) is Terrain.DOOR
        for dx in range(-_DOOR_NEAR, _DOOR_NEAR + 1, TILE)
        for dy in range(-_DOOR_NEAR, _DOOR_NEAR + 1, TILE)
    )


def _entrance_exits(reach: Reach, doors: Sequence[Point]) -> Iterator[Exit]:
    for x, y in doors:
        # Link walks up into a doorway. It is one block wide or two, and the table
        # gives its left block, so try the middle of two first, and the nearest
        # place below it that he fits. A few, like the tavern's back door, are at
        # the foot of an alley from the north, and he walks down into them.
        ways = [
            *[((x + dx, y + dy), Button.UP) for dy in (8, 16, 24) for dx in (8, 0)],
            *[((x + dx, y + dy), Button.DOWN) for dy in (0, -8, -16) for dx in (8, 0)],
        ]
        for spot, button in ways:
            frames = reach.frames_to(*spot, 0)
            if frames is not None:
                yield Exit(ExitKind.ENTRANCE, spot, 0, button, frames, (x, y))
                break


def find_exits(
    reach: Reach,
    state: GameState,
    room: RoomObjects | None = None,
    entrances: Entrances | None = None,
) -> tuple[Exit, ...]:
    """The ways out of where Link is that he can reach, quickest to get to first.

    Indoors pass the room's objects, for its doors. Outdoors pass the ROM's
    `Entrances`, for the doorways; without them only edges and holes are found.
    """
    grid, location = reach.nav.grid, state.location
    found: list[Exit] = []
    if location.indoors:
        if room is not None:
            found.extend(_door_exits(reach, location, room))
        found.extend(
            _tile_exits(reach, grid, ExitKind.STAIRS, lambda tile: tile in _ROOM_STAIRS, 0)
        )
        for layer in range(len(grid.layers)):
            found.extend(_edge_exits(reach, grid, layer, _ROOM_SLACK))
    else:
        found.extend(_edge_exits(reach, grid))
        if entrances is not None:
            found.extend(_entrance_exits(reach, entrances.doors_in(location.screen, grid)))
    found.extend(_tile_exits(reach, grid, ExitKind.HOLE, lambda tile: tile == _PIT, 0))
    return tuple(sorted(found, key=lambda exit_: exit_.frames))


def survey(
    emulator: Emulator,
    state: GameState,
    grid: TileGrid,
    entrances: Entrances | None = None,
    costs: Costs | None = None,
) -> tuple[Exit, ...]:
    """Read what is needed and list the exits Link can reach from where he stands."""
    link = state.link
    reach = NavGrid(grid, costs).reach((link.x, link.y, link.layer))
    room = read_room(emulator, state, grid) if state.is_indoors else None
    return find_exits(reach, state, room, entrances)


@dataclass(frozen=True)
class Arrival:
    """How going through an exit ended."""

    exit: Exit
    left: str
    """The name of the place Link set out from."""
    state: GameState
    """The game once it was over."""
    frames: int
    problem: str | None = None
    """Why it failed, if it did."""

    @property
    def place(self) -> str:
        """The name of the place Link is in now."""
        return self.state.location.name

    @property
    def arrived(self) -> bool:
        """Link is somewhere new, and in control."""
        return self.problem is None

    @property
    def as_expected(self) -> bool:
        """Link is where the exit was known to lead. True when nothing was known."""
        return self.arrived and self.exit.leads_to in (None, self.place)

    def __str__(self) -> str:
        link = self.state.link
        if self.problem:
            return f"did not get through the {self.exit}: {self.problem}"
        return (
            f"{self.left} to {self.place} by the {self.exit.kind.value} in {self.frames} frames, "
            f"now at ({link.x},{link.y}) on layer {link.layer}"
        )


def whirlpool(at: Point, reach: Reach) -> Exit | None:
    """The whirlpool at a position, as an exit, if Link can swim to it."""
    spot = (at[0] + _POOL[0], at[1] + _POOL[1])
    frames = reach.frames_to(*spot)
    if frames is None:
        return None
    return Exit(ExitKind.WHIRLPOOL, spot, 0, Button.NONE, frames, at)


def _over(spot: Point, box: Box) -> bool:
    """Whether Link's body at a spot is over a box."""
    x, y, width, height = box
    return (
        x < spot[0] + 16 and spot[0] < x + width and y < spot[1] + 24 and spot[1] + 8 < y + height
    )


def toward(here: Point, there: Point, slack: int) -> Button:
    """The buttons that steer Link to a point, with none for an axis within `slack` of it."""
    buttons = Button.NONE
    for off, less, more in (
        (there[0] - here[0], Button.LEFT, Button.RIGHT),
        (there[1] - here[1], Button.UP, Button.DOWN),
    ):
        if abs(off) > slack:
            buttons |= more if off > 0 else less
    return buttons


class Crossing:
    """Takes Link through an exit, one frame at a time.

    Call `update` once a frame with the state, the tile grid if there is one,
    boxes to avoid and any `threat.danger`, and hold the buttons it gives. When `done` is set,
    `problem` is None if Link is in a new place and in control.

    It walks to the exit's spot, pushes on in the exit's direction until the
    game takes over, and then waits. A text box that comes up on the way in or
    once Link is through is pressed past, if `talk` is set. The wait is over
    when the place has changed and Link has been in control for a few frames.

    `recoveries` lists what the walk to the exit did about being stuck. When
    `reread` is True, whoever owns the tile reader should make it read afresh.
    """

    def __init__(self, exit_: Exit, *, talk: bool = True, costs: Costs | None = None) -> None:
        self.exit = exit_
        self.talk = talk
        self.done = False
        self.problem: str | None = None
        self.reason = f"going to the {exit_}"
        self.frames = 0
        self.left: str | None = None
        self.reread = False
        """True for the one update on which the tiles should be read afresh."""
        self._costs = costs
        self._navigator: Navigator | None = None
        self._leaning = 0
        self._trail: list[Point] = []
        """Where Link has been these last few frames, to tell how fast he drifts."""
        self._waiting = 0
        self._steady = 0
        self._taps = 0
        self._talked = 0

    def _fail(self, problem: str) -> Button:
        self.done, self.problem, self.reason = True, problem, problem
        return Button.NONE

    def update(
        self,
        state: GameState,
        grid: TileGrid | None,
        avoid: Sequence[Box] = (),
        danger: Sequence[tuple[Box, int]] = (),
    ) -> Button:
        self.reread = False
        if self.done:
            return Button.NONE
        self.frames += 1
        if self.left is None:
            self.left = state.location.name
        if state.screen is Screen.DIALOG and self.talk:
            self._taps += 1
            self._talked += 1
            if self._talked > _TALK and state.location.name == self.left:
                return self._fail("a text box kept coming back: someone will not let Link by")
            self.reason = "pressing past a text box"
            return Button.A if (self._taps - 1) % sum(_TAP) < _TAP[0] else Button.NONE
        self._taps = 0
        if state.screen in (Screen.DYING, Screen.GAME_OVER):
            return self._fail("Link died")
        if state.location.name != self.left:
            # Through. The game is still bringing the new place in.
            self._waiting += 1
            self._steady = self._steady + 1 if state.can_act and grid is not None else 0
            if self._steady >= 3:
                self.done = True
                self.reason = f"arrived in {state.location.name}"
            elif self._waiting > _SETTLE:
                return self._fail(f"{state.location.name} was not ready after {_SETTLE} frames")
            else:
                self.reason = f"waiting for {state.location.name}"
            return Button.NONE
        if self._navigator is None:
            if grid is None:
                self.reason = "waiting to look round"
                return Button.NONE
            x, y = self.exit.spot
            afloat = grid.terrain_at(x + 8, y + 16, self.exit.layer) is Terrain.DEEP_WATER
            self._navigator = Navigator(
                self.exit.spot, self.exit.layer, _AFLOAT if afloat else 1, costs=self._costs
            )
        if self.exit.kind is ExitKind.PORTAL:
            avoid = [box for box in avoid if not _over(self.exit.spot, box)]
        if self.exit.kind is ExitKind.WHIRLPOOL:
            self._trail = [*self._trail[-_PACE:], (state.link.x, state.link.y)]
            avoid = [box for box in avoid if not _over(self.exit.spot, box)]
        if not self._navigator.done:
            buttons = self._navigator.update(state, grid, avoid, danger)
            self.reread = self._navigator.reread
            if not self._navigator.done:
                self.reason = self._navigator.reason
                return buttons
            if self._navigator.outcome is not Outcome.ARRIVED:
                return self._fail(f"could not get to it: {self._navigator.reason}")
        self._leaning += 1
        if self._leaning > _LEAN:
            return self._fail(f"pushed at it for {_LEAN} frames and nothing happened")
        self.reason = f"going through the {self.exit}"
        if self.exit.kind is ExitKind.MIRROR:
            # Y, let go between tries: held, it is one press, which a hit may have lost.
            press = state.can_act and self._leaning % _MIRROR_TRY < 2
            return self.exit.button if press else Button.NONE
        if self.exit.kind is ExitKind.PORTAL:
            # Off it and on again, a new way each time, for one side may be a wall.
            turn, since = divmod(self._leaning, 3 * _PORTAL_OFF)
            if _PORTAL_OFF <= since < 2 * _PORTAL_OFF and state.can_act:
                return tuple(BUTTON.values())[turn % len(BUTTON)]
            return toward((state.link.x, state.link.y), self.exit.spot, 1)
        if self.exit.kind is ExitKind.WHIRLPOOL:
            # Swimming carries him on past it, so he steers for its middle all the
            # while, from where he would drift to.
            (x0, y0), (x, y), frames = self._trail[0], self._trail[-1], len(self._trail) - 1
            carry = _CARRY / frames if frames else 0
            ahead = (round(x + (x - x0) * carry), round(y + (y - y0) * carry))
            return toward(ahead, self.exit.spot, _IN_POOL)
        if self.exit.kind is ExitKind.PASSAGE and grid is not None:
            x, y = state.link.x + 8, state.link.y + 16  # the middle of his body
            around = ((x + dx, y + dy) for dx in (-4, 3) for dy in (-4, 3))
            if all(grid.terrain_at(*each) is Terrain.WARP for each in around):
                # A warp tile takes him only if he stops on it: at a walk he is soon over it.
                return Button.NONE
        # Held even while the game has hold of Link: a pit draws him in only as
        # long as he keeps walking into it.
        return self.exit.button

    @property
    def recoveries(self) -> list[Recovery]:
        return self._navigator.recoveries if self._navigator is not None else []

    def arrival(self, state: GameState) -> Arrival:
        return Arrival(
            self.exit, self.left or state.location.name, state, self.frames, self.problem
        )


class Crosser(Protocol):
    """What takes Link through an exit a frame at a time: a `Crossing`, or something like one."""

    done: bool
    problem: str | None
    reason: str
    reread: bool

    @property
    def recoveries(self) -> list[Recovery]: ...

    def update(
        self, state: GameState, grid: TileGrid | None, avoid: Sequence[Box] = ()
    ) -> Button: ...


def take(
    emulator: Emulator,
    exit_: Exit,
    tiles: TileReader,
    *,
    talk: bool = True,
    avoid_sprites: bool = True,
    costs: Costs | None = None,
    wary: Wary | None = None,
    on_frame: Callable[[GameState, Button, Crossing], None] | None = None,
) -> Arrival:
    """Walk to an exit and go through it, stepping the game until Link is in the new place.

    It does not raise when that fails: check `arrival.arrived`. The tile
    reader notices the new place by itself, so it is ready to use again.
    With a `Wary`, the way keeps clear of enemies and Link steps out of the
    way of any that is about to touch him.
    """
    crossing = Crossing(exit_, talk=talk, costs=costs)
    state = GameState.read(emulator)
    while True:
        grid = tiles.update(emulator, state)
        boxes = sprite_boxes(state) if avoid_sprites and grid is not None else ()
        if wary is None:
            buttons = crossing.update(state, grid, boxes)
        else:
            wary.look(state, grid)
            buttons = wary.steer(state, grid, crossing.update(state, grid, boxes, wary.field))
        if crossing.reread:
            tiles.invalidate()
        if crossing.done:
            return crossing.arrival(state)
        if on_frame:
            on_frame(state, buttons, crossing)
        state = step(emulator, buttons)


def way_back(arrival: Arrival, exits: Sequence[Exit]) -> Exit | None:
    """The exit that leads back the way Link came: the nearest one facing the other way.

    This is a guess from where Link is standing. It is right for a door, a
    doorway or an edge he has just come through, and there is none for a hole, a whirlpool
    or the mirror and its portal.
    """
    if arrival.exit.button not in BUTTON.values() or arrival.exit.kind is ExitKind.HOLE:
        return None
    back = {value: BUTTON[OPPOSITE[key]] for key, value in BUTTON.items()}[arrival.exit.button]
    if arrival.exit.kind is ExitKind.ENTRANCE:
        back = Button.DOWN
    for exit_ in exits:
        if exit_.button is back and exit_.frames < 60:
            return exit_
    return None


__all__ = [
    "Arrival",
    "Crossing",
    "Entrances",
    "Exit",
    "ExitKind",
    "beside",
    "find_exits",
    "survey",
    "take",
    "way_back",
    "whirlpool",
]
