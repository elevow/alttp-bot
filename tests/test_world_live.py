"""The world graph against the real game. Run with `pytest --emulator`."""

from collections.abc import Callable

import pytest

from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.gamestate import GameState
from alttp_bot.journey import Verdict, travel, validate
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import Edge, Plan, WorldGraph, having, load_graph, parse_graph

pytestmark = pytest.mark.needs_emulator

# Every fixture, and the region of the graph it starts in.
REGIONS = {
    "links_house": "links_house",
    "house_door": "house_yard",
    "castle_gate": "castle_approach",
    "secret_bush": "castle_approach",
    "secret_passage": "secret_passage",
    "castle_uncle": "secret_passage",
    "castle_guard": "secret_passage",
    "castle_heart": "secret_passage",
    "castle_courtyard": "castle_garden",
    "castle_door": "castle_steps",
    "castle_hall": "castle_hall",
    "castle_west": "castle_west",
    "castle_rampart": "castle_wall_west",
    "castle_throne": "throne_room",
}


@pytest.fixture(scope="module")
def graph() -> WorldGraph:
    return load_graph()


@pytest.fixture(scope="module")
def tables() -> OverworldTables:
    return OverworldTables.load(load_config().rom_path)


@pytest.fixture(scope="module")
def entrances() -> Entrances:
    return Entrances.load(load_config().rom_path)


@pytest.mark.reference
@pytest.mark.parametrize("name", list(REGIONS))
def test_every_savestate_is_in_the_region_it_should_be(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    graph: WorldGraph,
    tables: OverworldTables,
    name: str,
) -> None:
    emulator = emulator_at(name)
    state = GameState.read(emulator)
    region = graph.locate(state, TileReader(tables).update(emulator, state))
    assert region is not None and region.key == REGIONS[name]
    assert region.place == state.location.name
    if name in region.states:
        return
    assert name in ("castle_guard", "castle_heart")  # the only two the graph does not start from


def test_link_follows_a_plan_across_rooms_and_areas(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    graph: WorldGraph,
    tables: OverworldTables,
    entrances: Entrances,
) -> None:
    emulator = emulator_at("links_house")
    plan = graph.route("links_house", "field_west", having(GameState.read(emulator)))
    assert isinstance(plan, Plan) and plan.regions == ("links_house", "house_yard", "field_west")
    seen: list[str] = []
    result = travel(
        emulator,
        graph,
        plan,
        TileReader(tables),
        entrances,
        on_frame=lambda buttons, traveller: seen.append(traveller.reason),
    )
    assert result.arrived and result.taken == 2, result.problem
    assert result.state.location.name == "overworld 2B" and result.state.can_act
    assert result.frames <= plan.frames * 1.5
    assert any("going through the door" in reason for reason in seen)
    assert any("overworld 2B" in reason for reason in seen)  # it waited for the next area


def test_a_plan_with_things_to_clear_gets_link_into_the_castle(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    graph: WorldGraph,
    tables: OverworldTables,
    entrances: Entrances,
) -> None:
    # From outside the walls with no sword: lift the bush, drop into the passage,
    # meet the uncle, come out in the garden, cut the hedge, go in at the front door.
    emulator = emulator_at("secret_bush")
    have = having(GameState.read(emulator))
    assert "sword" not in have
    plan = graph.route("castle_approach", "castle_hall", have, vanilla=True)
    assert isinstance(plan, Plan) and len(plan.edges) == 4
    result = travel(emulator, graph, plan, TileReader(tables), entrances)
    assert result.arrived, result.problem
    assert result.state.location.name == "room 0061"
    assert "sword" in having(result.state)  # the plan counted on it, and the game gave it


def test_an_edge_link_has_not_the_means_for_stops_the_journey(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    graph: WorldGraph,
    entrances: Entrances,
) -> None:
    emulator = emulator_at("links_house")
    locked = Edge("links_house", "house_yard", "door", slot=0, needs=("hookshot",))
    result = travel(emulator, graph, [locked], TileReader(), entrances)
    assert not result.arrived and result.taken == 0 and result.frames <= 2
    assert result.lacking == ("hookshot",)
    assert (
        result.problem is not None and "needs hookshot, which Link does not have" in result.problem
    )
    assert result.state.location.name == "room 0104"


def test_the_validator_passes_the_edges_round_links_house(
    fixtures: StateLibrary,
    emulator: BizHawkEmulator,
    library: StateLibrary,
    graph: WorldGraph,
    tables: OverworldTables,
    entrances: Entrances,
) -> None:
    near = {"links_house", "house_yard", "field_west"}
    checks, wrong = validate(
        emulator,
        library,
        graph,
        TileReader(tables),
        entrances,
        only=lambda edge: {edge.source, edge.target} <= near,
    )
    assert wrong == []
    assert len(checks) == 4 and all(check.verdict is Verdict.OK for check in checks), [
        str(check) for check in checks
    ]
    assert all(check.edge.checked for check in checks)  # and the file says so


def test_the_validator_flags_an_edge_that_is_wrong_and_does_not_try_what_it_cannot(
    fixtures: StateLibrary,
    emulator: BizHawkEmulator,
    library: StateLibrary,
    tables: OverworldTables,
    entrances: Entrances,
) -> None:
    wrong_graph = parse_graph(
        """
format = "alttp-bot graph 1"
[regions.links_house]
place = "room 0104"
states = ["links_house"]
[regions.house_yard]
place = "overworld 2C"
[regions.field_west]
place = "overworld 2B"
[regions.nowhere]
place = "room 00FF"
[[edges]]
from = "links_house"
to = "field_west"
by = "door"
slot = 0
[[edges]]
from = "links_house"
to = "house_yard"
by = "stairs"
[[edges]]
from = "links_house"
to = "nowhere"
by = "door"
slot = 0
needs = ["hookshot"]
[[edges]]
from = "nowhere"
to = "links_house"
by = "door"
side = "down"
"""
    )
    checks, wrong = validate(
        emulator, library, wrong_graph, TileReader(tables), entrances, attempts=1
    )
    assert wrong == []
    door, stairs, locked, beyond = checks
    assert door.verdict is Verdict.BROKEN and "came out in house_yard" in door.note
    assert stairs.verdict is Verdict.BROKEN and "no such stairs can be reached" in stairs.note
    assert locked.verdict is Verdict.NOT_TRIED and locked.note == "needs hookshot"
    assert beyond.verdict is Verdict.NOT_TRIED and beyond.note == "no savestate reaches it"
    assert str(door).startswith("BROKEN     links_house -> field_west by door 0  from links_house")


def test_a_savestate_named_for_the_wrong_region_is_reported(
    fixtures: StateLibrary,
    emulator: BizHawkEmulator,
    library: StateLibrary,
    tables: OverworldTables,
) -> None:
    misnamed = parse_graph(
        """
format = "alttp-bot graph 1"
[regions.yard]
place = "overworld 2C"
states = ["links_house", "no_such_state"]
[regions.house]
place = "room 0104"
[[edges]]
from = "yard"
to = "house"
by = "entrance"
"""
    )
    checks, wrong = validate(emulator, library, misnamed, TileReader(tables))
    assert wrong == [
        "savestate links_house starts in house, not yard",
        "savestate no_such_state, named by yard, does not exist",
    ]
    assert [check.verdict for check in checks] == [Verdict.NOT_TRIED]
