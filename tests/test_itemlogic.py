"""The item logic: the randomizer's helpers, its rules, and the spheres they give,
checked against the playthroughs of the spoiler logs where seeds are at hand."""

from pathlib import Path

import pytest

from alttp_bot.config import load_config
from alttp_bot.itemlogic import (
    Inventory,
    LogicError,
    load_logic,
    parse_logic,
    read_seed,
    spheres,
    unlisted,
)
from alttp_bot.locations import load_locations, spoiler_for

LOGIC = load_logic()
ESCAPE = {
    "Link's Uncle",
    "Secret Passage",
    "Hyrule Castle - Boomerang Chest",
    "Hyrule Castle - Map Chest",
    "Hyrule Castle - Zelda's Cell",
    "Sewers - Dark Cross",
}


# --- the helpers ---


def test_gloves_lift_rocks_and_two_lift_dark_ones() -> None:
    assert not Inventory().can_lift_rocks()
    assert Inventory(["ProgressiveGlove"]).can_lift_rocks()
    assert not Inventory(["ProgressiveGlove"]).can_lift_dark_rocks()
    assert Inventory(["ProgressiveGlove"] * 2).can_lift_dark_rocks()
    assert Inventory(["TitansMitt"]).can_lift_dark_rocks()


def test_swords_count_up_from_uncles() -> None:
    assert Inventory(["UncleSword"]).has_sword()
    assert not Inventory(["UncleSword"]).has_sword(2)
    assert Inventory(["UncleSword", "ProgressiveSword"]).has_sword(2)
    assert Inventory(["MasterSword"]).has_sword(2)
    assert not Inventory(["MasterSword"]).has_sword(3)


def test_silver_arrows_need_a_bow() -> None:
    assert not Inventory(["SilverArrowUpgrade"]).can_shoot_arrows(2)
    assert Inventory(["SilverArrowUpgrade", "ProgressiveBow"]).can_shoot_arrows(2)
    assert Inventory(["ProgressiveBow"] * 2).can_shoot_arrows(2)
    assert not Inventory(["ProgressiveBow"]).can_shoot_arrows(2)


def test_magic_grows_with_bottles_and_upgrades() -> None:
    assert not Inventory().can_extend_magic(2)
    assert Inventory(["Bottle"]).can_extend_magic(2)
    assert Inventory(["HalfMagic"]).can_extend_magic(2)
    assert not Inventory(["HalfMagic"]).can_extend_magic(3)
    assert Inventory(["HalfMagic", "BottleWithBee"]).can_extend_magic(4)


def test_health_counts_pieces_as_quarters() -> None:
    hearts = Inventory(["BossHeartContainer"] * 3 + ["PieceOfHeart"] * 4)
    assert hearts.has_health(4)
    assert not hearts.has_health(5)


# --- the rules ---


def test_the_logic_has_every_place_the_location_database_has() -> None:
    assert {location.name for location in load_locations()} <= set(LOGIC.rules)


def test_the_logic_holds_the_randomizers_events() -> None:
    assert LOGIC.events["Zelda"] == "RescueZelda"
    assert LOGIC.events["Ganon"] == "Triforce"


def test_at_the_start_only_the_escape_is_open() -> None:
    reach = LOGIC.reachable(Inventory(["UncleSword"]))
    assert reach >= ESCAPE
    assert "Sanctuary" not in reach  # it takes the sewer key
    assert "Link's House" not in reach  # it takes Zelda's rescue
    assert reach - ESCAPE <= {"Pyramid Bottle", "Waterfall Bottle"}


def test_with_the_sewer_key_zelda_is_rescued() -> None:
    have = Inventory(["UncleSword", "KeyH2"])
    assert LOGIC.can_have("Sanctuary", have)
    assert LOGIC.can_have("Zelda", have)
    have.add("RescueZelda")
    reach = LOGIC.reachable(have)
    assert {"Link's House", "Sahasrahla's Hut - Left", "Eastern Palace - Compass Chest"} <= reach
    assert "Eastern Palace - Boss" not in reach


def test_the_eastern_palace_boss_takes_a_bow_a_lamp_and_its_big_key() -> None:
    have = ["UncleSword", "RescueZelda", "ProgressiveBow", "Lamp", "BigKeyP1"]
    assert LOGIC.can_have("Eastern Palace - Boss", Inventory(have))
    for missing in ("ProgressiveBow", "Lamp", "BigKeyP1"):
        less = Inventory(item for item in have if item != missing)
        assert not LOGIC.can_have("Eastern Palace - Boss", less), missing


def test_where_things_are_can_change_the_answer() -> None:
    # Misery Mire opens with the medallion the seed asks for, which is known only
    # from where it is placed.
    have = Inventory(
        ["UncleSword", "ProgressiveSword", "RescueZelda", "OcarinaActive", "TitansMitt"]
        + ["MoonPearl", "Hookshot", "ProgressiveArmor", "KeyD6"]
        + ["BossHeartContainer"] * 12
        + ["Bombos", "Ether", "Quake"]
    )
    assert LOGIC.can_have("Mire Shed - Left", have)
    place = "Misery Mire - Main Lobby"
    assert not LOGIC.can_have(place, have, {})
    assert LOGIC.can_have(place, have, {"Misery Mire Medallion": "Ether"})


def test_a_logic_file_that_names_what_is_not_there_is_refused() -> None:
    with pytest.raises(LogicError, match="no region"):
        parse_logic('[[regions]]\nname = "A"\nenter = "region(\'B\')"\n')
    with pytest.raises(LogicError, match="no helper"):
        parse_logic('[[regions]]\nname = "A"\n[regions.locations]\n"X" = "can_teleport"\n')
    with pytest.raises(LogicError, match="two regions"):
        text = '[[regions]]\nname = "{0}"\n[regions.locations]\n"X" = "true"\n'
        parse_logic(text.format("A") + text.format("B"))


def test_spheres_play_a_placement_out_round_by_round() -> None:
    placement = {
        "Link's Uncle": "Lamp",
        "Sewers - Dark Cross": "KeyH2",
        "Sanctuary": "KeyP1",
        "Zelda": "RescueZelda",
        "Link's House": "PegasusBoots",
        "Library": "BookOfMudora",
    }
    got = spheres(LOGIC, placement, ["UncleSword"], placement)
    # Zelda is had with the Sanctuary, and that round found only her and a key,
    # which the randomizer's numbering does not count: the round after has its number.
    assert got == {
        "Link's Uncle": 1,
        "Sewers - Dark Cross": 1,
        "Sanctuary": 2,
        "Zelda": 2,
        "Link's House": 2,
        "Library": 3,
    }


def test_the_unlisted_items_are_keys_maps_compasses_and_zelda() -> None:
    assert all(unlisted(item) for item in ("KeyH2", "MapP1", "CompassD7", "RescueZelda"))
    assert not any(unlisted(item) for item in ("BigKeyP1", "Lamp", "Crystal3"))


# --- against the seeds' spoiler logs, where they are ---

SEEDS = sorted(load_config().seeds_dir.glob("*.sfc")) if Path("config.toml").exists() else []
LOGGED = [seed for seed in SEEDS if spoiler_for(seed).is_file()]


@pytest.mark.skipif(not LOGGED, reason="no randomizer seeds with spoiler logs")
@pytest.mark.parametrize("seed", LOGGED, ids=lambda seed: seed.stem.rsplit("_", 1)[-1])
def test_the_spheres_match_the_spoiler_logs_playthrough(seed: Path) -> None:
    logged = read_seed(spoiler_for(seed), LOGIC)
    # The randomizer's playthrough also collects the small keys and Zelda, unlisted.
    keys = [place for place, item in logged.placement.items() if item.startswith("Key")]
    places = set(logged.playthrough) | {*keys, "Zelda"}
    got = spheres(LOGIC, logged.placement, logged.start, places & set(LOGIC.rules))
    assert logged.playthrough
    assert {place: got.get(place) for place in logged.playthrough} == logged.playthrough
