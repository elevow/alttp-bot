"""The explore-and-collect loop: keep making the checks that can be had until the game can be won.

This is the randomizer's top level. Over and over, with what Link has now:

1. the item logic (`itemlogic`) says which places can be had;
2. the world graph says which of them the bot can walk to, and how far each is;
3. the next one is chosen by its worth and the walk to it (`choose`);
4. the bot goes there, makes the check, and reads what it gave;
5. what it gave is written down (`Progress`), and the logic is asked again.

When everything that is needed to win is in hand (`go_mode`), the loop makes
only the checks on the way to the end: the tower Agahnim is in, Ganon's tower,
and Ganon.

The choosing is kept apart from the playing, so that it can be tried on a
seed's whole placement without the game (`simulate`): docs/collect.md.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from alttp_bot import memory_map as mm
from alttp_bot.goals import BOMBS_PRICE, FAIRY, PRIZE_LEFT, Goal, Handling, Look, go_to
from alttp_bot.itemids import item_name
from alttp_bot.itemlogic import Inventory, Logic
from alttp_bot.locations import Flag, Location
from alttp_bot.opening import Check, Finds, noted
from alttp_bot.runlog import Trace
from alttp_bot.screens import Boot
from alttp_bot.survival import low
from alttp_bot.world import Blocked, Edge, Plan, WorldGraph

START = ("UncleSword", "BossHeartContainer", "BossHeartContainer", "BossHeartContainer")
"""What Link has before any check, on the seeds the logic is for: a sword (the
randomizer's "assured" weapons) and three hearts."""

CHECK_FRAMES = 600
"""About how long a check takes once there, so that a near check is not worth
many times a far one."""

DUNGEON = {
    "Hyrule Castle": "H2",
    "Castle Tower": "A1",
    "Eastern Palace": "P1",
    "Desert Palace": "P2",
    "Tower of Hera": "P3",
    "Dark Palace": "D1",
    "Swamp Palace": "D2",
    "Skull Woods": "D3",
    "Thieves Town": "D4",
    "Ice Palace": "D5",
    "Misery Mire": "D6",
    "Turtle Rock": "D7",
    "Ganons Tower": "A2",
}
"""The randomizer's code for each dungeon, by the area its places are in."""

FINISH = {"Hyrule Castle Tower": ("A1", 2, False), "Ganons Tower": ("A2", 4, True)}
"""The dungeons on the way to the end, with their code, how many small keys
they hold, and whether a big key."""

DUNGEONS = {
    "Eastern Palace": mm.DUNGEON_EASTERN_PALACE,
    "Desert Palace": 0x06,
    "Castle Tower": 0x08,
    "Swamp Palace": 0x0A,
    "Dark Palace": 0x0C,
    "Misery Mire": 0x0E,
    "Skull Woods": 0x10,
    "Ice Palace": 0x12,
    "Tower of Hera": 0x14,
    "Thieves Town": 0x16,
    "Turtle Rock": 0x18,
    "Ganons Tower": 0x1A,
}
"""The dungeons the loop takes as one target each, by the area their places are
in, with the game's number for each (`memory_map.DUNGEON`), which says Link is
inside. Hyrule Castle is not one: the escape has its own targets. Only the
Eastern Palace's number has been read from the game so far."""

LAST_FIGHT = {"Castle Tower": "Agahnim"}
"""What finishes a dungeon whose last fight the logic does not call its boss."""

DUNGEON_KEYS = 8
"""More small keys than any dungeon holds: counted as had when asking whether a
dungeon could be finished with the keys inside it (`Collecting.finishable`)."""

ON_THE_WAY = 2500
"""The most frames a check may add to the walk to the target chosen and still be
made on the way there: about 40 seconds. Sahasrahla's hut adds 1300 to the walk to
the Eastern Palace, and Aginah's cave 2450 to the walk to the desert. King Zora
adds 4000 to any walk past the witch's hut, and is a trip of his own."""

PRIZE_WORTH = 3.0
"""What a dungeon's prize is worth beyond its places, once its boss is open:
pendants and crystals are always progress (docs/planner.md, decision 2)."""


# --- what Link has ---


def item_found(ids: Sequence[int], location: Location | None) -> str:
    """The logic's name for what a check gave, from the ids the game handed over.

    A dungeon's own small key, big key, map or compass can be handed over as the
    plain one (`Key`); it is named for the dungeon the place is in.
    """
    if not ids:
        return "Nothing"
    name = item_name(ids[0])
    if name in ("Key", "BigKey", "Map", "Compass") and location is not None:
        code = DUNGEON.get(location.area)
        if code is not None:
            return name + code
    return name


def inventory(
    had: Iterable[str], placement: Mapping[str, str], start: Iterable[str] = START
) -> Inventory:
    """What Link has: what he started with, and what each place he has had holds."""
    have = Inventory(start)
    for place in had:
        if place in placement:
            have.add(placement[place])
    return have


# --- choosing ---


@dataclass(frozen=True)
class Target:
    """Something the loop can do: most are a place an item can be, some are not
    (a fight for a key, a talk), and one is an event (Zelda taken to the sanctuary)."""

    name: str
    check: Check
    place: str | None = None
    """The logic's place it is, if any. It is open only when the logic says the
    place can be had."""
    needs: tuple[str, ...] = ()
    """What else it takes, as `world.having` names things."""
    unless: tuple[str, ...] = ()
    """It is done, or no longer wanted, once Link has any of these."""
    worth: float = 1.0
    last: bool = False
    """It is chosen only when nothing else can be: it ends a part of the game, and
    the way back may be shut after it (the sanctuary, at the end of the escape)."""
    sees: str | None = None
    """The logic's place it shows what is in, without having it. It is done once
    that is known."""
    price: int = 0
    """The rupees it costs: it is open only when Link holds that many."""
    dungeon: str | None = None
    """The dungeon it is inside (`DUNGEONS`). The loop does not choose it on its
    own: it chooses the dungeon, and inside, the dungeon's targets one by one."""
    taken: Flag | None = None
    """For a target that is not a place, what in the save data marks it done, so
    that a run resumed after a crash or a death does not make it again: a key
    under a pot, or one an enemy carried."""


@dataclass(frozen=True)
class Option:
    """A target that is open now, and the walk to it."""

    target: Target
    frames: int
    """About how long the walk there takes."""
    strands: int = 0
    """How many of the other open targets could not be walked to from there."""
    worth: float | None = None
    """What it is worth, if not the target's own: for a dungeon, all it holds."""
    dungeon: str | None = None
    """The dungeon chosen as one target, whose target this is the first of."""

    @property
    def rate(self) -> float:
        return _worth(self) / (self.frames + CHECK_FRAMES)


def choose(options: Sequence[Option]) -> Option | None:
    """The next thing to do: one not marked `last` if there is one; of those, one that
    strands nothing if there is one; and of those, the most worth for the time.
    Within a region, where `together` makes them all worth the same, the target
    worth most on its own goes first: Zelda is freed before her cell's chest is
    opened, as the escape was played before issue 88. Other ties go to the first."""
    if not options:
        return None
    return min(
        options,
        key=lambda option: (
            option.target.last,
            option.strands,
            -option.rate,
            -option.target.worth,
        ),
    )


def together(found: Sequence[Option]) -> list[Option]:
    """Each option worth everything open in its region, not itself alone (issue 88).

    The walk into a region is paid once for all that is there: the seven block
    pushes in Blind's hideout clear the way to four chests. Weighed alone, each
    chest carried the whole walk, and a single check outside looked better, so
    Link left the room and came back for the four later."""
    worth: dict[str, float] = {}
    for option in found:
        region = option.target.check.region
        worth[region] = worth.get(region, 0.0) + _worth(option)
    return [replace(option, worth=worth[option.target.check.region]) for option in found]


def _worth(option: Option) -> float:
    return option.target.worth if option.worth is None else option.worth


def options(
    graph: WorldGraph,
    here: str,
    open_: Sequence[Target],
    have: frozenset[str],
    keys: int | None = None,
    toward: Callable[[str], tuple[frozenset[str], int]] | None = None,
) -> list[Option]:
    """The open targets that can be walked to from `here`, each with its walk and
    how many of the others it would leave out of reach. With `keys`, the small
    keys Link holds are counted, and a walk that spends the last one strands
    what lies behind another locked door. `toward`, given, says what a route to
    a region counts on instead (`Look.toward`): from outside a dungeon, its keys."""
    routes: dict[str, Plan] = {}
    for target in open_:
        if target.check.region not in routes:
            held, counted = (have, keys) if toward is None else toward(target.check.region)
            route = graph.route(here, target.check.region, held, keys=counted)
            if isinstance(route, Plan):
                routes[target.check.region] = route
    found = []
    for target in open_:
        plan = routes.get(target.check.region)
        if plan is None:
            continue
        there = target.check.region
        strands = len(
            [
                other
                for other in open_
                if other is not target
                and other.check.region in routes
                and isinstance(
                    graph.route(there, other.check.region, plan.have, keys=plan.keys), Blocked
                )
            ]
        )
        found.append(Option(target, plan.frames, strands))
    return found


def on_the_way(
    graph: WorldGraph,
    best: Option,
    found: Iterable[Option],
    have: frozenset[str],
    keys: int | None = None,
    toward: Callable[[str], tuple[frozenset[str], int]] | None = None,
) -> Option | None:
    """The option to take before `best`, since the walk to `best` passes near it: the
    one that adds the fewest frames, of those that add no more than `ON_THE_WAY` and
    leave Link nearer to `best` than he is. None if there is none. A check that takes
    him further from it, as out of a room he has just got into, is not on the way.

    Every check belongs to an area, and is made when Link is there for something
    else: Sahasrahla's hut on the way to the Eastern Palace, Aginah's cave on the
    way to the desert. Without this the hut would be a trip of its own, later."""
    goal = best.target.check.region
    held, counted = (have, keys) if toward is None else toward(goal)
    added: list[tuple[int, float, Option]] = []
    for option in found:
        region = option.target.check.region
        if region == goal or option.target.last or option.strands:
            continue
        onward = graph.route(region, goal, held, keys=counted)
        if isinstance(onward, Plan) and onward.frames < best.frames:
            detour = option.frames + onward.frames - best.frames
            if detour <= ON_THE_WAY:
                added.append((detour, -option.target.worth, option))
    return min(added, key=lambda each: each[:2])[2] if added else None


def walls(
    graph: WorldGraph, here: str, target: Target, have: frozenset[str], keys: int | None = None
) -> frozenset[Edge] | None:
    """The cracked walls still shut on the way to a target that only bombs open,
    or None if it cannot be walked to even with bombs. Empty when it needs none:
    the way is open without them, or its walls are open already (the game keeps
    them open, `WorldGraph.opened`)."""
    if isinstance(graph.route(here, target.check.region, have - {"bombs"}, keys=keys), Plan):
        return frozenset()
    plan = graph.route(here, target.check.region, have | {"bombs"}, keys=keys)
    if not isinstance(plan, Plan):
        return None
    without = have - {"bombs"}
    return frozenset(
        edge
        for edge in plan.edges
        if any(need == "bombs" or "bombs" in need for need in edge.missing(without))
    )


@dataclass(frozen=True)
class Shortage:
    """What the open targets that want bombs come to: the walls still shut on the
    ways to them, and what they are worth together."""

    walls: frozenset[Edge] = frozenset()
    worth: float = 0.0
    wanting: tuple[Target, ...] = ()

    def short(self, bombs: int) -> bool:
        """Whether Link holds too few bombs for those walls: one each."""
        return bombs < len(self.walls)


def shortage(
    graph: WorldGraph,
    here: str,
    open_: Iterable[Target],
    have: frozenset[str],
    keys: int | None = None,
) -> Shortage:
    """The cracked walls between Link and the targets given, and their worth."""
    shut: set[Edge] = set()
    worth, wanting = 0.0, []
    for target in open_:
        found = walls(graph, here, target, have, keys)
        if found:
            shut |= found
            worth += target.worth
            wanting.append(target)
    return Shortage(frozenset(shut), worth, tuple(wanting))


def fights_first(open_: Sequence[Target]) -> list[Target]:
    """Leave out the other targets of a region where a fight is still open: what is
    to be fought may stand in the way of a chest, and harm Link while he tries."""
    fighting = {target.check.region for target in open_ if target.check.fight}
    return [target for target in open_ if target.check.fight or target.check.region not in fighting]


# --- go-mode ---


def go_mode(logic: Logic, have: Inventory, known: Mapping[str, str]) -> bool:
    """Whether Link has everything needed to win, but what is in the dungeons on
    the way there (`FINISH`): their keys are counted as had, since they are in
    those dungeons on these settings, and the events are played out in turn.

    Their keys can be anywhere in them, so every place in them must be one Link
    could have with the keys: otherwise a key may lie where only an item he has
    not found yet reaches. On one seed made by `seeds` a key of Ganon's tower
    was at Bob's Torch, which takes the boots, and a go-mode that did not ask
    went to the tower without them and was stuck there."""
    events = finishing(logic, have, known)
    if "Ganon" not in events:
        return False
    keyed = _with_finish_keys(have)
    for event in events:
        keyed.add(logic.events[event])
    return all(
        logic.can_have(place, keyed, known)
        for region in FINISH
        for place in logic.regions[region].places
        if place not in logic.events
    )


def _with_finish_keys(have: Inventory) -> Inventory:
    have = have.copy()
    for code, keys, big in FINISH.values():
        for _ in range(keys - have.counts[f"Key{code}"]):
            have.add(f"Key{code}")
        if big and not have.has(f"BigKey{code}"):
            have.add(f"BigKey{code}")
    return have


def finishing(logic: Logic, have: Inventory, known: Mapping[str, str]) -> tuple[str, ...]:
    """The events that can be had from here, in order, with the finishing dungeons'
    keys counted as had: Zelda, Agahnim, Agahnim 2, Ganon, as far as they go."""
    have = _with_finish_keys(have)
    done: list[str] = [event for event, item in logic.events.items() if have.has(item)]
    while True:
        new = [
            event
            for event in logic.events
            if event not in done and logic.can_have(event, have, known)
        ]
        if not new:
            return tuple(done)
        for event in new:
            done.append(event)
            have.add(logic.events[event])


def finish_regions(logic: Logic, have: Inventory) -> frozenset[str]:
    """The regions the loop keeps to in go-mode: those of the events not yet had."""
    return frozenset(
        logic.region_of[event] for event, item in logic.events.items() if not have.has(item)
    )


# --- remembering ---


@dataclass
class Progress:
    """What the loop knows, kept in a file so that a run can go on after a crash.

    `seen` is where things are: once a check has shown what a place holds, that
    stays true, whatever happens to the game after. What Link has is not kept
    here: it is read from the game's save data, so that a check made after the
    game was last saved, and lost with it, is made again.
    """

    seed: str
    slot: int | None = None
    """The game's file the run plays in, 0 to 2, once one has been made."""
    seen: dict[str, str] = field(default_factory=dict)
    """Each place a check has been made at, and what it held; and each place whose
    item has been seen without being had, and what it is."""
    given_up: dict[str, int] = field(default_factory=dict)
    """Targets that failed too often, each with how many places had been seen
    then. One is tried again once more have been: what was in the way, or
    lacking, may not be now."""

    def give_up(self, target: str) -> None:
        self.given_up[target] = len(self.seen)

    def gave_up(self, target: str) -> bool:
        return self.given_up.get(target, -1) == len(self.seen)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "seed": self.seed,
            "slot": self.slot,
            "seen": self.seen,
            "given_up": self.given_up,
        }
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=1), "utf-8")
        temporary.replace(path)  # a crash mid-write leaves the old file whole

    @staticmethod
    def load(path: Path, seed: str) -> Progress:
        """The progress kept for a seed, or none yet if the file is missing or for
        another seed."""
        if not path.is_file():
            return Progress(seed)
        data = json.loads(path.read_text("utf-8"))
        if data.get("seed") != seed:
            return Progress(seed)
        slot = data.get("slot")
        seen, given_up = dict(data.get("seen", {})), dict(data.get("given_up", {}))
        return Progress(seed, slot if isinstance(slot, int) else None, seen, given_up)


# --- without the game ---


@dataclass(frozen=True)
class Simulated:
    order: tuple[str, ...]
    """The places, in the order the loop had them."""
    go_mode_at: int | None
    """How many places were had when go-mode was first reached."""
    won: bool


def simulate(
    logic: Logic,
    placement: Mapping[str, str],
    *,
    start: Iterable[str] = START,
    frames: Callable[[str, str], int] | None = None,
) -> Simulated:
    """Play the loop on a whole placement with the logic alone, every place being
    walkable: what it would choose, in turn, until Ganon is beaten or nothing is
    left. `frames(here, there)` is the walk between two regions of the logic;
    by default 0 within a region and 3000 between."""
    frames = frames or (lambda here, there: 0 if here == there else 3000)
    start = tuple(start)
    had: list[str] = []
    here = "Escape"
    go_at: int | None = None
    while True:
        have = inventory(had, placement, start)
        known = {place: placement[place] for place in had}
        if go_at is None and go_mode(logic, have, known):
            go_at = len(had)
        keep = finish_regions(logic, have) if go_at is not None else None
        reach = logic.reachable(have, placement)
        open_ = [
            Option(
                Target(place, Check(logic.region_of[place]), place),
                frames(here, logic.region_of[place]),
            )
            for place in logic.places
            if place in reach
            and place not in had
            and place in placement
            and (keep is None or logic.region_of[place] in keep)
        ]
        best = choose(open_)
        if best is None:
            return Simulated(tuple(had), go_at, "Ganon" in had)
        had.append(best.target.name)
        here = best.target.check.region
        if best.target.name == "Ganon":
            return Simulated(tuple(had), go_at, True)


# --- with the game ---

_BOSS_TRIES = 6
"""Times a boss is gone after before it is given up: one may be lost to a fall off
the edge of its floor, which costs a walk back up and little else."""
_RESCUED = ("zelda_rescued",)

ESCAPE_TARGETS = (
    Target("castle guards 1", Check("castle_cells_1", fight=True), unless=_RESCUED, worth=0.5),
    Target("castle guards 4", Check("castle_cells_4", fight=True), unless=_RESCUED, worth=0.5),
    Target("castle guards 6", Check("castle_cells_6", fight=True), unless=_RESCUED, worth=0.5),
    Target("free Zelda", Check("zelda_cell"), unless=("zelda_following", *_RESCUED), worth=2.0),
    Target("sewer rats", Check("sewer_water_2", fight=True), unless=_RESCUED, worth=0.5),
    Target(
        "Zelda",
        Check("sanctuary", go=True),
        place="Zelda",
        needs=("zelda_following",),
        unless=_RESCUED,
        last=True,  # the graph counts on keys for the way back that will have been spent
    ),
)
"""What the escape takes besides the places an item can be: the guards and rats
who carry keys, talking to Zelda, and taking her to the sanctuary."""

SIGHTS = (
    Target(
        "a look at the lumberjacks' tree",
        Check("lumberjack_cave_foot", see=True),
        needs=_RESCUED,
        unless=("agahnim_defeated",),
        worth=2.0,
        sees="Lumberjack Tree",
    ),
    Target(
        "a look at the library's shelf",
        Check("library", see=True),
        needs=_RESCUED,
        worth=2.0,
        sees="Library",
    ),
    Target(
        "a look at the race game's prize",
        Check("race_field", see=True),
        needs=_RESCUED,
        worth=2.0,
        sees="Maze Race",
    ),
)
"""Items to be seen before they are had (issues 49 and 59). The tree's is had
only once Agahnim is beaten, so it is worth knowing early whether a seed has put
something needed there: from the door north of the lumberjacks' house it can be
seen on its ledge. The library's is on top of a shelf and is had only with the
boots, but it is in sight from the door, so whether the boots are needed for it
is known. The race game's is at the course's finish, in sight from the field
below, and is had only if it is worth the way in (`ONLY_UNIQUE`). Each is worth
more than a place, so that it is seen on the way past. The unrandomized game is
passed over: there nothing beside the sprite says what it is."""

SWITCHES = (
    Target(
        "the dam's floodgate",
        Check("dam_switches", pull=True),
        needs=_RESCUED,
        unless=("floodgate_open",),
        worth=0.5,
    ),
    Target(
        "the bird in the weathervane",
        Check("kakariko", wake=True),
        needs=(*_RESCUED, "flute_asleep"),
        unless=("flute_bird",),
    ),
)
"""What changes the world and gives nothing itself (issues 45 and 72). The flute, played
to Kakariko's weathervane, frees the bird, and from then on Link can fly to its eight
stops, the desert ledge with the way to the Swamp of Evil among them. The lever in the
dam opens the floodgate: the water outside drains, and what lay sunk in it can be had.
It is worth a fight's 0.5, since it opens one place."""

POT_KEYS = (
    Target(
        "the Eastern Palace's dark room key",
        Check("palace_dark_pots", pot=(5568, 5728)),
        worth=0.5,
        dungeon="Eastern Palace",
        taken=Flag("room", 0xBA, mm.ROOM_FLAG_KEY),
    ),
    Target(
        "the Eastern Palace's north room key",
        Check("palace_north", fight=True),
        worth=0.5,
        dungeon="Eastern Palace",
        taken=Flag("room", 0x99, mm.ROOM_FLAG_KEY),
    ),
    Target(
        "the Desert Palace's back entrance key",
        Check("desert_back_tiles", pot=(1584, 3264)),
        worth=0.5,
        dungeon="Desert Palace",
        taken=Flag("room", 0x63, mm.ROOM_FLAG_KEY),
    ),
    Target(
        "the Desert Palace's back room of pots key",
        Check("desert_back_pots", pot=(1936, 2736)),
        worth=0.5,
        dungeon="Desert Palace",
        taken=Flag("room", 0x53, mm.ROOM_FLAG_KEY),
    ),
    Target(
        "the Desert Palace's second tile room key",
        Check("desert_far_tiles", pot=(1984, 2368)),
        worth=0.5,
        dungeon="Desert Palace",
        taken=Flag("room", 0x43, mm.ROOM_FLAG_KEY),
    ),
)
"""Small keys under pots or carried by enemies (issue 29), which a randomizer
leaves where they are. The graph counts each as had on arriving in its region
(`vanilla`); this lifts the pot or fights for it. Each is worth a fight's 0.5,
since it gives only a key. In the Eastern Palace's dark room the key is under the
pot nearest the room's east wall, in its upper row, and the walk there needs the
lamp; in its north room, behind the big key door, an enemy carries the key to the
stairs up. The Desert Palace's three are each for the next locked door on the way to
its boss. The game marks each room's key as taken for good (`taken`), so a
run resumed in a file saved after it does not go back for it."""

MINOR = frozenset(
    {
        "Nothing",
        *("OneRupee", "FiveRupees", "TwentyRupees", "TwentyRupees2", "FiftyRupees"),
        *("OneHundredRupees", "ThreeHundredRupees", "Rupoor"),
        *("Arrow", "TenArrows", "Bomb", "ThreeBombs", "TenBombs"),
        *("ArrowUpgrade5", "ArrowUpgrade10", "ArrowUpgrade70"),
        *("BombUpgrade5", "BombUpgrade10", "BombUpgrade50"),
        *("Heart", "PieceOfHeart", "HeartContainer", "HeartContainerNoAnimation"),
        *("BossHeartContainer", "SmallMagic", "GreenClock", "BlueClock", "RedClock"),
    }
)
"""Items a seed has many of, none of them needed to win."""

ONLY_UNIQUE = frozenset({"Maze Race"})
"""Places had only once they have been seen to hold an item not `MINOR`. The race
game's prize takes a bomb through the quarreling brothers' wall and a way cut
through bushes, which a heart piece or rupees are not worth."""


KAKARIKO = frozenset(
    {
        *("kakariko", "tavern_back", "kakariko_shop"),
        *("blinds_entry", "blinds_hideout", "blinds_chests", "blinds_top"),
        *("well", "well_top", "chicken_house", "chicken_house_back"),
    }
)
"""The village's regions. The checks in them are what bombs are bought for (#62):
three are behind cracked walls, in Blind's hideout, the well and the chicken house."""

RACE_AREA = KAKARIKO | {
    *("kakariko_south", "library", "race_field"),
    *("brothers_east", "brothers_west", "race_front", "race_ledge"),
}
"""Where Link is near enough to the race game's prize to go for it on the way
past, once it is known to be worth it and he has a bomb for the brothers' wall."""

BOMBS = Target(
    "bombs from Kakariko's shop",
    Check("kakariko_shop", buy=True),
    needs=_RESCUED,
    price=BOMBS_PRICE,
)
"""Ten bombs bought at the shop's counter (#62). The loop wants it only while
the open checks in Kakariko are behind more cracked walls than Link has bombs;
it is worth what they are worth then (`Collecting.next`)."""

WAIT = {"Sanctuary": ("zelda_rescued",), "Sunken Treasure": ("floodgate_open",)}
"""Places held back until Link has these. The sanctuary's chest waits for Zelda's
rescue: going there before it would leave the castle behind, as `last` says. The
item sunk by the dam waits for the floodgate to be opened (`SWITCHES`)."""

UNFLAGGED = {"Mushroom": "powder"}
"""Places the unrandomized game keeps no flag for, each with the inventory slot
that shows Link has had what is there. Only a randomizer seed flags them."""


def place_targets(locations: Iterable[Location]) -> tuple[Target, ...]:
    """A target for every place the bot can make a check at yet."""
    return tuple(
        Target(
            location.name,
            check,
            location.name,
            needs=WAIT.get(location.name, ()),
            price=location.price,
            dungeon=location.area if location.area in DUNGEONS else None,
        )
        for location in locations
        if (check := location.check()) is not None
    )


def all_targets(locations: Iterable[Location]) -> tuple[Target, ...]:
    """Every target the loop has: the places, what the escape takes besides, and
    the items to be seen, the levers and the keys under pots."""
    return (*place_targets(locations), *ESCAPE_TARGETS, *SIGHTS, *SWITCHES, *POT_KEYS)


@dataclass
class Collecting:
    """What one collect loop is going on with."""

    logic: Logic
    graph: WorldGraph
    targets: Sequence[Target]
    locations: Mapping[str, Location]
    progress: Progress
    store: Path | None = None
    finds: Finds = field(default_factory=Finds)
    trace: Trace | None = None
    start: tuple[str, ...] = START
    boot: Boot | None = None
    """The file being played, so that the progress can say which it is."""
    made: set[str] = field(default_factory=set)
    """Targets made on this run that are not places (fights, talks)."""
    _noted: int = 0

    def note_finds(self) -> None:
        """Write what the checks made since last time gave into the progress."""
        named = {target.check.goal(self.graph).name: target for target in self.targets}
        for find in self.finds.made[self._noted :]:
            target = named.get(find.check)
            if target is None:
                continue
            if target.sees is not None:
                if find.items:
                    location = self.locations.get(target.sees)
                    self.progress.seen.setdefault(target.sees, item_found(find.items, location))
                self.made.add(target.name)
            elif target.place is not None and target.place in self.locations:
                location = self.locations[target.place]
                self.progress.seen[target.place] = item_found(find.items, location)
            else:
                self.made.add(target.name)
        self._noted = len(self.finds.made)
        self._save()

    def _save(self) -> None:
        if self.boot is not None and self.boot.made:
            self.progress.slot = self.boot.slot
        if self.store is not None:
            self.progress.save(self.store)

    def had(self, look: Look) -> set[str]:
        """The places Link has had, as the game's save data says, and the events.

        On the unrandomized game the places in `UNFLAGGED` are read from what
        Link holds instead.
        """
        places = {
            name for name, location in self.locations.items() if location.collected(look.emulator)
        }
        if look.kit.vanilla:
            owned = look.state.inventory.owned
            places |= {name for name, slot in UNFLAGGED.items() if owned.get(slot, 0)}
        if look.state.progress >= mm.PROGRESS_ZELDA_RESCUED:
            places.add("Zelda")
        if look.state.progress >= mm.PROGRESS_AGAHNIM_DEFEATED:
            places.add("Agahnim")
        return places

    def done(self, target: Target, had: set[str], look: Look) -> bool:
        """Whether a target is done, or not wanted any more."""
        if self.progress.gave_up(target.name):
            return True
        if any(name in look.held for name in target.unless):
            return True
        if target.sees is not None:
            seen = target.sees in self.progress.seen or target.sees in had
            return seen or target.name in self.made
        if target.place is not None:
            return target.place in had
        if target.taken is not None and target.taken.had(look.emulator):
            return True
        return target.name in self.made

    def worth_having(self, place: str) -> bool:
        """Whether a place has been seen to hold an item not `MINOR`."""
        item = self.progress.seen.get(place)
        return item is not None and item not in MINOR

    def open_targets(self, look: Look) -> tuple[list[Target], Inventory]:
        had = self.had(look)
        # Where things are stays known after a crash, even where the game lost them.
        known = dict(self.progress.seen) | dict(self.logic.events)
        have = inventory(had, known, self.start)
        reach = self.logic.reachable(have, known)
        keep = finish_regions(self.logic, have) if go_mode(self.logic, have, known) else None
        holding = look.held
        found = [
            target
            for target in self.targets
            if not self.done(target, had, look)
            and not (target.sees is not None and look.kit.vanilla)
            and (target.place is None or target.place in reach)
            and all(need in holding for need in target.needs)
            and look.state.inventory.rupees >= target.price
            and (target.place not in ONLY_UNIQUE or self.worth_having(target.place))
            and (keep is None or target.place is None or self.logic.region_of[target.place] in keep)
        ]
        return fights_first(found), have

    def needed_now(self, place: str, have: Inventory) -> bool:
        """Whether what has been seen at a place opens places the logic does not
        open without it."""
        item = self.progress.seen.get(place)
        if item is None:
            return False
        known = dict(self.progress.seen) | dict(self.logic.events)
        more = have.copy()
        more.add(item)
        return len(self.logic.reachable(more, known)) > len(self.logic.reachable(have, known))

    def next(self, look: Look) -> Option | None:
        """The next thing to do.

        A dungeon is one target (`dungeons`). While anything else can be done,
        only one that can be finished is gone into (`finishable`), so that a
        dungeon is not gone into twice. Once Link is inside one, its own
        targets come first, one by one, until none can be walked to, or he is low
        on health with nothing to heal him (`spent`): then it hands back, and the
        choice is made among everything again.

        Bombs are bought only for Kakariko's checks behind cracked walls, and only
        while Link has fewer than the walls still shut. The race game's prize,
        known to be worth it, is gone for when Link is near it, or when nothing
        else can be done and it opens more of the game; then bombs may be bought
        for it too.
        """
        here = look.region
        if here is None:
            return None
        self.note_finds()
        open_, have = self.open_targets(look)
        holding, keys = look.held, look.keys
        spent = self.spent(look)
        inside = self.inside(look)
        if inside is not None and not spent:
            within = [target for target in open_ if target.dungeon == inside]
            best = choose(together(options(self.graph, here, within, holding, keys, look.toward)))
            if best is not None:
                return replace(best, dungeon=inside)
        race = [target for target in open_ if target.place in ONLY_UNIQUE]
        rest = [target for target in open_ if target.place not in ONLY_UNIQUE]
        village = [target for target in rest if target.check.region in KAKARIKO]
        nearby = race if here in RACE_AREA else []
        found = options(
            self.graph,
            here,
            [*rest, *nearby, *self._bombs(look, village)],
            holding,
            keys,
            look.toward,
        )
        outside = together([option for option in found if option.target.dungeon is None])
        dungeons = self.dungeons(found, open_)
        # A dungeon is gone into while there is anything else to do only if it can
        # be finished; low with nothing to heal him, Link keeps out of them all.
        ready = [] if spent else [option for option in dungeons if self.finishable(option, have)]
        best = choose([*outside, *ready]) or choose(dungeons)
        if best is not None:
            if best.target.last or "zelda_rescued" not in holding:
                # In the escape each key opens one door, and the order matters: on the
                # way to the boomerang chest Link went on to the cells instead, spent
                # the key there, and had none for the sewers.
                return best
            near = on_the_way(self.graph, best, outside, holding, keys, look.toward)
            return near or best
        needed = [target for target in race if self.needed_now(target.place or "", have)]
        return choose(
            options(
                self.graph, here, [*needed, *self._bombs(look, needed)], holding, keys, look.toward
            )
        )

    def finishable(self, option: Option, have: Inventory) -> bool:
        """Whether a dungeon can be finished in one visit: the logic opens its boss
        (issue 88). One that cannot waits while anything else can be done, so that
        it is gone into once and not twice: the Eastern Palace waits for the bow
        and the lamp. Its own keys are counted as had, since on these settings
        they are in it. Agahnim's tower is finished with Agahnim, who wants the
        lamp. A dungeon with no boss in the logic counts as one that can."""
        boss = LAST_FIGHT.get(option.dungeon or "", f"{option.dungeon} - Boss")
        code = DUNGEON.get(option.dungeon or "")
        if boss not in self.logic.region_of or code is None:
            return True
        keyed = have.copy()
        for _ in range(DUNGEON_KEYS - keyed.counts[f"Key{code}"]):
            keyed.add(f"Key{code}")
        if not keyed.has(f"BigKey{code}"):
            keyed.add(f"BigKey{code}")
        known = dict(self.progress.seen) | dict(self.logic.events)
        return self.logic.can_have(boss, keyed, known)

    @staticmethod
    def inside(look: Look) -> str | None:
        """The dungeon Link is in, of `DUNGEONS`, if any."""
        location = look.state.location
        if not location.indoors or location.dungeon is None:
            return None
        return next((name for name, number in DUNGEONS.items() if number == location.dungeon), None)

    @staticmethod
    def spent(look: Look) -> bool:
        """Whether Link is low on health with nothing to heal him: no fairy in a
        bottle. (The bot does not drink potions yet.)"""
        return low(look.state.link) and FAIRY not in look.state.inventory.bottles

    @staticmethod
    def dungeons(found: Sequence[Option], open_: Sequence[Target]) -> list[Option]:
        """Each dungeon as one option: open when the logic opens any place in it
        and one of its targets can be walked to. It is worth its open places, and
        its prize once its boss is one of them (`PRIZE_WORTH`); its walk is to its
        target that would be chosen first, which is what is made first."""
        chosen = []
        for dungeon in dict.fromkeys(target.dungeon for target in open_ if target.dungeon):
            inner = [target for target in open_ if target.dungeon == dungeon]
            places = [target for target in inner if target.place is not None]
            if not places:
                continue  # a key alone is no reason to go in
            first = choose([option for option in found if option.target.dungeon == dungeon])
            if first is None:
                continue
            worth = sum(target.worth for target in places)
            if any(target.place == f"{dungeon} - Boss" for target in places):
                worth += PRIZE_WORTH
            chosen.append(replace(first, worth=worth, dungeon=dungeon))
        return chosen

    def _bombs(self, look: Look, wanting: Sequence[Target]) -> list[Target]:
        """The shop's bombs, as a target, if the targets given want more bombs
        than Link holds and he holds their price: worth what they are worth."""
        if look.region is None or not wanting or self.progress.gave_up(BOMBS.name):
            return []
        if not all(need in look.held for need in BOMBS.needs):
            return []
        if look.state.inventory.rupees < BOMBS.price:
            return []  # no farming: rupees come from what is had on the way
        lack = shortage(self.graph, look.region, wanting, look.held, look.keys)
        if not lack.short(look.state.inventory.level("bombs")):
            return []
        return [replace(BOMBS, worth=lack.worth)]


def collect(
    work: Collecting, *, name: str = "collect what can be reached", budget: int = 200_000
) -> Goal:
    """Make checks, one at a time, the next chosen afresh each time from what Link
    has then, until none is left that can be had and walked to.

    A check that fails twice is given up on, and kept as given up: a boss's after
    `_BOSS_TRIES`. Where the failure put Link out of the room, as off the edge of
    Moldorm's floor, he goes back to it first.
    """

    def tries(target: Target) -> int:
        return _BOSS_TRIES if target.check.boss else 2

    def give_up(target: Target, there: bool = False) -> Callable[[Look, str, int], Handling]:
        def handle(look: Look, problem: str, failures: int) -> Handling:
            prize = target.check.boss and PRIZE_LEFT in problem
            if target.place is not None and target.place in work.had(look) and not prize:
                # The game says it was had, whatever the check made of it.
                if work.trace is not None:
                    work.trace.event("had all the same", target=target.name, problem=problem)
                return Handling.SKIP
            if there and look.place != work.graph.region(target.check.region).place:
                return Handling.FAIL  # and so the way there is taken again
            if failures < tries(target):
                return Handling.RETRY
            work.progress.give_up(target.name)
            work.note_finds()
            if work.trace is not None:
                work.trace.event("given up", target=target.name, problem=problem)
            return Handling.SKIP

        return handle

    def parts(look: Look) -> Sequence[Goal]:
        best = work.next(look)
        assert best is not None
        target = best.target
        if work.trace is not None:
            work.trace.event(
                "next",
                target=target.name,
                frames=best.frames,
                strands=best.strands,
                dungeon=best.dungeon,
            )
        goal = target.check.goal(work.graph)
        made = replace(noted(goal, work.finds, work.trace), on_fail=give_up(target, True))
        travel = go_to(work.graph, target.check.region)
        # A way there that fails is given up on too: the check is not met by trying
        # it again from one level up, and the levels are many by then.
        there = Goal(
            f"get {target.name}",
            parts=(travel, made),
            budget=travel.budget + made.budget,
            tries=tries(target),
            on_fail=give_up(target),
        )
        return (there, again())

    def met(look: Look) -> bool:
        if look.region is None:
            return False
        if work.next(look) is None:
            work.note_finds()
            return True
        return False

    def again() -> Goal:
        return Goal(name, parts=parts, met=met, budget=budget, tries=3)

    return again()
