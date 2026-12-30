"""Every place an item can be, as data: the item randomizer's locations.

`graph/locations.toml` lists them by the names a seed's spoiler log uses, with
where each is, what kind of place it is, and what in the save data marks it as
had. docs/locations.md says where the table came from and how it was checked.

The bot never reads what a place holds before it is had: in play, what a check
gave is read from the game after (see `opening.Noting`). `item_in_rom` reads a
seed's ROM, and is for checking the table and the bot against a spoiler log.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from importlib.resources import files
from pathlib import Path

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Emulator
from alttp_bot.itemids import PRIZES, ids_of, item_name
from alttp_bot.opening import Check, Find
from alttp_bot.world import GraphError, Step, WorldGraph, parse_steps

KINDS = (
    "chest",
    "big_chest",
    "npc",
    "standing",
    "boss",
    "dash",
    "dig",
    "tablet",
    "pedestal",
    "game",
)

HOW: dict[str, str] = {
    "chest": "open it: opening.Check(region, chest=slot), with goals.open_chest",
    "big_chest": "open it with the dungeon's big key: as a chest",
    "npc": "talk to whoever is there: opening.Check(region), with goals.talk_to",
    "boss": "beat it and take what it leaves: opening.Check(region, boss=True), goals.beat_boss",
    "standing": "walk onto it: opening.Check(region, pick=True), with goals.pick_up",
    "dash": "run into it with the boots: opening.Check(region, dash=True, stands, faces)",
    "dig": "dig with the shovel: opening.Check(region, dig=True, stands, faces), with goals.dig_up",
    "tablet": "read it with the book: opening.Check(region, read=True, stands, faces)",
    "pedestal": "pull the sword with the three pendants: not yet",
    "game": "play the game there and win: not yet",
}
"""How each kind of place is had, by the bot's primitives, and which it cannot do yet."""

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

OWN = ("Key", "BigKey", "Map", "Compass")
"""What a dungeon can hand over as the plain one when it is its own."""

FLAG_KINDS = ("room", "overworld", "npc", "save")


class LocationError(ValueError):
    """The location table is not as it should be."""


@dataclass(frozen=True)
class Flag:
    """What marks a place as had, in the save data in memory."""

    kind: str
    """room: a bit of a room's word of `ROOM_FLAGS`. overworld: the item bit of a
    screen's byte of `OVERWORLD_FLAGS`. npc: a bit of `NPC_FLAGS`. save: a bit of
    a byte of the save data."""
    number: int = 0
    """The room or screen, or for `save` the address."""
    mask: int = 0

    def address(self) -> tuple[int, int]:
        """Where it is: (address, size in bytes)."""
        if self.kind == "room":
            return mm.ROOM_FLAGS.address + 2 * self.number, 2
        if self.kind == "overworld":
            return mm.OVERWORLD_FLAGS.address + self.number, 1
        if self.kind == "npc":
            return mm.NPC_FLAGS.address, 2
        return self.number, 1

    @property
    def bits(self) -> int:
        return mm.OVERWORLD_ITEM_TAKEN if self.kind == "overworld" else self.mask

    def set_in(self, data: bytes) -> bool:
        """Whether it is set in the bytes read from `address`."""
        return int.from_bytes(data, "little") & self.bits != 0

    def had(self, emulator: Emulator) -> bool:
        """Whether the save data in memory has it set.

        A room's word is saved as Link leaves it, so for the room he is in, or
        was last in, what has been taken there so far counts too.
        """
        address, size = self.address()
        if self.set_in(emulator.read(address, size)):
            return True
        if self.kind != "room":
            return False
        if mm.ROOM.read(emulator) != self.number:
            return False
        return (mm.ROOM_ITEMS_TAKEN.read(emulator) << mm.ROOM_TAKEN_SHIFT) & self.mask != 0


@dataclass(frozen=True)
class Location:
    name: str
    """The randomizer's name for it, as in a spoiler log."""
    area: str
    """The spoiler log's heading it is under."""
    kind: str
    """One of `KINDS`."""
    flag: Flag
    address: int
    """Where a seed's ROM holds the id of its item (a file offset, without a header)."""
    region: str | None = None
    """The world graph region it is in, where the graph has one."""
    room: int | None = None
    chest: int | None = None
    """For a chest, its slot in the room."""
    screen: int | None = None
    person: int | None = None
    """For someone to talk to where others are about, as in a village, their
    sprite's kind. Without it the bot talks to whoever is there."""
    stands: tuple[int, int] | None = None
    """Where that person or standing item is, out of doors, where they are put in
    the game only once the screen comes near them."""
    faces: str | None = None
    """For someone who speaks only from one side, the way Link faces to talk to
    them: up, down, left or right."""
    escort: str | None = None
    """For someone who gives what they have once they are brought home, the region
    that is: the old man of the dark cave."""
    price: int = 0
    """The rupees it costs, for something bought."""
    first: tuple[Step, ...] = ()
    """For a chest or a standing item, what to do in its room before it shows or can
    be got to, written as an edge's `first` is: as in the Eastern Palace's big key
    room, or for the key in the cage under the Tower of Hera."""

    def check(self) -> Check | None:
        """The check the bot makes here, if it can make one yet."""
        if self.region is None:
            return None
        if self.kind in ("chest", "big_chest"):
            return Check(self.region, chest=self.chest, first=self.first)
        if self.kind == "npc":
            return Check(
                self.region,
                person=self.person,
                stands=self.stands,
                faces=self.faces,
                escort=self.escort,
            )
        if self.kind == "standing":
            return Check(self.region, pick=True, stands=self.stands, first=self.first)
        if self.kind == "boss":
            return Check(self.region, boss=True)
        if self.kind == "dig":
            return Check(self.region, dig=True, stands=self.stands, faces=self.faces)
        if self.kind == "dash" and self.stands is not None:
            return Check(self.region, dash=True, stands=self.stands, faces=self.faces)
        if self.kind == "tablet":
            return Check(self.region, read=True, stands=self.stands, faces=self.faces)
        return None

    def collected(self, emulator: Emulator) -> bool:
        """Whether the save data in memory says it has been had (`Flag.had`)."""
        return self.flag.had(emulator)


def _flag(raw: object, where: str) -> Flag:
    if not isinstance(raw, list) or not raw or raw[0] not in FLAG_KINDS:
        raise LocationError(f"{where}: flag is one of {', '.join(FLAG_KINDS)} and its numbers")
    kind, *numbers = raw
    wanted = {"room": 2, "overworld": 1, "npc": 1, "save": 2}[kind]
    if len(numbers) != wanted or not all(isinstance(n, int) for n in numbers):
        raise LocationError(f"{where}: a {kind} flag has {wanted} numbers")
    if kind == "room":
        return Flag(kind, numbers[0], numbers[1])
    if kind == "overworld":
        return Flag(kind, numbers[0])
    if kind == "npc":
        return Flag(kind, 0, numbers[0])
    return Flag(kind, numbers[0], numbers[1])


_FIELDS = {
    "name",
    "area",
    "kind",
    "region",
    "room",
    "chest",
    "screen",
    "flag",
    "address",
    "person",
    "stands",
    "faces",
    "escort",
    "price",
    "first",
}

_FACES = ("up", "down", "left", "right")


def parse_locations(text: str) -> tuple[Location, ...]:
    raw = tomllib.loads(text).get("locations", [])
    found: list[Location] = []
    for number, entry in enumerate(raw, start=1):
        where = f"location {entry.get('name', number)!r}"
        unknown = set(entry) - _FIELDS
        if unknown:
            raise LocationError(f"{where} has fields that are not known: {sorted(unknown)}")
        if entry.get("kind") not in KINDS:
            raise LocationError(f"{where}: kind is one of {', '.join(KINDS)}")
        chest = entry.get("chest")
        if (chest is not None) != (entry["kind"] in ("chest", "big_chest")):
            raise LocationError(f"{where}: a chest has a slot, and nothing else has")
        if "first" in entry and chest is None and entry["kind"] != "standing":
            raise LocationError(f"{where}: only a chest or a standing item has things to do first")
        try:
            first = parse_steps(entry.get("first", []), where)
        except GraphError as error:
            raise LocationError(str(error)) from None
        location = Location(
            name=entry["name"],
            area=entry["area"],
            kind=entry["kind"],
            flag=_flag(entry.get("flag"), where),
            address=entry["address"],
            region=entry.get("region"),
            room=entry.get("room"),
            chest=chest,
            screen=entry.get("screen"),
            person=entry.get("person"),
            stands=tuple(entry["stands"]) if "stands" in entry else None,
            faces=entry.get("faces"),
            escort=entry.get("escort"),
            price=entry.get("price", 0),
            first=first,
        )
        digs = location.kind in ("dig", "tablet", "dash")
        if location.faces is not None and (
            location.kind not in ("npc", "dig", "tablet", "dash") or location.faces not in _FACES
        ):
            raise LocationError(
                f"{where}: faces is for someone to talk to or somewhere to dig, read or run, "
                f"one of {', '.join(_FACES)}"
            )
        if (
            digs
            and location.kind != "dash"
            and location.region
            and None in (location.stands, location.faces)
        ):
            raise LocationError(f"{where}: to dig or read, say where Link stands and faces")
        if location.person is not None and location.kind != "npc":
            raise LocationError(f"{where}: only someone to talk to has a person")
        if location.escort is not None and location.person not in mm.FOLLOWS_AS:
            raise LocationError(f"{where}: only a person who can follow Link is brought home")
        if location.stands is not None and (
            (location.person is None and not digs and location.kind != "standing")
            or len(location.stands) != 2
        ):
            raise LocationError(
                f"{where}: stands is an x and a y, for a person, a standing item, or to dig or read"
            )
        if chest is not None and location.flag != Flag(
            "room", location.room or 0, mm.chest_bit(chest)
        ):
            raise LocationError(f"{where}: a chest's flag is its slot's bit of its room's word")
        found.append(location)
    names = [location.name for location in found]
    if len(set(names)) != len(names):
        raise LocationError("two locations have the same name")
    return tuple(found)


def load_locations(path: Path | None = None) -> tuple[Location, ...]:
    """Read the location table. With no path, the one that comes with the bot."""
    if path is None:
        text = files("alttp_bot").joinpath("graph", "locations.toml").read_text("utf-8")
    else:
        text = path.read_text("utf-8")
    return parse_locations(text)


def at(locations: Iterable[Location], check: Check) -> Location | None:
    """The location a check is made at, if it is one."""
    for location in locations:
        if location.region is not None and location.check() == check:
            return location
    return None


def item_in_rom(location: Location, rom: bytes) -> int:
    """The id of the item a seed's ROM has there. `rom` is the file, with or without
    a copier header. Not for play: the bot finds out what a place holds by having it."""
    return rom[len(rom) % 0x8000 + location.address]


def read_spoiler(path: Path) -> dict[str, str]:
    """What a spoiler log says each location holds: location name to item name.

    The file is the one alttpr.com gives for a seed, which has the log under
    "spoiler", or the log alone. The counts it adds to names (`:1`) are left off.
    """
    data = json.loads(path.read_text("utf-8-sig"))
    log = data.get("spoiler", data)
    if not isinstance(log, dict):
        raise LocationError(f"{path} has no spoiler log")
    places: dict[str, str] = {}
    for heading, section in log.items():
        if heading in ("meta", "playthrough", "Bosses", "Shops", "Equipped", "Special"):
            continue
        if isinstance(section, dict):
            for place, item in section.items():
                places[place.rsplit(":", 1)[0]] = str(item).rsplit(":", 1)[0]
    return places


def spoiler_for(seed: Path) -> Path:
    """Where a seed's spoiler log is kept: beside it, with the same name, as a .json
    (alttpr.com's page for the seed) or a .txt (the log alone). The .json when
    there is neither."""
    for suffix in (".json", ".txt"):
        if seed.with_suffix(suffix).is_file():
            return seed.with_suffix(suffix)
    return seed.with_suffix(".json")


def by_name(locations: Sequence[Location]) -> dict[str, Location]:
    return {location.name: location for location in locations}


@dataclass(frozen=True)
class Compared:
    """One check, set beside what the spoiler log says is there."""

    location: Location
    said: str
    """The spoiler log's item."""
    got: tuple[int, ...]
    """The ids of what the game handed over."""

    @property
    def agrees(self) -> bool:
        if len(self.got) != 1:
            return False
        name, code = item_name(self.got[0]), DUNGEON.get(self.location.area)
        if name in OWN and code is not None and self.said == name + code:
            return True
        return self.got[0] in ids_of(self.said)

    def __str__(self) -> str:
        got = ", ".join(item_name(item) for item in self.got) or "nothing"
        mark = "same" if self.agrees else "DIFFERS"
        return f"{mark:<8} {self.location.name}: got {got}, the spoiler log says {self.said}"


def against_spoiler(
    finds: Iterable[Find],
    locations: Sequence[Location],
    graph: WorldGraph,
    spoiler: dict[str, str],
) -> list[Compared]:
    """Each find made at a randomizer location, beside what the spoiler log says it holds.

    A find is matched to its location by its check's goal: the same check makes
    the same goal. Finds made elsewhere, as by a fight, are left out.

    Beating a boss gives two things in one find: what the boss leaves, and the
    dungeon's prize. The log has them as two places, so they are compared as two.
    """
    named = {}
    for location in locations:
        check = location.check()
        if check is not None:
            named[check.goal(graph).name] = location
    compared = []
    for find in finds:
        place = named.get(find.check)
        if place is None or place.name not in spoiler:
            continue
        prize = f"{place.area} - Prize"
        if place.kind != "boss" or prize not in spoiler:
            compared.append(Compared(place, spoiler[place.name], find.items))
            continue
        left = tuple(item for item in find.items if item not in PRIZES)
        won = tuple(item for item in find.items if item in PRIZES)
        compared.append(Compared(place, spoiler[place.name], left))
        compared.append(Compared(replace(place, name=prize), spoiler[prize], won))
    return compared
