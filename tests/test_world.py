"""The world graph: reading it, planning across it, and telling regions apart."""

from types import SimpleNamespace
from typing import cast

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.cli import main
from alttp_bot.emulator import Button, Emulator
from alttp_bot.fixtures import ROUTES, load_route
from alttp_bot.gamestate import GameState, Plane, Position
from alttp_bot.journey import Clearing, Traveller, first_bush, passage, shut_shutter
from alttp_bot.newgame import LINKS_HOUSE
from alttp_bot.pathfinding import SWIMMING, Costs, NavGrid
from alttp_bot.rooms import Door, RoomObjects, Side
from alttp_bot.tiles import ROOM_TILES, TileGrid, TileReader, room_grid
from alttp_bot.transitions import Exit, ExitKind
from alttp_bot.world import (
    Blocked,
    Bombing,
    Bonking,
    Breaking,
    Casting,
    Clear,
    Cloaking,
    Edge,
    Equipping,
    Fighting,
    GraphError,
    Hooking,
    Hopping,
    Lighting,
    Plan,
    Pounding,
    Praying,
    Sheltering,
    Shifting,
    Striking,
    Swatting,
    Treading,
    Unlocking,
    Waiting,
    doors_opened,
    having,
    load_graph,
    parse_graph,
    portal_name,
    step_text,
)
from dumps import OUTSIDE_VALUES, state
from walkgame import WalkGame

X0, Y0 = 2048, 8192  # the top left corner of room 0104, where the made-up game is

SMALL = """
format = "alttp-bot graph 1"

[regions.home]
name = "home"
place = "room 0104"
anchor = [2104, 8240]

[regions.yard]
place = "overworld 2C"
vanilla = ["sword"]

[regions.cave]
place = "room 00E0"
sets = ["cave_seen"]

[regions.vault]
place = "room 00E1"

[regions.far]
place = "overworld 2D"

[[edges]]
from = "home"
to = "yard"
by = "door"
slot = 0
frames = 100
checked = true

[[edges]]
from = "yard"
to = "cave"
by = "entrance"
at = [2224, 2800]
frames = 100

[[edges]]
from = "cave"
to = "vault"
by = "door"
side = "up"
needs = ["small_key", ["lamp", "fire_rod"]]
frames = 100

[[edges]]
from = "yard"
to = "far"
by = "edge"
side = "right"
needs = ["cave_seen"]
frames = 50

[[edges]]
from = "yard"
to = "far"
by = "edge"
side = "down"
needs = ["sword"]
frames = 20

[[edges]]
from = "cave"
to = "yard"
by = "door"
side = "down"
frames = 100
"""


def plan(result: Plan | Blocked) -> Plan:
    assert isinstance(result, Plan), str(result)
    return result


def blocked(result: Plan | Blocked) -> Blocked:
    assert isinstance(result, Blocked)
    return result


def test_a_graph_is_read_from_toml() -> None:
    graph = parse_graph(SMALL)
    assert list(graph.regions) == ["home", "yard", "cave", "vault", "far"]
    home = graph.region("home")
    assert (home.name, home.place, home.anchor, home.layer) == (
        "home",
        "room 0104",
        (2104, 8240),
        0,
    )
    assert graph.region("yard").name == "yard"  # a region with no name goes by its key
    door, entrance, locked, *_ = graph.edges
    assert (door.kind, door.slot, door.checked) == (ExitKind.DOOR, 0, True)
    assert (entrance.kind, entrance.at, entrance.checked) == (
        ExitKind.ENTRANCE,
        (2224, 2800),
        False,
    )
    assert locked.side is Button.UP and locked.needs == ("small_key", ("lamp", "fire_rod"))
    assert str(locked) == "cave -> vault by door up"
    assert [edge.target for edge in graph.out_of("yard")] == ["cave", "far", "far"]
    assert graph.problems() == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("alttp-bot graph 1", "something else"), "must say format"),
        (('to = "cave"', 'to = "nowhere"'), "region that does not exist: nowhere"),
        (('by = "entrance"', 'by = "magic"'), "not a way to go"),
        (('side = "up"', 'side = "north"'), "side must be one of"),
        (("at = [2224, 2800]", "at = [2224]"), "two whole numbers"),
        (("slot = 0", "slot = 0\ncolour = 3"), "fields that are not known: colour"),
        (('place = "room 00E1"', "layer = 1"), "needs a place"),
        (('by = "entrance"', 'by = "walk"'), "both ends must be in one place"),
        (("[regions.home]", "[regions.home"), "not valid TOML"),
    ],
)
def test_a_graph_that_is_wrong_says_how(change: tuple[str, str], message: str) -> None:
    with pytest.raises(GraphError, match=message):
        parse_graph(SMALL.replace(*change, 1))


def test_a_route_is_the_cheapest_edges_that_what_link_has_allows() -> None:
    graph = parse_graph(SMALL)
    cheap = plan(graph.route("home", "far", ["sword"]))
    assert [str(edge) for edge in cheap.edges] == [
        "home -> yard by door 0",
        "yard -> far by edge down",
    ]
    assert cheap.frames == 120 and cheap.regions == ("home", "yard", "far")
    assert cheap.unchecked == (cheap.edges[1],)
    # Without the sword the only way is round by the cave, which sets an event.
    round_about = plan(graph.route("home", "far"))
    assert round_about.regions == ("home", "yard", "cave", "yard", "far")
    assert round_about.frames == 350 and "cave_seen" in round_about.have
    assert plan(graph.route("home", "home")).edges == ()


def test_needs_are_all_of_the_list_and_any_of_a_list_within_it() -> None:
    graph = parse_graph(SMALL)
    locked = graph.edges[2]
    assert locked.missing([]) == ("small_key", ("lamp", "fire_rod"))
    assert locked.missing(["lamp"]) == ("small_key",)
    assert locked.missing(["small_key"]) == (("lamp", "fire_rod"),)
    assert locked.allowed(["small_key", "fire_rod"]) and not locked.allowed(["sword", "lamp"])
    assert isinstance(graph.route("home", "vault", ["small_key"]), Blocked)
    assert plan(graph.route("home", "vault", ["small_key", "lamp"])).frames == 300


def test_no_route_says_what_would_open_one() -> None:
    graph = parse_graph(SMALL)
    stuck = blocked(graph.route("home", "vault", ["lamp"]))
    assert stuck.reached == {"home", "yard", "cave", "far"}
    assert str(stuck) == "no route from home to vault without: small_key"
    assert str(blocked(graph.route("far", "home"))) == "no edges lead from far to home"
    with pytest.raises(GraphError, match="no region called 'moon'"):
        graph.route("home", "moon")


def test_what_the_unrandomized_game_gives_is_counted_only_when_asked() -> None:
    graph = parse_graph(SMALL)
    # The yard gives a sword in the unrandomized game. A route does not count on it...
    assert plan(graph.route("home", "far")).frames == 350
    assert "sword" not in plan(graph.route("home", "far")).have
    # ...unless it is told to.
    counting = plan(graph.route("home", "far", vanilla=True))
    assert counting.frames == 120 and "sword" in counting.have
    assert graph.arrive("cave", ["lamp"]) == {"lamp", "cave_seen"}  # an event always counts


def test_a_plan_reads_as_steps() -> None:
    graph = parse_graph(SMALL.replace("frames = 20", "frames = 20\nfirst = [{ cut = [8, 16] }]"))
    text = plan(graph.route("home", "far", ["sword"])).describe(graph)
    assert text.splitlines() == [
        "From home:",
        "   1. take the door 0 to yard",
        "      cut the bush at (8,16)",
        "   2. take the edge down to far  (not checked)",
        "About 120 frames, 2 edges.",
    ]


def test_an_edge_picks_its_exit_from_those_of_the_place() -> None:
    graph = parse_graph(SMALL)

    def exit_(kind: ExitKind, button: Button, at: tuple[int, int], slot: int | None = None) -> Exit:
        return Exit(kind, (0, 0), 0, button, 0, at, None, slot)

    exits = [
        exit_(ExitKind.DOOR, Button.DOWN, (1, 1), 1),
        exit_(ExitKind.DOOR, Button.UP, (2, 2), 0),
        exit_(ExitKind.ENTRANCE, Button.UP, (5, 5)),
        exit_(ExitKind.ENTRANCE, Button.UP, (2224, 2800)),
        exit_(ExitKind.EDGE, Button.RIGHT, (9, 9)),
    ]
    door, entrance, locked, right, down, _ = graph.edges
    assert door.choose(exits) is exits[1]  # by its number
    assert entrance.choose(exits) is exits[3]  # by where it is
    assert locked.choose(exits) is exits[1]  # by the way Link walks through it
    assert right.choose(exits) is exits[4]
    assert down.choose(exits) is None


def test_what_link_has_is_read_from_the_game() -> None:
    assert having(state()) == frozenset()
    assert having(state(lamp=1, sword=2, keys=1)) == {"lamp", "sword", "small_key"}
    assert "small_key" not in having(state(keys=0))


def test_the_big_key_of_the_dungeon_link_is_in_and_zelda_following_are_read_too() -> None:
    castle = mm.DUNGEON_HYRULE_CASTLE
    assert "big_key" in having(state(dungeon=castle, big_keys=mm.dungeon_bit(castle)))
    assert "big_key" not in having(state(dungeon=castle, big_keys=mm.dungeon_bit(castle + 2)))
    assert "big_key" not in having(state(big_keys=mm.dungeon_bit(castle)))  # not in a dungeon
    assert having(state(follower=mm.FOLLOWER_ZELDA)) == {"zelda_following"}


def test_no_follower_is_read_when_nobody_follows_link() -> None:
    assert "no_follower" in having(state(follower=0))
    assert "no_follower" not in having(state(follower=mm.FOLLOWER_ZELDA))
    assert "no_follower" not in having(state())  # the unseen one of the opening


RESTARTS = (
    SMALL
    + """
[[restarts]]
to = "home"
start = 0
needs = ["zelda_rescued", "no_follower"]
frames = 30
"""
)


def test_a_restart_is_a_way_home_from_any_region_once_allowed() -> None:
    """Issue 44: save and quit, and start the file again at home."""
    graph = parse_graph(RESTARTS)
    assert graph.edges == parse_graph(SMALL).edges and graph.problems() == []
    (restart,) = graph.restarts
    assert (restart.target, restart.slot, restart.restarts, restart.kind) == ("home", 0, True, None)
    alone = ["zelda_rescued", "no_follower"]
    home = plan(graph.route("far", "home", alone))
    assert [str(edge) for edge in home.edges] == ["far -> home by quit 0"]
    assert home.frames == 30 and "save and quit, and start" in home.describe(graph)
    # From home itself there is none, and a way that walks is taken where cheaper.
    assert plan(graph.route("home", "home", alone)).edges == ()
    assert plan(graph.route("home", "far", [*alone, "sword"])).frames == 120
    # Not before Zelda is rescued, nor with someone following; and the want of
    # one is not given as what shuts the way.
    assert str(blocked(graph.route("far", "home", ["zelda_rescued"]))) == (
        "no edges lead from far to home"
    )
    assert isinstance(graph.route("far", "home", ["no_follower"]), Blocked)
    eased = graph.under(frozenset({"no_follower"}))
    assert plan(eased.route("far", "home", ["zelda_rescued"])).edges[0].restarts


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("start = 0", "start = 0\ncolour = 3"), "fields that are not known: colour"),
        (("start = 0", 'start = "house"'), "needs to = a region and start"),
        (('to = "home"\nstart', 'to = "moon"\nstart'), "not a restart to a region"),
    ],
)
def test_a_restart_that_is_wrong_says_how(change: tuple[str, str], message: str) -> None:
    text = RESTARTS[: len(SMALL)] + RESTARTS[len(SMALL) :].replace(*change, 1)
    with pytest.raises(GraphError, match=message):
        parse_graph(text)


def test_the_graph_restarts_at_the_house_or_the_sanctuary_once_zelda_is_rescued() -> None:
    graph = load_graph()
    assert {(each.target, each.slot) for each in graph.restarts} == {
        ("links_house", 0),
        ("sanctuary", 1),
        ("old_man_home", 2),
        ("pyramid", 0),
    }
    alone = {"zelda_rescued", "no_follower"}
    cave = next(each for each in graph.restarts if each.target == "old_man_home")
    assert not cave.allowed(alone) and cave.allowed({*alone, "old_man_rescued"})  # issue 66
    for restart in graph.restarts:
        if restart is cave or restart.dark:
            continue
        assert restart.allowed(alone) and not restart.allowed({"zelda_rescued"})


def test_from_the_dark_world_a_file_starts_on_the_pyramid_once_agahnim_is_beaten() -> None:
    """Issue 72, seen in the game: until then it asks as ever, and starts in the light."""
    graph = load_graph()
    alone = ["zelda_rescued", "no_follower", "agahnim_defeated"]
    first = plan(graph.route("outcasts", "links_house", alone[:2])).edges[0]
    assert (first.by, first.target) == ("quit", "links_house")
    for here, ways in (("outcasts", {"pyramid"}), ("kakariko", {"links_house", "sanctuary"})):
        assert {way.target for way in graph.starts(here, alone)} == ways
    up = plan(graph.route("outcasts", "pyramid", alone))
    assert [edge.by for edge in up.edges] == ["quit"]
    assert not any(edge.restarts for edge in plan(graph.route("kakariko", "library", alone)).edges)


def test_the_bird_takes_link_from_anywhere_outdoors_in_the_light_world() -> None:
    graph = load_graph()
    awake = ["zelda_rescued", "no_follower", "flute_bird"]
    assert sorted(flight.slot or 0 for flight in graph.flights) == list(range(8))
    ledge = plan(graph.route("kakariko", "desert_warp", awake))
    assert [str(edge) for edge in ledge.edges] == ["kakariko -> desert_warp by flute 5"]
    assert "call the bird with the flute, and fly" in ledge.describe(graph)
    # There is no way up there but to fly, and the want of the flute does not say so.
    assert isinstance(graph.route("kakariko", "desert_warp", awake[:2]), Blocked)
    regions = graph.regions
    assert regions["kakariko"].flown_from and not regions["kakariko"].dark
    for key in ("links_house", "outcasts", "lake_pool", "zoras_domain"):
        assert not regions[key].flown_from, key
    assert regions["outcasts"].dark and regions["zoras_domain"].area is None
    for wrong in ('to = "moon"\nstop = 1', 'to = "home"\nstop = 8', 'to = "home"\nway = 1'):
        with pytest.raises(GraphError):
            parse_graph(SMALL + "\n[[flights]]\n" + wrong)


def test_the_pond_by_the_dam_is_swum_into_from_the_ground_round_it() -> None:
    """That ground was not a region at first, and Link who came to it was taken to be
    in the pond. With both, an edge straight to the pond left him somewhere else."""
    graph = load_graph()
    swim = ["zelda_rescued", "flippers"]
    way = plan(graph.route("house_south", "river_pool", swim))
    assert [edge.target for edge in way.edges] == ["dam_north", "dam_pond", "river_pool"]
    assert {edge.kind for edge in graph.edges if edge.target == "dam_pond"} == {
        None,
        ExitKind.WHIRLPOOL,
    }
    assert graph.regions["dam_pond"].water and not graph.regions["dam_pond"].flown_from


def test_the_flute_is_read_as_asleep_or_awake_and_the_shovel_as_neither() -> None:
    assert not {"flute_asleep", "flute_bird"} & having(state(flute=mm.SHOVEL))
    assert "flute_asleep" in having(state(flute=mm.FLUTE))
    assert "flute_bird" in having(state(flute=mm.FLUTE_BIRD))
    # On a seed the one of the two that is not in the menu is known by its bit.
    both = state(flute=mm.SHOVEL, swaps=mm.SWAP_SHOVEL | mm.SWAP_BIRD)
    assert "flute_bird" in having(both) and both.inventory.shovel
    assert "mitts" in having(state(gloves=2)) and "mitts" not in having(state(gloves=1))


def test_the_mirror_leaves_a_portal_that_leads_back_while_it_is_there() -> None:
    graph = load_graph()
    mirrors = [edge for edge in graph.edges if edge.kind is ExitKind.MIRROR]
    edge = next(edge for edge in mirrors if (edge.source, edge.target) == ("mire", "desert"))
    assert edge.at is not None
    x, y = edge.at
    places = {
        mm.MIRROR_PORTAL_X_LOW: (x + 7) & 0xFF,  # a few pixels off, as Link stood
        mm.MIRROR_PORTAL_X_HIGH: (x + 7) >> 8,
        mm.MIRROR_PORTAL_Y_LOW: (y - 8) & 0xFF,
        mm.MIRROR_PORTAL_Y_HIGH: (y - 8) >> 8,
    }
    there = state(places)
    assert there.portal == (x + 7, y - 8) and state().portal is None
    held = having(there)
    back = plan(graph.route("desert", "mire", held))
    assert [(way.by, way.at) for way in back.edges] == [("portal", edge.at)]
    assert isinstance(graph.route("desert", "mire", []), Blocked)
    # Every spot is told from the others by its block, whichever way Link stood in it.
    spots = {portal_name(edge.at) for edge in mirrors if edge.at is not None}
    assert len(spots) == len({edge.at for edge in mirrors})
    assert all(each.at and {each.at[0] % 16, each.at[1] % 16} == {8} for each in mirrors)


def test_each_way_into_the_dark_world_needs_what_its_rock_does() -> None:
    graph = load_graph()
    alone = ["zelda_rescued", "no_follower"]
    hammer = [*alone, "hammer", "gloves"]
    assert isinstance(graph.route("links_house", "outcasts", alone), Blocked)
    armed = [*hammer, "moon_pearl", "sword"]
    assert isinstance(graph.route("links_house", "outcasts", armed), Plan)
    # Without the Moon Pearl he is a bunny there: he can walk, and lift and swing nothing.
    assert isinstance(graph.route("links_house", "dark_rocks", hammer), Plan)
    assert isinstance(graph.route("links_house", "darkness_south", hammer), Blocked)
    mire = [*alone, "flute_bird", "gloves", "moon_pearl"]
    assert isinstance(graph.route("links_house", "mire", mire), Blocked)
    assert isinstance(graph.route("links_house", "mire", [*mire, "mitts"]), Plan)


def test_zelda_rescued_is_read_from_how_far_the_story_has_gone() -> None:
    assert "zelda_rescued" not in having(state(progress=1))
    assert "zelda_rescued" in having(state(progress=mm.PROGRESS_ZELDA_RESCUED))
    assert "zelda_rescued" in having(state(progress=3))


def test_agahnim_defeated_is_read_from_how_far_the_story_has_gone() -> None:
    assert "agahnim_defeated" not in having(state(progress=mm.PROGRESS_ZELDA_RESCUED))
    assert "agahnim_defeated" in having(state(progress=mm.PROGRESS_AGAHNIM_DEFEATED))


LOCKED = SMALL.replace(
    'needs = ["small_key", ["lamp", "fire_rod"]]',
    'first = [{ unlock = 2 }]\nneeds = ["small_key"]',
)


def test_an_edge_can_unlock_a_door_or_open_a_gate_first() -> None:
    graph = parse_graph(LOCKED)
    locked = graph.edges[2]
    assert locked.first == (Unlocking(slot=2),) and locked.unlocks
    gated = parse_graph(LOCKED.replace("{ unlock = 2 }", "{ gate = [352, 4208] }")).edges[2]
    assert gated.first == (Unlocking(gate=(352, 4208)),)
    text = plan(graph.route("cave", "vault", ["small_key"])).describe(graph)
    assert "      unlock door 2" in text.splitlines()
    with pytest.raises(GraphError, match="unlock takes the number of a door"):
        parse_graph(LOCKED.replace("{ unlock = 2 }", '{ unlock = "two" }'))


def test_an_edge_can_open_a_wall_with_a_bomb_or_the_boots_first() -> None:
    text = LOCKED.replace("{ unlock = 2 }", "{ blast = 1 }").replace(
        'needs = ["small_key"]', 'needs = [["bombs", "boots"]]'
    )
    graph = parse_graph(text)
    wall = graph.edges[2]
    assert wall.first == (Breaking(1),) and not wall.unlocks
    assert wall.allowed(["bombs"]) and wall.allowed(["boots"]) and not wall.allowed([])
    described = plan(graph.route("cave", "vault", ["boots"])).describe(graph)
    assert "      bomb or run into wall 1" in described.splitlines()
    with pytest.raises(GraphError, match="blast takes the number of a door"):
        parse_graph(text.replace("{ blast = 1 }", "{ blast = [1, 2] }"))


def test_the_sewers_secret_room_is_behind_a_wall_that_takes_bombs_or_the_boots() -> None:
    graph = load_graph()
    assert isinstance(graph.route("sewer_levers", "sewer_secret", []), Blocked)
    for means in ("bombs", "boots"):
        way = plan(graph.route("sewer_levers", "sewer_secret", [means]))
        assert way.edges[0].first == (Breaking(1),)
    assert plan(graph.route("sewer_secret", "sewer_levers", [])).edges


def test_an_edge_can_run_into_rocks_first() -> None:
    text = LOCKED.replace("{ unlock = 2 }", '{ bonk = [1592, 1240], to = "up" }').replace(
        'needs = ["small_key"]', 'needs = ["boots"]'
    )
    graph = parse_graph(text)
    rocks = graph.edges[2]
    assert rocks.first == (Bonking((1592, 1240), Button.UP),) and not rocks.unlocks
    assert rocks.allowed(["boots"]) and not rocks.allowed([])
    described = plan(graph.route("cave", "vault", ["boots"])).describe(graph)
    assert "      run up into the rocks from (1592,1240)" in described.splitlines()
    with pytest.raises(GraphError, match="bonk takes where Link stands"):
        parse_graph(text.replace('to = "up"', 'to = "over"'))


def test_an_edge_can_hop_off_a_ledge_first() -> None:
    text = LOCKED.replace("{ unlock = 2 }", '{ hop = [1120, 4016], to = "up" }').replace(
        'needs = ["small_key"]', "needs = []"
    )
    graph = parse_graph(text)
    ledge = graph.edges[2]
    assert ledge.first == (Hopping((1120, 4016), Button.UP),) and not ledge.unlocks
    described = plan(graph.route("cave", "vault", [])).describe(graph)
    assert "      hop up off the ledge from (1120,4016)" in described.splitlines()
    with pytest.raises(GraphError, match="hop takes where Link stands"):
        parse_graph(text.replace('to = "up"', 'to = "over"'))


def test_with_zelda_the_way_up_keeps_clear_of_the_room_of_pits() -> None:
    """Issue 46: up the corridor's stairs and along the upper level, past the room
    of pits and the lower floor beyond, where the blue guards come back."""
    graph = load_graph()
    up = plan(graph.route("zelda_cell", "castle_upper", ["zelda_following", "small_key"]))
    regions = [edge.target for edge in up.edges]
    assert regions[3:] == [
        "castle_cells_3",
        "castle_cells_2_corner",
        "castle_cells_1_corner",
        "castle_cells_1_lower",
        "castle_cells_1",
        "castle_upper",
    ]
    assert up.edges[6].first == (Hopping((1120, 4016), Button.UP),)
    # The way down is the way it was: the upper level leads only up.
    down = plan(graph.route("castle_upper", "zelda_cell", ["small_key", "big_key"]))
    assert "castle_cells_2" in [edge.target for edge in down.edges]
    assert not {"castle_cells_2_corner", "castle_cells_1_corner"} & {
        edge.target for edge in down.edges
    }


def test_the_bonk_rocks_cave_is_reached_from_the_west_and_needs_the_boots() -> None:
    graph = load_graph()
    assert isinstance(graph.route("sanctuary_yard", "bonk_cave", []), Blocked)
    way = plan(graph.route("sanctuary_yard", "bonk_cave", ["boots"]))
    assert [edge.target for edge in way.edges] == ["west_pond", "bonk_rocks", "bonk_cave"]
    assert way.edges[-1].first == (Bonking((1592, 1240), Button.UP),)
    assert plan(graph.route("bonk_cave", "sanctuary_yard", [])).edges


def test_the_lumberjacks_tree_needs_agahnim_beaten_and_the_boots() -> None:
    """Issue 41: the hole is there only once Agahnim is beaten, under a treetop
    that only a run knocks off."""
    graph = load_graph()
    for have in ([], ["boots"], ["agahnim_defeated"]):
        assert isinstance(graph.route("sanctuary_yard", "lumberjack_cave", have), Blocked)
    way = plan(graph.route("sanctuary_yard", "lumberjack_cave", ["boots", "agahnim_defeated"]))
    assert [edge.target for edge in way.edges] == [
        "west_pond",
        "mountain_foot",
        "lumberjacks",
        "lumberjack_cave",
    ]
    assert way.edges[-1].first == (Bonking((1224, 344), Button.UP),)
    back = plan(graph.route("lumberjack_cave", "sanctuary_yard", []))
    assert [edge.target for edge in back.edges][:2] == ["lumberjacks", "mountain_foot"]


def test_the_lost_woods_are_west_of_the_lumberjacks_and_need_nothing() -> None:
    """Issue 42: the mushroom's patch behind two bushes, and the thieves' hideout
    below a hole under a bush, out by its door."""
    graph = load_graph()
    to_patch = plan(graph.route("sanctuary_yard", "mushroom_patch", []))
    assert [edge.target for edge in to_patch.edges] == [
        "west_pond",
        "mountain_foot",
        "lumberjacks",
        "lost_woods",
        "mushroom_patch",
    ]
    assert to_patch.edges[-1].first == (Clear((544, 368)), Clear((528, 368)))
    down = plan(graph.route("mushroom_patch", "woods_hideout_top", []))
    assert [edge.target for edge in down.edges] == ["lost_woods", "woods_hideout_top"]
    assert down.edges[-1].first == (Clear((768, 512)), Clear((768, 528)))
    out = plan(graph.route("woods_hideout_top", "sanctuary_yard", []))
    assert [edge.target for edge in out.edges][:3] == ["woods_hideout", "lost_woods", "woods_south"]


def test_kakariko_is_south_of_the_lost_woods_and_its_cracked_walls_need_bombs() -> None:
    """Issue 43: the tavern's back door, the well dropped into from the ledge
    above, the pushes round Blind's chests, and three walls a bomb opens."""
    graph = load_graph()
    there = plan(graph.route("sanctuary_yard", "kakariko", []))
    assert [edge.target for edge in there.edges][-3:] == ["lost_woods", "woods_south", "kakariko"]
    well = plan(graph.route("kakariko", "well", []))
    assert [(edge.by, edge.at) for edge in well.edges] == [("hole", (88, 1736))]
    chests = plan(graph.route("kakariko", "blinds_chests", []))
    assert [edge.target for edge in chests.edges] == [
        "blinds_entry",
        "blinds_hideout",
        "blinds_chests",
    ]
    pushes = chests.edges[-1].first
    assert len(pushes) == 7 and all(isinstance(step, Shifting) for step in pushes)
    for top in ("well_top", "blinds_top", "chicken_house_back"):
        assert isinstance(graph.route("kakariko", top, []), Blocked)
        opened = plan(graph.route("kakariko", top, ["bombs"])).edges[-1]
        assert opened.first[0] == Breaking(0)
    back = plan(graph.route("kakariko", "sanctuary_yard", []))
    assert [edge.target for edge in back.edges][:2] == ["woods_south", "west_pond"]


def test_kakariko_is_reached_from_links_house_by_road_and_not_through_the_castle() -> None:
    """Issue 47: round the south, by the field's foot and the haunted grove."""
    graph = load_graph()
    road = [
        "field_west",
        "field_strip",
        "grove_south",
        "grove_corner",
        "kakariko_south",
        "kakariko",
    ]
    there = plan(graph.route("house_yard", "kakariko", []))
    assert [edge.target for edge in there.edges] == road
    assert all(edge.by == "edge" and not edge.needs for edge in there.edges)
    back = plan(graph.route("kakariko", "house_yard", []))
    assert [edge.target for edge in back.edges] == [*road[-2::-1], "house_yard"]
    # Put back at the castle's door after dying in the sewers, Link walks out.
    out = plan(graph.route("castle_steps", "kakariko", ["sword", "zelda_rescued"]))
    assert [edge.target for edge in out.edges][-7:] == ["house_yard", *road]
    assert not {"sewer_key", "sewer_levers"} & {edge.target for edge in out.edges}


def test_an_edge_can_push_or_pull_something_first() -> None:
    pushed = parse_graph(LOCKED.replace("{ unlock = 2 }", '{ push = [716, 2608], to = "right" }'))
    assert pushed.edges[2].first == (Shifting((716, 2608), Button.RIGHT),)
    pulled = parse_graph(
        LOCKED.replace("{ unlock = 2 }", '{ pull = [1360, 376], to = "down", far = 4 }')
    )
    assert pulled.edges[2].first == (Shifting((1360, 376), Button.DOWN, pull=True, far=4),)
    text = plan(pulled.route("cave", "vault", ["small_key"])).describe(pulled)
    assert "      pull down from (1360,376)" in text.splitlines()
    for wrong in (
        "{ push = [1, 2] }",
        '{ push = [1, 2], to = "north" }',
        '{ pull = [1, 2], to = "up", by = 3 }',
    ):
        with pytest.raises(GraphError, match="takes where Link stands"):
            parse_graph(LOCKED.replace("{ unlock = 2 }", wrong))


def test_a_door_once_opened_needs_no_key() -> None:
    graph = parse_graph(LOCKED)
    locked = graph.edges[2]
    assert locked.missing([]) == ("small_key",)
    assert locked.missing([locked.unlocked]) == ()
    assert isinstance(graph.route("cave", "vault", []), Blocked)
    plan(graph.route("cave", "vault", [locked.unlocked]))


def test_a_door_the_game_says_is_open_needs_no_key() -> None:
    """Issue 55: a file played again after a death has the doors it opened before,
    with their keys spent. The game's flags for the room say so."""
    graph = parse_graph(LOCKED)
    locked = graph.edges[2]
    assert graph.door_rooms() == {locked: 0xE0}  # the door is in the cave, room 00E0
    assert graph.opened({}) == frozenset()
    assert graph.opened({0xE0: 0x8000 >> 1}) == frozenset()  # another door of the room
    assert graph.opened({0xE1: 0x8000 >> 2}) == frozenset()  # the same door of another room
    opened = graph.opened({0xE0: 0x8000 >> 2})
    assert opened == {locked.unlocked}
    plan(graph.route("cave", "vault", opened))
    gated = parse_graph(LOCKED.replace("{ unlock = 2 }", "{ gate = [352, 4208] }"))
    assert gated.door_rooms() == {}  # the game keeps no flag for a gate
    # The castle dungeon's first locked door, as the file saved mid-escape had it.
    castle = load_graph()
    assert isinstance(castle.route("castle_cells_1", "castle_cells_1_lower", []), Blocked)
    plan(castle.route("castle_cells_1", "castle_cells_1_lower", castle.opened({0x72: 0x8000})))


TWO_DOORS = """
format = "alttp-bot graph 1"

[regions.hall]
place = "room 0010"

[regions.middle]
place = "room 0011"
vanilla = ["small_key"]

[regions.end]
place = "room 0012"

[[edges]]
from = "hall"
to = "middle"
by = "door"
side = "up"
first = [{ unlock = 0 }]
needs = ["small_key"]

[[edges]]
from = "middle"
to = "end"
by = "door"
side = "up"
first = [{ unlock = 1 }]
needs = ["small_key"]

[[edges]]
from = "middle"
to = "hall"
by = "door"
side = "down"
"""


def test_counted_each_locked_door_still_shut_uses_up_a_key() -> None:
    """Issue 56: one key is not two. Without a count, one opens every door."""
    graph = parse_graph(TWO_DOORS)
    first, second = graph.edges[0], graph.edges[1]
    plan(graph.route("hall", "end", ["small_key"]))  # had or not, as before
    assert plan(graph.route("hall", "end", ["small_key"])).keys is None
    assert isinstance(graph.route("hall", "end", ["small_key"], keys=1), Blocked)
    assert plan(graph.route("hall", "end", ["small_key"], keys=2)).keys == 0
    assert plan(graph.route("hall", "middle", ["small_key"], keys=2)).keys == 1
    blocked(graph.route("hall", "middle", [], keys=0))
    # A door already open takes none.
    assert plan(graph.route("hall", "end", ["small_key", first.unlocked], keys=1)).keys == 0
    assert plan(graph.route("hall", "end", [first.unlocked, second.unlocked], keys=0)).keys == 0


def test_counted_a_key_the_unrandomized_game_gives_is_one_more_once() -> None:
    graph = parse_graph(TWO_DOORS)
    way = plan(graph.route("hall", "end", ["small_key"], keys=1, vanilla=True))
    assert way.keys == 0  # one spent on the first door, one given past it and spent
    assert isinstance(graph.route("hall", "end", [], keys=0, vanilla=True), Blocked)


def test_the_sewers_two_locked_doors_take_two_keys() -> None:
    """On seed 5yoA64E4Mm Link held one key in the sewers' key room, and the way
    to the secret room was planned through both locked doors with it."""
    sewers = load_graph()
    have = ["small_key", "bombs", "lamp"]
    assert isinstance(sewers.route("sewer_key", "sewer_secret", have, keys=1), Blocked)
    assert plan(sewers.route("sewer_key", "sewer_water_2", have, keys=1)).keys == 0
    plan(sewers.route("sewer_key", "sewer_secret", have, keys=2))
    plan(sewers.route("sewer_water_2", "sewer_secret", have, keys=1))  # with the rats' key


def test_after_the_rescue_the_secret_room_is_behind_the_throne_again() -> None:
    """Issue 88: the mantle stays moved once Zelda is rescued, and the escape opened
    the sewers' locked doors, so the secret room is walked to with no key."""
    graph = load_graph()
    opened = [
        edge.unlocked
        for edge in graph.edges
        if edge.source.startswith("sewer") and "small_key" in edge.needs
    ]
    have = ["lamp", "bombs", "sword", *opened]
    assert isinstance(graph.route("castle_hall", "sewer_secret", have, keys=0), Blocked)
    way = plan(graph.route("castle_hall", "sewer_secret", [*have, "zelda_rescued"], keys=0))
    assert ("throne_room", "sewer_entry") in [(edge.source, edge.target) for edge in way.edges]


class SavedRooms:
    """Work RAM with some rooms' saved words set."""

    def __init__(self, words: dict[int, int]) -> None:
        self.words = words

    def read_many(self, ranges: list[tuple[int, int]]) -> list[bytes]:
        found = []
        for address, size in ranges:
            room = (address - mm.ROOM_FLAGS.address) // 2
            found.append(self.words.get(room, 0).to_bytes(size, "little"))
        return found


def test_the_doors_opened_are_read_from_the_save_and_the_room_link_is_in() -> None:
    """A room's word is saved as Link leaves it: for the room he is in, its doors
    are read from the game's flags for the room."""
    saved = cast(Emulator, SavedRooms({0x72: 0x8000 | 0x0400 | 0x000F, 0x71: 0x4000}))
    outside = state(OUTSIDE_VALUES)
    assert doors_opened(saved, outside, [0x72, 0x71, 0x80]) == {
        0x72: 0x8000,  # only the doors' bits
        0x71: 0x4000,
        0x80: 0,
    }
    inside = state(OUTSIDE_VALUES, indoors=1, room=0x80, room_doors_opened=0x20)
    assert doors_opened(saved, inside, [0x72, 0x80])[0x80] == 0x2000


# --- telling regions apart ---


def split_room() -> TileGrid:
    """A room with a wall down the middle: two parts with no way between."""
    tiles = bytearray([0x01]) * (ROOM_TILES * ROOM_TILES)
    for row in range(2, 12):
        for column in (*range(2, 10), *range(12, 20)):
            tiles[row * ROOM_TILES + column] = 0x00
    return room_grid(0x0104, bytes(tiles), bytes([0x1C]) * len(tiles))


TWO_PARTS = """
format = "alttp-bot graph 1"
[regions.west]
place = "room 0104"
anchor = [2080, 8224]
[regions.east]
place = "room 0104"
anchor = [2160, 8224]
[regions.yard]
place = "overworld 2C"
[[edges]]
from = "west"
to = "east"
by = "walk"
"""


def test_link_is_in_the_region_whose_anchor_he_can_walk_to() -> None:
    graph, grid = parse_graph(TWO_PARTS), split_room()
    west = graph.locate(state(link_x=2072, link_y=8250), grid)
    east = graph.locate(state(link_x=2180, link_y=8250), grid)
    assert west is not None and east is not None
    assert (west.key, east.key) == ("west", "east")
    # A place with one region needs no grid, and a place with none has no region.
    yard = graph.locate(state(OUTSIDE_VALUES))
    assert yard is not None and yard.key == "yard"
    assert graph.locate(state(room=0x0055), grid) is None
    assert graph.locate(state(link_x=2072, link_y=8250)) is None  # two regions and no grid


def test_with_no_wall_between_two_anchors_the_nearer_region_is_the_one() -> None:
    graph = parse_graph(TWO_PARTS)
    tiles = bytearray(split_room().layers[0])
    for column in (10, 11):
        for row in range(2, 12):
            tiles[row * ROOM_TILES + column] = 0x00
    grid = room_grid(0x0104, bytes(tiles), bytes([0x1C]) * len(tiles))
    near_east = graph.locate(state(link_x=2150, link_y=8250), grid)
    assert near_east is not None and near_east.key == "east"


def test_in_deep_water_link_is_in_the_region_he_is_the_shortest_swim_from() -> None:
    tiles = bytearray([0x01]) * (64 * 64)
    for row in range(2, 12):
        for column in range(2, 30):
            tiles[row * 64 + column] = 0x00 if column < 10 else 0x08
    grid = TileGrid(Plane.LIGHT_WORLD, 2048, 2560, 64, 64, (bytes(tiles),))
    graph = parse_graph(
        TWO_PARTS.replace("room 0104", "overworld 2C")
        .replace('[regions.yard]\nplace = "overworld 2C"', '[regions.yard]\nplace = "room 0001"')
        .replace("[2080, 8224]", "[2080, 2592]")  # on the bank
        .replace("[2160, 8224]", "[2240, 2592]")  # out in the water
    )

    def where(x: int, action: int, flippers: int) -> str | None:
        values = {"link_x": x, "link_y": 2600, "link_state": action, "flippers": flippers}
        region = graph.locate(state(OUTSIDE_VALUES, **values), grid)
        return region.key if region else None

    assert where(2090, 0, 0) == where(2090, 0, 1) == "west"
    assert where(2220, mm.LINK_SWIMMING, 1) == "east"
    assert where(2130, mm.LINK_SWIMMING, 1) == "west"
    assert where(2220, 0, 0) is None


def test_a_passage_is_an_exit_only_the_graph_knows_of() -> None:
    graph = load_graph()
    edge = next(edge for edge in graph.edges if edge.target == "under_bridge" and edge.side)
    assert edge.kind is ExitKind.PASSAGE and edge.swims
    tiles = bytes([0x08]) * (64 * 64)
    grid = TileGrid(Plane.LIGHT_WORLD, 2560, 2560, 64, 64, (tiles,))
    found = passage(edge, NavGrid(grid, SWIMMING).reach((2960, 2856, 0)))
    assert found is not None and (found.spot, found.button) == (edge.at, Button.LEFT)
    assert passage(edge, NavGrid(grid).reach((2960, 2856, 0))) is None  # no way but to swim
    for missing in ('side = "left"', "at = [1, 1]"):
        text = TWO_PARTS.replace('by = "walk"', 'by = "passage"\nside = "left"\nat = [1, 1]')
        with pytest.raises(GraphError, match="needs at and side"):
            parse_graph(text.replace(missing, ""))


def test_an_edge_by_the_mirror_is_used_where_it_says_with_the_mirror_on_y() -> None:
    edge = next(edge for edge in load_graph().edges if edge.kind is ExitKind.MIRROR)
    assert (edge.source, edge.target) == ("dark_mountain", "spectacle_rock")
    assert "mirror" in edge.needs
    assert step_text(Equipping("mirror")) == "put the mirror on Y"
    text = TWO_PARTS.replace('by = "walk"', 'by = "mirror"')
    with pytest.raises(GraphError, match="by the mirror, so it needs at"):
        parse_graph(text)


def test_death_mountain_is_climbed_through_the_dark_cave() -> None:
    """Issue 66: the glove lifts the rock before the cave, the lamp lights it, and
    the mirror is wanted only for Spectacle Rock and the Tower of Hera."""
    graph = load_graph()
    have = ["zelda_rescued", "sword", "gloves", "lamp"]
    for region in ("old_man_home", "spectacle_cave"):
        there = graph.route("links_house", region, have)
        assert isinstance(there, Plan), region
        assert isinstance(graph.route(region, "links_house", have), Plan), region
        for without in ("gloves", "lamp"):
            less = [each for each in have if each != without]
            assert isinstance(graph.route("links_house", region, less), Blocked), (region, without)
    for region in ("spectacle_rock", "hera_entrance"):
        assert isinstance(graph.route("links_house", region, have), Blocked), region
        there = graph.route("links_house", region, [*have, "mirror"])
        assert isinstance(there, Plan) and "dark_mountain" in str(there), region
        assert isinstance(graph.route(region, "links_house", [*have, "mirror"]), Plan), region


def test_the_old_man_following_is_read_from_who_follows_link() -> None:
    held = having(state(follower=mm.FOLLOWER_OLD_MAN))
    assert "old_man_following" in held and "no_follower" not in held


def test_each_whirlpool_needs_the_flippers_and_leads_to_its_partner() -> None:
    graph = load_graph()
    pools = [edge for edge in graph.edges if edge.kind is ExitKind.WHIRLPOOL]
    assert all(edge.swims for edge in pools)
    # The game's own table, by screen.
    pairs = {("35", "0F"), ("15", "33"), ("12", "3F")}
    found = {(graph.region(e.source).place[-2:], graph.region(e.target).place[-2:]) for e in pools}
    assert found == pairs | {(b, a) for a, b in pairs}
    assert len({(graph.region(edge.source).place, edge.at) for edge in pools}) == 6
    for missing in ("at = [1, 1]", 'needs = ["flippers"]'):
        text = TWO_PARTS.replace(
            'by = "walk"', 'by = "whirlpool"\nat = [1, 1]\nneeds = ["flippers"]'
        )
        with pytest.raises(GraphError, match="needs at and the flippers"):
            parse_graph(text.replace(missing, ""))


def test_the_way_from_zoras_ledge_to_the_lake_is_by_whirlpool() -> None:
    graph = load_graph()
    plan = graph.route("zoras_ledge", "lake_north", ["flippers"])
    assert not isinstance(plan, Blocked) and "lake_pool" in [e.target for e in plan.edges]
    assert isinstance(graph.route("falls", "lake_pool", ["gloves", "boots"]), Blocked)


def test_a_region_reached_one_way_only_is_not_mistaken_for_where_link_came_from() -> None:
    # Outdoors, a ledge to jump down: from the top both anchors can be walked
    # to, and from the bottom only the lower one.
    tiles = bytearray([0x01]) * (64 * 64)
    for row in range(2, 20):
        for column in range(2, 12):
            tiles[row * 64 + column] = 0x29 if row in (9, 10) else 0x00
    grid = TileGrid(Plane.LIGHT_WORLD, 2048, 2560, 64, 64, (bytes(tiles),))
    graph = parse_graph(
        TWO_PARTS.replace("room 0104", "overworld 2C")
        .replace('[regions.yard]\nplace = "overworld 2C"', '[regions.yard]\nplace = "room 0001"')
        .replace("[2080, 8224]", "[2080, 2592]")  # above the ledge
        .replace("[2160, 8224]", "[2080, 2672]")  # below it
    )
    nav = NavGrid(grid)
    assert nav.reach((2080, 2592, 0)).can_reach(2080, 2672, 0)
    assert not nav.reach((2080, 2672, 0)).can_reach(2080, 2592, 0)
    above = graph.locate(state(OUTSIDE_VALUES, link_x=2100, link_y=2592), grid)
    below = graph.locate(state(OUTSIDE_VALUES, link_x=2100, link_y=2680), grid)
    assert above is not None and below is not None
    assert (above.key, below.key) == ("west", "east")


# --- the graph that comes with the bot ---


def test_the_bots_own_graph_is_sound() -> None:
    graph = load_graph()
    assert graph.problems() == []
    assert len(graph.regions) >= 40 and len(graph.edges) >= 70
    known = {
        LINKS_HOUSE,
        *(point.name for name in ROUTES for point in load_route(name).checkpoints),
    }
    for region in graph.regions.values():
        assert set(region.states) <= known, f"{region.key} names a savestate that is not a fixture"
        assert region.name != region.key, f"{region.key} has no name"
    # An edge is marked checked only where a savestate can start the validator off.
    startable = {region.key for region in graph.regions.values() if region.states}
    assert startable and all(
        isinstance(graph.route(edge.source, edge.source), Plan) for edge in graph.edges
    )
    for edge in graph.edges:
        if edge.checked:
            assert any(
                isinstance(graph.route(start, edge.source, vanilla=True), Plan)
                for start in startable
            ), f"{edge} is marked checked and no savestate can reach it"


def test_there_is_a_route_from_links_bed_to_the_eastern_palace_boss_door() -> None:
    graph = load_graph()
    route = plan(graph.route("links_house", "palace_boss_door", vanilla=True))
    places = [graph.region(key).place for key in route.regions]
    assert places[0] == "room 0104" and places[-1] == "room 00D8"
    for wanted in ("room 0055", "room 0080", "room 0012", "overworld 1E", "room 00C9"):
        assert wanted in places  # the passage, Zelda's cell, the sanctuary, the palace
    assert places.index("room 0080") < places.index("room 0012") < places.index("room 00C9")
    assert {"zelda_rescued", "big_key", "lamp", "sword", "bow"} <= route.have
    # Only an arrow kills the red eyegore before the boss's door.
    have = ["lamp", "sword", "big_key", "small_key"]
    assert "bow" in str(blocked(graph.route("palace_lobby", "palace_boss_door", have)))
    assert plan(graph.route("palace_lobby", "palace_boss_door", [*have, "bow"]))
    # Every edge on it could be taken with what Link had by then.
    held = graph.arrive("links_house", (), vanilla=True)
    for edge in route.edges:
        assert edge.allowed(held), str(edge)
        held = graph.arrive(edge.target, held, vanilla=True)
    # Counting on nothing, it stops where the first thing is needed.
    stuck = blocked(graph.route("links_house", "palace_boss_door"))
    assert "castle_garden" in stuck.reached and "castle_hall" not in stuck.reached
    assert "sword" in str(stuck)


# --- acting on it, on the made-up game ---


def test_clearing_walks_beside_the_block_faces_it_and_lifts() -> None:
    tiles = bytearray([0x01]) * (ROOM_TILES * ROOM_TILES)
    for row in range(1, 12):
        for column in range(1, 12):
            tiles[row * ROOM_TILES + column] = 0x00
    bush = (X0 + 48, Y0 + 48, 16, 16)
    for row in (6, 7):
        for column in (6, 7):
            tiles[row * ROOM_TILES + column] = 0x50
    grid = room_grid(0x0104, bytes(tiles), bytes([0x1C]) * len(tiles))
    walls = [
        (X0 + 8 * (index % ROOM_TILES), Y0 + 8 * (index // ROOM_TILES), 8, 8)
        for index, tile in enumerate(tiles)
        if tile != 0x00 and index // ROOM_TILES < 14 and index % ROOM_TILES < 14
    ]
    game = WalkGame(walls, start=(X0 + 48, Y0 + 8 * 10 - 8))  # below the bush, two tiles off
    reach = NavGrid(grid).reach((game.px, game.py, 0))
    clearing = Clearing(Clear((bush[0], bush[1])), reach)
    held: list[Button] = []
    for _ in range(300):
        buttons = clearing.update(GameState.read(game), grid)
        if clearing.done:
            break
        held.append(buttons)
        game.step(buttons)
    assert clearing.done and clearing.problem is None
    assert game.px == X0 + 48 and abs(game.py - (Y0 + 56)) <= 1  # touching its lower side
    pressed = [index for index, buttons in enumerate(held) if buttons is Button.A]
    assert len(pressed) == 4 and pressed[2] - pressed[1] == 41  # lift, wait, throw
    lean = pressed[0]
    assert held[lean - 6 : lean] == [Button.UP] * 6  # into the bush first

    walled_in = NavGrid(grid).reach((X0 + 8, Y0 + 8, 0))
    out_of_reach = Clearing(Clear((X0 + 400, Y0 + 400)), walled_in)
    assert (
        out_of_reach.done
        and out_of_reach.problem == f"no way to the bush at ({X0 + 400},{Y0 + 400})"
    )


def test_a_way_through_bushes_names_the_first_bush_on_it() -> None:
    """Issue 50: boxed in by bushes beside the fortune teller's house, a way is cut."""
    tiles = bytearray([0x01]) * (ROOM_TILES * ROOM_TILES)
    for row in range(1, 12):
        for column in range(1, 12):
            tiles[row * ROOM_TILES + column] = 0x00
    for row in range(1, 12):  # a hedge right across, two bushes thick
        for column in (6, 7):
            tiles[row * ROOM_TILES + column] = 0x50
    grid = room_grid(0x0104, bytes(tiles), bytes([0x1C]) * len(tiles))
    start, goal = (X0 + 8, Y0 + 32, 0), (X0 + 80, Y0 + 32)
    assert NavGrid(grid).plan(start, goal, 0) is None  # bushes are walls to walk
    route = NavGrid(grid, Costs(bushes=4.0)).plan(start, goal, 0)
    assert route is not None
    assert first_bush(grid, start[:2], route.waypoints) == (X0 + 48, Y0 + 32)
    assert first_bush(grid, start[:2], [(X0 + 24, Y0 + 32)]) is None  # short of the hedge


def test_a_traveller_with_nothing_to_do_is_done() -> None:
    traveller = Traveller(parse_graph(SMALL), [], TileReader())
    assert traveller.done and traveller.problem is None and traveller.edge is None


# --- the command line ---


def test_the_command_line_lists_the_graph_and_plans_across_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["graph", "list"]) == 0
    listing = capsys.readouterr().out
    assert "links_house          room 0104     Link's house" in listing
    assert "    ok -> house_yard           by door 0" in listing
    assert "       -> house_east           by edge right  needs zelda_rescued" in listing
    assert "284 regions, 648 edges, 80 of them checked" in listing and "problem" not in listing

    assert main(["graph", "route", "links_house", "throne_room", "--have", "sword, lamp"]) == 0
    steps = capsys.readouterr().out
    assert steps.startswith("From Link's house:") and "(not checked)" not in steps
    assert (
        "lift the bush at (2432,1696)" in steps and "7. take the stairs to the throne room" in steps
    )

    assert main(["graph", "route", "links_house", "throne_room"]) == 1
    blocked = capsys.readouterr().out
    assert "without: " in blocked and "sword" in blocked.split("without: ")[1].strip().split(", ")
    assert main(["graph", "route", "links_house", "the_moon"]) == 1
    assert "no region called 'the_moon'" in capsys.readouterr().err


# --- shutters ---


def test_a_shut_shutter_is_what_stands_in_the_way_of_a_door_edge() -> None:
    def door(slot: int, kind: int, side: Side, open_: bool) -> Door:
        return Door(slot, kind, side, 0, Position(Plane.UNDERWORLD, X0, Y0), open_)

    shut = door(1, 0x44, Side.SOUTH, False)
    room = cast(RoomObjects, SimpleNamespace(doors=(door(0, 0x1C, Side.NORTH, False), shut)))
    assert shut_shutter(room, Edge("a", "b", "door", slot=1)) is shut
    assert shut_shutter(room, Edge("a", "b", "door", side=Button.DOWN)) is shut
    assert (
        shut_shutter(room, Edge("a", "b", "door", slot=0)) is None
    )  # a locked door, not a shutter
    assert shut_shutter(room, Edge("a", "b", "door", side=Button.UP)) is None
    assert shut_shutter(room, Edge("a", "b", "stairs")) is None
    assert shut_shutter(None, Edge("a", "b", "door", slot=1)) is None


def test_an_edge_can_bomb_a_cracked_wall_outdoors_or_fight_first() -> None:
    """Issue 45: the caves by the lake are behind cracked walls, and the mini
    moldorms keep a shutter shut."""
    bombed = parse_graph(LOCKED.replace("{ unlock = 2 }", "{ bomb = [2664, 3848] }"))
    assert bombed.edges[2].first == (Bombing((2664, 3848)),)
    text = plan(bombed.route("cave", "vault", ["small_key"])).describe(bombed)
    assert "      bomb the cracked wall from (2664,3848)" in text.splitlines()
    fought = parse_graph(
        LOCKED.replace("{ unlock = 2 }", "{ fight = [[1, 2, 3, 4], [5, 6, 7, 8]] }")
    )
    assert fought.edges[2].first == (Fighting(((1, 2, 3, 4), (5, 6, 7, 8))),)
    assert parse_graph(LOCKED.replace("{ unlock = 2 }", "{ fight = [] }")).edges[2].first == (
        Fighting(),
    )
    with pytest.raises(GraphError, match="bomb takes where"):
        parse_graph(LOCKED.replace("{ unlock = 2 }", '{ bomb = [1, 2], to = "up" }'))


def test_the_hookshot_the_hammer_and_a_thrown_bomb_are_things_to_do_first() -> None:
    """Issue 66: the broken bridge, the pegs of the upper one, and Paradox Cave's switch."""
    for text, step, says in (
        (
            '{ hook = [2816, 736], to = "right" }',
            Hooking((2816, 736), Button.RIGHT),
            "hookshot right from (2816,736)",
        ),
        (
            '{ pound = [3048, 192], to = "left" }',
            Pounding((3048, 192), Button.LEFT),
            "hammer the peg left of (3048,192)",
        ),
        (
            '{ bomb = [8056, 7320], throw = "up" }',
            Bombing((8056, 7320), Button.UP),
            "throw a bomb up from (8056,7320)",
        ),
    ):
        edge = parse_graph(LOCKED.replace("{ unlock = 2 }", text)).edges[2]
        assert edge.first == (step,) and step_text(step) == says
    for wrong in ("{ hook = [1, 2] }", '{ pound = [1, 2], to = "north" }'):
        with pytest.raises(GraphError, match="takes where Link stands and to"):
            parse_graph(LOCKED.replace("{ unlock = 2 }", wrong))
    with pytest.raises(GraphError, match="throw = one of"):
        parse_graph(LOCKED.replace("{ unlock = 2 }", '{ bomb = [1, 2], throw = "north" }'))


def test_the_east_of_death_mountain_is_come_to_by_the_hookshot_or_the_hammer() -> None:
    """Issue 66. The broken bridge is crossed one way only: back is over the pegs,
    or by a restart."""
    graph = load_graph()
    west = ["zelda_rescued", "no_follower", "sword", "gloves", "lamp"]
    for region in ("spiral_cave", "paradox_lower", "paradox_upper"):
        for tools in (["hookshot"], ["mirror", "hammer"]):
            have = [*west, "bombs", *tools]
            assert isinstance(graph.route("links_house", region, have), Plan), (region, tools)
        assert isinstance(graph.route("links_house", region, [*west, "bombs"]), Blocked), region
    hooked = [*west, "hookshot"]
    back = graph.route("east_mountain", "mountain", hooked)
    assert isinstance(back, Plan) and any(edge.restarts for edge in back.edges)
    over = graph.route("east_mountain", "hera_grounds", [*hooked, "hammer"])
    assert isinstance(over, Plan) and not any(edge.restarts for edge in over.edges)
    # The chests past the blue blocks and the bomb wall take bombs; Spiral Cave does not.
    assert isinstance(graph.route("east_mountain", "spiral_cave", hooked), Plan)
    for region in ("paradox_lower", "paradox_upper"):
        assert isinstance(graph.route("east_mountain", region, hooked), Blocked), region


def test_the_cape_and_a_medallion_are_things_to_do_first() -> None:
    caped = parse_graph(LOCKED.replace("{ unlock = 2 }", "{ cape = [2040, 1664] }"))
    assert any(edge.first == (Cloaking((2040, 1664)),) for edge in caped.edges)
    cast = parse_graph(LOCKED.replace("{ unlock = 2 }", '{ cast = "bombos" }'))
    assert any(edge.first == (Casting(("bombos",)),) for edge in cast.edges)
    either = parse_graph(LOCKED.replace("{ unlock = 2 }", '{ cast = ["bombos", "quake"] }'))
    assert any(edge.first == (Casting(("bombos", "quake")),) for edge in either.edges)
    with pytest.raises(GraphError, match="cape takes only"):
        parse_graph(LOCKED.replace("{ unlock = 2 }", '{ cape = [1, 2], to = "up" }'))
    with pytest.raises(GraphError, match="the medallions to cast"):
        parse_graph(LOCKED.replace("{ unlock = 2 }", '{ cast = "ether" }'))


def test_agahnims_tower_wants_the_cape_and_the_magic_to_wear_it() -> None:
    """The lightning across its door lets the cape by, which drains magic while worn."""
    graph = load_graph()
    tower = "tower_entry"
    assert isinstance(graph.route("castle_wall_west", tower, frozenset({"cape"})), Blocked)
    have = frozenset({"cape", "cape_magic"})
    assert isinstance(graph.route("castle_wall_west", tower, have), Plan)
    assert "cape_magic" in having(state(cape=1, magic=mm.CAPE_MAGIC))
    assert "cape_magic" not in having(state(cape=1, magic=mm.CAPE_MAGIC - 1))
    with pytest.raises(GraphError, match="fight takes a list"):
        parse_graph(LOCKED.replace("{ unlock = 2 }", "{ fight = [[1, 2, 3]] }"))


def test_an_edge_can_fight_one_part_of_a_room_or_cross_from_refuge_to_refuge() -> None:
    """Issue 29: in the Eastern Palace's room of bones only its own stalfos keep
    the shutters shut, and the balls of its hall are crossed from nook to nook."""
    fought = parse_graph(LOCKED.replace("{ unlock = 2 }", "{ fight = [], within = [1, 2, 3, 4] }"))
    assert fought.edges[2].first == (Fighting((), (1, 2, 3, 4)),)
    some = parse_graph(LOCKED.replace("{ unlock = 2 }", "{ fight = [], every = false }"))
    assert some.edges[2].first == (Fighting(every=False),)
    sheltered = parse_graph(
        LOCKED.replace("{ unlock = 2 }", "{ shelter = [[1, 2], [3, 4]], lanes = [5, 6] }")
    )
    assert sheltered.edges[2].first == (Sheltering(((1, 2), (3, 4)), (5, 6)),)
    text = plan(sheltered.route("cave", "vault", ["small_key"])).describe(sheltered)
    assert "      cross from refuge to refuge, 2 of them" in text.splitlines()
    with pytest.raises(GraphError, match="fight takes a list"):
        parse_graph(LOCKED.replace("{ unlock = 2 }", "{ fight = [], within = [1, 2] }"))
    with pytest.raises(GraphError, match="shelter takes a list"):
        parse_graph(LOCKED.replace("{ unlock = 2 }", "{ shelter = [] }"))
    waited = parse_graph(LOCKED.replace("{ unlock = 2 }", "{ wait = 150 }"))
    assert waited.edges[2].first == (Waiting(150),)
    assert (
        "      wait 150 frames"
        in plan(waited.route("cave", "vault", ["small_key"])).describe(waited).splitlines()
    )
    with pytest.raises(GraphError, match="wait takes only a number"):
        parse_graph(LOCKED.replace("{ unlock = 2 }", "{ wait = 0 }"))


def test_the_eastern_palace_is_walked_without_the_lamp_but_for_its_dark_room() -> None:
    """Issue 29: the compass, map and cannonball chests can be had without the
    lamp; the dark room, and so its key, cannot."""
    graph = load_graph()
    for region in ("palace_compass", "palace_east_chest", "palace_hall", "palace_below"):
        plan(graph.route("palace_lobby", region, []))
    assert isinstance(graph.route("palace_lobby", "palace_dark_east", []), Blocked)
    dark = plan(graph.route("palace_lobby", "palace_dark_pots", ["lamp"]))
    assert [edge.target for edge in dark.edges][-2:] == ["palace_dark_east", "palace_dark_pots"]


def test_the_south_is_walked_to_with_bombs_and_a_sword() -> None:
    """Issue 45: the dam's two block puzzles shut each other, so the levers are
    reached by going out and in again; the caves by the lake need bombs, and the
    moldorms' room a sword."""
    graph = load_graph()
    assert plan(graph.route("house_yard", "dam_chest", [])).edges[-1].first == (
        Shifting((5864, 8608), Button.UP, far=16),
        Shifting((5896, 8608), Button.UP, far=16),
        Shifting((5896, 8588), Button.LEFT, far=16),
    )
    there = plan(graph.route("dam_chest", "dam_switches", []))
    assert [edge.target for edge in there.edges] == ["dam_yard", "dam_entry", "dam_switches"]
    for target in ("moldorm_top", "ice_rod_cave"):
        assert isinstance(graph.route("house_yard", target, ["sword"]), Blocked)
    plan(graph.route("house_yard", "ice_rod_cave", ["bombs"]))
    assert isinstance(graph.route("house_yard", "moldorm_top", ["bombs"]), Blocked)
    fight = plan(graph.route("house_yard", "moldorm_top", ["bombs", "sword"])).edges[-1]
    assert isinstance(fight.first[0], Fighting) and len(fight.first[0].areas) == 3


def test_a_cracked_wall_the_game_says_is_open_needs_no_bomb() -> None:
    """Issue 62: a wall broken once stays open, as the room's flags keep it, so
    the check behind it can be walked to with no bombs left."""
    graph = load_graph()
    rescued = frozenset({"zelda_rescued"})
    for below, behind, room in (
        ("blinds_hideout", "blinds_top", 0x11D),
        ("well", "well_top", 0x2F),
        ("chicken_house", "chicken_house_back", 0x108),
    ):
        assert isinstance(graph.route(below, behind, rescued), Blocked), behind
        plan(graph.route(below, behind, rescued | {"bombs"}))
        assert graph.opened({room: 0x8000 >> 1}) == frozenset()  # another door
        plan(graph.route(below, behind, rescued | graph.opened({room: 0x8000})))


def test_pegs_flying_tiles_and_torches_are_things_to_do_first() -> None:
    """Issue 68: what the Tower of Hera's rooms ask."""
    for text, step, says in (
        (
            '{ strike = [896, 1952], up = "blue" }',
            Striking((896, 1952), "blue"),
            "have the blue pegs up, by the crystal switch at (896,1952)",
        ),
        (
            "{ swat = [3704, 4264] }",
            Swatting((3704, 4264)),
            "break the flying floor tiles from (3704,4264)",
        ),
        ("{ light = [0, 1, 3, 2] }", Lighting((0, 1, 3, 2)), "light torches 0, 1, 3, 2"),
    ):
        edge = parse_graph(LOCKED.replace("{ unlock = 2 }", text)).edges[2]
        assert edge.first == (step,) and step_text(step) == says
    for wrong in ('{ strike = [1, 2], up = "red" }', "{ swat = [1, 2], to = 3 }", "{ light = [] }"):
        with pytest.raises(GraphError):
            parse_graph(LOCKED.replace("{ unlock = 2 }", wrong))


def test_praying_and_stepping_on_a_switch_are_things_to_do_first() -> None:
    """Issue 67: what the Desert Palace's door and its room of pots ask."""
    for text, step, says in (
        (
            '{ pray = [992, 3960], to = "up" }',
            Praying((992, 3960), Button.UP),
            "pray up with the book at (992,3960)",
        ),
        ("{ tread = [1616, 3952] }", Treading((1616, 3952)), "step on the switch at (1616,3952)"),
    ):
        edge = parse_graph(LOCKED.replace("{ unlock = 2 }", text)).edges[2]
        assert edge.first == (step,) and step_text(step) == says
    for wrong in (
        "{ pray = [1, 2] }",
        '{ pray = [1, 2], to = "in" }',
        "{ tread = [1, 2], to = 3 }",
    ):
        with pytest.raises(GraphError):
            parse_graph(LOCKED.replace("{ unlock = 2 }", wrong))


def test_the_desert_palace_is_gone_through_with_its_keys_and_big_key() -> None:
    """Issue 67: from the statue before its door, by the ledge and the door behind the
    rocks, to the Lanmolas; and out by that back door, where the prize puts Link."""
    graph = load_graph()
    held = {"sword", "book", "gloves", "lamp", "small_key", "big_key"}
    way = graph.route("desert", "desert_boss", held)
    assert not isinstance(way, Blocked)
    seen = [edge.target for edge in way.edges]
    assert seen.index("desert_ledge") < seen.index("desert_back") < seen.index("desert_torches")
    for lacking in ("book", "gloves", "big_key"):
        assert isinstance(graph.route("desert", "desert_boss", held - {lacking}), Blocked), lacking
    assert not isinstance(graph.route("desert_back_step", "desert", held), Blocked)


def test_the_tower_of_hera_is_climbed_with_its_big_key() -> None:
    """Issue 68: from its door to Moldorm, and to the big chest by the fall."""
    graph = load_graph()
    keyed = {"sword", "big_key"}
    up = graph.route("hera_entrance", "hera_boss", keyed)
    assert not isinstance(up, Blocked)
    seen = [edge.target for edge in up.edges]
    assert seen.index("hera_second_top") < seen.index("hera_fourth") < seen.index("hera_top")
    assert isinstance(graph.route("hera_entrance", "hera_boss", {"sword"}), Blocked)
    fall = graph.route("hera_fourth", "hera_big_chest", keyed)
    assert not isinstance(fall, Blocked) and [edge.by for edge in fall.edges] == ["hole"]
