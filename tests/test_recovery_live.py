"""Getting unstuck in the real game, with failures put in. Run with `pytest --emulator`."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from alttp_bot import journey
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator, Button, Emulator
from alttp_bot.gamestate import GameState
from alttp_bot.harness import Scenario, run_once, run_scenario
from alttp_bot.journey import travel
from alttp_bot.movement import Outcome
from alttp_bot.pathfinding import Navigator, go_to
from alttp_bot.runlog import Trace, read_log
from alttp_bot.scenarios import SCENARIOS, travelling
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import TILE, OverworldTables, TileGrid, TileReader
from alttp_bot.transitions import Crossing, Entrances, Exit, ExitKind, take
from alttp_bot.world import Plan, WorldGraph, having, parse_graph

pytestmark = pytest.mark.needs_emulator

TABLE = (2456, 8560, 48, 64)  # the table in Link's house, with its two stools
WEST_OF_TABLE, EAST_OF_TABLE = (2432, 8584), (2504, 8584)


class Doctored(TileReader):
    """A tile reader that is wrong on purpose: it says a box of the room is open floor."""

    def __init__(self, box: tuple[int, int, int, int]) -> None:
        super().__init__()
        self.box = box

    def update(self, emulator: Emulator, state: GameState) -> TileGrid | None:
        grid = super().update(emulator, state)
        if grid is None:
            return None
        x, y, width, height = self.box
        upper = bytearray(grid.layers[0])
        for row in range((y - grid.y) // TILE, (y + height - grid.y) // TILE):
            for column in range((x - grid.x) // TILE, (x + width - grid.x) // TILE):
                upper[row * grid.width + column] = 0x00
        return replace(grid, layers=(bytes(upper), *grid.layers[1:]))


@pytest.fixture(scope="module")
def tables() -> OverworldTables:
    return OverworldTables.load(load_config().rom_path)


@pytest.fixture(scope="module")
def entrances() -> Entrances:
    return Entrances.load(load_config().rom_path)


def test_a_wrong_collision_tile_is_found_out_and_walked_round(emulator: BizHawkEmulator) -> None:
    assert go_to(emulator, *WEST_OF_TABLE, TileReader()).arrived
    # With the true tiles the way east goes round the table and takes a while.
    honest = go_to(emulator, *EAST_OF_TABLE, TileReader())
    assert honest.arrived
    assert go_to(emulator, *WEST_OF_TABLE, TileReader()).arrived

    # Told that the table is open floor, Link walks straight into it.
    tiles = Doctored(TABLE)
    seen: list[Navigator] = []
    asked: list[int] = []

    def watch(state: GameState, held: Button, nav: Navigator) -> None:
        seen.append(nav)
        if nav.reread:
            asked.append(nav.frames)

    result = go_to(emulator, *EAST_OF_TABLE, tiles, on_frame=watch)
    navigator = seen[-1]
    done = [recovery.what for recovery in navigator.recoveries]
    assert result.arrived, f"{result}: {done}"
    assert done[:4] == [
        "plan again",
        "back off and try again",
        "read the tiles again",
        "take it for a wall",
    ]
    assert len(asked) == 1  # it asked once for the tiles to be read afresh; they said the same
    # At every place taken for wall, his body would have been in the table or a stool.
    assert navigator.walls and all(
        TABLE[0] - 16 < x < TABLE[0] + TABLE[2] and TABLE[1] - 24 < y < TABLE[1] + TABLE[3] - 8
        for x, y in navigator.walls
    )
    assert result.frames < honest.frames + 1200
    assert result.state.link.health == honest.state.link.health


def test_a_wrong_tile_with_no_way_round_is_reported(emulator: BizHawkEmulator) -> None:
    # The pots' corner of the house is walled off. Told it is open, Link tries, and says so.
    start = GameState.read(emulator)
    tiles = Doctored((2336, 8528, 64, 32))
    result = go_to(emulator, 2344, 8532, tiles)
    assert result.outcome in (Outcome.BLOCKED, Outcome.UNREACHABLE)
    assert result.frames < 1500
    assert result.state.can_act and result.state.location.name == start.location.name


def test_a_door_that_is_not_there_is_pushed_at_and_given_up(emulator: BizHawkEmulator) -> None:
    # A made-up door in the north wall of Link's house.
    wall = Exit(ExitKind.DOOR, (2392, 8528), 0, Button.UP, 0, (2392, 8512), "room 0000", 7)
    arrival = take(emulator, wall, TileReader())
    assert not arrival.arrived and arrival.place == "room 0104"
    assert arrival.problem == "pushed at it for 300 frames and nothing happened"
    assert arrival.frames < 500 and arrival.state.can_act


THRONE = """
format = "alttp-bot graph 1"
[regions.throne]
place = "room 0051"
[regions.hall]
place = "room 0061"
[regions.beyond]
place = "room 0041"
[[edges]]
from = "throne"
to = "beyond"
by = "door"
slot = 0
frames = 200
[[edges]]
from = "throne"
to = "hall"
by = "stairs"
frames = 300
"""


def planned(graph: WorldGraph, start: str, goal: str, state: GameState) -> Plan:
    plan = graph.route(start, goal, having(state))
    assert isinstance(plan, Plan)
    return plan


def test_a_door_with_something_standing_in_front_of_it_ends_the_journey_cleanly(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    entrances: Entrances,
) -> None:
    # The mantle stands in front of the throne room's door, and will not move for Link alone.
    emulator = emulator_at("castle_throne")
    graph = parse_graph(THRONE)
    state = GameState.read(emulator)
    trace = Trace()
    result = travel(
        emulator,
        graph,
        planned(graph, "throne", "beyond", state),
        TileReader(),
        entrances,
        trace=trace,
    )
    assert not result.arrived and result.taken == 0
    assert result.problem is not None
    assert "standing in the only way" in result.problem
    assert result.problem.endswith("and there is no other way: no edges lead from throne to beyond")
    assert result.frames < 2500
    assert result.state.location.name == "room 0051" and result.state.can_act
    assert result.state.link.health == state.link.health
    kinds = [event["kind"] for event in trace.take_events()]
    assert "retry" in kinds and "stuck" in kinds


WRONG_FIRST = """
format = "alttp-bot graph 1"
[regions.links_house]
place = "room 0104"
[regions.house_yard]
place = "overworld 2C"
[[edges]]
from = "links_house"
to = "house_yard"
by = "stairs"
frames = 10
[[edges]]
from = "links_house"
to = "house_yard"
by = "door"
slot = 0
"""


def test_an_edge_that_is_not_there_sends_link_another_way(
    emulator: BizHawkEmulator, tables: OverworldTables, entrances: Entrances
) -> None:
    graph = parse_graph(WRONG_FIRST)
    plan = planned(graph, "links_house", "house_yard", GameState.read(emulator))
    assert plan.edges[0].by == "stairs"  # the graph's first choice, and there are none
    result = travel(emulator, graph, plan, TileReader(tables), entrances)
    assert result.arrived, result.problem
    assert result.state.location.name == "overworld 2C" and result.taken == 1
    assert (
        len(result.recoveries) == 1 and "going another way from links_house" in result.recoveries[0]
    )


def test_a_journey_that_overruns_is_stopped_logged_and_can_be_replayed(
    emulator: BizHawkEmulator,
    library: StateLibrary,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # The mantle again, with a budget too small to finish pushing at it.
    monkeypatch.setattr(journey, "_BUDGET", (0, 150))
    graph = parse_graph(THRONE)
    scenario = Scenario(
        "overrun",
        "a journey that cannot be finished in its budget",
        "castle_throne",
        lambda trace: travelling(trace, "beyond", graph=graph),
        lambda game: False,
        3000,
    )
    report = run_scenario(emulator, library, scenario)
    (result,) = report.results
    assert not result.success and "not done within 150 frames" in result.error
    assert result.frames < 200  # stopped by the watchdog, long before the scenario's own budget
    events = [event for entry in result.log for event in entry.get("events", [])]
    watchdog = [event for event in events if event["kind"] == "watchdog"]
    assert watchdog == [{"kind": "watchdog", "goal": "throne -> beyond by door 0", "budget": 150}]
    (saved,) = report.save_replays(tmp_path)
    assert saved.name == "overrun-000-fail.replay.json"
    log = read_log(saved.with_name("overrun-000-fail.log.jsonl"))
    assert any(event["kind"] == "watchdog" for entry in log for event in entry.get("events", []))
    # The replay takes the game back to the same end.
    again = run_once(emulator, library, scenario)
    assert again.replay.final_wram_sha256 == result.replay.final_wram_sha256
    assert again.replay.inputs == result.replay.inputs


@pytest.mark.journey
def test_the_journey_scenario_reaches_the_castle(
    fixtures: StateLibrary, emulator: BizHawkEmulator, library: StateLibrary
) -> None:
    report = run_scenario(emulator, library, SCENARIOS["travel_to_castle"], repeat=3)
    assert report.successes == 3, [result.error for result in report.results]


def test_a_crossing_passes_on_what_its_walk_did_about_being_stuck(
    emulator: BizHawkEmulator,
) -> None:
    assert go_to(emulator, *WEST_OF_TABLE, TileReader()).arrived
    tiles = Doctored(TABLE)
    # A made-up way out on the far side of the table, to walk to across the wrong tiles.
    far = Exit(ExitKind.DOOR, EAST_OF_TABLE, 0, Button.RIGHT, 0, (2528, 8592), None, 7)
    crossing = Crossing(far)
    state = GameState.read(emulator)
    asked = 0
    for _ in range(3000):
        buttons = crossing.update(state, tiles.update(emulator, state))
        if crossing.reread:
            asked += 1
            tiles.invalidate()
        if crossing.done or crossing.reason.startswith("going through"):
            break
        emulator.step(buttons)
        state = GameState.read(emulator)
    assert crossing.reason.startswith("going through"), crossing.reason
    assert asked == 1 and "take it for a wall" in [r.what for r in crossing.recoveries]
