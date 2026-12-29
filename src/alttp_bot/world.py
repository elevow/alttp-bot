"""The world as a graph of regions joined by edges, and routes across it.

A region is somewhere Link can walk about freely: a room, a part of a room, or
a part of an overworld area. An edge is one way from a region to another: an
exit to go through, or a walk within the same place once something is cleared.

The graph is data, read from a TOML file. What an edge needs is data too: a
list of names such as "sword" or "zelda_rescued". Nothing here knows what the
names mean, so item logic can later evaluate the same file.

A restart is a way from anywhere: save and quit, and load the file again to
start at Link's house or the sanctuary. A flight is one from anywhere outdoors
in the Light World: call the bird with the flute, and pick one of its stops. The
graph lists them apart from the edges, and `route` can take one from any region.

The mirror leaves a portal behind it in the Light World, which takes Link back to
where he used it. The graph has one for every edge by the mirror, the other way
round, and `having` says which of them is there.

`route` finds the cheapest list of edges from one region to another that what
Link has allows. `locate` says which region he is in.
"""

import heapq
import tomllib
from collections.abc import Container, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from importlib.resources import files
from pathlib import Path
from typing import Any

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import GameState, Link
from alttp_bot.movement import Point
from alttp_bot.pathfinding import SWIMMING, NavGrid, plain_grid
from alttp_bot.tiles import TileGrid
from alttp_bot.transitions import Exit, ExitKind

FORMAT = "alttp-bot graph 1"
DEFAULT_FRAMES = 300  # what an edge is taken to cost when the file does not say
WALK = "walk"
QUIT = "quit"
"""How a restart goes: save and quit from the save menu, and load the file again."""
FLY = "flute"
"""How a flight goes: the bird, called with the flute."""
_DARK = 0x40  # the bit of an overworld area's number that says it is in the Dark World
_AREAS = 0x80  # the areas of both worlds; those from here on, as the Master Sword's, are apart
_SIDES = {"up": Button.UP, "down": Button.DOWN, "left": Button.LEFT, "right": Button.RIGHT}
_SIDE_NAMES = {button: name for name, button in _SIDES.items()}
_KINDS = {kind.value: kind for kind in ExitKind}

type Need = str | tuple[str, ...]
"""One thing an edge needs: a name, or several names of which any one will do."""


def unlocking_text(unlocking: "Unlocking") -> str:
    if unlocking.gate is not None:
        return f"open the gate at ({unlocking.gate[0]},{unlocking.gate[1]})"
    return f"unlock door {unlocking.slot}"


def step_text(step: "Step") -> str:
    if isinstance(step, Unlocking):
        return unlocking_text(step)
    if isinstance(step, Breaking):
        return f"bomb or run into wall {step.slot}"
    if isinstance(step, Bonking):
        return f"run {_SIDE_NAMES[step.way]} into the rocks from ({step.at[0]},{step.at[1]})"
    if isinstance(step, Hopping):
        return f"hop {_SIDE_NAMES[step.way]} off the ledge from ({step.at[0]},{step.at[1]})"
    if isinstance(step, Bombing):
        if step.throw is not None:
            way = _SIDE_NAMES[step.throw]
            return f"throw a bomb {way} from ({step.at[0]},{step.at[1]})"
        return f"bomb the cracked wall from ({step.at[0]},{step.at[1]})"
    if isinstance(step, Hooking):
        return f"hookshot {_SIDE_NAMES[step.way]} from ({step.at[0]},{step.at[1]})"
    if isinstance(step, Pounding):
        return f"hammer the peg {_SIDE_NAMES[step.way]} of ({step.at[0]},{step.at[1]})"
    if isinstance(step, Cloaking):
        return f"put the cape on at ({step.at[0]},{step.at[1]})"
    if isinstance(step, Equipping):
        return f"put the {step.item} on Y"
    if isinstance(step, Casting):
        return f"use the {' or '.join(step.medallions)} medallion, if there is magic for it"
    if isinstance(step, Striking):
        x, y = step.at
        return f"have the {step.up} pegs up, by the crystal switch at ({x},{y})"
    if isinstance(step, Lighting):
        return f"light torches {', '.join(map(str, step.torches))}"
    if isinstance(step, Swatting):
        return f"break the flying floor tiles from ({step.stands[0]},{step.stands[1]})"
    if isinstance(step, Fighting):
        return "fight what is in the room"
    if isinstance(step, Sheltering):
        return f"cross from refuge to refuge, {len(step.refuges)} of them"
    if isinstance(step, Waiting):
        return f"wait {step.frames} frames"
    if isinstance(step, Passing):
        return "go on past the enemies, not stopping to fight"
    if isinstance(step, Charging):
        return "hold B to charge the sword, and go on with it held"
    if isinstance(step, Praying):
        return f"pray {_SIDE_NAMES[step.way]} with the book at ({step.at[0]},{step.at[1]})"
    if isinstance(step, Treading):
        return f"step on the switch at ({step.tile[0]},{step.tile[1]})"
    if isinstance(step, Spinning):
        return f"spin attack at ({step.at[0]},{step.at[1]})"
    if isinstance(step, Shifting):
        verb = "pull" if step.pull else "push"
        x, y = step.at
        return f"{verb} {_SIDE_NAMES[step.way]} from ({x},{y})"
    x, y = step.block
    return f"{'cut' if step.cut else 'lift'} the bush at ({x},{y})"


def need_text(need: Need) -> str:
    return need if isinstance(need, str) else " or ".join(need)


class GraphError(Exception):
    """The graph file is wrong, or was asked about something it does not hold."""


@dataclass(frozen=True)
class Clear:
    """Something to lift or cut before an edge can be taken: the bush on a 16-pixel block."""

    block: Point
    cut: bool = False
    """Cut it with the sword. Otherwise it is lifted and thrown."""


@dataclass(frozen=True)
class Unlocking:
    """A locked door to open before an edge can be taken: a door of the room by
    its number, or a big-key gate that is not a door, by where it is."""

    slot: int | None = None
    gate: Point | None = None


@dataclass(frozen=True)
class Shifting:
    """Something to push or pull before an edge can be taken. Link stands at `at`
    and walks `way`, or holds A and pulls `way`, until he has moved `far` pixels
    that way: a block or shelf has moved, or a lever has been pulled. Without
    `rest` he goes on at once, not waiting for what moved to come to rest: as
    when nothing moved but him, onto a switch with an eyegore waking beside it."""

    at: Point
    way: Button
    pull: bool = False
    far: int = 8
    rest: bool = True


@dataclass(frozen=True)
class Breaking:
    """A wall to open before an edge can be taken: a door of the room, by its
    number, that gives way to a bomb or to Link running into it with the boots."""

    slot: int


@dataclass(frozen=True)
class Bonking:
    """Rocks outdoors to run into with the boots before an edge can be taken.
    Link stands at `at` and runs `way`."""

    at: Point
    way: Button


@dataclass(frozen=True)
class Hopping:
    """A ledge to hop off that the pathfinding does not take for one. Indoors it
    hops only downwards onto the other layer, or towards a wall; the corner of
    the castle dungeon's first floor down drops north onto the other layer.
    Link stands at `at` and walks `way` until he has landed."""

    at: Point
    way: Button


@dataclass(frozen=True)
class Bombing:
    """A cracked wall outdoors to bomb before an edge can be taken: Link puts a
    bomb down at `at` and gets clear. The game keeps the wall open after. With
    `throw` it is a bomb thrown that way, in a room too: at a crystal switch out
    of the sword's reach, as in Paradox Cave."""

    at: Point
    throw: Button | None = None


@dataclass(frozen=True)
class Hooking:
    """A gap to cross with the hookshot: Link goes to `at`, walks `way` as far as
    he can, and shoots it that way. It pulls him over to what it bites."""

    at: Point
    way: Button


@dataclass(frozen=True)
class Pounding:
    """A hammer peg to pound down before an edge can be taken. Link goes to `at`
    and walks `way` up against it. It is up again when the screen is come back to."""

    at: Point
    way: Button


@dataclass(frozen=True)
class Cloaking:
    """Putting the magic cape on at `at`, to take the edge in it: through the
    lightning across the door of Agahnim's tower. It comes off once Link is there."""

    at: Point


@dataclass(frozen=True)
class Equipping:
    """Putting an item on Y. The file does not say it: every edge by the mirror has it."""

    item: str


@dataclass(frozen=True)
class Casting:
    """Using a medallion before a fight, to spare Link's health: the first of these
    he can use. Without one, the sword or the magic it is passed over, and the fight
    that follows is had in full."""

    medallions: tuple[str, ...]


@dataclass(frozen=True)
class Fighting:
    """The enemies of the room to fight before an edge can be taken, as a shutter
    that opens only once they are dead. With `areas`, Link stands only in those
    boxes to fight, one after another (see `tactics.Battle`). With `within`,
    only the enemies in that box are fought: in a room in parts, those of
    another part cannot be got at and do not keep its shutters shut. Without
    `every`, one still alive after a while is left: they are fought to be out of
    the way, and nothing waits for the last of them to die."""

    areas: tuple[tuple[int, int, int, int], ...] = ()
    within: tuple[int, int, int, int] | None = None
    every: bool = True


@dataclass(frozen=True)
class Striking:
    """Pegs of one colour to have up, and so the other colour's down, before an edge
    can be taken: Link strikes the crystal switch at `at` with his sword, unless
    they are up already. They stay so from room to room."""

    at: Point
    up: str
    """"blue" or "orange"."""


@dataclass(frozen=True)
class Swatting:
    """Floor tiles that rise and fly at Link, to be broken with the sword until the
    last has flown and the shutters open. He meets them at `stands`."""

    stands: Point


@dataclass(frozen=True)
class Lighting:
    """Torches of the room to light with the lamp or the fire rod, by their numbers, one straight
    after another: they go out again after a while."""

    torches: tuple[int, ...]


@dataclass(frozen=True)
class Sheltering:
    """A hall that thrown things fly along, crossed from one refuge to the next:
    nooks out of their lines, in turn, the last where the hall is left. Link sets
    off for the next only when nothing he can see will cross his way there in
    time, as the balls rolling down the Eastern Palace's hall (see
    `threat.Shelter`)."""

    refuges: tuple[Point, ...]
    lanes: tuple[int, ...] = ()
    """Columns of the hall to walk along between refuges, each out of one of the
    lines things fly along."""


@dataclass(frozen=True)
class Waiting:
    """Standing still for a while, as for enemies Link has woken to come after
    him and stop, out of the way of where he is going next."""

    frames: int


@dataclass(frozen=True)
class Passing:
    """Going on through the room without stopping to fight or to lift pots for
    health, for the rest of the edge: as past the Eastern Palace's eyegores,
    which are slow to wake, to the switch that lets Link out."""


@dataclass(frozen=True)
class Charging:
    """Holding B from here on, to charge the sword, through the door and into the
    next room, not stopping to fight: until a `Spinning` lets it go."""


@dataclass(frozen=True)
class Spinning:
    """Walking to `at` with the sword charged, and letting go of B there: a spin
    attack, as just inside the room before the Eastern Palace boss's door,
    which kills the stalfos there."""

    at: Point


@dataclass(frozen=True)
class Praying:
    """Praying with the book where Link stands at `at`, going `way`: the Desert
    Palace's door is behind statues that walk aside for it."""

    at: Point
    way: Button


@dataclass(frozen=True)
class Treading:
    """Stepping on the floor switch whose tile is at `tile`, which walking keeps off."""

    tile: Point


type Step = (
    Clear
    | Unlocking
    | Shifting
    | Breaking
    | Bonking
    | Hopping
    | Bombing
    | Hooking
    | Pounding
    | Cloaking
    | Equipping
    | Casting
    | Fighting
    | Striking
    | Swatting
    | Lighting
    | Sheltering
    | Waiting
    | Passing
    | Charging
    | Spinning
    | Praying
    | Treading
)
"""One thing to do before an edge can be taken."""

_KEYS = ("small_key", "big_key")


@dataclass(frozen=True)
class Region:
    key: str
    name: str
    place: str
    """The room or overworld area it is in, as `Location.name` gives it."""
    anchor: Point | None = None
    """A position in it that Link can stand on. It is how a region is told from
    another in the same place: Link is in the one whose anchor he can walk to."""
    layer: int = 0
    states: tuple[str, ...] = ()
    """Savestates that start in it, for the validator."""
    sets: tuple[str, ...] = ()
    """What being here makes true from then on, such as an event."""
    vanilla: tuple[str, ...] = ()
    """What Link is given here in the unrandomized game. A route counts on it
    only when asked to; a randomized game may give something else."""
    dungeon: int | None = None
    """The game's number for the dungeon it is in, if any. Outside every dungeon
    the game shows no small keys; a route into one counts that dungeon's, which
    the save data keeps (`Look.toward`)."""
    water: bool = False
    """Whether it is deep water, where Link cannot play the flute."""

    @property
    def area(self) -> int | None:
        """The number of the overworld area it is in, of either world. None indoors,
        and in the few areas that are part of neither."""
        kind, _, number = self.place.partition(" ")
        area = int(number, 16) if kind == "overworld" else _AREAS
        return area if area < _AREAS else None

    @property
    def dark(self) -> bool:
        """Whether it is outdoors in the Dark World."""
        return self.area is not None and self.area & _DARK != 0

    @property
    def flown_from(self) -> bool:
        """Whether the bird comes there."""
        return self.area is not None and not self.dark and not self.water


@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    by: str
    """A kind of exit ("door", "stairs", "hole", "edge", "entrance"), "walk", or
    for a restart "quit"."""
    slot: int | None = None
    """For a door, its number in the room. For a restart, where to start: the line
    of the game's question, 0 for Link's house and 1 for the sanctuary."""
    side: Button | None = None
    """The direction Link walks to go through, when that picks the exit out."""
    at: Point | None = None
    """Where the exit is, when there are several of a kind."""
    first: tuple[Step, ...] = ()
    """What to do before it can be taken: bushes to clear, doors to unlock, things to push."""
    needs: tuple[Need, ...] = ()
    frames: int = DEFAULT_FRAMES
    checked: bool = False
    """Whether the validator has walked it in the game."""
    note: str = ""

    dark: bool = False
    """For a restart, that it is one from the Dark World and not from the Light."""

    @property
    def restarts(self) -> bool:
        return self.by == QUIT

    @property
    def flies(self) -> bool:
        return self.by == FLY

    @property
    def extra(self) -> bool:
        """Whether it is a way the graph has besides its edges: a restart, a flight or
        the mirror's portal. A place is not shut for want of one."""
        return self.restarts or self.flies or self.kind is ExitKind.PORTAL

    @property
    def kind(self) -> ExitKind | None:
        """The kind of exit, or None for a walk within one place."""
        return _KINDS.get(self.by)

    @property
    def unlocks(self) -> bool:
        return any(isinstance(step, Unlocking) for step in self.first)

    @property
    def breaks(self) -> bool:
        """Whether it goes through a wall that a bomb or a run with the boots opens."""
        return any(isinstance(step, Breaking) for step in self.first)

    @property
    def unlocked(self) -> str:
        """The event of its doors having been opened. After that it needs no key,
        and a cracked wall opened needs no bomb."""
        return f"opened: {self}"

    def allowed(self, have: Iterable[str]) -> bool:
        return not self.missing(have)

    def spends(self, have: Iterable[str]) -> bool:
        """Whether taking it uses up a small key: it is a locked door still shut."""
        return "small_key" in self.needs and self.unlocked not in set(have)

    def missing(self, have: Iterable[str]) -> tuple[Need, ...]:
        """The needs that what Link has does not meet."""
        held = set(have)
        opened = self.unlocked in held
        return tuple(
            need
            for need in self.needs
            if not (opened and (need in _KEYS or self.breaks))
            and not (need in held if isinstance(need, str) else held.intersection(need))
        )

    @property
    def swims(self) -> bool:
        """Whether its way crosses deep water."""
        return "flippers" in self.needs

    def choose(self, exits: Sequence[Exit]) -> Exit | None:
        """The exit this edge means, from those of the place Link is in: the first that fits."""
        for exit_ in exits:
            if exit_.kind is not self.kind:
                continue
            if self.slot not in (None, exit_.slot) or self.side not in (None, exit_.button):
                continue
            if self.at not in (None, exit_.at):
                continue
            return exit_
        return None

    def __str__(self) -> str:
        how = self.by
        if self.slot is not None:
            how += f" {self.slot}"
        if self.side is not None:
            how += f" {_SIDE_NAMES[self.side]}"
        return f"{self.source} -> {self.target} by {how}"


@dataclass(frozen=True)
class Plan:
    """A route: the edges to take in order."""

    start: str
    goal: str
    edges: tuple[Edge, ...]
    frames: int
    """About how long it takes, from the edges' own estimates."""
    have: frozenset[str]
    """What Link is expected to have at the end."""
    vanilla: bool = False
    """Whether it counts on what the unrandomized game gives on the way."""
    keys: int | None = None
    """The small keys Link is expected to hold at the end, if they were counted."""

    @property
    def regions(self) -> tuple[str, ...]:
        return (self.start, *(edge.target for edge in self.edges))

    @property
    def unchecked(self) -> tuple[Edge, ...]:
        """The edges in it that the validator has not walked."""
        return tuple(edge for edge in self.edges if not edge.checked)

    def describe(self, graph: "WorldGraph") -> str:
        lines = [f"From {graph.region(self.start).name}:"]
        for number, edge in enumerate(self.edges, 1):
            for each in edge.first:
                lines.append(f"      {step_text(each)}")
            if edge.restarts:
                how = "save and quit, and start"
            elif edge.flies:
                how = "call the bird with the flute, and fly"
            elif edge.kind is None:
                how = "walk"
            else:
                how = f"take the {str(edge).split(' by ')[1]}"
            mark = "" if edge.checked else "  (not checked)"
            lines.append(f"  {number:>2}. {how} to {graph.region(edge.target).name}{mark}")
        lines.append(f"About {self.frames} frames, {len(self.edges)} edges.")
        return "\n".join(lines)


@dataclass(frozen=True)
class Blocked:
    """Why there is no route: what would open one."""

    start: str
    goal: str
    reached: frozenset[str]
    """Every region that can be got to."""
    wanted: tuple[tuple[Edge, tuple[Need, ...]], ...]
    """Edges out of what can be reached that Link cannot take, with what each lacks."""

    def __str__(self) -> str:
        if not self.wanted:
            return f"no edges lead from {self.start} to {self.goal}"
        lacks = sorted({need_text(need) for _, needs in self.wanted for need in needs})
        return f"no route from {self.start} to {self.goal} without: {', '.join(lacks)}"


@dataclass(frozen=True)
class WorldGraph:
    regions: Mapping[str, Region]
    edges: tuple[Edge, ...]
    restarts: tuple[Edge, ...] = ()
    """Ways from anywhere, by `QUIT`. Each is kept with no source; `route` takes
    one from whichever region it is in."""
    flights: tuple[Edge, ...] = ()
    """The flute's stops, by `FLY`, kept as the restarts are."""
    _out: Mapping[str, tuple[Edge, ...]] = field(default_factory=dict, repr=False, compare=False)
    _back: Mapping[str, tuple[Edge, ...]] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        out: dict[str, list[Edge]] = {key: [] for key in self.regions}
        for edge in self.edges:
            for key in (edge.source, edge.target):
                if key not in self.regions:
                    raise GraphError(f"edge {edge} names a region that does not exist: {key}")
            if edge.kind is ExitKind.MIRROR and edge.at is None:
                raise GraphError(f"edge {edge} is by the mirror, so it needs at")
            if edge.kind is None and edge.by != WALK:
                raise GraphError(f"edge {edge} goes by '{edge.by}', which is not a way to go")
            if edge.kind is ExitKind.PASSAGE and (edge.at is None or edge.side is None):
                raise GraphError(f"edge {edge} is a passage, so it needs at and side")
            if edge.kind is ExitKind.WHIRLPOOL and (edge.at is None or not edge.swims):
                raise GraphError(f"edge {edge} is a whirlpool, so it needs at and the flippers")
            if edge.kind is None:
                a, b = self.regions[edge.source], self.regions[edge.target]
                if a.place != b.place or b.anchor is None:
                    raise GraphError(f"edge {edge} is a walk, so both ends must be in one place")
            out[edge.source].append(edge)
        object.__setattr__(self, "_out", {key: tuple(edges) for key, edges in out.items()})
        for restart in self.restarts:
            if restart.target not in self.regions or not restart.restarts:
                raise GraphError(f"restart to {restart.target} is not a restart to a region")
        for flight in self.flights:
            if flight.target not in self.regions or not flight.flies:
                raise GraphError(f"flight to {flight.target} is not a flight to a region")
        portals: dict[str, list[Edge]] = {key: [] for key in self.regions}
        for edge in self.edges:
            if edge.kind is ExitKind.MIRROR:
                portals[edge.target].append(_portal(edge))
        back = {
            key: tuple(
                replace(way, source=key)
                for way in (
                    *(each for each in self.restarts if each.dark in (False, region.dark)),
                    *(self.flights if region.flown_from else ()),
                    *portals[key],
                )
                if way.target != key
            )
            for key, region in self.regions.items()
        }
        object.__setattr__(self, "_back", back)

    def under(self, rules: frozenset[str]) -> "WorldGraph":
        """This graph on a ROM with these rule changes: needs they meet are dropped."""
        if not rules:
            return self

        def met(need: Need) -> bool:
            return need in rules if isinstance(need, str) else bool(rules.intersection(need))

        def eased(edges: tuple[Edge, ...]) -> tuple[Edge, ...]:
            return tuple(
                replace(edge, needs=tuple(need for need in edge.needs if not met(need)))
                for edge in edges
            )

        return WorldGraph(
            self.regions, eased(self.edges), eased(self.restarts), eased(self.flights)
        )

    def region(self, key: str) -> Region:
        try:
            return self.regions[key]
        except KeyError:
            raise GraphError(f"no region called '{key}'") from None

    def out_of(self, key: str) -> tuple[Edge, ...]:
        self.region(key)
        return self._out[key]

    def arrive(self, key: str, have: Iterable[str], vanilla: bool = False) -> frozenset[str]:
        """What Link has once he is in a region."""
        region = self.region(key)
        return frozenset({*have, *region.sets, *(region.vanilla if vanilla else ())})

    def _enter(
        self, key: str, have: frozenset[str], keys: int | None, vanilla: bool
    ) -> tuple[str, frozenset[str], int]:
        """Arriving in a region on a route: what Link has then, and his small keys
        if they are counted (0 if not). Counted, `small_key` is had while one is left."""
        held = self.arrive(key, have, vanilla)
        if keys is None:
            return key, held, 0
        taken = f"key taken: {key}"
        region = self.regions[key]
        if vanilla and "small_key" in region.vanilla and taken not in have:
            held, keys = held | {taken}, keys + 1
        held = held - {"small_key"} | ({"small_key"} if keys > 0 else set())
        return key, held, keys

    def route(
        self,
        start: str,
        goal: str,
        have: Iterable[str] = (),
        *,
        vanilla: bool = False,
        avoid: Container[Edge] = (),
        keys: int | None = None,
    ) -> Plan | Blocked:
        """The cheapest way from one region to another with what Link has.

        `have` is names of things: items, and events that have happened. With
        `vanilla` set, the route also counts on what the unrandomized game
        gives Link in the regions it passes through. Edges in `avoid` are not used.

        With `keys`, the small keys Link holds are counted: each locked door
        still shut on the way uses one up, and is open after. A key the
        unrandomized game gives in a region adds one, once. Without it, a
        small key is had or not, and one opens every door.

        A restart can be taken from any region, if what Link has allows it, a flight
        from any outdoors in the Light World, and the mirror's portal where it is.

        When there is no way, the answer is a `Blocked` that says what is missing.
        """
        self.region(goal)
        type Node = tuple[str, frozenset[str], int]
        first = self._enter(start, frozenset(have), keys, vanilla)
        queue: list[tuple[int, int, str, frozenset[str], int]] = [(0, 0, *first)]
        came: dict[Node, tuple[Node, Edge] | None] = {first: None}
        best = {first: 0}
        wanted: dict[Edge, tuple[Need, ...]] = {}
        count = 0
        while queue:
            cost, _, here, held, left = heapq.heappop(queue)
            if cost > best[here, held, left]:
                continue
            if here == goal:
                edges: list[Edge] = []
                node: Node = (here, held, left)
                while (step := came[node]) is not None:
                    node, edge = step
                    edges.append(edge)
                counted = left if keys is not None else None
                return Plan(start, goal, tuple(reversed(edges)), cost, held, vanilla, counted)
            for edge in (*self._out[here], *self._back[here]):
                if edge in avoid or not self._starts_there(here, edge, held):
                    continue
                lacking = edge.missing(held)
                if lacking:
                    if not edge.extra:  # the way is not shut for want of one
                        wanted[edge] = lacking
                    continue
                wanted.pop(edge, None)
                through, keeps = held, left
                if keys is not None and edge.spends(held):
                    through, keeps = held | {edge.unlocked}, left - 1
                after = self._enter(
                    edge.target, through, keeps if keys is not None else None, vanilla
                )
                total = cost + edge.frames
                if total < best.get(after, total + 1):
                    best[after], came[after] = total, ((here, held, left), edge)
                    count += 1
                    heapq.heappush(queue, (total, count, *after))
        reached = frozenset(key for key, _, _ in best)
        # An edge Link cannot take matters only if it leads somewhere he cannot get to.
        closed = tuple((edge, lack) for edge, lack in wanted.items() if edge.target not in reached)
        return Blocked(start, goal, reached, closed)

    def _starts_there(self, here: str, edge: Edge, held: Container[str]) -> bool:
        """Whether a restart leads where it says from a region: once Agahnim is beaten,
        a file saved in the Dark World starts on the pyramid and asks nothing. It is so
        for every way that is not a restart."""
        if not edge.restarts or not self.regions[here].dark:
            return True
        return edge.dark is (_BEATEN in held)

    def starts(self, here: str | None, have: Iterable[str]) -> tuple[Edge, ...]:
        """The restarts Link can take from a region, or from one that is not known."""
        held = frozenset(have)
        return tuple(
            edge
            for edge in self.restarts
            if edge.allowed(held)
            and (not edge.dark if here is None else self._starts_there(here, edge, held))
            and (here is None or self.regions[here].dark or not edge.dark)
        )

    def door_rooms(self) -> dict[Edge, int]:
        """The edges that unlock doors of a room or break its cracked walls, each
        with the room's number. A gate that is not a door is left out: the game
        keeps no flag for it."""
        found = {}
        for edge in self.edges:
            steps = [step for step in edge.first if isinstance(step, Unlocking | Breaking)]
            place = self.regions[edge.source].place
            if steps and all(step.slot is not None for step in steps) and place.startswith("room "):
                found[edge] = int(place.removeprefix("room "), 16)
        return found

    def opened(self, doors: Mapping[int, int]) -> frozenset[str]:
        """The events of edges whose doors were all opened for good, on this run
        or one before it: locked doors unlocked, and cracked walls broken. `doors`
        gives a room's doors opened, by its number, as the game keeps them: door
        0 in bit 0x8000, door 3 in bit 0x1000."""
        return frozenset(
            edge.unlocked
            for edge, room in self.door_rooms().items()
            if all(
                doors.get(room, 0) & (0x8000 >> step.slot)
                for step in edge.first
                if isinstance(step, Unlocking | Breaking) and step.slot is not None
            )
        )

    def in_place(self, place: str) -> tuple[Region, ...]:
        return tuple(region for region in self.regions.values() if region.place == place)

    def locate(self, state: GameState, grid: TileGrid | None = None) -> Region | None:
        """The region Link is in, or None if the graph has none for where he is.

        A place with one region needs no grid. With several, Link is in the one
        whose anchor he can walk to and that can walk to him; if that leaves
        more than one, the nearest. A region in deep water has its anchor there.
        """
        found = self.in_place(state.location.name)
        if len(found) <= 1 or grid is None:
            return found[0] if len(found) == 1 else None
        # With the flippers he may be in the water, or on shallows with deep water all
        # round. Then he is in the region he is the shortest swim from.
        afloat = state.link.swimming
        region = None if afloat else self._nearest(found, state.link, plain_grid(grid))
        if region is None and not state.is_indoors and state.inventory.has("flippers"):
            region = self._nearest(found, state.link, NavGrid(grid, SWIMMING))
        return region

    @staticmethod
    def _nearest(found: Sequence[Region], link: Link, nav: NavGrid) -> Region | None:
        """The nearest region whose anchor Link can get to, and back from."""
        here = (link.x, link.y, link.layer)
        reach = nav.reach(here)
        near: list[tuple[float, Region]] = []
        for region in found:
            if region.anchor is None:
                continue
            frames = reach.frames_to(*region.anchor, region.layer)
            if frames is None:
                continue
            back = nav.reach((*region.anchor, region.layer))
            if back.comes_near(link.x, link.y, link.layer):
                near.append((frames, region))
        return min(near, key=lambda pair: pair[0])[1] if near else None

    def problems(self) -> list[str]:
        """Things wrong with the graph that can be seen without the game."""
        found = []
        for key, region in self.regions.items():
            others = [other for other in self.in_place(region.place) if other is not region]
            if others and region.anchor is None:
                found.append(f"{key} shares {region.place} with others and has no anchor")
            if not self._out[key] and not any(edge.target == key for edge in self.edges):
                found.append(f"{key} has no edges")
        seen: set[tuple[Any, ...]] = set()
        for edge in self.edges:
            identity = (edge.source, edge.target, edge.by, edge.slot, edge.side, edge.at)
            if identity in seen:
                found.append(f"{edge} is there twice")
            seen.add(identity)
        return found


def portal_name(at: Point) -> str:
    """What a route calls the mirror's portal at a spot. Link does not use the mirror
    on the very pixel an edge says, so a spot is known by its 16-pixel block; that is
    why an edge by the mirror is best given the middle of one."""
    return f"portal {at[0] // 16 * 16},{at[1] // 16 * 16}"


def _portal(edge: Edge) -> Edge:
    """The way back through the portal that an edge by the mirror leaves."""
    assert edge.at is not None
    return Edge(
        source=edge.target,
        target=edge.source,
        by=ExitKind.PORTAL.value,
        at=edge.at,
        needs=(portal_name(edge.at),),
        frames=edge.frames,
        checked=edge.checked,
        note="The portal the mirror leaves.",
    )


OLD_MAN_RESCUED = "old_man_rescued"
_BEATEN = "agahnim_defeated"
MITTS = 2
"""The gloves' level when they are Titan's Mitts, which lift the dark rocks."""
CHANGES = {"floodgate_open": (0x3B, mm.OVERWORLD_OVERLAY)}
"""Events the game keeps in the save data as changes to the world, each with its
overworld screen and the bit of that screen's flags. Pulling the switch in the
dam opens the floodgate, drains the water outside, and shows what lay under it."""


def having(state: GameState) -> frozenset[str]:
    """The names of what Link has, read from the game: his items, and the keys he holds.

    `small_key` is any small key of the dungeon he is in, `big_key` its big key.
    `zelda_following` and `old_man_following` are read too, from who follows him,
    and `no_follower` when nobody does; and `zelda_rescued` and `agahnim_defeated` from how far the
    story has gone. `cape_magic` is magic enough to go through the lightning at
    Agahnim's tower in the cape, `mitts` gloves that lift the dark rocks,
    `flute_asleep` the flute, and `flute_bird` once it calls the bird, and
    `portal_name` gives the name of the mirror's portal, if there is one. Other
    events are not read: pass those to `route` yourself.
    """
    names = set(state.inventory.owned)
    if state.inventory.keys:
        names.add("small_key")
    if state.inventory.big_key:
        names.add("big_key")
    if state.follower == mm.FOLLOWER_ZELDA:
        names.add("zelda_following")
    if state.follower == mm.FOLLOWER_OLD_MAN:
        names.add("old_man_following")
    if not state.follower:
        names.add("no_follower")
    if state.inventory.magic >= mm.CAPE_MAGIC:
        names.add("cape_magic")
    if state.inventory.level("gloves") >= MITTS:
        names.add("mitts")
    if state.inventory.flute:
        names.add("flute_bird" if state.inventory.flute == mm.FLUTE_BIRD else "flute_asleep")
    if state.portal is not None:
        names.add(portal_name(state.portal))
    if state.progress >= mm.PROGRESS_ZELDA_RESCUED:
        names.add("zelda_rescued")
    if state.progress >= mm.PROGRESS_AGAHNIM_DEFEATED:
        names.add(_BEATEN)
    return frozenset(names)


def doors_opened(emulator: Emulator, state: GameState, rooms: Iterable[int]) -> dict[int, int]:
    """The doors opened for good in each of these rooms, as `WorldGraph.opened`
    takes them. They are read from the game's save data, which a file loaded
    after a death or a reset brings back. The room Link is in keeps its own until
    he leaves it, so those are read from the game's flags for the room."""
    rooms = sorted(set(rooms))
    words = emulator.read_many([mm.ROOM_FLAGS.at(room).range for room in rooms])
    found = {
        room: mm.ROOM_FLAGS.at(room).decode(word) & mm.ROOM_FLAG_DOORS
        for room, word in zip(rooms, words, strict=True)
    }
    if state.is_indoors:
        room = state.location.room
        found[room] = found.get(room, 0) | state.room.doors_opened << 8
    return found


def _point(value: object, where: str) -> Point:
    if (
        not isinstance(value, list)
        or len(value) != 2
        or not all(isinstance(number, int) for number in value)
    ):
        raise GraphError(f"{where} must be two whole numbers, [x, y]")
    return (value[0], value[1])


def _names(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        raise GraphError(f"{where} must be a list of names")
    return tuple(value)


def _needs(value: object, where: str) -> tuple[Need, ...]:
    if not isinstance(value, list):
        raise GraphError(f"{where} must be a list")
    needs: list[Need] = []
    for need in value:
        if isinstance(need, str):
            needs.append(need)
        else:
            needs.append(_names(need, f"an any-of in {where}"))
    return tuple(needs)


def _region(key: str, raw: Mapping[str, Any]) -> Region:
    where = f"region {key}"
    unknown = set(raw) - {
        "name",
        "place",
        "anchor",
        "layer",
        "states",
        "sets",
        "vanilla",
        "dungeon",
        "water",
    }
    if unknown:
        raise GraphError(f"{where} has fields that are not known: {', '.join(sorted(unknown))}")
    if not isinstance(raw.get("place"), str):
        raise GraphError(f"{where} needs a place")
    return Region(
        key=key,
        name=str(raw.get("name", key)),
        place=raw["place"],
        anchor=_point(raw["anchor"], f"{where}'s anchor") if "anchor" in raw else None,
        layer=int(raw.get("layer", 0)),
        states=_names(raw.get("states", []), f"{where}'s states"),
        sets=_names(raw.get("sets", []), f"{where}'s sets"),
        vanilla=_names(raw.get("vanilla", []), f"{where}'s vanilla"),
        dungeon=int(raw["dungeon"]) if "dungeon" in raw else None,
        water=bool(raw.get("water", False)),
    )


def parse_steps(raw: object, where: str) -> tuple[Step, ...]:
    """Things to do first, as an edge's `first` or a place's lists them."""
    if not isinstance(raw, list):
        raise GraphError(f"{where}: the things to do first are a list")
    first: list[Step] = []
    for clear in raw:
        if isinstance(clear, dict) and ("push" in clear or "pull" in clear):
            first.append(_shifting(clear, where))
            continue
        if isinstance(clear, dict) and "bonk" in clear:
            first.append(_bonking(clear, where))
            continue
        if isinstance(clear, dict) and "hop" in clear:
            first.append(_hopping(clear, where))
            continue
        if isinstance(clear, dict) and "bomb" in clear:
            if not set(clear) <= {"bomb", "throw"} or clear.get("throw", "up") not in _SIDES:
                raise GraphError(
                    f"{where}: bomb takes where Link puts the bomb down, "
                    f"and to throw it, throw = one of {', '.join(_SIDES)}"
                )
            throw = _SIDES[clear["throw"]] if "throw" in clear else None
            first.append(Bombing(_point(clear["bomb"], f"{where}'s bomb"), throw))
            continue
        if isinstance(clear, dict) and ("hook" in clear or "pound" in clear):
            first.append(_against(clear, where))
            continue
        if isinstance(clear, dict) and "cape" in clear:
            if set(clear) != {"cape"}:
                raise GraphError(f"{where}: cape takes only where Link puts the cape on")
            first.append(Cloaking(_point(clear["cape"], f"{where}'s cape")))
            continue
        if isinstance(clear, dict) and "cast" in clear:
            cast = clear["cast"]
            medallions = tuple(cast) if isinstance(cast, list) else (cast,)
            if len(clear) > 1 or not medallions or not set(medallions) <= {"bombos", "quake"}:
                raise GraphError(f'{where}: the medallions to cast are "bombos" and "quake"')
            first.append(Casting(medallions))
            continue
        if isinstance(clear, dict) and "fight" in clear:
            first.append(_fighting(clear, where))
            continue
        if isinstance(clear, dict) and "strike" in clear:
            if set(clear) != {"strike", "up"} or clear["up"] not in ("blue", "orange"):
                raise GraphError(
                    f"{where}: strike takes where the crystal switch is, and up = the "
                    'colour of the pegs to have up, "blue" or "orange"'
                )
            first.append(Striking(_point(clear["strike"], f"{where}'s strike"), clear["up"]))
            continue
        if isinstance(clear, dict) and "swat" in clear:
            if set(clear) != {"swat"}:
                raise GraphError(f"{where}: swat takes only where Link stands")
            first.append(Swatting(_point(clear["swat"], f"{where}'s swat")))
            continue
        if isinstance(clear, dict) and "light" in clear:
            torches = clear["light"]
            if (
                set(clear) != {"light"}
                or not isinstance(torches, list)
                or not torches
                or not all(isinstance(torch, int) for torch in torches)
            ):
                raise GraphError(f"{where}: light takes a list of the numbers of torches")
            first.append(Lighting(tuple(torches)))
            continue
        if isinstance(clear, dict) and "wait" in clear:
            frames = clear["wait"]
            if set(clear) != {"wait"} or not isinstance(frames, int) or frames <= 0:
                raise GraphError(f"{where}: wait takes only a number of frames")
            first.append(Waiting(frames))
            continue
        if isinstance(clear, dict) and "pray" in clear:
            if set(clear) != {"pray", "to"} or clear["to"] not in _SIDES:
                raise GraphError(
                    f"{where}: pray takes where Link stands, and to = one of {', '.join(_SIDES)}"
                )
            first.append(Praying(_point(clear["pray"], f"{where}'s pray"), _SIDES[clear["to"]]))
            continue
        if isinstance(clear, dict) and "tread" in clear:
            if set(clear) != {"tread"}:
                raise GraphError(f"{where}: tread takes only where the switch is")
            first.append(Treading(_point(clear["tread"], f"{where}'s tread")))
            continue
        if isinstance(clear, dict) and "charge" in clear:
            if clear != {"charge": []}:
                raise GraphError(f"{where}: charge takes an empty list")
            first.append(Charging())
            continue
        if isinstance(clear, dict) and "spin" in clear:
            if set(clear) != {"spin"}:
                raise GraphError(f"{where}: spin takes only where Link spins")
            first.append(Spinning(_point(clear["spin"], f"{where}'s spin")))
            continue
        if isinstance(clear, dict) and "pass" in clear:
            if clear != {"pass": []}:
                raise GraphError(f"{where}: pass takes an empty list")
            first.append(Passing())
            continue
        if isinstance(clear, dict) and "shelter" in clear:
            spots, lanes = clear["shelter"], clear.get("lanes", [])
            if (
                not set(clear) <= {"shelter", "lanes"}
                or not isinstance(spots, list)
                or not spots
                or not isinstance(lanes, list)
                or not all(isinstance(lane, int) for lane in lanes)
            ):
                raise GraphError(
                    f"{where}: shelter takes a list of the refuges, each [x, y], "
                    "and lanes = the columns to walk along between them"
                )
            first.append(
                Sheltering(tuple(_point(spot, f"{where}'s refuge") for spot in spots), tuple(lanes))
            )
            continue
        if (
            not isinstance(clear, dict)
            or len(clear) != 1
            or next(iter(clear)) not in ("lift", "cut", "unlock", "gate", "blast")
        ):
            raise GraphError(
                f"{where}: each thing to do first is {{lift = [x, y]}}, {{cut = ...}}, "
                "{unlock = door number}, {gate = [x, y]}, {blast = door number}, "
                '{push = [x, y], to = "up"} or {pull = ...}, with far = pixels if need be, '
                '{bonk = [x, y], to = "up"} or {hop = [x, y], to = "up"}, {bomb = [x, y]}, '
                '{hook = [x, y], to = "up"} or {pound = [x, y], to = "up"}, '
                '{cape = [x, y]}, {cast = ["bombos", "quake"]}, '
                "{fight = [[x, y, width, height], ...]}, {shelter = [[x, y], ...]}, "
                '{strike = [x, y], up = "blue"}, {swat = [x, y]}, {light = [torch number, ...]}, '
                '{pray = [x, y], to = "up"}, {tread = [x, y]} '
                "or {wait = frames}"
            )
        ((verb, block),) = clear.items()
        if verb == "unlock":
            if not isinstance(block, int):
                raise GraphError(f"{where}: unlock takes the number of a door of the room")
            first.append(Unlocking(slot=block))
        elif verb == "blast":
            if not isinstance(block, int):
                raise GraphError(f"{where}: blast takes the number of a door of the room")
            first.append(Breaking(block))
        elif verb == "gate":
            first.append(Unlocking(gate=_point(block, f"{where}'s gate")))
        else:
            first.append(Clear(_point(block, f"{where}'s {verb}"), cut=verb == "cut"))
    return tuple(first)


def _edge(raw: Mapping[str, Any]) -> Edge:
    try:
        source, target, by = raw["from"], raw["to"], raw["by"]
    except KeyError as missing:
        raise GraphError(f"an edge has no {missing}: {dict(raw)}") from None
    where = f"edge {source} -> {target}"
    known = {
        "from",
        "to",
        "by",
        "slot",
        "side",
        "at",
        "first",
        "needs",
        "frames",
        "checked",
        "note",
    }
    unknown = set(raw) - known
    if unknown:
        raise GraphError(f"{where} has fields that are not known: {', '.join(sorted(unknown))}")
    if "side" in raw and raw["side"] not in _SIDES:
        raise GraphError(f"{where}: side must be one of {', '.join(_SIDES)}")
    first = parse_steps(raw.get("first", []), where)
    return Edge(
        source=source,
        target=target,
        by=by,
        slot=raw.get("slot"),
        side=_SIDES[raw["side"]] if "side" in raw else None,
        at=_point(raw["at"], f"{where}'s at") if "at" in raw else None,
        first=first,
        needs=_needs(raw.get("needs", []), f"{where}'s needs"),
        frames=int(raw.get("frames", DEFAULT_FRAMES)),
        checked=bool(raw.get("checked", False)),
        note=str(raw.get("note", "")),
    )


def _restart(raw: Mapping[str, Any]) -> Edge:
    where = f"restart to {raw.get('to')}"
    unknown = set(raw) - {"to", "start", "dark", "needs", "frames", "checked", "note"}
    if unknown:
        raise GraphError(f"{where} has fields that are not known: {', '.join(sorted(unknown))}")
    if not isinstance(raw.get("to"), str) or not isinstance(raw.get("start"), int):
        raise GraphError(f"{where} needs to = a region and start = the line to choose")
    return Edge(
        source="",
        target=raw["to"],
        by=QUIT,
        slot=raw["start"],
        needs=_needs(raw.get("needs", []), f"{where}'s needs"),
        frames=int(raw.get("frames", DEFAULT_FRAMES)),
        checked=bool(raw.get("checked", False)),
        note=str(raw.get("note", "")),
        dark=bool(raw.get("dark", False)),
    )


def _flight(raw: Mapping[str, Any]) -> Edge:
    where = f"flight to {raw.get('to')}"
    unknown = set(raw) - {"to", "stop", "needs", "frames", "checked", "note"}
    if unknown:
        raise GraphError(f"{where} has fields that are not known: {', '.join(sorted(unknown))}")
    if not isinstance(raw.get("to"), str) or raw.get("stop") not in range(8):
        raise GraphError(f"{where} needs to = a region and stop = 0 to 7")
    return Edge(
        source="",
        target=raw["to"],
        by=FLY,
        slot=raw["stop"],
        needs=_needs(raw.get("needs", []), f"{where}'s needs"),
        frames=int(raw.get("frames", DEFAULT_FRAMES)),
        checked=bool(raw.get("checked", False)),
        note=str(raw.get("note", "")),
    )


def _bonking(raw: dict[str, Any], where: str) -> Bonking:
    if set(raw) != {"bonk", "to"} or raw["to"] not in _SIDES:
        raise GraphError(
            f"{where}: bonk takes where Link stands and to = one of {', '.join(_SIDES)}"
        )
    return Bonking(_point(raw["bonk"], f"{where}'s bonk"), _SIDES[raw["to"]])


def _is_box(box: object) -> bool:
    return isinstance(box, list) and len(box) == 4 and all(isinstance(n, int) for n in box)


def _fighting(raw: dict[str, Any], where: str) -> Fighting:
    areas = raw["fight"]
    within, every = raw.get("within"), raw.get("every", True)
    if (
        not set(raw) <= {"fight", "within", "every"}
        or not isinstance(areas, list)
        or not all(_is_box(box) for box in areas)
        or (within is not None and not _is_box(within))
        or not isinstance(every, bool)
    ):
        raise GraphError(
            f"{where}: fight takes a list of the boxes Link fights from, "
            "each [x, y, width, height], or an empty list for anywhere; "
            "within = the box whose enemies are fought, if not all the room's, "
            "and every = false if one may be left alive"
        )
    return Fighting(
        tuple((box[0], box[1], box[2], box[3]) for box in areas),
        None if within is None else (within[0], within[1], within[2], within[3]),
        every,
    )


def _hopping(raw: dict[str, Any], where: str) -> Hopping:
    if set(raw) != {"hop", "to"} or raw["to"] not in _SIDES:
        raise GraphError(
            f"{where}: hop takes where Link stands and to = one of {', '.join(_SIDES)}"
        )
    return Hopping(_point(raw["hop"], f"{where}'s hop"), _SIDES[raw["to"]])


def _against(raw: dict[str, Any], where: str) -> Hooking | Pounding:
    verb = "hook" if "hook" in raw else "pound"
    if set(raw) != {verb, "to"} or raw["to"] not in _SIDES:
        raise GraphError(
            f"{where}: {verb} takes where Link stands and to = one of {', '.join(_SIDES)}"
        )
    at, way = _point(raw[verb], f"{where}'s {verb}"), _SIDES[raw["to"]]
    return Hooking(at, way) if verb == "hook" else Pounding(at, way)


def _shifting(raw: dict[str, Any], where: str) -> Shifting:
    verb = "pull" if "pull" in raw else "push"
    unknown = set(raw) - {verb, "to", "far", "rest"}
    if unknown or raw.get("to") not in _SIDES or not isinstance(raw.get("rest", True), bool):
        raise GraphError(
            f"{where}: {verb} takes where Link stands, to = one of {', '.join(_SIDES)}, "
            "and far = pixels and rest = false if need be"
        )
    return Shifting(
        _point(raw[verb], f"{where}'s {verb}"),
        _SIDES[raw["to"]],
        pull=verb == "pull",
        far=int(raw.get("far", 8)),
        rest=raw.get("rest", True),
    )


def parse_graph(text: str) -> WorldGraph:
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise GraphError(f"the graph is not valid TOML: {error}") from None
    if raw.get("format") != FORMAT:
        raise GraphError(f'the graph must say format = "{FORMAT}"')
    regions = {key: _region(key, value) for key, value in raw.get("regions", {}).items()}
    edges = tuple(_edge(edge) for edge in raw.get("edges", []))
    restarts = tuple(_restart(each) for each in raw.get("restarts", []))
    flights = tuple(_flight(each) for each in raw.get("flights", []))
    return WorldGraph(regions, edges, restarts, flights)


def load_graph(path: Path | None = None, rules: frozenset[str] = frozenset()) -> WorldGraph:
    """Read a graph file. With no path, the one that comes with the bot.

    `rules` are the ROM's changes to the game's own rules, from `romrules`.
    A need that one of them meets is dropped.
    """
    if path is None:
        text = files("alttp_bot").joinpath("graph", "hyrule.toml").read_text("utf-8")
    else:
        text = path.read_text("utf-8")
    return parse_graph(text).under(rules)
