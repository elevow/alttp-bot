"""The location table: its shape, its fit with the world graph, and, where the
seeds are, what their ROMs and spoiler logs say is at each place."""

from collections import Counter
from pathlib import Path
from typing import cast

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.castle import CASTLE_CHECKS, ESCAPE_CHECKS, SANCTUARY_CHEST
from alttp_bot.config import load_config
from alttp_bot.emulator import Button, Emulator
from alttp_bot.itemids import ITEM_IDS, ITEM_NAMES, ids_of, item_name
from alttp_bot.locations import (
    HOW,
    KINDS,
    Flag,
    LocationError,
    against_spoiler,
    at,
    by_name,
    item_in_rom,
    load_locations,
    parse_locations,
    read_spoiler,
    spoiler_for,
)
from alttp_bot.opening import OPENING_CHECKS, Check, Find
from alttp_bot.world import Clear, Fighting, Sheltering, Shifting, load_graph

LOCATIONS = load_locations()
NAMED = by_name(LOCATIONS)
SEEDS = sorted(load_config().seeds_dir.glob("*.sfc")) if Path("config.toml").exists() else []
CHEST_TABLE = 0xE96C  # the game's chest table: a room word (top bit: big chest), an item id
CHESTS = 168


def test_every_place_an_item_can_be_is_listed_once() -> None:
    assert len(LOCATIONS) == 216
    assert len(NAMED) == len(LOCATIONS)
    assert Counter(location.kind for location in LOCATIONS) == {
        "chest": 153,
        "standing": 19,
        "npc": 14,
        "big_chest": 11,
        "boss": 10,
        "dash": 3,
        "dig": 2,
        "tablet": 2,
        "pedestal": 1,
        "game": 1,
    }
    assert {location.kind for location in LOCATIONS} <= set(KINDS)


def test_every_region_named_is_in_the_world_graph() -> None:
    regions = set(load_graph().regions)
    assert {location.region for location in LOCATIONS if location.region} <= regions


def test_the_checks_the_bot_makes_are_the_randomizers_locations() -> None:
    checks = {*OPENING_CHECKS, *CASTLE_CHECKS, *ESCAPE_CHECKS, SANCTUARY_CHEST}
    places = {check: at(LOCATIONS, check) for check in checks}
    named = {check: place.name for check, place in places.items() if place is not None}
    assert named == {
        Check("links_house", chest=0): "Link's House",
        Check("secret_passage"): "Link's Uncle",
        Check("secret_passage", chest=0): "Secret Passage",
        Check("castle_cells_1", chest=0): "Hyrule Castle - Map Chest",
        Check("castle_cells_4", chest=0): "Hyrule Castle - Boomerang Chest",
        Check("zelda_cell", chest=0): "Hyrule Castle - Zelda's Cell",
        Check("sewer_secret", chest=0): "Sewers - Secret Room - Left",
        Check("sewer_secret", chest=1): "Sewers - Secret Room - Middle",
        Check("sewer_secret", chest=2): "Sewers - Secret Room - Right",
        Check("sewer_key", chest=0): "Sewers - Dark Cross",
        Check("sanctuary", chest=0): "Sanctuary",
    }
    # The rest are fights, the talk with Zelda and the sanctuary's scene: no item is had there.
    rest = [check for check, place in places.items() if place is None]
    assert all(check.fight or check.go or check.region == "zelda_cell" for check in rest)


def test_each_kind_has_a_way_to_be_had() -> None:
    assert set(HOW) == set(KINDS)
    assert all(location.check() is None for location in LOCATIONS if location.region is None)


def test_where_each_flag_is_read() -> None:
    assert Flag("room", 0x80, 0x10).address() == (0x7EF100, 2)
    assert Flag("overworld", 0x2A).address() == (0x7EF2AA, 1)
    assert Flag("npc", 0, 0x0400).address() == (0x7EF410, 2)
    assert Flag("save", 0x7EF3C6, 1).address() == (0x7EF3C6, 1)
    assert Flag("overworld", 0x2A).set_in(bytes([mm.OVERWORLD_ITEM_TAKEN]))
    assert not Flag("room", 0x80, 0x10).set_in(bytes([0x0F, 0xF0]))
    assert Flag("npc", 0, 0x0400).set_in(bytes([0x00, 0x04]))


class Ram:
    """Memory to read the save data from: zero but for the bytes given."""

    def __init__(self, **values: tuple[int, int, int]) -> None:
        self.bytes: dict[int, int] = {}
        for address, size, value in values.values():
            for offset, byte in enumerate(value.to_bytes(size, "little")):
                self.bytes[address + offset] = byte

    def read(self, address: int, size: int) -> bytes:
        return bytes(self.bytes.get(address + offset, 0) for offset in range(size))


def test_what_stands_in_a_room_is_had_once_taken_before_the_room_is_left() -> None:
    """Issue 41: a room's word is saved as Link leaves it, so for the room he is
    in what has been taken there counts too."""
    tree = NAMED["Lumberjack Tree"]
    assert tree.check() == Check("lumberjack_cave", pick=True)
    word, room, taken = (
        mm.ROOM_FLAGS.address + 2 * 0xE2,
        mm.ROOM.address,
        mm.ROOM_ITEMS_TAKEN.address,
    )

    def had(ram: Ram) -> bool:
        return tree.collected(cast(Emulator, ram))

    assert not had(Ram())
    assert had(Ram(saved=(word, 2, 0x200)))
    assert had(Ram(room=(room, 2, 0xE2), taken=(taken, 1, 0x20)))
    assert not had(Ram(room=(room, 2, 0xE1), taken=(taken, 1, 0x20)))  # another room's
    assert not had(Ram(room=(room, 2, 0xE2), taken=(taken, 1, 0x40)))  # its key, not this


def test_a_chest_is_marked_by_its_slots_bit() -> None:
    for location in LOCATIONS:
        if location.chest is not None:
            assert location.flag == Flag("room", location.room or 0, mm.chest_bit(location.chest))


@pytest.mark.parametrize(
    ("entry", "problem"),
    [
        ('kind = "pot"\nflag = ["npc", 1]', "kind is one of"),
        ('kind = "chest"\nflag = ["npc", 1]', "a chest has a slot"),
        ('kind = "chest"\nchest = 1\nroom = 5\nflag = ["room", 5, 0x10]', "slot's bit"),
        ('kind = "npc"\nflag = ["room", 5]', "a room flag has 2 numbers"),
        ('kind = "npc"\nflag = ["npc", 1]\ncolour = "red"', "not known"),
        ('kind = "standing"\nflag = ["npc", 1]\nperson = 0x75', "only someone to talk to"),
        ('kind = "npc"\nflag = ["npc", 1]\nperson = 0x75\nescort = "x"', "brought home"),
        ('kind = "npc"\nflag = ["npc", 1]\nfaces = "north"', "faces is for someone"),
        ('kind = "standing"\nflag = ["npc", 1]\nfaces = "up"', "faces is for someone"),
        (
            'kind = "npc"\nflag = ["npc", 1]\nfirst = [{fight = []}]',
            "only a chest or a standing item has",
        ),
        ('kind = "dig"\nregion = "house_yard"\nflag = ["npc", 1]\nfaces = "up"', "dig"),
        (
            'kind = "chest"\nchest = 0\nroom = 5\nflag = ["room", 5, 0x10]\nfirst = [{wait = 0}]',
            "wait takes only",
        ),
    ],
)
def test_a_table_that_is_wrong_is_refused(entry: str, problem: str) -> None:
    text = f'[[locations]]\nname = "X"\narea = "Y"\naddress = 1\n{entry}\n'
    with pytest.raises(LocationError, match=problem):
        parse_locations(text)


def test_the_big_key_chest_of_the_eastern_palace_is_opened_after_its_puzzle() -> None:
    """Issue 29: the chest shows once the room's enemies are dead and Link stands on
    the switch under the room's middle pot."""
    chest = by_name(load_locations())["Eastern Palace - Big Key Chest"]
    check = chest.check()
    assert check is not None and check.region == "palace_big_key"
    assert check.first == (
        Fighting(),
        Clear((4480, 5840)),
        Shifting((4480, 5880), Button.UP, far=48),
    )


def test_what_is_dug_up_says_where_link_stands_and_faces() -> None:
    check = by_name(load_locations())["Flute Spot"].check()
    assert check is not None and check.dig and check.region == "flute_grove"
    assert check.stands is not None and check.faces == "left"


def test_the_east_of_the_mountain_and_the_ether_tablet_have_their_checks() -> None:
    """Issue 66."""
    lower = {f"Paradox Cave Lower - {end}" for end in ("Far Left", "Left", "Right", "Far Right")}
    for name in lower | {"Paradox Cave Lower - Middle"}:
        check = NAMED[name].check()
        assert check is not None and check.region == "paradox_lower" and check.chest is not None
    for slot, side in enumerate(("Left", "Right")):
        assert NAMED[f"Paradox Cave Upper - {side}"].check() == Check("paradox_upper", chest=slot)
    assert NAMED["Spiral Cave"].check() == Check("spiral_cave", chest=0)
    tablet = NAMED["Ether Tablet"].check()
    assert tablet == Check("hera_grounds", read=True, stands=(1712, 80), faces="up")
    assert (
        tablet.goal(load_graph()).name == "read the tablet in the ground before the Tower of Hera"
    )


def test_the_old_man_is_brought_home_and_the_rest_of_the_mountain_picked_up() -> None:
    """Issue 66."""
    graph = load_graph()
    check = NAMED["Old Man"].check()
    assert check == Check("old_man_cave", person=0xAD, escort="old_man_home")
    goal = check.goal(graph)
    assert goal.lasting and goal.name == "bring the old man to the old man's home"
    assert NAMED["Spectacle Rock Cave"].check() == Check("spectacle_cave", pick=True)
    assert NAMED["Spectacle Rock"].check() == Check("spectacle_rock", pick=True)


def test_the_tower_chest_shows_once_its_room_is_fought() -> None:
    check = by_name(load_locations())["Castle Tower - Room 03"].check()
    assert check is not None and check.region == "tower_chest" and check.first == (Fighting(),)


def test_the_cannonball_chest_is_reached_from_nook_to_nook_up_the_hall() -> None:
    """Issue 61: the way to the chest is up the hall the balls roll down, and
    walked straight it is knocked back until the action runs out of time."""
    check = by_name(load_locations())["Eastern Palace - Cannonball Chest"].check()
    assert check is not None and check.region == "palace_hall"
    (hall,) = check.first
    assert isinstance(hall, Sheltering)
    assert hall.refuges[-1] == (4848, 5768) and hall.lanes == (4872, 4888)


def test_item_names_go_both_ways() -> None:
    assert item_name(0x12) == "Lamp"
    assert 0x66 not in ITEM_NAMES and item_name(0x66) == "item 66"
    assert ids_of("Lamp:1") == {0x12}
    # What the ROM holds, and what the game hands over for it.
    assert ids_of("ProgressiveGlove:1") == {0x61, ITEM_IDS["PowerGlove"], ITEM_IDS["TitansMitt"]}
    assert {0x64, 0x65} <= ids_of("ProgressiveBow")
    with pytest.raises(KeyError):
        ids_of("Banana")


# --- against the seeds, where they are ---

needs_seeds = pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")


@needs_seeds
@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: seed.stem.rsplit("_", 1)[-1])
def test_a_seeds_rom_holds_what_its_spoiler_log_says_at_every_place(seed: Path) -> None:
    if not spoiler_for(seed).exists():
        pytest.skip(f"no spoiler log beside {seed.name}")
    spoiler = read_spoiler(spoiler_for(seed))
    rom = seed.read_bytes()
    prizes = {name for name in spoiler if name.endswith(" - Prize")}
    assert set(spoiler) - prizes == set(NAMED)
    wrong = {
        name: (item, item_name(item_in_rom(NAMED[name], rom)))
        for name, item in spoiler.items()
        if name in NAMED and item_in_rom(NAMED[name], rom) not in ids_of(item)
    }
    assert wrong == {}


@needs_seeds
def test_each_chests_room_and_slot_are_the_chest_tables() -> None:
    rom = SEEDS[0].read_bytes()
    rom = rom[len(rom) % 0x8000 :]
    rooms: dict[int, list[int]] = {}
    for entry in range(CHESTS):
        place = CHEST_TABLE + 3 * entry
        word = rom[place] | rom[place + 1] << 8
        rooms.setdefault(word & 0x7FFF, []).append(place + 2)
        location = next((each for each in LOCATIONS if each.address == place + 2), None)
        if location is not None:
            assert location.room == word & 0x7FFF
            assert (location.kind == "big_chest") == bool(word & 0x8000)
    for location in LOCATIONS:
        if location.chest is not None:
            assert location.room is not None
            assert rooms[location.room].index(location.address) == location.chest


def test_what_the_bot_got_is_set_beside_the_spoiler_log() -> None:
    graph = load_graph()
    house = Check("links_house", chest=0).goal(graph).name
    uncle = Check("secret_passage").goal(graph).name
    finds = [
        Find(house, "room 0104", {"bottles": (0, 1)}, (ITEM_IDS["BottleWithGreenPotion"],)),
        Find(uncle, "room 0055", {"rupees": (0, 1)}, (ITEM_IDS["FiveRupees"],)),
        Find("fight what is in the room", "room 0072", {"keys": (0, 1)}, ()),
    ]
    spoiler = {"Link's House": "BottleWithGreenPotion", "Link's Uncle": "OneRupee"}
    compared = against_spoiler(finds, LOCATIONS, graph, spoiler)
    assert [(each.location.name, each.agrees) for each in compared] == [
        ("Link's House", True),
        ("Link's Uncle", False),
    ]
    assert str(compared[1]) == (
        "DIFFERS  Link's Uncle: got FiveRupees, the spoiler log says OneRupee"
    )


def test_a_dungeons_own_key_may_be_handed_over_as_the_plain_one() -> None:
    """On seeds dMEp8a7xG1 and Rv2lBbp2Gl the cage in the Tower of Hera gave a plain key."""
    graph = load_graph()
    cage = by_name(LOCATIONS)["Tower of Hera - Basement Cage"].check()
    assert cage is not None
    find = Find(cage.goal(graph).name, "room 0087", {"keys": (0, 1)}, (ITEM_IDS["Key"],))
    for said, agrees in (("KeyP3", True), ("KeyP1", False), ("BigKeyP3", False)):
        spoiler = {"Tower of Hera - Basement Cage": said}
        assert [each.agrees for each in against_spoiler([find], LOCATIONS, graph, spoiler)] == [
            agrees
        ]


def test_a_bosss_item_and_its_dungeons_prize_are_two_places_in_the_log() -> None:
    """On seed Rv2lBbp2Gl the nightly took the crystal for a second item from the boss."""
    graph = load_graph()
    boss = by_name(LOCATIONS)["Eastern Palace - Boss"].check()
    assert boss is not None
    spoiler = {
        "Eastern Palace - Boss": "BottleWithGreenPotion",
        "Eastern Palace - Prize": "Crystal3",
    }

    def compared(*items: str) -> list[tuple[str, bool]]:
        find = Find(boss.goal(graph).name, "overworld 1E", {}, tuple(ITEM_IDS[i] for i in items))
        found = against_spoiler([find], LOCATIONS, graph, spoiler)
        return [(each.location.name, each.agrees) for each in found]

    def both(boss: bool, prize: bool) -> list[tuple[str, bool]]:
        return [("Eastern Palace - Boss", boss), ("Eastern Palace - Prize", prize)]

    assert compared("BottleWithGreenPotion", "Crystal") == both(True, True)
    assert compared("BottleWithGreenPotion", "PendantOfCourage") == both(True, False)
    assert compared("BottleWithGreenPotion") == both(True, False)
    assert compared("Lamp", "Crystal") == both(False, True)
    assert compared("BottleWithGreenPotion", "Lamp", "Crystal") == both(False, True)
