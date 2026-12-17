"""What the bot can do yet, by issue, and which missing skill holds back the most seeds.

Each issue of #36 adds a skill: places the bot can make a check at (a dungeon,
the checks of part of the world) or items it can use (the hookshot, the
mirror). A seed is played with the logic alone, as in `strategy`, but only the
places of the skills built can be had, and an item found counts only if a
skill built can use it. That says how far the bot could get on a seed with a
given set of skills, and so which skill to build next (`order`) and which no
seed can be won without (`needed`). docs/planner.md has the report.
"""

from __future__ import annotations

import statistics
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from alttp_bot.collect import START
from alttp_bot.itemlogic import Inventory, Logic
from alttp_bot.locations import Location


@dataclass(frozen=True)
class Skill:
    issue: int
    name: str
    regions: tuple[str, ...] = ()
    """The logic's regions whose places it adds (those not added by name)."""
    places: tuple[str, ...] = ()
    """Places it adds by name, whatever their region."""
    items: tuple[str, ...] = ()
    """Items it lets the bot use."""
    needs: tuple[int, ...] = ()
    """Skills without which it is no use."""


_LIGHT = ("North East Light World", "North West Light World", "South Light World")
_DARK = (
    *("North East Dark World", "North West Dark World", "South Dark World", "Mire"),
    *("East Dark World Death Mountain", "West Dark World Death Mountain"),
)
_TRAVEL = 72

SKILLS = (
    Skill(
        29,
        "Eastern Palace and Armos Knights (#29 to #31)",
        ("Eastern Palace",),
        (),
        ("ProgressiveBow",),
    ),
    Skill(64, "boots, gloves, flippers", items=("ProgressiveGlove", "Flippers")),
    Skill(65, "light world checks, north and east", _LIGHT, ("Waterfall Bottle",)),
    Skill(66, "Death Mountain", ("West Death Mountain", "East Death Mountain")),
    Skill(67, "Desert Palace", ("Desert Palace",)),
    Skill(68, "Tower of Hera", ("Tower of Hera",)),
    Skill(
        69, "pedestal and tablets", (), ("Master Sword Pedestal", "Ether Tablet", "Bombos Tablet")
    ),
    Skill(70, "Agahnim's Tower", ("Hyrule Castle Tower",)),
    Skill(_TRAVEL, "dark world travel", items=("MagicMirror", "MoonPearl", "OcarinaInactive")),
    Skill(
        73,
        "room items",
        items=(
            *("Hookshot", "Hammer", "FireRod", "IceRod", "CaneOfSomaria", "CaneOfByrna"),
            *("Cape", "Bombos", "Ether", "Quake"),
        ),
    ),
    Skill(74, "dark world overworld checks", _DARK, ("Pyramid Bottle",), needs=(_TRAVEL,)),
    Skill(75, "Palace of Darkness", ("Palace of Darkness",), needs=(_TRAVEL,)),
    Skill(76, "Swamp Palace", ("Swamp Palace",), needs=(_TRAVEL,)),
    Skill(77, "Skull Woods", ("Skull Woods",), needs=(_TRAVEL,)),
    Skill(78, "Thieves' Town", ("Thieves Town",), needs=(_TRAVEL,)),
    Skill(79, "Ice Palace", ("Ice Palace",), needs=(_TRAVEL,)),
    Skill(80, "Misery Mire", ("Misery Mire",), needs=(_TRAVEL,)),
    Skill(81, "Turtle Rock", ("Turtle Rock",), needs=(_TRAVEL,)),
    Skill(82, "Ganon's Tower", ("Ganons Tower",), needs=(_TRAVEL,)),
    Skill(83, "Ganon", (), ("Ganon",), needs=(82,)),
)
"""The skills #36's issues add. The boots are not here: the bot runs with them
into the bonk rocks and the lumberjacks' tree already. Small items with one use
(the shovel, the mushroom, the powder, the book) count as usable: what they
open is a check of the skill that has that place."""

BY_ISSUE = {skill.issue: skill for skill in SKILLS}


def built_places(logic: Logic, locations: Iterable[Location]) -> frozenset[str]:
    """The places the bot can make a check at now: every place the location table
    gives a check, the escape, and Zelda's rescue."""
    made = {location.name for location in locations if location.check() is not None}
    return frozenset(made | set(logic.regions["Escape"].places))


def unusable(skills: Collection[int]) -> frozenset[str]:
    """The items no skill in `skills` can use yet."""
    return frozenset(item for skill in SKILLS if skill.issue not in skills for item in skill.items)


def places_of(logic: Logic, skills: Collection[int], built: frozenset[str]) -> frozenset[str]:
    """The places the bot can make a check at with `skills`."""
    named = {place: skill.issue for skill in SKILLS for place in skill.places}
    by_region = {region: skill.issue for skill in SKILLS for region in skill.regions}
    found = set(built)
    for place in logic.places:
        if place in built:
            continue
        issue = named.get(place, by_region.get(logic.region_of[place]))
        if issue is not None and issue in skills:
            found.add(place)
    return frozenset(found)


def reach(
    logic: Logic,
    placement: Mapping[str, str],
    skills: Collection[int],
    built: frozenset[str],
    start: Iterable[str] = START,
) -> frozenset[str]:
    """Every place the bot could have on the seed with `skills`, in any order."""
    allowed = places_of(logic, skills, built)
    blocked = unusable(skills)
    had: set[str] = set()
    have = Inventory(start)
    while True:
        new = [
            place
            for place in logic.reachable(have, placement)
            if place in allowed and place not in had and place in placement
        ]
        if not new:
            return frozenset(had)
        for place in new:
            had.add(place)
            if placement[place] not in blocked:
                have.add(placement[place])


def with_needs(issues: Iterable[int]) -> frozenset[int]:
    """The skills and every skill they need."""
    found: set[int] = set()
    todo = list(issues)
    while todo:
        issue = todo.pop()
        if issue not in found:
            found.add(issue)
            todo.extend(BY_ISSUE[issue].needs)
    return frozenset(found)


@dataclass(frozen=True)
class Step:
    added: tuple[int, ...]
    """The issues built at this step: one, with any it needs."""
    places: float
    """The mean number of places had on a seed, with the skills so far."""
    won: int
    """Seeds won with the skills so far."""


def _score(
    logic: Logic,
    placements: Sequence[Mapping[str, str]],
    skills: Collection[int],
    built: frozenset[str],
) -> tuple[float, int]:
    reached = [reach(logic, placement, skills, built) for placement in placements]
    return statistics.fmean(len(had) for had in reached), sum("Ganon" in had for had in reached)


def order(
    logic: Logic, placements: Sequence[Mapping[str, str]], built: frozenset[str]
) -> list[Step]:
    """The skills in the order that opens the most places soonest: each time, the
    one (with what it needs) that adds the most places a seed for each issue
    built. The first step is what the bot has now."""
    have: set[int] = set()
    places, won = _score(logic, placements, have, built)
    steps = [Step((), places, won)]
    while len(have) < len(SKILLS):
        best: tuple[float, int, tuple[int, ...], float, int] | None = None
        for skill in SKILLS:
            if skill.issue in have:
                continue
            adding = tuple(sorted(with_needs([skill.issue]) - have))
            more, won_now = _score(logic, placements, have | set(adding), built)
            gain = (more - places) / len(adding)
            key = (gain, -adding[-1])
            if best is None or key > best[:2]:
                best = (gain, -adding[-1], adding, more, won_now)
        assert best is not None
        _, _, adding, places, won = best
        have |= set(adding)
        steps.append(Step(adding, places, won))
    return steps


def needed(
    logic: Logic, placements: Sequence[Mapping[str, str]], built: frozenset[str]
) -> dict[int, int]:
    """For each skill, on how many seeds the game cannot be won without it, every
    other skill being built (and the ones that need it left out)."""
    everything = {skill.issue for skill in SKILLS}
    lost: dict[int, int] = {}
    for skill in SKILLS:
        without = {issue for issue in everything if skill.issue not in with_needs([issue])}
        lost[skill.issue] = sum(
            "Ganon" not in reach(logic, placement, without, built) for placement in placements
        )
    return lost
