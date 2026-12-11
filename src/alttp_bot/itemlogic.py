"""What can be reached with what Link has: the item randomizer's logic.

`graph/logic.toml` has the randomizer's own rules for every place an item can
be, in the language of `requirements`. `Logic` reads them and answers, for any
`Inventory`, which places can be had. Where things are matters to a few rules,
mostly in dungeons ("if this chest holds the big key, fewer keys are needed"),
so the answer also takes a `placement`: what is known to be where. In play that
is only what has been found; where it is not known, a rule that asks is answered
no, which is the careful answer, since those rules ask so as to need less.

`spheres` plays a seed's placement out from the start, a round at a time, as the
randomizer works out a seed's playthrough. That is how the logic is checked
against spoiler logs (docs/logic.md). The bot itself never reads a placement it
has not found.
"""

from __future__ import annotations

import json
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path

from alttp_bot.requirements import Call, Helper, Requirement, parse

BOTTLES = frozenset(
    {
        "Bottle",
        "BottleWithRedPotion",
        "BottleWithGreenPotion",
        "BottleWithBluePotion",
        "BottleWithBee",
        "BottleWithGoldBee",
        "BottleWithFairy",
    }
)
HEALTH = {"PieceOfHeart": 0.25, "HeartContainer": 1.0, "BossHeartContainer": 1.0}
HEALTH["HeartContainerNoAnimation"] = 1.0


class LogicError(ValueError):
    """The logic file is not as it should be."""


class Inventory:
    """What Link has, by the randomizer's item names, with its helpers.

    The helpers are the randomizer's own (`ItemCollection` in its source), for
    the settings in the logic file: no rupee bow, catchable fairies, enemies at
    their usual health.
    """

    def __init__(self, items: Iterable[str] = ()) -> None:
        self.counts: Counter[str] = Counter(items)

    def __repr__(self) -> str:
        return f"Inventory({sorted(self.counts.elements())})"

    def add(self, item: str) -> None:
        self.counts[item] += 1

    def copy(self) -> Inventory:
        return Inventory(self.counts.elements())

    def has(self, item: str, count: int = 1) -> bool:
        return self.counts[item] >= count

    def bottles(self) -> int:
        return sum(self.counts[name] for name in BOTTLES)

    # --- the helpers, by the names the logic file uses ---

    def can_lift_rocks(self) -> bool:
        return self.has("PowerGlove") or self.has("ProgressiveGlove") or self.has("TitansMitt")

    def can_lift_dark_rocks(self) -> bool:
        return self.has("TitansMitt") or self.has("ProgressiveGlove", 2)

    def can_light_torches(self) -> bool:
        return self.has("FireRod") or self.has("Lamp")

    def can_melt_things(self) -> bool:
        return self.has("FireRod") or (self.has("Bombos") and self.has_sword())

    def can_fly(self) -> bool:
        return self.has("OcarinaActive") or self.has("OcarinaInactive")

    def can_shoot_arrows(self, level: float = 1) -> bool:
        if level >= 2:
            return (
                self.has("BowAndSilverArrows")
                or self.has("ProgressiveBow", 2)
                or (
                    self.has("SilverArrowUpgrade")
                    and (self.has("Bow") or self.has("BowAndArrows") or self.has("ProgressiveBow"))
                )
            )
        return (
            self.has("Bow")
            or self.has("ProgressiveBow")
            or self.has("BowAndArrows")
            or self.has("BowAndSilverArrows")
        )

    def can_block_lasers(self) -> bool:
        return self.has("MirrorShield") or self.has("ProgressiveShield", 3)

    def can_extend_magic(self, bars: float = 2) -> bool:
        base = 4 if self.has("QuarterMagic") else 2 if self.has("HalfMagic") else 1
        return base + base * self.bottles() >= bars

    def has_health(self, minimum: float) -> bool:
        return sum(HEALTH.get(name, 0) * n for name, n in self.counts.items()) >= minimum

    def can_kill_escape_things(self) -> bool:
        return (
            self.has("UncleSword")
            or self.has("CaneOfSomaria")
            or self.has("TenBombs")
            or self.has("CaneOfByrna")
            or self.can_shoot_arrows()
            or self.has("Hammer")
            or self.has("FireRod")
        )

    def can_kill_most_things(self, enemies: float = 5) -> bool:
        return (
            self.has_sword()
            or self.has("CaneOfSomaria")
            or enemies < 6  # bombs, which Link always has
            or (self.has("CaneOfByrna") and (enemies < 6 or self.can_extend_magic()))
            or self.can_shoot_arrows()
            or self.has("Hammer")
            or self.has("FireRod")
        )

    def can_get_good_bee(self) -> bool:
        return (
            self.has("BugCatchingNet")
            and self.has_a_bottle()
            and (self.has("PegasusBoots") or (self.has_sword() and self.has("Quake")))
        )

    def has_sword(self, level: float = 1) -> bool:
        progressive, uncle = self.counts["ProgressiveSword"], self.has("UncleSword")
        if progressive + uncle >= level:
            return True
        better = ("L1Sword", "L1SwordAndShield", "L2Sword", "MasterSword", "L3Sword", "L4Sword")
        tier = {"L1Sword": 1, "L1SwordAndShield": 1, "L2Sword": 2, "MasterSword": 2}
        tier |= {"L3Sword": 3, "L4Sword": 4}
        return any(self.has(name) and tier[name] >= level for name in better)

    def has_armor(self, level: float = 1) -> bool:
        if level >= 2:
            return self.has("ProgressiveArmor", 2) or self.has("RedMail")
        return self.has("ProgressiveArmor") or self.has("BlueMail") or self.has("RedMail")

    def has_bottle(self, count: float = 1) -> bool:
        return self.bottles() >= count

    def has_a_bottle(self) -> bool:
        return self.bottles() >= 1


HELPERS = frozenset(
    {
        "can_lift_rocks",
        "can_lift_dark_rocks",
        "can_light_torches",
        "can_melt_things",
        "can_fly",
        "can_shoot_arrows",
        "can_block_lasers",
        "can_extend_magic",
        "has_health",
        "can_kill_escape_things",
        "can_kill_most_things",
        "can_get_good_bee",
        "has_sword",
        "has_armor",
        "has_bottle",
        "has_a_bottle",
    }
)


@dataclass(frozen=True)
class Region:
    name: str
    enter: Requirement
    complete: Requirement
    boss: str | None = None
    places: tuple[str, ...] = ()


@dataclass
class Logic:
    """The rules, read from the logic file."""

    regions: dict[str, Region]
    rules: dict[str, Requirement]
    """What each place takes beyond entering its region."""
    region_of: dict[str, str]
    bosses: dict[str, Requirement]
    events: dict[str, str]
    """The places that always hold the same thing: Zelda gives RescueZelda, and so on."""
    settings: dict[str, object] = field(default_factory=dict)

    @property
    def places(self) -> tuple[str, ...]:
        return tuple(self.rules)

    def can_have(
        self, place: str, inventory: Inventory, placement: Mapping[str, str] | None = None
    ) -> bool:
        """Whether the place can be had with what Link has."""
        return _Answer(self, inventory, placement or {}).location(place)

    def reachable(
        self, inventory: Inventory, placement: Mapping[str, str] | None = None
    ) -> frozenset[str]:
        """Every place that can be had with what Link has."""
        answer = _Answer(self, inventory, placement or {})
        return frozenset(place for place in self.rules if answer.location(place))


class _Answer:
    """Answers requirements for one inventory and placement, remembering as it goes."""

    def __init__(self, logic: Logic, inventory: Inventory, placement: Mapping[str, str]) -> None:
        self.logic, self.inventory, self.placement = logic, inventory, placement
        self.known: dict[tuple[str, str], bool] = {}

    def _remember(self, kind: str, name: str, rule: Requirement) -> bool:
        key = (kind, name)
        if key not in self.known:
            self.known[key] = False  # what is being worked out is not yet had
            self.known[key] = rule.holds_for(self)
        return self.known[key]

    def has(self, item: str, count: int) -> bool:
        return self.inventory.has(item, count)

    def helper(self, name: str, number: float | None) -> bool:
        method = getattr(self.inventory, name)
        return bool(method() if number is None else method(number))

    def region(self, name: str) -> bool:
        return self._remember("region", name, self.logic.regions[name].enter)

    def location(self, name: str) -> bool:
        def both(answer: _Answer) -> bool:
            region = self.logic.region_of[name]
            return answer.region(region) and self.logic.rules[name].holds_for(answer)

        key = ("location", name)
        if key not in self.known:
            self.known[key] = False
            self.known[key] = both(self)
        return self.known[key]

    def complete(self, name: str) -> bool:
        return self._remember("complete", name, self.logic.regions[name].complete)

    def beat(self, boss: str) -> bool:
        return self._remember("beat", boss, self.logic.bosses[boss])

    def holds(self, place: str, item: str) -> bool:
        return self.placement.get(place) == item

    def placed(self, item: str, places: tuple[str, ...]) -> bool:
        return any(self.placement.get(place) == item for place in places)


def parse_logic(text: str) -> Logic:
    data = tomllib.loads(text)
    bosses = {name: parse(rule) for name, rule in data.get("bosses", {}).items()}
    regions: dict[str, Region] = {}
    rules: dict[str, Requirement] = {}
    region_of: dict[str, str] = {}
    for raw in data.get("regions", []):
        name = raw["name"]
        places = raw.get("locations", {})
        regions[name] = Region(
            name,
            parse(raw.get("enter", "true")),
            parse(raw.get("complete", "true")),
            raw.get("boss"),
            tuple(places),
        )
        for place, rule in places.items():
            if place in rules:
                raise LogicError(f"{place} is in two regions")
            rules[place] = parse(rule)
            region_of[place] = name
    logic = Logic(regions, rules, region_of, bosses, dict(data.get("events", {})))
    logic.settings = dict(data.get("settings", {}))
    _check(logic)
    return logic


def _check(logic: Logic) -> None:
    """Every name a rule uses is one the logic has."""
    everything: list[tuple[str, Requirement]] = [
        *((f"place {name}", rule) for name, rule in logic.rules.items()),
        *((f"boss {name}", rule) for name, rule in logic.bosses.items()),
    ]
    for region in logic.regions.values():
        everything += [(f"region {region.name}", region.enter)]
        everything += [(f"region {region.name}", region.complete)]
    for where, rule in everything:
        for part in rule.parts():
            if isinstance(part, Helper) and part.name not in HELPERS:
                raise LogicError(f"{where}: no helper is named {part.name}")
            if isinstance(part, Call):
                kind, names = part.kind, part.names
                if kind in ("region", "complete") and names[0] not in logic.regions:
                    raise LogicError(f"{where}: no region is named {names[0]}")
                if kind == "location" and names[0] not in logic.rules:
                    raise LogicError(f"{where}: no place is named {names[0]}")
                if kind == "beat" and names[0] not in logic.bosses:
                    raise LogicError(f"{where}: no boss is named {names[0]}")


def load_logic(path: Path | None = None) -> Logic:
    """Read the logic file. With no path, the one that comes with the bot."""
    if path is None:
        text = files("alttp_bot").joinpath("graph", "logic.toml").read_text("utf-8")
    else:
        text = path.read_text("utf-8")
    return parse_logic(text)


# --- seeds and their spoiler logs ---

_NOT_PLACES = ("meta", "playthrough", "Bosses", "Shops", "Equipped")


@dataclass(frozen=True)
class Seed:
    """What a spoiler log says of a seed."""

    placement: dict[str, str]
    """What is at every place, the medallions and the events included."""
    start: tuple[str, ...]
    """What Link has before the first round."""
    playthrough: dict[str, int]
    """The places the log's playthrough lists, by the round each is had in."""


def read_seed(path: Path, logic: Logic) -> Seed:
    """Read a seed's spoiler log, as alttpr.com gives it (alone, or under "spoiler")."""
    data = json.loads(path.read_text("utf-8-sig"))
    log = data.get("spoiler", data)

    def bare(name: str) -> str:
        return name.rsplit(":", 1)[0]

    placement = dict(logic.events)
    for heading, section in log.items():
        if heading not in _NOT_PLACES and isinstance(section, dict):
            for place, item in section.items():
                placement[bare(place)] = bare(str(item))
    playthrough: dict[str, int] = {}
    start: list[str] = []
    for round_, regions in log.get("playthrough", {}).items():
        if not round_.isdigit():
            continue
        for heading, places in regions.items():
            for place, item in places.items():
                if heading == "Equipped":
                    start.append(bare(item))
                else:
                    playthrough[bare(place)] = int(round_)
    # The playthrough leaves the hearts Link starts with out of its list.
    start += [bare(item) for item in log.get("Equipped", {}).values() if bare(item) in HEALTH]
    return Seed(placement, tuple(start), playthrough)


def spheres(
    logic: Logic,
    placement: Mapping[str, str],
    start: Iterable[str],
    places: Iterable[str],
) -> dict[str, int]:
    """Play a placement out from the start, a round at a time, as the randomizer does.

    Each round has every place in `places` that can be had with what the rounds
    before gave, and then gives what they hold. Returns the number of the round
    each place was had in; places never had are left out. The rules that ask
    where things are see the whole of `placement`.

    The numbers are the randomizer's: a round that found nothing but small keys,
    maps, compasses and Zelda (`unlisted`) does not move the number on, so the
    round after it has the same number.
    """
    inventory = Inventory(start)
    left = [place for place in places if place in logic.rules]
    had: dict[str, int] = {}
    number = 1
    while left:
        answer = _Answer(logic, inventory, placement)
        now = [place for place in left if answer.location(place)]
        if not now:
            break
        for place in now:
            had[place] = number
            inventory.add(placement[place])
        if any(not unlisted(placement[place]) for place in now):
            number += 1
        left = [place for place in left if place not in had]
    return had


def unlisted(item: str) -> bool:
    """An item a spoiler log's playthrough does not list: small keys, maps, compasses
    and Zelda's rescue."""
    return item.startswith(("Key", "Map", "Compass")) or item == "RescueZelda"
