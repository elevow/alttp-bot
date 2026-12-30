"""The collect loop's choosing, go-mode and progress, without the game; and the loop
played on the seeds' whole placements, where seeds are at hand."""

from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.collect import (
    BOMBS,
    DUNGEONS,
    ESCAPE_TARGETS,
    POT_KEYS,
    PRIZE_WORTH,
    RACE_AREA,
    SIGHTS,
    START,
    SWITCHES,
    Collecting,
    Option,
    Progress,
    Target,
    all_targets,
    choose,
    collect,
    fights_first,
    finishing,
    go_mode,
    inventory,
    item_found,
    on_the_way,
    options,
    place_targets,
    simulate,
    together,
)
from alttp_bot.config import load_config
from alttp_bot.emulator import WRAM_START, Emulator
from alttp_bot.goals import FAIRY, PRIZE_LEFT, Goal, Handling, Kit, Look, Seeing
from alttp_bot.itemids import ITEM_IDS
from alttp_bot.itemlogic import Inventory, load_logic, read_seed
from alttp_bot.locations import load_locations, spoiler_for
from alttp_bot.opening import Check, Find
from alttp_bot.tiles import TileReader
from alttp_bot.world import Blocked, Plan, load_graph, parse_graph
from dumps import HOUSE_VALUES, state, wram

LOGIC = load_logic()
LOCATIONS = {location.name: location for location in load_locations()}

# Three parts of a room in a row; the way from b to c goes one way only.
GRAPH = parse_graph(
    """
format = "alttp-bot graph 1"
[regions.a]
place = "room 0001"
anchor = [16, 16]
[regions.b]
place = "room 0001"
anchor = [64, 16]
[regions.c]
place = "room 0001"
anchor = [112, 16]
[[edges]]
from = "a"
to = "b"
by = "walk"
frames = 100
[[edges]]
from = "b"
to = "a"
by = "walk"
frames = 100
[[edges]]
from = "b"
to = "c"
by = "walk"
frames = 100
"""
)


def target(region: str, worth: float = 1.0) -> Target:
    return Target(f"chest in {region}", Check(region, chest=0), worth=worth)


# --- what Link has ---


def test_a_plain_key_is_named_for_the_dungeon_it_was_found_in() -> None:
    cell = LOCATIONS["Hyrule Castle - Zelda's Cell"]
    assert item_found((ITEM_IDS["Key"],), cell) == "KeyH2"
    assert (
        item_found((ITEM_IDS["BigKey"],), LOCATIONS["Eastern Palace - Big Key Chest"]) == "BigKeyP1"
    )
    assert item_found((ITEM_IDS["KeyH2"],), cell) == "KeyH2"
    assert item_found((ITEM_IDS["Key"],), LOCATIONS["Link's House"]) == "Key"
    assert item_found((ITEM_IDS["Lamp"],), cell) == "Lamp"
    assert item_found((), cell) == "Nothing"


def test_the_bonk_rocks_wait_for_the_boots() -> None:
    """Issue 40: the cave's chest is a target once the boots are had, and not before."""
    named = {target.name: target for target in place_targets(LOCATIONS.values())}
    assert named["Pegasus Rocks"].check == Check("bonk_cave", chest=0)
    known = {**LOGIC.events, "Link's House": "PegasusBoots"}
    without = LOGIC.reachable(inventory(["Zelda"], known), known)
    with_boots = LOGIC.reachable(inventory(["Zelda", "Link's House"], known), known)
    assert "Pegasus Rocks" not in without and "Pegasus Rocks" in with_boots


def test_the_lumberjacks_tree_waits_for_agahnim_and_the_boots() -> None:
    """Issue 41: what stands in the cave under the tree is a target once Agahnim
    is beaten and the boots are had, and not before."""
    named = {target.name: target for target in place_targets(LOCATIONS.values())}
    assert named["Lumberjack Tree"].check == Check("lumberjack_cave", pick=True)
    known = {**LOGIC.events, "Link's House": "PegasusBoots"}
    for had in (["Zelda", "Link's House"], ["Zelda", "Agahnim"]):
        assert "Lumberjack Tree" not in LOGIC.reachable(inventory(had, known), known)
    both = inventory(["Zelda", "Agahnim", "Link's House"], known)
    assert "Lumberjack Tree" in LOGIC.reachable(both, known)


def test_what_is_across_deep_water_waits_for_the_flippers() -> None:
    """Issue 91: Zora's Ledge, the two chests behind the waterfall and the hobo are
    targets once the flippers are had, and there is no way to them before."""
    named = {target.name: target for target in place_targets(LOCATIONS.values())}
    checks = {
        "Zora's Ledge": Check("zoras_ledge", pick=True, stands=(944, 608)),
        "Waterfall Fairy - Left": Check("falls_cave", chest=0),
        "Waterfall Fairy - Right": Check("falls_cave", chest=1),
        "Hobo": LOCATIONS["Hobo"].check(),
    }
    assert {name: named[name].check for name in checks} == checks
    known = {**LOGIC.events, "Link's House": "Flippers"}
    without = LOGIC.reachable(inventory(["Zelda"], known), known)
    with_them = LOGIC.reachable(inventory(["Zelda", "Link's House"], known), known)
    assert not without & set(checks) and set(checks) <= with_them
    graph = load_graph()
    have = ["zelda_rescued", "gloves", "bombs", "boots", "sword"]
    for name, check in checks.items():
        assert check is not None
        assert isinstance(graph.route("links_house", check.region, have), Blocked), name
        there = graph.route("links_house", check.region, [*have, "flippers"])
        back = graph.route(check.region, "links_house", [*have, "flippers"])
        assert isinstance(there, Plan) and isinstance(back, Plan), name


def test_death_mountain_waits_for_the_glove_and_the_lamp_and_its_rock_for_the_mirror() -> None:
    """Issue 66."""
    named = {target.name for target in place_targets(LOCATIONS.values())}
    cave, rock = {"Old Man", "Spectacle Rock Cave"}, "Spectacle Rock"
    assert {*cave, rock} <= named
    known = {
        **LOGIC.events,
        "Link's House": "ProgressiveGlove",
        "Sanctuary": "Lamp",
        "Mushroom": "MagicMirror",
    }

    def reach(*had: str) -> set[str]:
        return set(LOGIC.reachable(inventory(["Zelda", *had], known), known))

    assert not cave & reach("Link's House") and not cave & reach("Sanctuary")
    assert cave <= reach("Link's House", "Sanctuary")
    assert rock not in reach("Link's House", "Sanctuary")
    assert rock in reach("Link's House", "Sanctuary", "Mushroom")


def test_the_lost_woods_need_nothing_once_zelda_is_rescued() -> None:
    """Issue 42: the mushroom and what stands in the thieves' hideout are
    picked up, and the logic opens both with nothing."""
    named = {target.name: target for target in place_targets(LOCATIONS.values())}
    assert named["Mushroom"].check == Check("mushroom_patch", pick=True)
    assert named["Lost Woods Hideout"].check == Check("woods_hideout_top", pick=True)
    known = dict(LOGIC.events)
    reach = LOGIC.reachable(inventory(["Zelda"], known), known)
    assert {"Mushroom", "Lost Woods Hideout"} <= reach


class Blank:
    """Save data with nothing in it."""

    def read(self, address: int, size: int) -> bytes:
        return bytes(size)

    def read_many(self, ranges: list[tuple[int, int]]) -> list[bytes]:
        return [bytes(size) for _, size in ranges]


class Ram:
    """Work RAM with some entries set."""

    def __init__(self, values: dict[mm.Entry, int]) -> None:
        self.ram = wram(values)

    def read(self, address: int, size: int) -> bytes:
        start = address - WRAM_START
        return self.ram[start : start + size] if 0 <= start < len(self.ram) else bytes(size)

    def read_many(self, ranges: list[tuple[int, int]]) -> list[bytes]:
        return [self.read(address, size) for address, size in ranges]


TREE_SIGHT = SIGHTS[0]
CANE = ITEM_IDS["CaneOfSomaria"]


def standing(slot: int, x: int, y: int, shows: int) -> dict[mm.Entry, int]:
    """A heart piece's sprite in a slot, at (x, y), drawn as an item, with the
    picture's top left at (1280, 7424)."""
    return {
        mm.CAMERA_X: 1280,
        mm.CAMERA_Y: 7424,
        mm.SPRITE_KIND.at(slot): 0xEB,
        mm.SPRITE_STATE.at(slot): 9,
        mm.SPRITE_X_LOW.at(slot): x & 0xFF,
        mm.SPRITE_X_HIGH.at(slot): x >> 8,
        mm.SPRITE_Y_LOW.at(slot): y & 0xFF,
        mm.SPRITE_Y_HIGH.at(slot): y >> 8,
        mm.SPRITE_SHOWS.at(slot): shows,
    }


def seeing(values: dict[mm.Entry, int], frames: int, vanilla: bool = False) -> Seeing:
    task = Seeing()
    # What the sprite is drawn as is read on its own, not with the rest of the state.
    shown = {entry for entry in values if entry.name.startswith(mm.SPRITE_SHOWS.name)}
    look = Look(
        cast(Emulator, Ram(values)),
        state(
            HOUSE_VALUES | {entry: value for entry, value in values.items() if entry not in shown}
        ),
        None,
        Kit(TileReader(), vanilla=vanilla),
    )
    for _ in range(frames):
        if not task.done:
            task.update(look)
    return task


def test_what_stands_in_sight_is_read_as_it_is_drawn() -> None:
    """Issue 49: the randomizer keeps the item a standing sprite is drawn as
    beside it, once it has been on screen; that is read, and not the seed."""
    task = seeing(standing(4, 1328, 7408, CANE), 3)
    assert task.done and task.problem is None and task.shown == (CANE,)
    out_of_sight = seeing(standing(4, 1328, 7380, CANE), 200)
    assert out_of_sight.problem == "no item stands in sight here"
    not_drawn = seeing(standing(4, 1328, 7424, 0), 200)
    assert not_drawn.problem == "no item stands in sight here"
    vanilla = seeing(standing(4, 1328, 7424, CANE), 3, vanilla=True)
    assert vanilla.problem is not None and "unrandomized" in vanilla.problem


def test_the_lumberjacks_tree_is_seen_from_the_caves_foot_before_agahnim() -> None:
    """Issue 49: the door north of the lumberjacks' house is open from the start
    and leads to the foot of the cave, where the tree's item is in sight."""
    assert TREE_SIGHT.check == Check("lumberjack_cave_foot", see=True)
    assert TREE_SIGHT.sees == "Lumberjack Tree"
    assert TREE_SIGHT.unless == ("agahnim_defeated",)
    graph = load_graph()
    there = graph.route("lumberjacks", "lumberjack_cave_foot", frozenset({"zelda_rescued"}))
    back = graph.route("lumberjack_cave_foot", "lumberjacks", frozenset({"zelda_rescued"}))
    assert isinstance(there, Plan) and [edge.by for edge in there.edges] == ["entrance"]
    assert isinstance(back, Plan) and [edge.by for edge in back.edges] == ["door"]


def test_what_the_tree_was_seen_to_hold_is_kept_and_it_is_not_looked_at_again(
    tmp_path: Path,
) -> None:
    graph = load_graph()
    path = tmp_path / "seed.json"
    work = Collecting(LOGIC, graph, (TREE_SIGHT,), LOCATIONS, Progress("abc"), store=path)
    rescued = Look(cast(Emulator, Blank()), state(progress=2), None, Kit(TileReader(), graph))
    assert work.open_targets(rescued)[0] == [TREE_SIGHT]
    vanilla = Look(rescued.emulator, rescued.state, None, Kit(TileReader(), graph, vanilla=True))
    assert work.open_targets(vanilla)[0] == []
    beaten = Look(rescued.emulator, state(progress=3), None, rescued.kit)
    assert work.open_targets(beaten)[0] == []

    seen = TREE_SIGHT.check.goal(graph).name
    work.finds.made.append(Find(seen, "room 00E2", {}, (CANE,)))
    work.note_finds()
    assert work.progress.seen == {"Lumberjack Tree": "CaneOfSomaria"}
    assert Progress.load(path, "abc").seen == work.progress.seen
    assert work.open_targets(rescued)[0] == []
    # After a crash, what was seen is still known, and it is not looked at again.
    again = Collecting(LOGIC, graph, (TREE_SIGHT,), LOCATIONS, Progress.load(path, "abc"))
    assert again.open_targets(rescued)[0] == []


def test_the_bottle_merchant_is_open_only_once_link_holds_his_price() -> None:
    """Issue 58: he is talked to in Kakariko, and not among the townsfolk at
    random, and what he sells is bought only with 100 rupees in hand."""
    graph = load_graph()
    (merchant,) = place_targets([LOCATIONS["Bottle Merchant"]])
    assert merchant.check == Check("kakariko", person=0x75, stands=(384, 1888))
    assert merchant.price == 100
    assert merchant.check.goal(graph).name == "talk to the bottle merchant in Kakariko Village"
    work = Collecting(LOGIC, graph, [merchant], LOCATIONS, Progress("abc"))
    kit = Kit(TileReader(), graph)

    def holding(rupees: int) -> Look:
        return Look(cast(Emulator, Blank()), state(progress=2, rupees=rupees), None, kit)

    assert work.open_targets(holding(99))[0] == []
    assert work.open_targets(holding(100))[0] == [merchant]
    assert work.open_targets(holding(300))[0] == [merchant]


def test_the_library_and_the_race_prize_are_looked_at_from_where_they_are_in_sight() -> None:
    """Issue 59: the library's item is seen from its door, and the race game's
    from the field below the course; neither takes anything but the escape."""
    graph = load_graph()
    sights = {target.sees: target for target in SIGHTS}
    assert sights["Library"].check == Check("library", see=True)
    assert sights["Maze Race"].check == Check("race_field", see=True)
    rescued = frozenset({"zelda_rescued"})
    for region in ("library", "race_field"):
        assert isinstance(graph.route("kakariko_south", region, rescued), Plan), region
        assert isinstance(graph.route(region, "kakariko_south", rescued), Plan), region


def test_the_race_prize_is_had_only_once_seen_to_be_an_item_not_minor() -> None:
    """Issue 59: the way in is through the quarreling brothers' wall, with a bomb,
    so the prize is gone for only when it is worth it."""
    graph = load_graph()
    (race,) = place_targets([LOCATIONS["Maze Race"]])
    assert race.check == Check("race_ledge", pick=True)
    route = graph.route("kakariko_south", "race_ledge", frozenset({"zelda_rescued", "bombs"}))
    assert isinstance(route, Plan)
    assert [edge.target for edge in route.edges] == [
        "brothers_east",
        "brothers_west",
        "race_front",
        "race_ledge",
    ]
    no_bombs = graph.route("kakariko_south", "race_ledge", frozenset({"zelda_rescued"}))
    assert not isinstance(no_bombs, Plan)

    kit = Kit(TileReader(), graph)
    look = Look(cast(Emulator, Blank()), state(progress=2), None, kit)
    for seen, open_ in (
        (None, False),
        ("PieceOfHeart", False),
        ("TwentyRupees", False),
        ("PegasusBoots", True),
        ("ProgressiveSword", True),
    ):
        progress = Progress("abc", seen={} if seen is None else {"Maze Race": seen})
        work = Collecting(LOGIC, graph, [race], LOCATIONS, progress)
        assert (work.open_targets(look)[0] == [race]) is open_, seen


def test_the_tree_is_seen_on_the_way_past_before_the_lost_woods() -> None:
    """Issue 49: the lumberjacks are on the way to the woods, so the look is
    taken first."""
    graph = load_graph()
    named = {target.name: target for target in place_targets(LOCATIONS.values())}
    open_ = [named["Mushroom"], named["Lost Woods Hideout"], TREE_SIGHT]
    for here in ("kakariko", "lumberjacks"):
        best = choose(options(graph, here, open_, frozenset({"zelda_rescued", "sword"})))
        assert best is not None and best.target is TREE_SIGHT, here


def test_on_the_unrandomized_game_the_mushroom_is_had_once_link_holds_it() -> None:
    """Issue 42: only a seed flags the mushroom's place, so on the unrandomized
    game it is read from the mushroom in Link's hands."""
    mushroom = LOCATIONS["Mushroom"]
    work = Collecting(
        LOGIC, load_graph(), place_targets([mushroom]), {mushroom.name: mushroom}, Progress("x")
    )
    for vanilla, held, had in ((True, 0, False), (True, 1, True), (False, 1, False)):
        kit = Kit(TileReader(), vanilla=vanilla)
        look = Look(cast(Emulator, Blank()), state(powder=held), None, kit)
        assert (mushroom.name in work.had(look)) is had, (vanilla, held)


def test_the_inventory_is_the_start_and_what_the_places_had_hold() -> None:
    placement = {"Link's House": "Lamp", "Sanctuary": "Hookshot"}
    have = inventory(["Link's House"], placement)
    assert have.has("Lamp") and not have.has("Hookshot")
    assert have.has("UncleSword") and have.has_health(3)


# --- choosing ---


def test_the_most_worth_for_the_time_is_chosen() -> None:
    near, far = target("a"), target("b", worth=1.5)
    assert choose([Option(near, 0), Option(far, 1000)]) == Option(near, 0)
    assert choose([Option(near, 0), Option(far, 100)]) == Option(far, 100)
    assert choose([]) is None


def test_what_strands_others_comes_last() -> None:
    options_ = [Option(target("c"), 0, strands=1), Option(target("a"), 9000)]
    best = choose(options_)
    assert best is not None and best.target.check.region == "a"


def test_what_is_marked_last_waits_for_everything_else() -> None:
    end = Target("the end", Check("a", go=True), worth=5.0, last=True)
    assert choose([Option(end, 0), Option(target("b"), 9000, strands=3)]) == Option(
        target("b"), 9000, strands=3
    )
    assert choose([Option(end, 0)]) == Option(end, 0)


def test_options_have_the_walk_and_what_they_would_strand() -> None:
    open_ = [target("a"), target("b"), target("c")]
    found = {
        option.target.check.region: option for option in options(GRAPH, "b", open_, frozenset())
    }
    assert found["b"].frames == 0 and found["b"].strands == 0
    assert found["a"].frames == 100 and found["a"].strands == 0
    # From c, nothing else can be walked to.
    assert found["c"].frames == 100 and found["c"].strands == 2
    best = choose(list(found.values()))
    assert best is not None and best.target.check.region == "b"


def test_with_one_key_the_rats_come_before_the_sewers_secret_room() -> None:
    """Issue 56: on seed 5yoA64E4Mm Link stood in the sewers' key room with one
    key, and went for the secret room, two locked doors on. Counted, the one key
    reaches the rats, whose key opens the second door."""
    graph = load_graph()
    places = {each.name: each for each in place_targets(load_locations())}
    rats = next(each for each in ESCAPE_TARGETS if each.name == "sewer rats")
    open_ = [places["Sewers - Secret Room - Left"], rats]
    have = frozenset({"small_key", "bombs", "lamp"})

    def reached(keys: int | None) -> list[str]:
        return [option.target.name for option in options(graph, "sewer_key", open_, have, keys)]

    assert reached(1) == ["sewer rats"]
    assert reached(2) == ["Sewers - Secret Room - Left", "sewer rats"]
    assert reached(None) == ["Sewers - Secret Room - Left", "sewer rats"]  # as it was
    # From the rats' room, with their key, the secret room is next.
    assert [o.target.name for o in options(graph, "sewer_water_2", open_, have, 1)] == [
        "Sewers - Secret Room - Left",
        "sewer rats",
    ]


def test_what_cannot_be_walked_to_is_no_option() -> None:
    found = options(GRAPH, "c", [target("a"), target("c")], frozenset())
    assert [option.target.check.region for option in found] == ["c"]


# --- go-mode ---

EVERYTHING = Inventory(
    [*START, "ProgressiveSword", "ProgressiveSword", "ProgressiveGlove", "ProgressiveGlove"]
    + ["MoonPearl", "Lamp", "Hookshot", "Hammer", "FireRod", "IceRod", "ProgressiveBow"]
    + ["ProgressiveBow", "MagicMirror", "OcarinaActive", "Flippers", "PegasusBoots"]
    + ["CaneOfSomaria", "Cape", "ProgressiveArmor", "BookOfMudora", "Bottle", "Bottle"]
    + ["HalfMagic", "Bombos", "Ether", "Quake", "BossHeartContainer"] * 1
    + ["HeartContainer"] * 9
    + [f"Crystal{n}" for n in range(1, 8)]
    + ["PendantOfCourage", "PendantOfPower", "PendantOfWisdom", "KeyH2"]
)


def test_at_the_start_the_game_cannot_be_won() -> None:
    assert not go_mode(LOGIC, Inventory(START), {})
    assert finishing(LOGIC, Inventory(START), {}) == ()


def test_with_everything_but_the_finishing_dungeons_the_game_can_be_won() -> None:
    assert go_mode(LOGIC, EVERYTHING, {})
    assert finishing(LOGIC, EVERYTHING, {}) == ("Zelda", "Agahnim", "Agahnim 2", "Ganon")


def test_without_what_a_finishing_dungeons_place_needs_it_is_not_go_mode() -> None:
    """Issue 60: a key of Ganon's tower can be at Bob's Torch, which takes the
    boots, so the tower is not gone to without them."""
    less = EVERYTHING.copy()
    less.counts["PegasusBoots"] = 0
    assert "Ganon" in finishing(LOGIC, less, {})
    assert not go_mode(LOGIC, less, {})


def test_without_a_crystal_the_game_cannot_be_won() -> None:
    less = EVERYTHING.copy()
    less.counts["Crystal3"] = 0
    assert not go_mode(LOGIC, less, {})
    assert "Ganon" not in finishing(LOGIC, less, {})


def test_a_rooms_fight_comes_before_its_chest() -> None:
    chest, fight = target("a"), Target("guards", Check("a", fight=True))
    elsewhere = target("b")
    assert fights_first([chest, fight, elsewhere]) == [fight, elsewhere]
    assert fights_first([chest, elsewhere]) == [chest, elsewhere]


# --- remembering ---


def test_progress_is_kept_and_read_back(tmp_path: Path) -> None:
    path = tmp_path / "progress" / "seed.json"
    Progress("abc", 1, {"Link's House": "Lamp"}, {"sewer rats": 1}).save(path)
    back = Progress.load(path, "abc")
    assert back == Progress("abc", 1, {"Link's House": "Lamp"}, {"sewer rats": 1})
    assert not path.with_suffix(".tmp").exists()


def test_what_was_given_up_is_tried_again_once_more_is_known() -> None:
    progress = Progress("abc", seen={"Link's House": "Lamp"})
    progress.give_up("Sanctuary")
    assert progress.gave_up("Sanctuary")
    assert not progress.gave_up("Secret Passage")
    progress.seen["Secret Passage"] = "ThreeBombs"
    assert not progress.gave_up("Sanctuary")


def test_progress_for_another_seed_or_none_is_a_fresh_start(tmp_path: Path) -> None:
    path = tmp_path / "seed.json"
    assert Progress.load(path, "abc") == Progress("abc")
    Progress("abc", 0, {"Link's House": "Lamp"}).save(path)
    assert Progress.load(path, "xyz") == Progress("xyz")


def test_what_checks_gave_is_written_into_the_progress(tmp_path: Path) -> None:
    graph = load_graph()
    targets = all_targets(LOCATIONS.values())
    path = tmp_path / "seed.json"
    work = Collecting(LOGIC, graph, targets, LOCATIONS, Progress("abc"), store=path)
    house = Check("links_house", chest=0).goal(graph).name
    rats = Check("sewer_water_2", fight=True).goal(graph).name
    cell = Check("zelda_cell", chest=0).goal(graph).name
    work.finds.made += [
        Find(house, "room 0104", {}, (ITEM_IDS["Lamp"],)),
        Find(rats, "room 0032", {"small_key": (0, 1)}),
        Find(cell, "room 0080", {}, (ITEM_IDS["Key"],)),
    ]
    work.note_finds()
    assert work.progress.seen == {"Link's House": "Lamp", "Hyrule Castle - Zelda's Cell": "KeyH2"}
    assert work.made == {"sewer rats"}
    assert Progress.load(path, "abc").seen == work.progress.seen
    work.note_finds()  # each find is noted once
    assert work.made == {"sewer rats"}


def test_a_check_whose_way_there_keeps_failing_is_given_up() -> None:
    """In Kakariko's well, a wall Link could not open stopped the way to the top
    chest, and the loop chose that chest again and again."""
    work = Collecting(LOGIC, GRAPH, (target("c"),), {}, Progress("x"))
    look = Look(cast(Emulator, Blank()), state(), None, Kit(TileReader(), GRAPH))
    look.region = "a"  # Link is in a
    loop = collect(work)
    assert callable(loop.parts)
    there, again = loop.parts(look)
    assert [part.name for part in cast(tuple[Goal, ...], there.parts)] == [
        "go to c",
        "open chest 0 in c",
    ]
    assert again.name == loop.name
    assert there.on_fail is not None
    assert there.on_fail(look, "no way", 1) is Handling.RETRY
    assert not work.progress.gave_up("chest in c")
    assert there.on_fail(look, "no way", 2) is Handling.SKIP
    assert work.progress.gave_up("chest in c")


def test_a_check_that_failed_with_its_place_had_is_not_given_up() -> None:
    """On seed mykaDkx8MQ the dig in the haunted grove was called a failure with
    the item in Link's hands, and was tried again and given up."""
    work = Collecting(LOGIC, GRAPH, (target("c"),), {}, Progress("x"))
    look = Look(cast(Emulator, Blank()), state(), None, Kit(TileReader(), GRAPH))
    look.region = "a"
    best = work.next(look)
    assert best is not None
    known = replace(best, target=replace(best.target, place="Link's House"))
    work.next = lambda look: known  # type: ignore[method-assign]
    loop = collect(work)
    assert callable(loop.parts)
    there = loop.parts(look)[0]
    assert there.on_fail is not None
    work.had = lambda look: {"Link's House"}  # type: ignore[method-assign]
    assert there.on_fail(look, "dug, and nothing came up", 1) is Handling.SKIP
    assert not work.progress.gave_up("chest in c")


def test_every_place_the_graph_reaches_is_a_target() -> None:
    named = {target.name: target for target in place_targets(LOCATIONS.values())}
    assert {"Link's House", "Link's Uncle", "Secret Passage", "Sanctuary"} <= set(named)
    assert named["Sanctuary"].needs == ("zelda_rescued",)
    assert named["Sewers - Secret Room - Middle"].unless == ()  # reached again behind the throne
    assert {target.place for target in ESCAPE_TARGETS} - {None} <= set(LOGIC.rules)


# --- on the seeds ---

SEEDS = sorted(load_config().seeds_dir.glob("*.sfc")) if Path("config.toml").exists() else []
LOGGED = [seed for seed in SEEDS if spoiler_for(seed).is_file()]


@pytest.mark.skipif(not LOGGED, reason="no randomizer seeds with spoiler logs")
@pytest.mark.parametrize("seed", LOGGED, ids=lambda seed: seed.stem.rsplit("_", 1)[-1])
def test_the_loop_wins_a_seed_when_every_place_can_be_walked_to(seed: Path) -> None:
    logged = read_seed(spoiler_for(seed), LOGIC)
    played = simulate(LOGIC, logged.placement)
    assert played.won
    assert played.go_mode_at is not None
    # Go-mode leaves only the finishing dungeons and the end: no place is had twice.
    assert len(set(played.order)) == len(played.order)
    after = played.order[played.go_mode_at :]
    regions = {LOGIC.region_of[place] for place in after}
    assert regions <= {"Hyrule Castle Tower", "Ganons Tower", "North East Dark World"}
    # Every place the log's first two spheres list was had before go-mode.
    early = {place for place, sphere in logged.playthrough.items() if sphere <= 2}
    assert early <= set(played.order[: played.go_mode_at])


def test_the_sunken_treasure_waits_for_the_floodgate_and_the_lever_is_pulled_once() -> None:
    """Issue 45: the item by the dam is under water until the lever in the dam
    opens its floodgate, which the game keeps."""
    graph = load_graph()
    named = {target.name: target for target in place_targets(LOCATIONS.values())}
    sunken, lever = named["Sunken Treasure"], SWITCHES[0]
    assert sunken.check == Check("dam_yard", pick=True) and sunken.needs == ("floodgate_open",)
    assert lever.check == Check("dam_switches", pull=True)
    assert lever.check.goal(graph).name == "pull the lever in the dam's room of levers"
    assert named["Mini Moldorm Cave - NPC"].check.faces == "up"
    assert lever in all_targets(LOCATIONS.values())
    work = Collecting(LOGIC, graph, [sunken, lever], LOCATIONS, Progress("abc"))
    kit = Kit(TileReader(), graph)

    def looking(gate: int) -> Look:
        values = {**HOUSE_VALUES, mm.OVERWORLD_FLAGS.at(0x3B): gate}
        return Look(cast(Emulator, Ram(values)), state(progress=2), None, kit)

    assert work.open_targets(looking(0))[0] == [lever]
    assert work.open_targets(looking(mm.OVERWORLD_OVERLAY))[0] == [sunken]


# --- supplies (issue 62) ---

KAKARIKO_WALLS = ("Blind's Hideout - Top", "Kakariko Well - Top", "Chicken House")


def in_region(look: Look, region: str) -> Look:
    look.__dict__["region"] = region  # as the graph would find Link there
    return look


def shopping(
    places: tuple[str, ...] = KAKARIKO_WALLS,
    seen: dict[str, str] | None = None,
) -> Collecting:
    named = {target.name: target for target in place_targets(LOCATIONS.values())}
    targets = [named[place] for place in places]
    return Collecting(LOGIC, load_graph(), targets, LOCATIONS, Progress("abc", seen=seen or {}))


def at(
    region: str, *, bombs: int = 0, rupees: int = 200, rooms: dict[int, int] | None = None
) -> Look:
    values = {**HOUSE_VALUES, mm.ENTRIES["progress"]: 2, mm.ENTRIES["bombs"]: bombs}
    values[mm.RUPEES] = rupees
    flags = {mm.ROOM_FLAGS.at(room): doors for room, doors in (rooms or {}).items()}
    kit = Kit(TileReader(), load_graph())
    ram = Ram(values | flags)
    return in_region(Look(cast(Emulator, ram), state(values), None, kit), region)


def test_bombs_are_bought_when_kakarikos_walls_want_more_than_link_has() -> None:
    """Three checks in Kakariko are behind cracked walls, one bomb each. With
    fewer bombs than walls the shop is a target, worth the three; with enough it
    is not, and with no bombs it is the only way to them."""
    work = shopping()
    best = work.next(at("kakariko"))
    assert best is not None and best.target.name == BOMBS.name
    assert best.target.worth == 3.0 and best.target.price == 50
    assert best.target.check == Check("kakariko_shop", buy=True)
    for bombs in (1, 2):
        names = {option.target.name for option in options_at(work, at("kakariko", bombs=bombs))}
        assert BOMBS.name in names, bombs
    names = {option.target.name for option in options_at(work, at("kakariko", bombs=3))}
    assert BOMBS.name not in names
    assert names == set(KAKARIKO_WALLS)


def options_at(work: Collecting, look: Look) -> list[Option]:
    """Everything `next` chooses among, by asking it again with each choice taken away."""
    found: list[Option] = []
    taken: list[str] = []
    targets, made = list(work.targets), set(work.made)
    while (best := work.next(look)) is not None and best.target.name not in taken:
        found.append(best)
        taken.append(best.target.name)
        if best.target.name == BOMBS.name:
            work.progress.give_up(BOMBS.name)
        else:
            work.made.add(best.target.name)
            work.targets = [t for t in work.targets if t.name != best.target.name]
    work.progress.given_up.clear()
    work.targets, work.made = targets, made
    return found


def test_no_bombs_are_bought_without_the_rupees_or_once_the_walls_are_open() -> None:
    """No farming: without 50 rupees the shop is no target. And a wall broken
    before stays open, so it wants no bomb."""
    work = shopping()
    assert work.next(at("kakariko", rupees=49)) is None
    opened = {0x11D: 0x8000, 0x2F: 0x8000, 0x108: 0x8000}
    best = work.next(at("kakariko", rooms=opened))
    assert best is not None and best.target.name in KAKARIKO_WALLS
    two_open = {0x11D: 0x8000, 0x2F: 0x8000}
    best = work.next(at("kakariko", bombs=1, rooms=two_open))
    assert best is not None and best.target.name != BOMBS.name


def test_checks_that_need_no_bomb_buy_none() -> None:
    work = shopping(("Kakariko Tavern", "Blind's Hideout - Left"))
    best = work.next(at("kakariko"))
    assert best is not None and best.target.name != BOMBS.name
    assert BOMBS.name not in {option.target.name for option in options_at(work, at("kakariko"))}


def test_the_race_prize_is_no_reason_to_buy_bombs_on_its_own() -> None:
    """Issue 62: the race game's prize, even a unique one, does not send Link to
    the shop while something else can be done."""
    work = shopping(("Maze Race", "Kakariko Tavern"), seen={"Maze Race": "Bottle"})
    best = work.next(at("kakariko"))
    assert best is not None and best.target.name == "Kakariko Tavern"


def test_a_unique_race_prize_is_taken_with_a_bomb_when_link_is_near() -> None:
    work = shopping(("Maze Race",), seen={"Maze Race": "HalfMagic"})
    assert "kakariko_south" in RACE_AREA and "lumberjacks" not in RACE_AREA
    best = work.next(at("kakariko_south", bombs=1))
    assert best is not None and best.target.name == "Maze Race"
    assert work.next(at("kakariko_south")) is None  # no bomb, and it opens nothing
    assert work.next(at("sanctuary", bombs=1)) is None  # so it is not needed right away
    minor = shopping(("Maze Race",), seen={"Maze Race": "PieceOfHeart"})
    assert minor.next(at("kakariko_south", bombs=1)) is None


def test_a_race_prize_needed_right_away_is_gone_for_and_bombs_bought_for_it() -> None:
    """When nothing else can be done and the prize opens more of the game, Link
    goes back for it from anywhere, and buys a bomb for it if he has none."""
    work = shopping(("Maze Race",), seen={"Maze Race": "PegasusBoots"})
    best = work.next(at("sanctuary", bombs=1))
    assert best is not None and best.target.name == "Maze Race"
    best = work.next(at("sanctuary"))
    assert best is not None and best.target.name == BOMBS.name and best.target.worth == 1.0


# --- dungeons as targets (issue 61) ---

EASTERN = "Eastern Palace"
EASTERN_OPEN = ("Eastern Palace - Compass Chest", "Eastern Palace - Cannonball Chest")
"""Two of the palace's chests that the logic opens with nothing but Zelda's rescue."""

FAR_AWAY = Target("far away", Check("palace_road", go=True), worth=0.25)
"""Something outside the palace, by its door, worth less than its chests."""
NEAR_AND_DEAR = Target("near and dear", Check("palace_road", go=True), worth=100.0)
"""Something outside the palace worth far more than its chests."""


def palace(*extra: Target) -> Collecting:
    named = {target.name: target for target in all_targets(LOCATIONS.values())}
    inner = [named[name] for name in (*EASTERN_OPEN, "Eastern Palace - Big Key Chest")]
    return Collecting(LOGIC, load_graph(), [*inner, *POT_KEYS, *extra], LOCATIONS, Progress("abc"))


def in_palace(
    region: str,
    *,
    health: int = 24,
    bottles: tuple[int, ...] = (),
    rooms: dict[int, int] | None = None,
    room: int = 0xB9,
    lamp: int = 0,
) -> Look:
    """Link in a region of the Eastern Palace, three hearts at most, with the
    rooms' saved words given."""
    values = {
        **HOUSE_VALUES,
        mm.ENTRIES["progress"]: 2,
        mm.INDOORS: 1,
        mm.ROOM: room,
        mm.DUNGEON: mm.DUNGEON_EASTERN_PALACE,
        mm.HEALTH: health,
        mm.MAX_HEALTH: 24,
        mm.ENTRIES["lamp"]: lamp,
        mm.FOLLOWER: 0,  # nobody: Link can save and quit to get out
    }
    values |= {mm.BOTTLE_CONTENTS.at(slot): kind for slot, kind in enumerate(bottles)}
    flags = {mm.ROOM_FLAGS.at(number): word for number, word in (rooms or {}).items()}
    kit = Kit(TileReader(), load_graph())
    return in_region(Look(cast(Emulator, Ram(values | flags)), state(values), None, kit), region)


EAST_KEYS = tuple(key for key in POT_KEYS if key.dungeon == EASTERN)


def test_a_dungeons_places_and_keys_are_its_targets() -> None:
    named = {target.name: target for target in all_targets(LOCATIONS.values())}
    for name, location in LOCATIONS.items():
        if name in named:
            assert named[name].dungeon == (location.area if location.area in DUNGEONS else None)
    assert named["Eastern Palace - Map Chest"].dungeon == EASTERN
    assert all(key.dungeon == EASTERN and key.taken is not None for key in EAST_KEYS)


def test_from_outside_a_dungeon_is_chosen_as_one_target_worth_its_open_places() -> None:
    """Issue 61: the palace is one choice, worth its open chests, against a lone
    check by its door. With the bow and the lamp its boss is open, so it can be
    finished in one visit (issue 88), and the lamp opens the big key's chest too."""
    work = palace(FAR_AWAY)
    work.start = (*START, "Bow", "Lamp")
    best = work.next(at("palace_grounds"))
    assert best is not None and best.dungeon == EASTERN
    assert best.worth == 3.0
    assert best.target.dungeon == EASTERN and best.target.place in EASTERN_OPEN


def test_a_dungeon_that_cannot_be_finished_waits_while_anything_else_can_be_done() -> None:
    """Issue 88: without the bow and the lamp the palace's boss is shut, and going
    in now means going in again. So the lone check by its door, worth less than
    the palace's open chests, comes first; with nothing else left, Link goes in."""
    work = palace(FAR_AWAY)
    best = work.next(at("palace_grounds"))
    assert best is not None and best.target is FAR_AWAY
    work.start = (*START, "Bow")
    best = work.next(at("palace_grounds"))
    assert best is not None and best.target is FAR_AWAY  # the lamp too
    alone = palace()
    best = alone.next(at("palace_grounds"))
    assert best is not None and best.dungeon == EASTERN


def test_a_dungeon_with_only_keys_left_is_no_target() -> None:
    work = Collecting(LOGIC, load_graph(), [*POT_KEYS], LOCATIONS, Progress("abc"))
    assert work.next(at("palace_grounds")) is None


def test_the_prize_adds_to_a_dungeons_worth_once_its_boss_is_open() -> None:
    boss = Target(f"{EASTERN} - Boss", Check("palace_hall", go=True), f"{EASTERN} - Boss")
    chest = replace(boss, name="chest", place=f"{EASTERN} - Compass Chest", dungeon=EASTERN)
    boss = replace(boss, dungeon=EASTERN)
    found = [Option(chest, 100), Option(boss, 200)]
    (alone,) = Collecting.dungeons(found, [chest])
    (with_boss,) = Collecting.dungeons(found, [chest, boss])
    assert alone.worth == 1.0 and with_boss.worth == 2.0 + PRIZE_WORTH
    assert with_boss.target is chest  # the nearer is made first


def test_inside_a_dungeon_its_own_targets_come_first() -> None:
    """Inside, what is worth more outside waits until the palace has nothing
    left that can be walked to: then the solver hands back."""
    work = palace(NEAR_AND_DEAR)
    best = work.next(in_palace("palace_hall"))
    assert best is not None and best.dungeon == EASTERN and best.target.dungeon == EASTERN
    taken = {0xB9: mm.chest_bit(0), 0xA8: mm.chest_bit(0)}  # the cannonball and compass chests
    best = work.next(in_palace("palace_hall", rooms=taken))
    assert best is not None and best.target is NEAR_AND_DEAR and best.dungeon is None
    # Outside, the dungeon is weighed like anything else.
    assert work.next(at("palace_grounds")).target is NEAR_AND_DEAR  # type: ignore[union-attr]


def test_the_rest_of_a_dungeon_waits_for_what_it_needs_and_opens_again_with_it() -> None:
    """Without the lamp the big key's chest is shut to the logic, and the dark
    room's key to the walk: once the open chests are had the solver hands back.
    With the lamp the dungeon is a target again."""
    work = palace(FAR_AWAY)
    taken = {0xB9: mm.chest_bit(0), 0xA8: mm.chest_bit(0)}
    best = work.next(in_palace("palace_hall", rooms=taken))
    assert best is not None and best.target is FAR_AWAY
    work.start = (*START, "Lamp")  # as if a check had given it
    best = work.next(in_palace("palace_hall", rooms=taken, lamp=1))
    assert best is not None and best.dungeon == EASTERN, best


def test_low_with_nothing_to_heal_him_link_hands_the_dungeon_back() -> None:
    work = palace(FAR_AWAY)
    best = work.next(in_palace("palace_hall", health=8))
    assert best is not None and best.target is FAR_AWAY
    best = work.next(in_palace("palace_hall", health=8, bottles=(FAIRY,)))
    assert best is not None and best.dungeon == EASTERN
    # With nothing else to do, he goes on all the same.
    alone = palace()
    best = alone.next(in_palace("palace_hall", health=8))
    assert best is not None and best.dungeon == EASTERN


def test_a_key_the_game_says_was_taken_is_not_gone_for_again() -> None:
    """A run resumed in a file saved after a key was taken does not go back for
    it: the game keeps it taken in the room's word."""
    dark_key, north_key = EAST_KEYS
    work = Collecting(LOGIC, load_graph(), [*EAST_KEYS], LOCATIONS, Progress("abc"))
    open_, _ = work.open_targets(in_palace("palace_hall"))
    assert open_ == [dark_key, north_key]
    taken = {0xBA: mm.ROOM_FLAG_KEY}
    open_, _ = work.open_targets(in_palace("palace_hall", rooms=taken))
    assert open_ == [north_key]
    # Taken just now in the room Link is in, before its word is saved.
    look = in_palace("palace_north", room=0x99)
    values = {**HOUSE_VALUES, mm.ROOM: 0x99, mm.ROOM_ITEMS_TAKEN: mm.ROOM_FLAG_KEY >> 4}
    look.emulator = cast(Emulator, Ram(values))
    open_, _ = work.open_targets(look)
    assert open_ == [dark_key]


BLINDS_FOUR = tuple(
    f"Blind's Hideout - {side}" for side in ("Left", "Right", "Far Left", "Far Right")
)


def test_the_four_chests_behind_blinds_blocks_come_before_a_single_check_outside() -> None:
    """Issue 88: from the room behind the cracked wall, the four chests below
    take seven block pushes to reach, and the bottle merchant is a short walk
    out. Weighed one at a time, each chest carried all the pushes, so Link
    left for the merchant and came back. The four are worth the walk together."""
    work = shopping(places=(*BLINDS_FOUR, "Bottle Merchant"))
    best = work.next(at("blinds_top"))
    assert best is not None and best.target.place in BLINDS_FOUR, best
    assert best.worth == 4.0


def test_options_in_one_region_are_each_worth_all_of_it() -> None:
    near = Target("near", Check("kakariko", go=True))
    far = [Target(f"far {n}", Check("blinds_chests", go=True)) for n in range(3)]
    found = together([Option(near, 100), *(Option(target, 1000) for target in far)])
    assert [option.worth for option in found] == [1.0, 3.0, 3.0, 3.0]
    assert choose(found).target is far[0]  # type: ignore[union-attr]


def test_from_outside_the_palace_its_saved_keys_are_counted() -> None:
    """Issue 88: out of the palace's north room by save and quit, Link still held
    the key taken there, but outside every dungeon the game shows no keys, and the
    walk back to the dark room's pots, through a locked door, was given up."""
    graph = load_graph()
    kit = Kit(TileReader(), graph)
    values = {**HOUSE_VALUES, mm.DUNGEON_KEYS.at(mm.DUNGEON_EASTERN_PALACE // 2): 1}
    look = Look(cast(Emulator, Ram(values)), state(progress=2), None, kit)
    held, keys = look.toward("palace_dark_pots")
    assert "small_key" in held and keys == 1
    assert look.toward("house_yard") == (look.held, look.keys)
    pots = [POT_KEYS[0]]
    assert options(graph, "house_east", pots, look.held, look.keys) == []
    (found,) = options(graph, "house_east", pots, look.held, look.keys, look.toward)
    assert found.target is POT_KEYS[0]


# --- on the way ---


def named(name: str, region: str, **more: object) -> Target:
    return Target(name, Check(region, go=True), **more)  # type: ignore[arg-type]


HUT = named("hut", "sahasrahla_hut", worth=0.1)
OPEN_WORLD = frozenset({"gloves", "boots", "bombs", "sword", "zelda_rescued", "no_follower"})


def way(target: Target, *others: Target, here: str = "links_house") -> Option | None:
    graph = load_graph()
    best, *found = options(graph, here, [target, *others], OPEN_WORLD)
    assert best.target is target
    return on_the_way(graph, best, found, OPEN_WORLD)


def test_a_check_near_the_way_to_the_next_target_is_made_on_the_way() -> None:
    """Sahasrahla's hut belongs to the walk to the Eastern Palace, and Aginah's
    cave to the walk to the desert: neither is a trip of its own, and neither is
    made for the other's sake."""
    palace_, desert = named("palace", "palace_lobby"), named("desert", "desert")
    aginah = named("aginah", "aginah_back")
    near = way(palace_, HUT, aginah)
    assert near is not None and near.target is HUT
    near = way(desert, HUT, aginah)
    assert near is not None and near.target is aginah


def test_what_is_far_off_the_way_or_takes_link_back_is_not_on_it() -> None:
    palace_ = named("palace", "palace_lobby")
    assert way(palace_, named("the king", "zoras_domain")) is None
    # Kakariko is the other way: the palace is further off from there.
    assert way(palace_, named("village", "kakariko")) is None
    # What ends a part of the game is never made in passing.
    assert way(palace_, replace(HUT, last=True)) is None


def test_in_the_escape_nothing_is_made_on_the_way() -> None:
    """On seed mykaDkx8MQ the cells, past the boomerang chest in the castle, were
    taken for a stop on the way to it. The key went on their door, and Link had
    none left for the sewers."""
    graph = load_graph()
    chest = named("the boomerang", "castle_cells_4")
    cells = named("the cells", "castle_cells_6", worth=0.5)
    work = Collecting(LOGIC, graph, (chest, cells), {}, Progress("x"))
    values = {**HOUSE_VALUES, mm.KEYS: 2}
    look = Look(cast(Emulator, Ram(values)), state(values), None, Kit(TileReader(), graph))
    look.region = "castle_cells_1"
    assert "zelda_rescued" not in look.held and "small_key" in look.held
    best = work.next(look)
    assert best is not None and best.target is chest


def test_agahnims_tower_waits_for_the_lamp_while_anything_else_can_be_done() -> None:
    """It is finished with Agahnim, past a dark maze: gone into without the lamp,
    it would have to be gone into twice (issue 88)."""
    work = palace()
    tower = Option(named("chest", "tower_chest"), 100, dungeon="Castle Tower")
    cape = (*START, "Cape", "ProgressiveSword")
    assert not work.finishable(tower, inventory({"Zelda"}, LOGIC.events, cape))
    assert work.finishable(tower, inventory({"Zelda"}, LOGIC.events, (*cape, "Lamp")))


def _handling(*, had: bool = False) -> tuple[Collecting, Goal]:
    boss = replace(target("c"), name="the boss", check=Check("c", boss=True), place="Boss")
    work = Collecting(LOGIC, GRAPH, (target("c"),), {}, Progress("x"))
    look = Look(cast(Emulator, Blank()), state(), None, Kit(TileReader(), GRAPH))
    look.region = "a"
    best = work.next(look)
    assert best is not None
    work.next = lambda look: replace(best, target=boss)  # type: ignore[method-assign]
    work.had = lambda look: {"Boss"} if had else set()  # type: ignore[method-assign]
    loop = collect(work)
    assert callable(loop.parts)
    there = loop.parts(look)[0]
    return work, cast(tuple[Goal, ...], there.parts)[1]


def test_thrown_out_of_the_bosss_room_link_takes_the_way_there_again() -> None:
    """Issue 68: off the edge of Moldorm's floor. A boss has more tries than a chest."""
    work, fight = _handling()
    look = Look(cast(Emulator, Blank()), state(), None, Kit(TileReader(), GRAPH))
    assert fight.on_fail is not None
    assert look.place != GRAPH.region("c").place
    assert fight.on_fail(look, "Link was thrown off the edge", 1) is Handling.FAIL
    assert not work.progress.gave_up("the boss")


def test_a_prize_left_behind_is_gone_back_for_with_the_bosss_item_had() -> None:
    fight = _handling(had=True)[1]
    look = Look(cast(Emulator, Blank()), state(), None, Kit(TileReader(), GRAPH))
    assert fight.on_fail is not None
    assert fight.on_fail(look, "anything else", 1) is Handling.SKIP
    assert fight.on_fail(look, f"{PRIZE_LEFT} in room 0007", 1) is Handling.FAIL
