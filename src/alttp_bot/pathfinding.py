"""Find a way for Link across one room or one overworld area.

The search runs over the tile grid. A place Link can stand is a "node": his 16
by 16 body sitting on two by two tiles that can all be walked on. Using the
body's own size this way is the same as growing every obstacle by Link's size,
and it is exact, because the game's tiles and Link's body share the 8-pixel grid.

`NavGrid.plan` gives a `Route`: legs of waypoints for `movement` to walk, with
the stairs and ledge hops between them. `NavGrid.reach` answers what can be
reached at all. `Navigator` walks a route one frame at a time and plans again
when the ground changes or something gets in the way.

Costs are in frames of walking, so the cheapest route is the quickest.
"""

import enum
import heapq
import math
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace

from alttp_bot import memory_map as mm
from alttp_bot.control import step
from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import Facing, GameState, Link, Plane, Screen
from alttp_bot.movement import (
    OPPOSITE,
    PATIENCE,
    VECTOR,
    Mover,
    MoveResult,
    Outcome,
    Point,
    clear_line,
)
from alttp_bot.recovery import Ladder, Oscillation, Recovery, Rung
from alttp_bot.rooms import Chest, Door, RoomObject, RoomObjects, Side
from alttp_bot.tiles import BUSHES, TILE, Terrain, TileGrid, TileReader, direction, terrain

type Box = tuple[int, int, int, int]
type Place = tuple[int, int, int]
"""Link's x, y and layer."""

BODY = 2  # Link's body is two tiles each way
_UNIT = 3  # cost units to a frame: walking a tile straight is 16, diagonally 24
_WALK = 16
_MANUAL_STAIRS = 0x22  # stairs inside a room that Link walks over himself, slowly
_SWAP_STAIRS = frozenset({0x1E, 0x1F, 0x3E, 0x3F})  # stairs that carry him to the other layer
_PLAIN_STAIRS = frozenset({0x1D, 0x3D})  # stairs that carry him and leave him on his layer
_AUTO_STAIRS = _SWAP_STAIRS | _PLAIN_STAIRS
_STAIR_RIDE = 60 * _UNIT
_HOP = 60 * _UNIT  # about 20 frames of leaning on the ledge, then 40 in the air
_HOP_REACH = 24  # tiles: how far below a ledge to look for the landing
_BRINK = 64  # what a step along the very side of a room costs, floor being 16
_AVOID = 240  # a node under a box to avoid
_OFF = 8
"""What each pixel costs from somewhere the search would not go: four times a walk's.
The nearest way back is best, because the others can lead over what kept the search
off. In Zora's Domain Link was a pixel off the shallows, made for a place further
along, and swam into the deep water in the corner between, some forty times."""
_DOORWAY = 32  # doorways are walked through, inside a room too, but are no short cut
_PIT_EDGES = frozenset(
    {(True, False, False, False), (False, True, False, False), (True, True, False, False)}
)
"""Which of a body's four tiles (top left, top right, bottom left, bottom right)
may be over a pit: those of its top row. With his feet over one the game draws
him in: in the cave on the lake's south shore he walks below its pits, and falls
into them walking above."""
PIT_EDGE_ROOMS = frozenset({0x0123})
"""The rooms whose only ways across run along a pit's edge, where `Costs.pit_edge`
lets Link walk with the top of his body over it: the cave on the lake's south
shore, whose strips of floor between its pits meet only in a row one tile high
below them. Elsewhere a pit's edge is kept off: allowed everywhere, it changed
Link's way through a room of the castle's dungeon into one where its guards
killed him."""
_CARDINALS = ((0, -1), (0, 1), (-1, 0), (1, 0))
_PIT_TILES = bytes(int(terrain(tile) is Terrain.PIT) for tile in range(256))
_LEDGE_TILES = bytes(int(terrain(tile) is Terrain.LEDGE) for tile in range(256))
_CONVEYOR_TILES = bytes(int(terrain(tile) is Terrain.CONVEYOR) for tile in range(256))
_STEPS = (*_CARDINALS, (-1, -1), (1, -1), (-1, 1), (1, 1))
_BUTTONS = {(0, -1): Button.UP, (0, 1): Button.DOWN, (-1, 0): Button.LEFT, (1, 0): Button.RIGHT}


def _room(grid: TileGrid) -> int | None:
    """The room a grid is of, or None out of doors."""
    if grid.plane is not Plane.UNDERWORLD:
        return None
    return (grid.y // mm.ROOM_SIZE) * mm.ROOMS_PER_ROW + grid.x // mm.ROOM_SIZE


def _overlaps(x: int, y: int, boxes: Iterable[Box]) -> bool:
    """Whether Link's body at a position overlaps any of the boxes."""
    return any(
        x < bx + bw and bx < x + 16 and y + 8 < by + bh and by < y + 24 for bx, by, bw, bh in boxes
    )


def _drops(way: tuple[int, int] | None, step: tuple[int, int], indoors: bool) -> bool:
    """Whether a ledge tile that runs `way` is jumped off by a step: outdoors only
    the way it says, indoors either way along its axis."""
    if way is None:
        return False
    if not indoors:
        return way == step
    return way in (step, (-step[0], -step[1]))


def _past(
    raw: bytes, width: int, height: int, edge: Iterable[Point], step: Point
) -> Terrain | None:
    """What lies just past each of the ledge tiles Link's body leads onto, if the
    same for all of them: a wall, or the other layer's floor showing through."""
    dc, dr = step
    found: set[Terrain] = set()
    for c, r in edge:
        c, r = c + dc, r + dr
        while 0 <= c < width and 0 <= r < height and terrain(raw[r * width + c]) is Terrain.LEDGE:
            c, r = c + dc, r + dr
        if not (0 <= c < width and 0 <= r < height):
            return None
        found.add(terrain(raw[r * width + c]))
    return found.pop() if len(found) == 1 else None


def _crosses(start: Point, points: Iterable[Point], boxes: Sequence[Box]) -> bool:
    """Whether Link's body overlaps any of the boxes on the way through some points."""
    if not boxes:
        return False
    here = start
    for point in points:
        steps = max(1, math.ceil(max(abs(point[0] - here[0]), abs(point[1] - here[1])) / 4))
        for index in range(steps + 1):
            x = here[0] + (point[0] - here[0]) * index // steps
            y = here[1] + (point[1] - here[1]) * index // steps
            if _overlaps(x, y, boxes):
                return True
        here = point
    return False


@dataclass(frozen=True)
class Costs:
    """What the search may walk on, and how it weighs it.

    Pits, warps and everything solid are never walked on. A cost here is how
    many times slower than plain floor a tile counts as; None forbids it, as it
    does deep water unless Link is to swim (`SWIMMING`).
    """

    spikes: float | None = None
    ice: float | None = 2.0
    switches: float | None = 15.0
    """Floor switches and star tiles do something when stepped on, so they are avoided:
    a long way round is better. A switch that toggles shutters shuts again what
    the last step on it opened, as in the Eastern Palace's dark room. A step of
    an edge that means to press one walks onto it itself."""
    with_conveyor: float = 0.6
    against_conveyor: float | None = 4.0
    across_conveyor: float = 1.5
    bushes: float | None = None
    """Bushes, to plan a way to cut through. Left out, they are walls like rocks."""
    pit_edge: float | None = 4.0
    """Standing with the top of Link's body over a pit, his feet clear of it, in
    the rooms of `PIT_EDGE_ROOMS`. The game drops him only when all four corners
    of his body are over a pit, and draws him toward it when some are; walked on
    steadily, he gets by. None forbids it there too."""
    deep_water: float | None = None
    """Swimming, which takes the flippers: without them Link is put back on land,
    with less health. Forbidden unless asked for, as `SWIMMING` does."""

    def table(self) -> bytes:
        """The cost of standing on each of the 256 tile types; 0 is not allowed."""

        def scaled(factor: float | None) -> int:
            return 0 if factor is None else min(255, max(1, round(_WALK * factor)))

        costs = {
            Terrain.FLOOR: _WALK,
            Terrain.DIGGABLE: _WALK,
            Terrain.CRACKED_FLOOR: _WALK,
            Terrain.RUPEES: _WALK,
            Terrain.PEG_DOWN: _WALK,
            Terrain.RAIL: _WALK,
            Terrain.SHALLOW_WATER: 19,  # 1.25 pixels a frame against 1.5
            Terrain.GRASS: 19,
            Terrain.CONVEYOR: _WALK,
            Terrain.DOOR: _DOORWAY,
            Terrain.SPIKES: scaled(self.spikes),
            Terrain.ICE: scaled(self.ice),
            Terrain.SWITCH: scaled(self.switches),
            Terrain.DEEP_WATER: scaled(self.deep_water),
        }
        table = bytearray(costs.get(terrain(tile), 0) for tile in range(256))
        table[_MANUAL_STAIRS] = 35  # 0.69 pixels a frame
        if self.bushes is not None:
            for tile in BUSHES:
                table[tile] = scaled(self.bushes)
        return bytes(table)


SWIMMING = Costs(deep_water=1.5)
"""The costs for a way that may cross deep water, for Link with the flippers."""


class LegKind(enum.Enum):
    WALK = "walk"
    STAIRS = "stairs"  # stairs that carry Link to the room's other layer
    HOP = "hop"  # off a ledge


@dataclass(frozen=True)
class Leg:
    kind: LegKind
    points: tuple[Point, ...]
    """For a walk, the waypoints. For stairs or a hop, where Link should come out."""
    layer: int
    """The layer Link is on when the leg ends."""
    button: Button = Button.NONE
    """For stairs or a hop, the direction to hold to set it off."""


def _come_out(link: Link, leg: Leg) -> bool:
    """Whether Link, free to move, is already where stairs or a hop come out, or past it."""
    x, y = leg.points[-1]
    dx, dy = next((step for step, button in _BUTTONS.items() if button is leg.button), (0, 0))
    if not (dx or dy) or min(link.layer, 1) != min(leg.layer, 1):
        return False
    return (link.x - x) * dx + (link.y - y) * dy >= 0


@dataclass(frozen=True)
class Route:
    start: Place
    goal: Point
    legs: tuple[Leg, ...]
    frames: float
    """About how long it takes to walk."""

    @property
    def waypoints(self) -> tuple[Point, ...]:
        return tuple(point for leg in self.legs for point in leg.points)

    @property
    def layer(self) -> int:
        """The layer Link ends on."""
        return self.legs[-1].layer if self.legs else self.start[2]

    def __str__(self) -> str:
        legs = ", ".join(
            f"{leg.kind.value} to ({leg.points[-1][0]},{leg.points[-1][1]})" for leg in self.legs
        )
        return f"{self.frames:.0f} frames: {legs or 'already there'}"


@dataclass(frozen=True)
class _Jump:
    """A way between nodes that is not plain walking."""

    to: int
    cost: int
    kind: LegKind
    button: Button


class NavGrid:
    """A tile grid worked out for path-finding: where Link's body fits, and what it costs.

    `obstacles` and `avoid` are boxes in world pixels. Link's body must not
    overlap an obstacle. It may overlap a box to avoid, but only when every
    other way is much longer: each tile of it counts as fifteen of floor.
    Sprites belong in `avoid`, since most can be walked through or will move.
    `closed` is positions of Link's, as `link.x` and `link.y`, where his body
    turned out not to fit whatever the tiles say. He is kept from them and from
    anywhere less than a tile away, so the lane half a body to the side stays open.
    `danger` is boxes each with a cost, for ground that is worse to be on the
    nearer it is to something: a tile of one counts as its cost over 16 tiles
    of floor, and never as less than the ground itself. See `threat.danger`.

    Building one takes a few milliseconds, so build it when the grid or the
    boxes change and not on every frame.
    """

    def __init__(
        self,
        grid: TileGrid,
        costs: Costs | None = None,
        obstacles: Iterable[Box] = (),
        avoid: Iterable[Box] = (),
        closed: Iterable[Point] = (),
        danger: Iterable[tuple[Box, int]] = (),
    ) -> None:
        self.grid = grid
        self.costs = costs or Costs()
        self.obstacles = tuple(obstacles)
        self.avoid = tuple(avoid)
        self.closed = tuple(closed)
        self.danger = tuple(danger)
        self.width, self.height = grid.width, grid.height
        self._size = self.width * self.height
        table = self.costs.table()
        self._tiles = [layer.translate(table) for layer in grid.layers]
        self._pits = [layer.translate(_PIT_TILES) for layer in grid.layers]
        edge = self.costs.pit_edge
        self._edge = 0.0 if edge is None or _room(grid) not in PIT_EDGE_ROOMS else edge
        for tiles, raw in zip(self._tiles, grid.layers, strict=True):
            assert len(tiles) == len(raw) == self._size
        self._nodes = [
            self._node_costs(tiles, pits)
            for tiles, pits in zip(self._tiles, self._pits, strict=True)
        ]
        self._mark(self._brinks(), _BRINK, at_least=True)
        for box, cost in self.danger:
            self._mark([box], min(max(cost, 1), 255), at_least=True)
        self._mark(self.avoid, _AVOID)
        self._mark(self.obstacles, 0)
        for x, y in self.closed:
            column, row = (x - grid.x) // TILE, (y + 8 - grid.y) // TILE
            if 0 <= column < self.width and 0 <= row < self.height:
                for nodes in self._nodes:
                    nodes[row * self.width + column] = 0
        self._conveyors = self._conveyor_nodes()
        self._jumps: dict[int, list[_Jump]] = {}
        self._add_stairs()
        self._add_hops()

    # --- building ---

    def _node_costs(self, tiles: bytes, pits: bytes) -> bytearray:
        """For each tile, the cost of Link's body with its top left there; 0 if it does not fit."""
        width, size = self.width, self._size
        nodes = bytearray(size)
        for index in range(size - width - 1):
            if index % width == width - 1:
                continue
            a, b = tiles[index], tiles[index + 1]
            c, d = tiles[index + width], tiles[index + width + 1]
            if a and b and c and d:
                nodes[index] = max(a, b, c, d)
            elif self._edge:
                over = (
                    pits[index],
                    pits[index + 1],
                    pits[index + width],
                    pits[index + width + 1],
                )
                nodes[index] = self._over_edge((a, b, c, d), over)
        return nodes

    def _brinks(self) -> list[Box]:
        """The strips along a room's or an area's four sides where Link's next step
        takes him into the next one. He goes there only to leave: walking round
        something, he would find himself somewhere else, as in the Desert Palace's
        east room, and at the west end of the field by the dark lake."""
        x, y = self.grid.x, self.grid.y
        across, down = self.width * TILE, self.height * TILE
        return [
            (x, y, 1, down),
            (x + across - 1, y, 1, down),
            (x, y, across, 1),
            (x, y + down - 1, across, 1),
        ]

    def _over_edge(self, costs: Sequence[int], over: Sequence[int]) -> int:
        """The cost of a body on two by two tiles (top left, top right, bottom left,
        bottom right) with some over a pit: one row or one column may be; 0 if more is."""
        if not any(over) or any(
            not cost and not pit for cost, pit in zip(costs, over, strict=True)
        ):
            return 0
        if tuple(map(bool, over)) not in _PIT_EDGES:
            return 0
        ground = max(cost for cost, pit in zip(costs, over, strict=True) if not pit)
        return min(255, round(ground * self._edge))

    def _mark(self, boxes: Sequence[Box], cost: int, at_least: bool = False) -> None:
        """Give every node whose body overlaps one of the boxes a cost, if it had one at all.

        With `at_least`, a node that already costs more keeps what it costs.
        """
        for x, y, w, h in boxes:
            left = (x - self.grid.x - 16) // TILE + 1
            right = (x + w - 1 - self.grid.x) // TILE
            top = (y - self.grid.y - 16) // TILE + 1
            bottom = (y + h - 1 - self.grid.y) // TILE
            for row in range(max(top, 0), min(bottom, self.height - 1) + 1):
                for column in range(max(left, 0), min(right, self.width - 1) + 1):
                    for nodes in self._nodes:
                        was = nodes[row * self.width + column]
                        if was and not (at_least and was >= cost):
                            nodes[row * self.width + column] = cost

    def _conveyor_nodes(self) -> dict[int, tuple[int, int]]:
        found: dict[int, tuple[int, int]] = {}
        for layer, raw in enumerate(self.grid.layers):
            conveyors = raw.translate(_CONVEYOR_TILES)
            index = conveyors.find(1)
            while index != -1:
                tile = raw[index]
                way = direction(tile)
                assert way is not None
                column, row = index % self.width, index // self.width
                for dr in (0, -1):
                    for dc in (0, -1):
                        if column + dc >= 0 and row + dr >= 0:
                            found[layer * self._size + (row + dr) * self.width + column + dc] = way
                index = conveyors.find(1, index + 1)
        return found

    def _add_jump(self, start: int, jump: _Jump) -> None:
        self._jumps.setdefault(start, []).append(jump)

    def _add_stairs(self) -> None:
        """Stairs the game walks Link over join a node at one end to a node at the other.

        Some leave him on the other layer of the room, and some on the same one.

        The game takes Link as soon as his body is a pixel onto them, walks him
        through, and lets go of him one tile clear of the far end. So the node
        to start from is one tile clear too, and so is the one he comes out on.
        """
        if len(self.grid.layers) < 2:
            return
        raw, width = self.grid.layers[0], self.width
        layers = (0, 1)
        seen: set[int] = set()
        for index, tile in enumerate(raw):
            if tile not in _AUTO_STAIRS or index in seen:
                continue
            column, top = index % width, index // width
            right = column
            while right + 1 < width and raw[top * width + right + 1] in _AUTO_STAIRS:
                right += 1
            bottom = top
            while bottom + 1 < self.height and raw[(bottom + 1) * width + column] in _AUTO_STAIRS:
                bottom += 1
            seen.update(
                r * width + c for r in range(top, bottom + 1) for c in range(column, right + 1)
            )
            for c in range(column, right):
                south, north = (bottom + 2) * width + c, (top - 3) * width + c
                for layer in layers:
                    other = 1 - layer if tile in _SWAP_STAIRS else layer
                    self._join(layer, south, other, north, Button.UP)
                    self._join(other, north, layer, south, Button.DOWN)

    def _join(self, layer: int, start: int, other: int, end: int, button: Button) -> None:
        if not (0 <= start < self._size and 0 <= end < self._size):
            return
        if self._nodes[layer][start] and self._nodes[other][end]:
            jump = _Jump(other * self._size + end, _STAIR_RIDE, LegKind.STAIRS, button)
            self._add_jump(layer * self._size + start, jump)

    def _add_hops(self) -> None:
        """A ledge is a one-way step from the node above it to the first node below.

        Outdoors the tile says which way is down. Indoors it says only whether
        the edge runs across or along, so a hop there is taken only where a wall
        lies just past the ledge: that is the high side's view of a drop into a
        pool, as in the cave under the lumberjacks' tree, and from the low side
        the ledge is not where Link's body leads. Where the other layer shows
        through past the ledge instead, Link lands on that layer, as off the top
        of the thieves' hideout in the Lost Woods.
        """
        indoors = len(self.grid.layers) != 1
        for layer in range(len(self.grid.layers)):
            self._add_layer_hops(layer, indoors)

    def _landing(self, layer: int, index: int, step: Point) -> int | None:
        """The first node on a layer past a ledge, going one way from a node's tile.

        None if Link would come down in deep water first: off a ledge above a
        river he falls in, and without flippers is put back where he started.
        None too if a pit lies on the way down: off the sides of the stairs below
        the Eastern Palace's big key door he dropped into one, to the floor
        below, and not onto the floor past it (issue 88).
        """
        nodes, raw, width = self._nodes[layer], self.grid.layers[layer], self.width
        column, row = index % width, index // width
        for distance in range(BODY + 1, _HOP_REACH):
            c, r = column + step[0] * distance, row + step[1] * distance
            if not (0 <= c < width - 1 and 0 <= r < self.height - 1):
                return None
            if nodes[r * width + c]:
                return layer * self._size + r * width + c
            under = ((c, r), (c + 1, r)) if step[1] else ((c, r), (c, r + 1))
            if any(
                terrain(raw[y * width + x]) in (Terrain.DEEP_WATER, Terrain.PIT) for x, y in under
            ):
                return None
        return None

    def _add_layer_hops(self, layer: int, indoors: bool) -> None:
        raw, nodes, width, height = (
            self.grid.layers[layer],
            self._nodes[layer],
            self.width,
            self.height,
        )
        offset = layer * self._size
        ledges = raw.translate(_LEDGE_TILES)
        # Each node and step whose body leads onto two ledge tiles, found from the
        # first of the two and taken in the order of the nodes, then of the steps.
        leading: list[tuple[int, int, int, int]] = []
        first = ledges.find(1)
        while first != -1:
            c, r = first % width, first // width
            for order, (dc, dr) in enumerate(_CARDINALS):
                if dc:
                    column, row = c - BODY if dc > 0 else c + 1, r
                    second = first + width if r + 1 < height else -1
                else:
                    column, row = c, r - BODY if dr > 0 else r + 1
                    second = first + 1 if c + 1 < width else -1
                if second < 0 or not (0 <= column < width and 0 <= row < height):
                    continue
                index = row * width + column
                if nodes[index] and ledges[second]:
                    leading.append((index, order, first, second))
            first = ledges.find(1, first + 1)
        for index, order, one, other in sorted(leading):
            dc, dr = _CARDINALS[order]
            if not (
                _drops(direction(raw[one]), (dc, dr), indoors)
                and _drops(direction(raw[other]), (dc, dr), indoors)
            ):
                continue
            # The two tiles just past the body's leading edge.
            edge = [(one % width, one // width), (other % width, other // width)]
            land = layer
            if indoors:
                past = _past(raw, width, height, edge, (dc, dr))
                if past is Terrain.OVERLAY and dr > 0 and len(self.grid.layers) > 1:
                    # The floor beyond is the other layer's, and lower: going
                    # any other way, it is a raised floor seen from below.
                    land = 1 - layer
                elif past is not Terrain.WALL:
                    continue
            landing = self._landing(land, index, (dc, dr))
            if landing is not None:
                jump = _Jump(landing, _HOP, LegKind.HOP, _BUTTONS[dc, dr])
                self._add_jump(offset + index, jump)

    # --- nodes and points ---

    def _point(self, node: int) -> Point:
        """Link's position when his body's top left is on a node's tile."""
        index = node % self._size
        return (
            self.grid.x + (index % self.width) * TILE,
            self.grid.y + (index // self.width) * TILE - TILE,
        )

    def _layer(self, layer: int) -> int:
        return min(layer, len(self.grid.layers) - 1)

    def _tile_cost(self, layer: int, column: int, row: int) -> int:
        if not (0 <= column < self.width and 0 <= row < self.height):
            return 0
        return self._tiles[layer][row * self.width + column]

    def _pit(self, layer: int, column: int, row: int) -> bool:
        if not (0 <= column < self.width and 0 <= row < self.height):
            return False
        return bool(self._pits[layer][row * self.width + column])

    def _body_cost(self, layer: int, x: int, y: int, margin: int = 0) -> int:
        """The highest tile cost under Link's body at a position; 0 if he does not fit."""
        left = (x - margin - self.grid.x) // TILE
        right = (x + 15 + margin - self.grid.x) // TILE
        top = (y + 8 - margin - self.grid.y) // TILE
        bottom = (y + 23 + margin - self.grid.y) // TILE
        worst = 0
        over: list[tuple[int, int]] = []
        for row in range(top, bottom + 1):
            for column in range(left, right + 1):
                cost = self._tile_cost(layer, column, row)
                if not cost:
                    if not self._edge or not self._pit(layer, column, row):
                        return 0
                    over.append((column, row))
                    continue
                worst = max(worst, cost)
        if over:
            # Only the top of the body may be over a pit (see `_PIT_EDGES`).
            if not worst or not all(row == top for _, row in over):
                return 0
            worst = min(255, round(worst * self._edge))
        if _overlaps(x, y, self.obstacles):
            return 0
        reach = TILE + margin
        if any(abs(x - cx) < reach and abs(y - cy) < reach for cx, cy in self.closed):
            return 0
        if _overlaps(x, y, self.avoid):
            return _AVOID
        for box, cost in self.danger:
            if cost > worst and _overlaps(x, y, (box,)):
                worst = min(cost, 255)
        return worst

    def _in_doorway(self, layer: int, x: int, y: int) -> bool:
        """Whether any tile under Link's body at a position is part of a doorway."""
        raw = self.grid.layers[layer]
        column, row = (x - self.grid.x) // TILE, (y + 8 - self.grid.y) // TILE
        return any(
            terrain(raw[r * self.width + c]) is Terrain.DOOR
            for r in range(row, (y + 23 - self.grid.y) // TILE + 1)
            for c in range(column, (x + 15 - self.grid.x) // TILE + 1)
            if 0 <= c < self.width and 0 <= r < self.height
        )

    def standable(self, x: int, y: int, layer: int = 0) -> bool:
        """Whether Link's body fits at a position, on ground the search would walk on."""
        return self._body_cost(self._layer(layer), x, y) > 0

    def _near(self, x: int, y: int, layer: int) -> list[tuple[int, int]]:
        """Nodes Link can step straight to from a position, each with the cost of the step."""
        column, row = (x - self.grid.x) // TILE, (y + 8 - self.grid.y) // TILE
        aligned_x, aligned_y = (x - self.grid.x) % TILE == 0, (y + 8 - self.grid.y) % TILE == 0
        nodes = self._nodes[layer]
        found = []
        if self._body_cost(layer, x, y):
            for r in (row,) if aligned_y else (row, row + 1):
                for c in (column,) if aligned_x else (column, column + 1):
                    if 0 <= c < self.width and 0 <= r < self.height and nodes[r * self.width + c]:
                        found.append(r * self.width + c)
        off = not found
        if off:
            # Standing somewhere the search would not go, such as a doorway's far
            # edge or the top of a staircase: take the nearest nodes around.
            for reach in range(1, 5):
                for r in range(row - reach, row + reach + 2):
                    for c in range(column - reach, column + reach + 2):
                        if (
                            0 <= c < self.width
                            and 0 <= r < self.height
                            and nodes[r * self.width + c]
                        ):
                            found.append(r * self.width + c)
                if found:
                    break
        base = layer * self._size
        out = []
        for index in found:
            px, py = self._point(index)
            distance = max(abs(px - x), abs(py - y)) + 0.5 * min(abs(px - x), abs(py - y))
            out.append((base + index, round((_OFF if off else 2) * distance)))
        return out

    # --- searching ---

    def _edges(self, node: int) -> Iterator[tuple[int, int, _Jump | None]]:
        size, width = self._size, self.width
        layer, index = divmod(node, size)
        nodes = self._nodes[layer]
        base = layer * size
        column = index % width
        conveyors = self._conveyors
        for dc, dr in _STEPS:
            if not 0 <= column + dc < width:
                continue
            there = index + dr * width + dc
            if not 0 <= there < size:
                continue
            cost = nodes[there]
            if not cost:
                continue
            if dc and dr:
                # No cutting a corner: both tiles beside the diagonal must be free too.
                if not nodes[index + dc] or not nodes[index + dr * width]:
                    continue
                cost = cost * 3 // 2
            if conveyors:
                way = conveyors.get(base + there) or conveyors.get(node)
                if way:
                    along = dc * way[0] + dr * way[1]
                    factor = (
                        self.costs.with_conveyor
                        if along > 0
                        else self.costs.against_conveyor
                        if along < 0
                        else self.costs.across_conveyor
                    )
                    if factor is None:
                        continue
                    cost = max(1, round(cost * factor))
            yield base + there, cost, None
        for jump in self._jumps.get(node, ()):
            yield jump.to, jump.cost, jump

    def _search(
        self,
        starts: list[tuple[int, int]],
        goals: dict[int, int] | None,
        cap: float | None = None,
    ) -> tuple[dict[int, int], dict[int, tuple[int, _Jump | None]], int | None]:
        """Cheapest costs from the starts. With goals, stops at the best one and names
        it, or once no way left to look at can cost `cap` or less."""
        best: dict[int, int] = {}
        came: dict[int, tuple[int, _Jump | None]] = {}
        heap: list[tuple[int, int, int]] = []
        size, width = self._size, self.width
        if goals:
            # Every goal node is beside the goal point, so one of them stands for all.
            anchor = next(iter(goals)) % size
            gc, gr = anchor % width, anchor // width
            slack = max(goals.values()) + 2 * 24
        for node, cost in starts:
            if cost < best.get(node, math.inf):
                best[node] = cost
                heapq.heappush(heap, (cost, cost, node))
        found: int | None = None
        found_cost = math.inf
        while heap:
            estimate, cost, node = heapq.heappop(heap)
            if cost > best.get(node, math.inf):
                continue
            if not goals and cap is not None and cost > cap:
                break  # in order of cost, so all that is left is further still
            if goals:
                if estimate >= found_cost or (cap is not None and estimate > cap):
                    break
                if node in goals and cost + goals[node] < found_cost:
                    found, found_cost = node, cost + goals[node]
            for there, extra, jump in self._edges(node):
                total = cost + extra
                if total < best.get(there, math.inf):
                    best[there] = total
                    came[there] = (node, jump)
                    ahead = 0
                    if goals:
                        index = there % size
                        dx, dy = abs(index % width - gc), abs(index // width - gr)
                        ahead = max(0, 16 * max(dx, dy) + 8 * min(dx, dy) - slack)
                    heapq.heappush(heap, (total + ahead, total, there))
        return best, came, found

    def plan(
        self,
        start: Place,
        goal: Point,
        goal_layer: int | None = None,
        limit: float | None = None,
    ) -> Route | None:
        """The quickest way from where Link is to a position, or None if there is none.

        `start` is Link's x, y and layer. `goal_layer` picks the layer the goal
        is on; left out, the goal is the position on whichever layer is nearer.
        With a `limit`, a way that takes longer than so many frames counts as
        none, and the search stops there: outdoors, finding that there is no way
        at all means going over the whole area.
        """
        layer = self._layer(start[2])
        starts = self._near(start[0], start[1], layer)
        goals: dict[int, int] = {}
        layers = range(len(self.grid.layers)) if goal_layer is None else (self._layer(goal_layer),)
        for target in layers:
            if self._body_cost(target, goal[0], goal[1]):
                goals.update(self._near(goal[0], goal[1], target))
        if not starts or not goals:
            return None
        if (start[0], start[1]) == goal and layer in layers:
            return Route(start, goal, (), 0.0)
        cap = None if limit is None else limit * _UNIT
        best, came, found = self._search(starts, goals, cap)
        if found is None or (cap is not None and best[found] + goals[found] > cap):
            return None
        chain: list[tuple[int, _Jump | None]] = []
        node: int | None = found
        while node is not None:
            previous = came.get(node)
            chain.append((node, previous[1] if previous else None))
            node = previous[0] if previous else None
        chain.reverse()
        legs: list[Leg] = []
        here: Point = (start[0], start[1])
        walk: list[int] = []

        def close(last: Point | None) -> None:
            nonlocal here
            if not walk and last is None:
                return
            where = walk[0] // self._size if walk else legs[-1].layer if legs else layer
            points = [self._point(item) for item in walk]
            if last is not None:
                points.append(last)
            smooth = self._smooth(where, here, points)
            if smooth:
                legs.append(Leg(LegKind.WALK, tuple(smooth), where))
                here = smooth[-1]
            walk.clear()

        for node, jump in chain:
            if jump is None:
                walk.append(node)
                continue
            close(None)
            end = self._point(node)
            legs.append(Leg(jump.kind, (end,), node // self._size, jump.button))
            here = end
        close(goal)
        return Route(start, goal, tuple(legs), (best[found] + goals[found]) / _UNIT)

    def _clear(self, layer: int, a: Point, b: Point, margin: int, limit: int) -> bool:
        """Whether Link's body can go straight from a to b over ground no worse than `limit`."""
        steps = max(1, math.ceil(max(abs(b[0] - a[0]), abs(b[1] - a[1])) / 4))
        for index in range(steps + 1):
            x = a[0] + (b[0] - a[0]) * index // steps
            y = a[1] + (b[1] - a[1]) * index // steps
            cost = self._body_cost(layer, x, y, margin)
            if not cost or cost > limit:
                return False
        return True

    def _smooth(self, layer: int, start: Point, points: list[Point]) -> list[Point]:
        """Drop the waypoints Link can walk straight past.

        A straight line is taken only if Link's body clears it with 2 pixels to
        spare, since he wobbles a pixel or two about a line. Along one of his
        eight directions he does not wobble, so there it only has to fit.
        """
        if not points:
            return []
        limit = max((self._body_cost(layer, x, y) for x, y in points), default=_WALK)
        limit = max(limit, self._body_cost(layer, *start), _WALK)
        out: list[Point] = []
        anchor, index = start, 0
        while index < len(points):
            reach = index
            while reach + 1 < len(points):
                ahead = points[reach + 1]
                dx, dy = abs(ahead[0] - anchor[0]), abs(ahead[1] - anchor[1])
                margin = 0 if not dx or not dy or dx == dy else 2
                if not self._clear(layer, anchor, ahead, margin, limit):
                    break
                reach += 1
            anchor = points[reach]
            if anchor != (out[-1] if out else start):
                out.append(anchor)
            index = reach + 1
        return out

    def reach(self, start: Place, limit: float | None = None) -> "Reach":
        """Everywhere Link can get to from a position; with a `limit`, only where he
        can get to in so many frames."""
        layer = self._layer(start[2])
        cap = None if limit is None else limit * _UNIT
        best, _, _ = self._search(self._near(start[0], start[1], layer), None, cap)
        if cap is not None:
            # Those past it were seen but not settled: what they cost is not known.
            best = {node: cost for node, cost in best.items() if cost <= cap}
        return Reach(self, best)


@dataclass(frozen=True)
class Spot:
    """A place to stand to use something, and the way to face there."""

    point: Point
    layer: int
    facing: Facing
    frames: float
    """About how long it takes to get there."""


@dataclass(frozen=True)
class Reachable:
    """What in a room can be got to, each with the spot to use it from."""

    doors: tuple[tuple[Door, Spot], ...]
    chests: tuple[tuple[Chest, Spot], ...]
    objects: tuple[tuple[RoomObject, Spot], ...]


_INWARD = {
    Side.NORTH: Facing.DOWN,
    Side.SOUTH: Facing.UP,
    Side.WEST: Facing.RIGHT,
    Side.EAST: Facing.LEFT,
}


@dataclass(frozen=True)
class Reach:
    """The answer to "where can Link get to from here?" for one starting point."""

    nav: NavGrid
    _best: dict[int, int] = field(repr=False)

    def frames_to(self, x: int, y: int, layer: int = 0) -> float | None:
        """About how long it takes to walk to a position, or None if Link cannot."""
        layer = self.nav._layer(layer)
        if not self.nav._body_cost(layer, x, y):
            return None
        costs = [
            self._best[node] + step
            for node, step in self.nav._near(x, y, layer)
            if node in self._best
        ]
        return min(costs) / _UNIT if costs else None

    def can_reach(self, x: int, y: int, layer: int = 0) -> bool:
        return self.frames_to(x, y, layer) is not None

    def comes_near(self, x: int, y: int, layer: int = 0) -> bool:
        """Whether a node Link could step straight to from a position is reached.
        Unlike `can_reach`, it holds for where he stands that the search does not
        walk on, such as with his feet just over a pit's edge after a hit."""
        layer = self.nav._layer(layer)
        return any(node in self._best for node, _ in self.nav._near(x, y, layer))

    def __len__(self) -> int:
        """How many places to stand can be reached."""
        return len(self._best)

    def points(self, layer: int = 0) -> Iterator[Point]:
        """Every reachable position on the 8-pixel grid, on one layer."""
        size = self.nav._size
        for node in self._best:
            if node // size == layer:
                yield self.nav._point(node)

    def within(self, frames: float, layer: int = 0) -> Iterator[tuple[Point, float]]:
        """Every reachable position on the 8-pixel grid, on one layer, that Link can
        walk to in so many frames, with how long it takes. The same as `frames_to`
        on each of `points`, without working each out again: outdoors there are
        thousands."""
        size, limit = self.nav._size, frames * _UNIT
        for node, cost in self._best.items():
            if node // size == layer and cost <= limit:
                yield self.nav._point(node), cost / _UNIT

    def _spot(self, x: int, y: int, layer: int, facing: Facing) -> Spot | None:
        frames = self.frames_to(x, y, layer)
        return None if frames is None else Spot((x, y), self.nav._layer(layer), facing, frames)

    def spot_at(self, point: Point, layer: int, facing: Facing) -> Spot | None:
        """Standing on a given point, facing a given way, if it can be reached."""
        return self._spot(point[0], point[1], layer, facing)

    def door_spot(self, door: Door) -> Spot | None:
        """The nearest place inside the room in front of a door, facing it."""
        inward = _INWARD[door.side]
        dx, dy = VECTOR[inward]
        x, y = door.position.x - 8, door.position.y - 16
        for _ in range(12):
            layer = self.nav._layer(door.layer)
            if self.nav._body_cost(layer, x, y) and not self.nav._in_doorway(layer, x, y):
                return self._spot(x, y, layer, OPPOSITE[inward])
            x, y = x + dx * TILE, y + dy * TILE
        return None

    def chest_spot(self, chest: Chest, shift: int = 0) -> Spot | None:
        """Below the chest, facing up: the only side a chest opens from. `shift`
        moves the place to stand that many pixels right of the middle, or left."""
        x, y, width, height = chest.box
        return self._spot(x + (width - 16) // 2 + shift, y + height - 8, chest.layer, Facing.UP)

    def object_spot(self, thing: RoomObject) -> Spot | None:
        """The quickest side of a pot or block to get to, facing it."""
        x, y, width, height = thing.box
        sides = (
            (x, y + height - 8, Facing.UP),
            (x, y - 24, Facing.DOWN),
            (x - 16, y - 8, Facing.RIGHT),
            (x + width, y - 8, Facing.LEFT),
        )
        spots = [self._spot(sx, sy, thing.layer, facing) for sx, sy, facing in sides]
        found = [spot for spot in spots if spot is not None]
        return min(found, key=lambda spot: spot.frames) if found else None

    def things(self, room: RoomObjects) -> Reachable:
        """The room's doors, chests and standing pots and blocks that can be reached."""

        def kept[T](pairs: Iterable[tuple[T, Spot | None]]) -> tuple[tuple[T, Spot], ...]:
            return tuple((thing, spot) for thing, spot in pairs if spot is not None)

        return Reachable(
            kept((door, self.door_spot(door)) for door in room.doors if door.passable),
            kept((chest, self.chest_spot(chest)) for chest in room.chests),
            kept((thing, self.object_spot(thing)) for thing in room.objects if thing.present),
        )


_BARRIER = 0x40  # the lightning across Agahnim's tower's door, which lets the cape by


def sprite_boxes(state: GameState, margin: int = 2) -> tuple[Box, ...]:
    """The hitboxes of the sprites to keep away from, grown by `margin` pixels.

    Pickups are left out: walking into those is the point. So are guards'
    probes, which are not there to be touched. A person who stands in the way
    over more than their hitbox, as the lumberjacks do, gives that ground too.
    """
    boxes = []
    for sprite in state.sprites:
        if state.cloaked and sprite.kind == _BARRIER:
            continue
        if sprite.alive and not sprite.pickup and not sprite.probe and not sprite.sunk:
            for x, y, width, height in filter(None, (sprite.box, sprite.barrier)):
                boxes.append((x - margin, y - margin, width + 2 * margin, height + 2 * margin))
    return tuple(boxes)


_BUMPER = 0x93
"""A bumper stays where it is, and throws Link across the room if he touches it: off
the floor, on the Tower of Hera's fourth. So no way goes through one."""
_LOOK = 15  # frames between plans while the way goes through a box to avoid
_REMEMBER = 180  # frames to treat a box that stopped Link as solid
_BACK_OFF = 12  # frames to walk away from whatever stopped Link
_WAIT = 300  # frames, in all, to wait for something standing in the only way
_COMMIT = 120  # frames to keep to one plan once plans have gone back and forth
_NEAR = 2  # pixels: an axis Link is this close on is not the one he is stopped on
_BESIDE = 16  # pixels: ground this near a wall the tiles missed is doubted at once
_WALLS = 40  # places to take for wall before giving the walk up
_WARY = 24  # frames of getting no nearer that count as stopped, once the tiles are doubted


def _touch(a: Box, b: Box) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def _toward(x: int, y: int, target: Point) -> Point:
    """The signs of the way from a position to a target, 0 on an axis already about there."""
    dx, dy = target[0] - x, target[1] - y
    return (
        (dx > _NEAR) - (dx < -_NEAR),
        (dy > _NEAR) - (dy < -_NEAR),
    )


def _ahead(grid: TileGrid, x: int, y: int, target: Point) -> tuple[Point, ...]:
    """Where Link's body would be one tile on, each way he was walking toward.

    He was stopped going there, so his body does not fit there. Only that one
    placement is known to be shut: half a body to either side may be open.
    """
    sx, sy = _toward(x, y, target)

    def snap(value: int, base: int, sign: int) -> int:
        offset = value - base
        if sign > 0:
            return base + offset // TILE * TILE + TILE
        if sign < 0:
            return base - (-offset // TILE) * TILE - TILE
        return base + (offset + TILE // 2) // TILE * TILE

    places: list[Point] = []
    if sx:
        places.append((snap(x, grid.x, sx), snap(y, grid.y, 0)))
    if sy:
        places.append((snap(x, grid.x, 0), snap(y, grid.y, sy)))
    return tuple(places)


_PLAIN: dict[int, tuple[TileGrid, NavGrid]] = {}
_PLAIN_KEPT = 8


def plain_grid(grid: TileGrid) -> NavGrid:
    """The `NavGrid` of a grid with the usual costs and nothing added, built once
    for each grid. A `NavGrid` is never changed once built, and the tile reader
    gives the same grid while the tiles stay the same, so the many questions
    asked of the plain grid each frame need not build it again."""
    kept = _PLAIN.get(id(grid))
    if kept is not None and kept[0] is grid:
        return kept[1]
    nav = NavGrid(grid)
    if len(_PLAIN) >= _PLAIN_KEPT:
        del _PLAIN[next(iter(_PLAIN))]
    _PLAIN[id(grid)] = (grid, nav)
    return nav


_WAYS = {way: step for step, way in _BUTTONS.items()}


def _off_ledges(grid: TileGrid, link: Link, buttons: Button) -> Button:
    """The buttons for a slanting walk, less the one that presses Link into a ledge
    beside him. A slant along a ledge can catch on it a pixel or two off its line, and
    leant on for about 20 frames a ledge is hopped off."""
    pressed = [way for way in _WAYS if way & buttons]
    if len(pressed) != 2:
        return buttons
    layer = min(link.layer, len(grid.layers) - 1)

    def against(way: Button) -> bool:
        dx, dy = _WAYS[way]
        x, y = link.x + 8 + 8 * dx - (dx < 0), link.y + _OFF + 8 + 8 * dy - (dy < 0)
        beside = [(x, link.y + _OFF + n) if dx else (link.x + n, y) for n in (0, 8, 15)]
        return any(grid.terrain_at(px, py, layer) is Terrain.LEDGE for px, py in beside)

    held = [way for way in pressed if against(way)]
    return buttons & ~held[0] if len(held) == 1 else buttons


def _turned(way: Button) -> Button:
    pairs = ((Button.UP, Button.DOWN), (Button.LEFT, Button.RIGHT))
    back = Button.NONE
    for one, other in pairs:
        back |= (other if one in way else Button.NONE) | (one if other in way else Button.NONE)
    return back


_BACK = {
    across | along: _turned(across | along)
    for across in (Button.NONE, Button.LEFT, Button.RIGHT)
    for along in (Button.NONE, Button.UP, Button.DOWN)
}
"""The way back from each way Link can be walked."""


class Navigator:
    """Takes Link to a position by the quickest way, one frame at a time.

    Call `update` once a frame with the state, the current tile grid and any
    boxes to avoid, and hold the buttons it gives. Pass None for the grid on
    frames when there is none, as `TileReader.update` gives while the screen
    scrolls or stairs are climbed. When `outcome` is set it is
    over: ARRIVED, UNREACHABLE (there is no way), BLOCKED (there should be a
    way, but walking it kept failing), TIMED_OUT or INTERRUPTED.

    `danger` is ground to keep off as far as the way allows, as `threat.danger`
    gives it. While it keeps changing the way is planned again every 15 frames.

    It plans again when the grid's tiles change, when a box to avoid moves onto
    the way ahead, when a walk is blocked, and after every staircase or hop,
    from wherever Link really ended up. A box to avoid that Link was up against
    when he was blocked is taken to be solid for the next few seconds, or
    until it moves.

    A walk that is blocked again in the same place climbs the `Ladder`: plan
    again, back off and try again, read the tiles again, give up. On the third
    rung `reread` is True for that one update, and whoever owns the tile
    reader should make it read afresh. If the tiles then read as before, the
    game is believed over them: the ground Link could not walk onto counts as
    a wall from then on, and so does ground next to it that stops him later.
    `recoveries` lists what was done.
    """

    def __init__(
        self,
        goal: Point,
        goal_layer: int | None = None,
        tolerance: int = 1,
        *,
        costs: Costs | None = None,
        max_failures: int = 8,
        timeout: int | None = None,
    ) -> None:
        self.goal = goal
        self.goal_layer = goal_layer
        self.tolerance = tolerance
        self.costs = costs
        self.max_failures = max_failures
        self.timeout = timeout
        self._timed = timeout is not None
        self.outcome: Outcome | None = None
        self.reason = "starting"
        self.frames = 0
        self.plans = 0
        self.failures = 0
        self.route: Route | None = None
        self._nav: NavGrid | None = None
        self._legs: list[Leg] = []
        self._lining_up: Leg | None = None  # the step to a hop's exact pixel, walked exactly
        self._mover: Mover | None = None
        self._riding = 0
        self._walking = Button.NONE  # the way Link was last walked, kept at a pit's edge
        self._place: str | None = None
        self._solid: list[tuple[Box, int]] = []
        self._through = False
        self._looked = 0
        self.ladder = Ladder()
        self.recoveries: list[Recovery] = []
        """What was done about being stuck, in order."""
        self.reread = False
        """True for the one update on which the tiles should be read afresh."""
        self.walls: list[Point] = []
        """Positions the tiles say Link fits at, where the game would not let him go."""
        self._doubt: tuple[tuple[Point, ...], tuple[bytes, ...]] | None = None
        self._from: Point | None = None
        """Where Link was when the way was last planned."""
        self._back = Button.NONE
        self._backing = 0
        self._pause = 0
        self._waited = 0
        self._flips = Oscillation(3, within=4 * _COMMIT)
        self._committed = 0
        self._danger: tuple[tuple[Box, int], ...] = ()

    @property
    def done(self) -> bool:
        return self.outcome is not None

    @property
    def path(self) -> tuple[Point, ...]:
        """The waypoints still ahead, for drawing."""
        return tuple(point for leg in self._legs for point in leg.points)

    def _end(self, outcome: Outcome, reason: str) -> Button:
        self.outcome, self.reason = outcome, reason
        return Button.NONE

    def _note(self, what: str, state: GameState, why: str) -> None:
        self.recoveries.append(Recovery(self.frames, what, (state.link.x, state.link.y), why))

    def _wall(self, places: Sequence[Point]) -> None:
        self.walls.extend(places)
        if not self._timed:
            # The time allowed came from a way that does not exist. Allow for the next one.
            self.timeout = None

    def _walk_ahead(self) -> Iterator[Point]:
        """The waypoints of the walking still to do before any stairs or hop."""
        for leg in self._legs:
            if leg.kind is not LegKind.WALK:
                return
            yield from leg.points

    def _plan(self, state: GameState, grid: TileGrid, avoid: Sequence[Box]) -> bool:
        self.plans += 1
        # What stopped Link stays solid for a while, unless it has moved away since.
        self._solid = [
            (box, until)
            for box, until in self._solid
            if until > self.frames and any(_touch(box, other) for other in avoid)
        ]
        solid = [box for box, _ in self._solid]
        solid += [sprite.box for sprite in state.sprites if sprite.kind == _BUMPER]
        link = state.link
        start = (link.x, link.y, link.layer)
        # Over no switch if there is any other way: a plan that turns aside for
        # what moves can come to one, and a toggle shuts what the last step opened.
        costs = self.costs or Costs()
        self.route = None
        if costs.switches is not None:
            strict = replace(costs, switches=None)
            self._nav = NavGrid(grid, strict, solid, avoid, self.walls, self._danger)
            self.route = self._nav.plan(start, self.goal, self.goal_layer)
        if self.route is None:
            self._nav = NavGrid(grid, self.costs, solid, avoid, self.walls, self._danger)
            self.route = self._nav.plan(start, self.goal, self.goal_layer)
        self._legs = list(self.route.legs) if self.route else []
        self._mover = None
        self._riding = 0
        self._looked = self.frames
        self._from = (link.x, link.y)
        self._through = _crosses((link.x, link.y), self._walk_ahead(), avoid)
        if self.route and self.timeout is None:
            self.timeout = self.frames + int(self.route.frames * 3) + 600
        if self.route:
            first = self.route.waypoints[0] if self.route.waypoints else self.goal
            if self._flips.update(first, self.frames):
                # Two plans, each given up for the other, over and over. Keep this one.
                self._committed = self.frames + _COMMIT
                self._note("keep to one plan", state, "the plan kept changing back and forth")
        return self.route is not None

    def _stale(self, grid: TileGrid, avoid: Sequence[Box], state: GameState) -> bool:
        nav = self._nav
        if nav is None:
            return True
        if grid is not nav.grid and grid.layers != nav.grid.layers:
            return True
        if self._danger != nav.danger and self.frames - self._looked >= _LOOK:
            # What is dangerous has moved. Plan round where it is now.
            return self.frames >= self._committed
        if tuple(avoid) == nav.avoid:
            return False
        # The boxes moved. If the way already went through one, a better way may
        # have opened, so look again every so often. If it did not, plan again
        # as soon as one is on it.
        if self.frames < self._committed:
            return False
        if self._through:
            return self.frames - self._looked >= _LOOK
        return _crosses((state.link.x, state.link.y), self._walk_ahead(), avoid)

    def update(
        self,
        state: GameState,
        grid: TileGrid | None,
        avoid: Sequence[Box] = (),
        danger: Sequence[tuple[Box, int]] = (),
    ) -> Button:
        self.reread = False
        self._danger = tuple(danger)
        return self._update(state, grid, avoid)

    def _update(self, state: GameState, grid: TileGrid | None, avoid: Sequence[Box]) -> Button:
        if self.outcome is not None:
            return Button.NONE
        if self._place is None:
            self._place = state.location.name
        elif state.location.name != self._place:
            return self._end(Outcome.INTERRUPTED, f"left {self._place} for {state.location.name}")
        if state.screen is Screen.DIALOG:
            return self._end(Outcome.INTERRUPTED, "a text box opened")
        self.frames += 1
        if self.timeout is not None and self.frames > self.timeout:
            return self._end(Outcome.TIMED_OUT, f"not there after {self.frames} frames")
        if (
            grid is not None
            and state.link.action == mm.LINK_PIT
            and state.link.near_pit
            and state.link.recoil == 0
            and self._walking is not Button.NONE
        ):
            # A pit's edge draws Link in. Walked on steadily he gets by; let go, he falls.
            # But not if the way he is walked leads right into the pit.
            if self._into_pit(state.link, grid):
                self._walking = _BACK[self._walking]
                self.reason = "stepping back from the pit's edge"
                return self._walking
            self.reason = "walking on past the pit's edge"
            return self._walking
        self._walking = Button.NONE
        if grid is None or not state.can_act:
            # The game has taken Link: onto stairs, off a ledge, or back from a hit.
            # Wait for it to let go, then plan from wherever that leaves him.
            self._riding = -1
            self._backing = self._pause = 0
            self.reason = "waiting until Link can move"
            return Button.NONE
        if self._backing:
            self._backing -= 1
            return self._back
        if self._pause:
            self._pause -= 1
            return Button.NONE
        if self._doubt is not None:
            boxes, layers = self._doubt
            self._doubt = None
            if grid.layers == layers:
                # Read afresh, the tiles still say Link can walk there. He cannot.
                self._wall(boxes)
                self._note("take it for a wall", state, "the tiles read the same as before")
        if self._riding >= 0 and not self._stale(grid, avoid, state):
            return self._walk_on(self._advance(state, grid, avoid))
        # Plan: for the first time, because something changed, or because Link has
        # just come off stairs or a ledge and may not be quite where the plan put him.
        if self._at_goal(state, grid):
            return self._end(Outcome.ARRIVED, f"at ({self.goal[0]},{self.goal[1]})")
        if self.failures > self.max_failures:
            return self._end(Outcome.BLOCKED, f"gave up after {self.failures} tries")
        if not self._plan(state, grid, avoid):
            return self._no_way(state, grid, avoid)
        return self._walk_on(self._advance(state, grid, avoid))

    def _into_pit(self, link: Link, grid: TileGrid) -> bool:
        """Whether walking on takes Link's feet over the pit, and walking back off it,
        when a pit is not where he is to go."""
        if self._over_pit(grid, self.goal, self.goal_layer):
            return False
        across = (Button.RIGHT in self._walking) - (Button.LEFT in self._walking)
        down = (Button.DOWN in self._walking) - (Button.UP in self._walking)
        ahead = all(
            self._over_pit(grid, (link.x + across * far, link.y + down * far), link.layer)
            for far in (12, 20)
        )
        back = (link.x - across * 16, link.y - down * 16)
        return ahead and not self._over_pit(grid, back, link.layer)

    @staticmethod
    def _over_pit(grid: TileGrid, spot: Point, layer: int | None) -> bool:
        """Whether the middle of Link's feet would be over a pit at a position."""
        return grid.terrain_at(spot[0] + 8, spot[1] + 20, min(layer or 0, 1)) is Terrain.PIT

    def _walk_on(self, buttons: Button) -> Button:
        """Note the way Link is walked, to keep on it should a pit's edge take hold of him."""
        self._walking = buttons & (Button.UP | Button.DOWN | Button.LEFT | Button.RIGHT)
        return buttons

    def _no_way(self, state: GameState, grid: TileGrid, avoid: Sequence[Box]) -> Button:
        link = state.link
        goal = f"({self.goal[0]},{self.goal[1]})"
        start = (link.x, link.y, link.layer)
        if self._solid:
            # Is it only what stopped Link that is in the way? That may yet move.
            open_ = NavGrid(grid, self.costs, (), avoid, self.walls)
            if open_.plan(start, self.goal, self.goal_layer) is not None:
                if self._waited >= _WAIT:
                    return self._end(
                        Outcome.BLOCKED,
                        f"something is standing in the only way to {goal} and has not moved",
                    )
                self._nav = None
                self._pause = _LOOK - 1
                self._waited += _LOOK
                self.reason = "waiting for what is in the way to move"
                return Button.NONE
        why = " past what stopped him" if self.walls else ""
        return self._end(Outcome.UNREACHABLE, f"no way from ({link.x},{link.y}) to {goal}{why}")

    def _at_goal(self, state: GameState, grid: TileGrid) -> bool:
        link = state.link
        top = len(grid.layers) - 1
        return (
            (self.goal_layer is None or min(link.layer, top) == min(self.goal_layer, top))
            and abs(link.x - self.goal[0]) <= self.tolerance
            and abs(link.y - self.goal[1]) <= self.tolerance
        )

    def _again(self, state: GameState, grid: TileGrid, avoid: Sequence[Box]) -> Button:
        """The plan did not work: throw it away and make another on this same frame."""
        self._nav = None
        self.failures += 1
        self.frames -= 1
        return self._update(state, grid, avoid)

    def _stopped(
        self, state: GameState, grid: TileGrid, avoid: Sequence[Box], target: Point, why: str
    ) -> Button:
        """A walk failed: do the next thing on the ladder about it."""
        x, y = state.link.x, state.link.y
        if self._off_the_tiles(state) and self.route and self.route.waypoints:
            # The tiles say Link does not fit where he stands, so the way began at
            # ground near him, and he could not take one step to it. That ground is
            # shut from here: try the next nearest. Below the fortune teller's house
            # a ledge's drop left him on its roof's edge, with the way out beside it.
            if len(self.walls) >= _WALLS:
                return self._end(Outcome.BLOCKED, f"no way off where Link stands at ({x},{y})")
            self._wall([self.route.waypoints[0]])
            self._note("take it for a wall", state, "Link could not step to it")
            self._nav = None
            self.frames -= 1
            return self._update(state, grid, avoid)
        # Whatever Link is up against is solid after all.
        against = False
        for bx, by, bw, bh in avoid:
            near = (bx - 6, by - 6, bw + 12, bh + 12)
            if _overlaps(x, y, [near]):
                self._solid.append(((bx, by, bw, bh), self.frames + _REMEMBER))
                against = True
        ahead = tuple(place for place in _ahead(grid, x, y, target) if place not in self.walls)
        if not against and any(
            max(abs(wx - px), abs(wy - py)) <= _BESIDE for wx, wy in self.walls for px, py in ahead
        ):
            # Beside ground the tiles were already wrong about. They are wrong here too.
            if len(self.walls) >= _WALLS:
                return self._end(
                    Outcome.BLOCKED, f"the tiles round ({x},{y}) are wrong in too many places"
                )
            self._wall(ahead)
            self._note("take it for a wall", state, "it is next to ground the tiles had wrong")
            self._nav = None
            self.frames -= 1
            return self._update(state, grid, avoid)
        rung = self.ladder.climb((x, y))
        self._note(rung.value, state, why)
        if rung is Rung.REPLAN:
            return self._again(state, grid, avoid)
        self._nav = None
        self.failures += 1
        if rung is Rung.ABANDON:
            return self._end(
                Outcome.BLOCKED, f"stuck at ({x},{y}) after {self.failures} tries: {why}"
            )
        if rung is Rung.BACK_OFF:
            sx, sy = _toward(x, y, target)
            back = (x - 18 * sx, y - 18 * sy)
            self._backing = _BACK_OFF - 1
            # Step back only onto ground that is safe to stand on. Else stand a moment.
            safe = (sx or sy) and clear_line(grid, (x, y), back, min(state.link.layer, 1), 0)
            self._back = (
                _BUTTONS.get((-sx, 0), Button.NONE) | _BUTTONS.get((0, -sy), Button.NONE)
                if safe
                else Button.NONE
            )
            self.reason = "backing off from what stopped Link"
            return self._back
        # Ask for the tiles to be read afresh. If they come back the same, the
        # ground ahead is not what they say. A sprite in the way explains it without.
        self.reread = True
        if not against:
            self._doubt = (ahead, grid.layers)
        self.reason = "reading the tiles again"
        return Button.NONE

    def _off_the_tiles(self, state: GameState) -> bool:
        """Whether Link has not moved since the way was planned, and stands where the
        tiles say his body does not fit."""
        link = state.link
        if self._nav is None or self._from != (link.x, link.y):
            return False
        return not self._nav._body_cost(self._nav._layer(link.layer), link.x, link.y)

    def _line_up(self, state: GameState, takeoff: Point) -> None:
        """Before a hop, put in a step to the exact pixel across the ledge it starts from.

        Along the hop, the ledge itself stops Link a pixel or so short, which does
        not matter. Across it, where the game puts him down depends on what is under
        his whole body: off the cliff above the house in the woods north of
        Kakariko, a pixel to the right put him over a bush, and the game carried him
        on until he came down wedged against the house's roof.
        """
        if not self._legs or self._legs[0].kind is not LegKind.HOP:
            return
        hop, link = self._legs[0], state.link
        across = (
            (takeoff[0], link.y)
            if hop.button in (Button.UP, Button.DOWN)
            else (
                link.x,
                takeoff[1],
            )
        )
        if across != (link.x, link.y):
            self._lining_up = Leg(LegKind.WALK, (across,), hop.layer)
            self._legs.insert(0, self._lining_up)

    def _advance(self, state: GameState, grid: TileGrid, avoid: Sequence[Box]) -> Button:
        while True:
            if not self._legs:
                if self._at_goal(state, grid):
                    return self._end(Outcome.ARRIVED, f"at ({self.goal[0]},{self.goal[1]})")
                return self._again(state, grid, avoid)
            leg = self._legs[0]
            if leg.kind is not LegKind.WALK:
                # Lean into the stairs or the ledge until the game takes over.
                if _come_out(state.link, leg):
                    # Some stairs Link walks down himself, and the game never takes
                    # him: leaning on would walk him on, out of a doorway even.
                    self._riding = -1
                    self.frames -= 1
                    return self._update(state, grid, avoid)
                self._riding += 1
                if self._riding > 90:
                    return self._again(state, grid, avoid)
                x, y = leg.points[0]
                self.reason = f"taking the {leg.kind.value} to ({x},{y})"
                return leg.button
            if self._mover is None:
                last = len(self._legs) == 1
                # Before stairs or a ledge, near is enough: the last pixel is theirs.
                # Where the tiles have been wrong already, less waiting shows a wall.
                patience = _WARY if self.walls else PATIENCE
                tolerance = 0 if leg is self._lining_up else self.tolerance if last else 1
                self._mover = Mover(leg.points, tolerance, patience=patience)
            buttons = self._mover.update(state)
            if not self._mover.done:
                self.reason = self._mover.reason
                return _off_ledges(grid, state.link, buttons)
            outcome, reason = self._mover.outcome, self._mover.reason
            target = self._mover.target
            self._mover = None
            if outcome is Outcome.ARRIVED:
                self._legs.pop(0)
                self._line_up(state, target)
                continue
            if outcome is Outcome.INTERRUPTED:
                return self._end(outcome, reason)
            return self._stopped(state, grid, avoid, target, reason)  # blocked, or too slow


def go_to(
    emulator: Emulator,
    x: int,
    y: int,
    tiles: TileReader,
    layer: int | None = None,
    tolerance: int = 1,
    *,
    avoid_sprites: bool = True,
    costs: Costs | None = None,
    timeout: int | None = None,
    on_frame: Callable[[GameState, Button, Navigator], None] | None = None,
) -> MoveResult:
    """Take Link to a position by the quickest way, stepping the game until it is over.

    It does not raise when Link fails to arrive: check `result.arrived`. With
    `avoid_sprites`, the way keeps clear of every sprite but pickups where it
    can, and is planned again as they move.
    """
    navigator = Navigator((x, y), layer, tolerance, costs=costs, timeout=timeout)
    state = GameState.read(emulator)
    waited = 0
    while True:
        grid = tiles.update(emulator, state)
        # With no grid the game is scrolling, climbing stairs or loading. Give it a while.
        waited = waited + 1 if grid is None else 0
        if waited > 600:
            return MoveResult(Outcome.INTERRUPTED, state, (x, y), navigator.frames)
        boxes = sprite_boxes(state) if avoid_sprites else ()
        buttons = navigator.update(state, grid, boxes)
        if navigator.reread:
            tiles.invalidate()
        if navigator.outcome is not None:
            return MoveResult(navigator.outcome, state, (x, y), navigator.frames)
        if on_frame:
            on_frame(state, buttons, navigator)
        state = step(emulator, buttons)
