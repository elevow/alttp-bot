"""Ways for the collect loop to choose, tried against each other without the game.

`collect.simulate` plays the loop on a placement with every walk between two of
the logic's regions the same. That says whether the loop wins, not how long it
takes, and so it cannot tell one way of choosing from another. Here the walks
are rough times on the world map (`walk`), and the loop can be played with
different rules (`Rule`):

- each place a target of its own, as the loop has it now, or each dungeon one
  target (`dungeons`): the bot goes in, takes everything it can there, and
  comes out, as the dungeon solver will;
- a dungeon's prize worth more than a place (`prize`): pendants and crystals
  are always needed, which an unknown chest's item mostly is not;
- a look one step ahead (`ahead`): each choice is scored with the best choice
  after it, so a far target with others round it beats a near one alone.

`compare` plays every rule on many placements (`seeds.make_placements`) and
says which reaches go-mode, and the end, soonest. docs/planner.md has the
results and what was chosen.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache

from alttp_bot.collect import CHECK_FRAMES, START, finish_regions, go_mode, inventory
from alttp_bot.itemlogic import Logic

SPOTS: Mapping[str, tuple[int, int, str]] = {
    "Escape": (2048, 1650, "light"),
    "North East Light World": (3300, 1100, "light"),
    "North West Light World": (600, 1300, "light"),
    "South Light World": (1800, 3000, "light"),
    "Eastern Palace": (3700, 1650, "light"),
    "Desert Palace": (250, 3300, "light"),
    "Hyrule Castle Tower": (2048, 1500, "light"),
    "Fountains": (3400, 900, "light"),
    "West Death Mountain": (1700, 400, "light mountain"),
    "East Death Mountain": (3100, 300, "light mountain"),
    "Tower of Hera": (2250, 150, "light mountain"),
    "North East Dark World": (2700, 1500, "dark"),
    "North West Dark World": (700, 1300, "dark"),
    "South Dark World": (1800, 3000, "dark"),
    "Mire": (300, 3300, "dark"),
    "Palace of Darkness": (3700, 1650, "dark"),
    "Swamp Palace": (1950, 3800, "dark"),
    "Skull Woods": (250, 250, "dark"),
    "Thieves Town": (500, 1600, "dark"),
    "Ice Palace": (3100, 3600, "dark"),
    "Misery Mire": (300, 3300, "dark"),
    "East Dark World Death Mountain": (3300, 300, "dark mountain"),
    "West Dark World Death Mountain": (1700, 400, "dark mountain"),
    "Turtle Rock": (3700, 200, "dark mountain"),
    "Ganons Tower": (2250, 150, "dark mountain"),
}
"""Where each of the logic's regions is, roughly, on the 4096-pixel world map,
and which world and level it is on."""

SPEED = 1.5
"""Pixels Link walks a frame."""
CROSSING = 1800
"""Frames to change worlds, or to go up or down Death Mountain."""
NEARBY = 900
"""Frames between two places in one region that are not in one building."""
ROOM = 900
"""Frames from one chest to the next inside a dungeon, or from its door to the first."""


def dungeon_regions(logic: Logic) -> frozenset[str]:
    """The regions the dungeon solver will play: those with a boss, and Agahnim's
    tower. The escape is played by its own targets."""
    return frozenset(
        name
        for name, region in logic.regions.items()
        if region.boss is not None or name == "Hyrule Castle Tower"
    )


def _group(place: str) -> str:
    return place.split(" - ", 1)[0]


@lru_cache(maxsize=4096)
def between(here: str, there: str) -> float:
    """Frames to walk from one of the logic's regions to another."""
    if here == there:
        return 0.0
    x1, y1, level1 = SPOTS[here]
    x2, y2, level2 = SPOTS[there]
    frames = math.hypot(x2 - x1, y2 - y1) / SPEED
    world1, _, mountain1 = level1.partition(" ")
    world2, _, mountain2 = level2.partition(" ")
    frames += CROSSING * ((world1 != world2) + (mountain1 != mountain2))
    return frames


@dataclass(frozen=True)
class Rule:
    """A way of choosing."""

    name: str
    dungeons: bool = False
    """Each dungeon is one target, played through by the solver."""
    prize: float = 0.0
    """What a dungeon's prize is worth beyond a place, when it can be had."""
    ahead: bool = False
    """Score each choice with the best choice after it."""


RULES = (
    Rule("each place"),
    Rule("dungeons", dungeons=True),
    Rule("dungeons, prize 3", dungeons=True, prize=3),
    Rule("dungeons, prize 10", dungeons=True, prize=10),
    Rule("dungeons, prize 3, ahead", dungeons=True, prize=3, ahead=True),
    Rule("each place, ahead", ahead=True),
)


@dataclass(frozen=True)
class _Target:
    places: tuple[str, ...]
    region: str
    worth: float
    cost: float
    """Frames for the checks, once at the region."""
    inside: bool


@dataclass(frozen=True)
class Played:
    order: tuple[str, ...]
    frames: float
    """Frames until the end, or until nothing was left."""
    go_mode_frames: float | None
    won: bool
    go_mode_at: int | None = None
    """How many places were had when go-mode was first reached."""


class _Walks:
    def __init__(self, dungeons: frozenset[str]) -> None:
        self.dungeons = dungeons

    def to(self, here: str, here_region: str, target: _Target) -> float:
        """Frames from the place Link is at to the target's first check."""
        if target.inside:
            if here_region == target.region:
                return ROOM
            return between(here_region, target.region) + ROOM
        if here_region == target.region:
            return 0.0 if _group(here) == _group(target.places[0]) else NEARBY
        return between(here_region, target.region)


def _targets(
    logic: Logic, open_: Sequence[str], rule: Rule, dungeons: frozenset[str]
) -> list[_Target]:
    found: list[_Target] = []
    grouped: dict[str, list[str]] = {}
    for place in open_:
        region = logic.region_of[place]
        inside = region in dungeons
        if inside and rule.dungeons:
            grouped.setdefault(region, []).append(place)
            continue
        worth = 1.0 + (rule.prize if place.endswith(" - Prize") else 0.0)
        found.append(_Target((place,), region, worth, CHECK_FRAMES, inside))
    for region, places in grouped.items():
        prize = any(place.endswith(" - Prize") for place in places)
        worth = len(places) + (rule.prize if prize else 0.0)
        cost = len(places) * CHECK_FRAMES + (len(places) - 1) * ROOM
        found.append(_Target(tuple(places), region, worth, cost, True))
    return found


def play(
    logic: Logic,
    placement: Mapping[str, str],
    rule: Rule,
    *,
    start: Iterable[str] = START,
) -> Played:
    """Play the loop on a whole placement by `rule`, every place being walkable,
    and time it by `walk`."""
    start = tuple(start)
    dungeons = dungeon_regions(logic)
    walks = _Walks(dungeons)
    had: list[str] = []
    here, here_region = "Link's Uncle", "Escape"
    frames = 0.0
    go_frames: float | None = None
    go_at: int | None = None
    while True:
        have = inventory(had, placement, start)
        known = {place: placement[place] for place in had}
        if go_frames is None and go_mode(logic, have, known):
            go_frames, go_at = frames, len(had)
        keep = finish_regions(logic, have) if go_frames is not None else None
        reach = logic.reachable(have, placement)
        taken = set(had)
        open_ = [
            place
            for place in logic.places
            if place in reach
            and place not in taken
            and place in placement
            and (keep is None or logic.region_of[place] in keep)
        ]
        targets = _targets(logic, open_, rule, dungeons)
        if not targets:
            return Played(tuple(had), frames, go_frames, "Ganon" in had, go_at)
        best = _choose(targets, here, here_region, walks, rule)
        frames += walks.to(here, here_region, best) + best.cost
        had.extend(best.places)
        if rule.dungeons and best.inside:
            frames += _clear(logic, placement, start, had, best.region, keep)
        here, here_region = had[-1], best.region
        if "Ganon" in had:
            return Played(tuple(had), frames, go_frames, True, go_at)


def _clear(
    logic: Logic,
    placement: Mapping[str, str],
    start: tuple[str, ...],
    had: list[str],
    region: str,
    keep: frozenset[str] | None,
) -> float:
    """Take what else in the dungeon its own finds open (keys, the big key), as
    the solver would before it leaves. Returns the frames it took."""
    frames = 0.0
    while True:
        have = inventory(had, placement, start)
        reach = logic.reachable(have, placement)
        more = [
            place
            for place in logic.regions[region].places
            if place in reach and place not in had and place in placement
        ]
        if not more or (keep is not None and region not in keep):
            return frames
        had.extend(more)
        frames += len(more) * (CHECK_FRAMES + ROOM)


def _choose(
    targets: Sequence[_Target], here: str, here_region: str, walks: _Walks, rule: Rule
) -> _Target:
    def frames(target: _Target, at: str, region: str) -> float:
        return walks.to(at, region, target) + target.cost

    scored: list[tuple[float, int, _Target]] = []
    for number, target in enumerate(targets):
        first = frames(target, here, here_region)
        worth, total = target.worth, first
        if rule.ahead and len(targets) > 1:
            end, end_region = target.places[-1], target.region
            best_rate, best = -1.0, (0.0, 0.0)
            for other in targets:
                if other is target:
                    continue
                then = frames(other, end, end_region)
                rate = other.worth / then if then else math.inf
                if rate > best_rate:
                    best_rate, best = rate, (other.worth, then)
            worth, total = worth + best[0], total + best[1]
        scored.append((worth / total if total else math.inf, -number, target))
    return max(scored, key=lambda entry: entry[:2])[2]


# --- comparing ---


@dataclass(frozen=True)
class Summary:
    rule: str
    won: int
    seeds: int
    go_mode_minutes: float
    """The median frames to go-mode, in minutes of play at 60 frames a second."""
    end_minutes: float
    worst_go_mode_minutes: float
    go_mode_places: float
    """The median number of places had when go-mode was reached."""


def compare(
    logic: Logic,
    placements: Sequence[Mapping[str, str]],
    rules: Sequence[Rule] = RULES,
) -> list[Summary]:
    """Every rule played on every placement."""
    summaries = []
    for rule in rules:
        played = [play(logic, placement, rule) for placement in placements]
        go = [p.go_mode_frames for p in played if p.go_mode_frames is not None]
        ends = [p.frames for p in played if p.won]
        at = [p.go_mode_at for p in played if p.go_mode_at is not None]
        summaries.append(
            Summary(
                rule.name,
                sum(p.won for p in played),
                len(played),
                _minutes(statistics.median(go)) if go else math.nan,
                _minutes(statistics.median(ends)) if ends else math.nan,
                _minutes(max(go)) if go else math.nan,
                statistics.median(at) if at else math.nan,
            )
        )
    return summaries


def _minutes(frames: float) -> float:
    return round(frames / 3600, 1)
