"""Seeds made without the randomizer, to try the collect loop's choices on many.

A spoiler log gives one seed's placement; there are only a few on disk, and each
takes a trip to alttpr.com. The loop's choosing can be judged only over many, so
this module makes placements itself, the way the randomizer does for the seeds
the logic is for (docs/logic.md: No Glitches, Standard, dungeon items in their
dungeons, the Beginner preset's item pool):

1. the dungeons' prizes, three pendants and seven crystals, go to the ten
   dungeons at random, and each of Misery Mire and Turtle Rock is given one of
   the three medallions;
2. each dungeon's small keys and big key go into it by an assumed fill: one at
   a time, each into an empty place in its dungeon that can be had with all
   the items not yet placed. Maps and compasses go anywhere in their dungeon;
3. the items the logic asks for go in by an assumed fill over the whole world;
4. the rest go anywhere left.

The hearts are assumed in hand in both fills, as if placed already: some
dungeons ask for 7 or 12 hearts to be entered, and without them nothing could
be put there. The check at the end throws away the few seeds where they fall
out of reach.

A placement where some place can never be had is thrown away and made again,
since the randomizer's "locations" accessibility asks that every place can be.
It is not the randomizer's own fill, so its seeds are like real ones, not the
same: `docs/planner.md` compares them with the spoiler logs on disk.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Callable, Iterable, Mapping

from alttp_bot.itemlogic import BOTTLES, HEALTH, Inventory, Logic, spheres

POOL: Mapping[str, int] = {
    **{"ProgressiveSword": 3, "ProgressiveBow": 2, "ProgressiveGlove": 2},
    **{"ProgressiveShield": 3, "ProgressiveArmor": 2, "HalfMagic": 1},
    **{"Hookshot": 1, "Hammer": 1, "FireRod": 1, "IceRod": 1, "Lamp": 1},
    **{"CaneOfSomaria": 1, "CaneOfByrna": 1, "Cape": 1, "MagicMirror": 1},
    **{"MoonPearl": 1, "Flippers": 1, "PegasusBoots": 1, "BookOfMudora": 1},
    **{"OcarinaInactive": 1, "Shovel": 1, "Mushroom": 1, "Powder": 1},
    **{"BugCatchingNet": 1, "Bombos": 1, "Ether": 1, "Quake": 1},
    **{"Boomerang": 1, "RedBoomerang": 1, "Bottle": 4},
    **{"BossHeartContainer": 10, "HeartContainer": 1, "PieceOfHeart": 24},
    **{"Arrow": 1, "TenArrows": 12, "TenBombs": 1, "ThreeBombs": 16},
    **{"OneRupee": 2, "FiveRupees": 4, "TwentyRupees": 28, "FiftyRupees": 8},
    **{"OneHundredRupees": 1, "ThreeHundredRupees": 5},
    **{"KeyH2": 1, "MapH2": 1, "KeyA1": 2},
    **{"KeyP2": 1, "KeyP3": 1, "KeyD1": 6, "KeyD2": 1, "KeyD3": 3},
    **{"KeyD4": 1, "KeyD5": 2, "KeyD6": 3, "KeyD7": 4, "KeyA2": 4},
    **{f"BigKey{code}": 1 for code in ("P1", "P2", "P3", "D1", "D2", "D3", "D4", "D5")},
    **{f"BigKey{code}": 1 for code in ("D6", "D7", "A2")},
    **{f"Map{code}": 1 for code in ("P1", "P2", "P3", "D1", "D2", "D3", "D4", "D5")},
    **{f"Map{code}": 1 for code in ("D6", "D7", "A2")},
    **{f"Compass{code}": 1 for code in ("P1", "P2", "P3", "D1", "D2", "D3", "D4", "D5")},
    **{f"Compass{code}": 1 for code in ("D6", "D7", "A2")},
}
"""What the seeds' 216 places that are not prizes, fountains or events hold, as
every Beginner spoiler log on disk has it. `Bottle` stands for a bottle of any
contents; each is given one at random."""

PROGRESS = frozenset(
    {
        *("ProgressiveSword", "ProgressiveBow", "ProgressiveGlove", "ProgressiveShield"),
        *("ProgressiveArmor", "HalfMagic", "Hookshot", "Hammer", "FireRod", "IceRod"),
        *("Lamp", "CaneOfSomaria", "CaneOfByrna", "Cape", "MagicMirror", "MoonPearl"),
        *("Flippers", "PegasusBoots", "BookOfMudora", "OcarinaInactive", "Shovel"),
        *("Mushroom", "Powder", "BugCatchingNet", "Bombos", "Ether", "Quake"),
        *("Boomerang", "RedBoomerang", "TenBombs", "Bottle"),
    }
)
"""The pool's items some rule of the logic asks for, besides keys and hearts."""

PRIZES = (
    *("PendantOfCourage", "PendantOfPower", "PendantOfWisdom"),
    *(f"Crystal{n}" for n in range(1, 8)),
)
MEDALLIONS = ("Bombos", "Ether", "Quake")
FOUNTAINS = ("Waterfall Bottle", "Pyramid Bottle")

DUNGEON_CODES = {
    "Escape": "H2",
    "Eastern Palace": "P1",
    "Desert Palace": "P2",
    "Tower of Hera": "P3",
    "Hyrule Castle Tower": "A1",
    "Palace of Darkness": "D1",
    "Swamp Palace": "D2",
    "Skull Woods": "D3",
    "Thieves Town": "D4",
    "Ice Palace": "D5",
    "Misery Mire": "D6",
    "Turtle Rock": "D7",
    "Ganons Tower": "A2",
}
"""The randomizer's code for each dungeon, by the logic's region for it."""

START = ("UncleSword", "BossHeartContainer", "BossHeartContainer", "BossHeartContainer")
TRIES = 50


class FillError(RuntimeError):
    """No placement could be made in the tries allowed."""


def make_placement(logic: Logic, rng: random.Random) -> dict[str, str]:
    """A placement every place of which can be had, as a spoiler log's would be."""
    for _ in range(TRIES):
        placement = _try(logic, rng)
        if placement is not None and complete(logic, placement):
            return placement
    raise FillError(f"no placement in {TRIES} tries")


def make_placements(logic: Logic, count: int, seed: int = 0) -> list[dict[str, str]]:
    """`count` placements, the same ones for the same `seed`."""
    rng = random.Random(seed)
    return [make_placement(logic, rng) for _ in range(count)]


def complete(logic: Logic, placement: Mapping[str, str], start: Iterable[str] = START) -> bool:
    """Whether every place can be had in turn from the start, Ganon included."""
    return len(spheres(logic, placement, start, logic.places)) == len(logic.places)


def _try(logic: Logic, rng: random.Random) -> dict[str, str] | None:
    placement: dict[str, str] = dict(logic.events)
    prizes = [place for place in logic.places if place.endswith(" - Prize")]
    for place, prize in zip(prizes, rng.sample(PRIZES, len(PRIZES)), strict=True):
        placement[place] = prize
    for dungeon in ("Misery Mire", "Turtle Rock"):
        placement[f"{dungeon} Medallion"] = rng.choice(MEDALLIONS)
    for place in FOUNTAINS:
        placement[place] = rng.choice(sorted(BOTTLES))

    pool = list(Counter(POOL).elements())
    pool = [rng.choice(sorted(BOTTLES)) if item == "Bottle" else item for item in pool]
    progress = [item for item in pool if item in PROGRESS or item in BOTTLES]
    keys = [item for item in pool if item.startswith(("Key", "BigKey"))]
    guides = [item for item in pool if item.startswith(("Map", "Compass"))]
    rest = [item for item in pool if item not in progress and item not in keys + guides]
    hearts = [item for item in rest if item in HEALTH]

    dungeon_of = {
        place: code
        for place, region in logic.region_of.items()
        if (code := DUNGEON_CODES.get(region)) is not None and place not in placement
    }

    def places_for(item: str) -> list[str]:
        code = item.removeprefix("Big").removeprefix("Key").removeprefix("Map")
        code = code.removeprefix("Compass")
        return [place for place, there in dungeon_of.items() if there == code]

    if not _assumed(logic, placement, keys, progress + hearts, places_for, rng):
        return None
    for item in guides:
        empty = [place for place in places_for(item) if place not in placement]
        if not empty:
            return None
        placement[rng.choice(empty)] = item
    anywhere = [place for place in logic.places if place not in placement]
    if not _assumed(logic, placement, progress, hearts, lambda item: anywhere, rng):
        return None
    empty = [place for place in logic.places if place not in placement]
    if len(empty) != len(rest):
        return None
    rng.shuffle(rest)
    placement.update(zip(empty, rest, strict=True))
    return placement


def _assumed(
    logic: Logic,
    placement: dict[str, str],
    items: list[str],
    also: list[str],
    choices: Callable[[str], list[str]],
    rng: random.Random,
) -> bool:
    """Place `items`, last first, each where it can be had with every item not yet
    placed (and `also`) assumed in hand; `choices` gives the places an item may
    go. False if one finds no room."""
    order = list(items)
    rng.shuffle(order)
    while order:
        item = order.pop()
        reach = _sweep(logic, placement, [*order, *also])
        empty = [place for place in choices(item) if place not in placement and place in reach]
        if not empty:
            return False
        placement[rng.choice(empty)] = item
    return True


def _sweep(logic: Logic, placement: Mapping[str, str], assumed: Iterable[str]) -> frozenset[str]:
    """The places that can be had with the start, `assumed`, and whatever the
    places had along the way hold."""
    have = Inventory([*START, *assumed])
    taken: set[str] = set()
    while True:
        reach = logic.reachable(have, placement)
        new = [place for place in reach if place in placement and place not in taken]
        if not new:
            return reach
        for place in new:
            taken.add(place)
            have.add(placement[place])
