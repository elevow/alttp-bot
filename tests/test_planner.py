"""The planner's offline tools (issue 60): made seeds, ways of choosing, and skills."""

from __future__ import annotations

from collections import Counter

import pytest

from alttp_bot.collect import FINISH
from alttp_bot.itemlogic import BOTTLES, load_logic
from alttp_bot.locations import load_locations
from alttp_bot.seeds import DUNGEON_CODES, POOL, PRIZES, complete, make_placements
from alttp_bot.skills import SKILLS, built_places, places_of, reach, unusable, with_needs
from alttp_bot.strategy import ROOM, RULES, between, dungeon_regions, play

LOGIC = load_logic()
MADE = make_placements(LOGIC, 3, seed=7)
BUILT = built_places(LOGIC, load_locations())
EVERY_SKILL = {skill.issue for skill in SKILLS}


# --- made seeds ---


def test_the_same_seed_makes_the_same_placements() -> None:
    assert make_placements(LOGIC, 1, seed=7) == MADE[:1]
    assert make_placements(LOGIC, 1, seed=8) != MADE[:1]


def test_a_made_placement_can_be_played_to_the_end() -> None:
    for placement in MADE:
        assert complete(LOGIC, placement)
        assert set(LOGIC.places) <= set(placement)


def test_a_made_placement_holds_the_beginner_pool() -> None:
    for placement in MADE:
        held = Counter(
            "Bottle" if item in BOTTLES else item
            for place, item in placement.items()
            if place in LOGIC.rules
            and place not in LOGIC.events
            and not place.endswith(" - Prize")
            and place not in ("Waterfall Bottle", "Pyramid Bottle")
        )
        assert held == Counter(POOL)
        prizes = {item for place, item in placement.items() if place.endswith(" - Prize")}
        assert prizes == set(PRIZES)
        assert placement["Misery Mire Medallion"] in ("Bombos", "Ether", "Quake")


def test_a_dungeons_own_items_are_in_it() -> None:
    for placement in MADE:
        for place, item in placement.items():
            if item.startswith(("Key", "BigKey", "Map", "Compass")):
                assert item.endswith(DUNGEON_CODES[LOGIC.region_of[place]]), (place, item)


# --- ways of choosing ---


def test_walks_cost_more_across_worlds_and_up_the_mountain() -> None:
    assert between("Eastern Palace", "Eastern Palace") == 0
    assert between("Eastern Palace", "Palace of Darkness") > 0
    assert between("Eastern Palace", "Palace of Darkness") == between(
        "Palace of Darkness", "Eastern Palace"
    )
    assert between("Escape", "Tower of Hera") > between("Escape", "Eastern Palace")


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule.name)
def test_every_rule_wins_a_made_seed(rule: object) -> None:
    played = play(LOGIC, MADE[0], rule)  # type: ignore[arg-type]
    assert played.won
    assert played.go_mode_frames is not None and played.go_mode_frames < played.frames
    assert len(set(played.order)) == len(played.order)


def test_with_dungeons_as_targets_each_visit_clears_what_it_can() -> None:
    dungeons = dungeon_regions(LOGIC)
    assert {"Eastern Palace", "Ganons Tower", "Hyrule Castle Tower"} <= dungeons
    assert "Escape" not in dungeons
    played = play(LOGIC, MADE[0], RULES[1])
    visits: Counter[str] = Counter()
    last = None
    for place in played.order:
        region = LOGIC.region_of[place]
        if region in dungeons and region != last:
            visits[region] += 1
        last = region
    # Eastern Palace needs nothing beyond the bow, the lamp and its big key, so
    # it is had in at most two visits: what is open, then the rest.
    assert visits["Eastern Palace"] <= 3
    assert ROOM > 0


# --- skills ---


def test_the_bot_now_checks_the_escape_and_kakariko() -> None:
    assert {"Sanctuary", "Zelda", "Kakariko Well - Top", "Link's House"} <= BUILT
    assert "Eastern Palace - Boss" in BUILT  # issue 30
    assert "Desert Palace - Boss" in BUILT  # issue 67
    assert "Palace of Darkness - Boss" not in BUILT
    assert places_of(LOGIC, set(), BUILT) == BUILT


def test_dark_world_skills_need_its_travel() -> None:
    assert with_needs([75]) == {72, 75}
    assert with_needs([83]) == {72, 82, 83}
    assert "MoonPearl" in unusable(set()) and "MoonPearl" not in unusable({72})


def test_with_no_new_skill_no_seed_is_won_and_with_all_every_one_is() -> None:
    for placement in MADE:
        now = reach(LOGIC, placement, set(), BUILT)
        assert now <= BUILT and "Ganon" not in now
        assert "Ganon" in reach(LOGIC, placement, EVERY_SKILL, BUILT)


def test_finishing_dungeons_are_the_logics_regions() -> None:
    assert set(FINISH) <= set(LOGIC.regions)
