"""Getting unstuck: the detectors, and injected failures on the made-up walking game."""

import pytest

from alttp_bot import journey
from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button
from alttp_bot.gamestate import GameState
from alttp_bot.journey import Traveller, travel
from alttp_bot.movement import Outcome
from alttp_bot.pathfinding import NavGrid, Navigator
from alttp_bot.recovery import Ladder, Oscillation, Recovery, Rung, Stall, Watchdog
from alttp_bot.runlog import Trace
from alttp_bot.tiles import TileGrid
from alttp_bot.transitions import Exit, ExitKind
from alttp_bot.world import Plan, WorldGraph, parse_graph
from test_pathfinding import OPEN, X0, Y0, FixedTiles, at, room, walls_of
from walkgame import WalkGame

type Box = tuple[int, int, int, int]

# --- the detectors ---


def test_a_stall_is_no_improvement_for_as_long_as_patience_allows() -> None:
    stall = Stall(3)
    assert [stall.update(score) for score in (10, 9, 9, 9)] == [False, False, False, False]
    assert stall.update(9.5)  # three frames now without getting under 9
    assert stall.update(9)  # and it stays stalled
    assert not stall.update(8) and stall.waited == 0
    stall.reset()
    assert not stall.update(100)  # anything is an improvement on nothing
    with pytest.raises(ValueError):
        Stall(0)


def test_an_oscillation_is_round_trips_between_two_states() -> None:
    flips = Oscillation(3)
    assert [flips.update(value) for value in "ABABA"] == [False] * 5
    assert flips.update("B")  # the third round trip
    assert not flips.update("A")  # and it starts counting afresh
    # Staying put is not a change, and a third state is not an oscillation.
    steady = Oscillation(2)
    assert not any(steady.update(value) for value in "AAAABBBBAAAA")
    assert steady.update("B")
    wandering = Oscillation(2)
    assert not any(wandering.update(value) for value in "ABCABCABC")
    with pytest.raises(ValueError):
        Oscillation(1)


def test_an_oscillation_can_be_asked_to_happen_within_a_time() -> None:
    slow = Oscillation(2, within=100)
    assert not any(
        slow.update(value, frame) for value, frame in zip("ABAB", (0, 90, 180, 270), strict=True)
    )
    quick = Oscillation(2, within=100)
    assert [
        quick.update(value, frame) for value, frame in zip("ABAB", (0, 30, 60, 90), strict=True)
    ][-1]


def test_the_ladder_climbs_in_one_place_and_starts_again_in_another() -> None:
    ladder = Ladder(radius=12)
    here = (100, 100)
    assert [ladder.climb(here) for _ in range(5)] == [
        Rung.REPLAN,
        Rung.BACK_OFF,
        Rung.REREAD,
        Rung.ABANDON,
        Rung.ABANDON,
    ]
    assert ladder.climb((140, 100)) is Rung.REPLAN  # somewhere new: the last try got him on
    assert ladder.climb((150, 108)) is Rung.BACK_OFF  # near enough to be the same trouble
    ladder.reset()
    assert ladder.climb((150, 108)) is Rung.REPLAN
    assert Ladder(rungs=(Rung.REPLAN, Rung.ABANDON)).climb(here) is Rung.REPLAN


def test_a_watchdog_runs_out_after_its_budget() -> None:
    watchdog = Watchdog("reach the door", 3)
    assert [watchdog.tick() for _ in range(4)] == [False, False, False, True]
    assert watchdog.expired and str(watchdog) == "reach the door was not done within 3 frames"
    assert str(Recovery(7, "plan again", (10, 20), "blocked")) == "plan again at (10,20): blocked"
    with pytest.raises(ValueError):
        Watchdog("nothing", 0)


# --- the navigator against things it was not told about ---


class Walk:
    """Runs a navigator on the made-up game and keeps what it said on the way."""

    def __init__(self, game: WalkGame, navigator: Navigator, grid: TileGrid) -> None:
        self.game, self.navigator, self.grid = game, navigator, grid
        self.reasons: list[str] = []
        self.rereads = 0

    def run(self, avoid: list[Box] | None = None, frames: int = 4000) -> None:
        for _ in range(frames):
            buttons = self.navigator.update(GameState.read(self.game), self.grid, avoid or ())
            self.reasons.append(self.navigator.reason)
            if self.navigator.reread:
                self.rereads += 1
                self.reread()
            if self.navigator.done:
                return
            self.game.step(buttons)
            self.frame(avoid)
        raise AssertionError("the navigator never finished: it hung")

    def reread(self) -> None:
        """What the owner of the tile reader does when asked to read afresh."""

    def frame(self, avoid: list[Box] | None) -> None:
        """Anything the test wants to happen in the game after each frame."""


def what(navigator: Navigator) -> list[str]:
    return [recovery.what for recovery in navigator.recoveries]


BLOCK = (X0 + 48, Y0 + 8, 8, 16)  # two tiles in the top of the open room
LADDER = ["plan again", "back off and try again", "read the tiles again"]


def test_a_wrong_collision_tile_is_found_out_and_walked_round() -> None:
    # The tiles say the room is open. The game has a block in the way.
    grid = room(OPEN)
    game = WalkGame([*walls_of(grid, NavGrid(grid)), BLOCK], start=at(1, 1))
    walk = Walk(game, Navigator(at(7, 1)), grid)
    walk.run()
    navigator = walk.navigator
    assert navigator.outcome is Outcome.ARRIVED
    assert what(navigator) == [*LADDER, *["take it for a wall"] * 3]
    assert walk.rereads == 1
    # Just the places Link's body would not go: it was in the block at every one.
    assert navigator.walls == [at(5, 1), at(5, 2), at(6, 2)]
    assert "backing off from what stopped Link" in walk.reasons
    assert min(x for x, _ in game.path[60:]) <= X0 + 16  # he did step back from it
    assert max(y for _, y in game.path) >= at(0, 3)[1]  # and went round underneath
    assert game.frame < 400


def test_reading_the_tiles_again_is_enough_when_they_had_only_gone_stale() -> None:
    stale = room(OPEN)
    lines = OPEN.strip("\n").splitlines()
    fresh = room(
        "\n".join(
            line[:6] + "#" + line[7:] if row in (1, 2) else line for row, line in enumerate(lines)
        )
    )
    game = WalkGame(walls_of(fresh, NavGrid(fresh)), start=at(1, 1))

    class Rereading(Walk):
        def reread(self) -> None:
            self.grid = fresh

    walk = Rereading(game, Navigator(at(7, 1)), stale)
    walk.run()
    assert walk.navigator.outcome is Outcome.ARRIVED
    assert what(walk.navigator) == LADDER  # the new tiles explained it: nothing was guessed
    assert walk.navigator.walls == [] and walk.rereads == 1


def test_a_wrong_tile_with_no_way_round_ends_the_walk_and_does_not_hang() -> None:
    grid = room(OPEN)
    across = (X0 + 40, Y0, 8, 64)  # right across the room, and the tiles know nothing of it
    game = WalkGame([*walls_of(grid, NavGrid(grid)), across], start=at(1, 1))
    walk = Walk(game, Navigator(at(7, 1)), grid)
    walk.run()
    navigator = walk.navigator
    assert navigator.outcome in (Outcome.BLOCKED, Outcome.UNREACHABLE)
    assert not any(x > X0 + 24 for x, _ in game.path)
    assert game.frame < 1500
    assert what(navigator)[:4] == [*LADDER, "take it for a wall"]


def test_something_standing_in_the_only_way_is_waited_for() -> None:
    grid = room(OPEN)
    body = (X0 + 40, Y0, 8, 64)  # an enemy, say, filling the way across
    game = WalkGame([*walls_of(grid, NavGrid(grid)), body], start=at(1, 1))

    class Leaving(Walk):
        def frame(self, avoid: list[Box] | None) -> None:
            if self.game.frame == 200 and avoid:
                avoid.clear()  # it walks off
                self.game.walls.remove(body)

    walk = Leaving(game, Navigator(at(7, 1)), grid)
    walk.run([body])
    assert walk.navigator.outcome is Outcome.ARRIVED
    assert "waiting for what is in the way to move" in walk.reasons
    assert walk.navigator.walls == []  # a body in the way is not mistaken for a wall
    assert 200 < game.frame < 300  # he went as soon as it was gone


def test_something_that_never_moves_out_of_the_only_way_is_reported() -> None:
    grid = room(OPEN)
    body = (X0 + 40, Y0, 8, 64)
    game = WalkGame([*walls_of(grid, NavGrid(grid)), body], start=at(1, 1))
    walk = Walk(game, Navigator(at(7, 1)), grid)
    walk.run([body])
    assert walk.navigator.outcome is Outcome.BLOCKED
    assert walk.navigator.reason.endswith("and has not moved")
    assert game.frame < 900 and walk.navigator.walls == []


TWO_GAPS = """
##########
#........#
#........#
#...#....#
#...#....#
#........#
#........#
##########
"""


def test_plans_that_keep_changing_back_and_forth_are_noticed_and_one_is_kept() -> None:
    # Two ways past a wall, and something that is always standing in the one
    # Link has just chosen. Left to itself the navigator would turn round for ever.
    grid = room(TWO_GAPS)
    top, bottom = (X0 + 32, Y0 + 8, 8, 16), (X0 + 32, Y0 + 40, 8, 16)
    game = WalkGame(walls_of(grid, NavGrid(grid)), start=at(1, 3))

    class Teasing(Walk):
        def frame(self, avoid: list[Box] | None) -> None:
            assert avoid is not None
            path = self.navigator.path
            if path:
                avoid[:] = [top if any(y <= at(0, 1)[1] for _, y in path) else bottom]

    walk = Teasing(game, Navigator(at(7, 3)), grid)
    walk.run([top], frames=1500)
    assert walk.navigator.outcome is Outcome.ARRIVED
    assert "keep to one plan" in what(walk.navigator)
    assert walk.navigator.plans >= 6
    assert game.frame < 400


# --- the traveller against edges that do not work ---

ROOMS = """
format = "alttp-bot graph 1"
[regions.home]
place = "room 0104"
[regions.next]
place = "room 0114"
[[edges]]
from = "home"
to = "next"
by = "door"
slot = 0
frames = 100
"""
STAIRS = """
[[edges]]
from = "home"
to = "next"
by = "stairs"
frames = 400
"""
DOOR = Exit(ExitKind.DOOR, at(4, 5), 0, Button.DOWN, 20, (X0 + 40, Y0 + 80), None, 0)
UP = Exit(ExitKind.STAIRS, at(4, 1), 0, Button.UP, 40, (X0 + 40, Y0))


def way(graph: WorldGraph) -> Plan:
    plan = graph.route("home", "next")
    assert isinstance(plan, Plan)
    return plan


class House(WalkGame):
    """The open room, with a door that will not open and stairs that work."""

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        if buttons is Button.UP and self.py <= at(4, 1)[1] and mm.ROOM not in self.values:
            self.values[mm.ROOM] = 0x0114  # the stairs take him
            self.frozen = 20
        super().step(buttons, frames)


@pytest.fixture
def house(monkeypatch: pytest.MonkeyPatch) -> tuple[House, FixedTiles]:
    grid = room(OPEN)
    monkeypatch.setattr(journey, "read_room", lambda *args: None)
    monkeypatch.setattr(journey, "find_exits", lambda *args: (DOOR, UP))
    return House(walls_of(grid, NavGrid(grid)), start=at(1, 1)), FixedTiles(grid)


def test_a_door_that_will_not_open_is_tried_twice_and_then_another_way_is_taken(
    house: tuple[House, FixedTiles],
) -> None:
    game, tiles = house
    graph = parse_graph(ROOMS + STAIRS)
    plan = way(graph)
    assert plan.edges[0].by == "door"
    trace = Trace()
    result = travel(game, graph, plan, tiles, trace=trace)
    assert result.arrived and result.state.location.name == "room 0114"
    assert result.taken == 1 and result.frames < 900
    assert [text.split("; ")[1] for text in result.recoveries] == [
        "trying it again",
        "going another way from home, 1 edges",
    ]
    assert "pushed at it for 300 frames and nothing happened" in result.recoveries[0]
    assert [event["kind"] for event in trace.take_events()] == ["retry", "reroute"]


def test_with_no_other_way_a_blocked_door_ends_the_journey_with_the_reason(
    house: tuple[House, FixedTiles],
) -> None:
    game, tiles = house
    graph = parse_graph(ROOMS)
    result = travel(game, graph, way(graph), tiles)
    assert not result.arrived and result.taken == 0 and result.frames < 700
    assert result.problem == (
        "home -> next by door 0: pushed at it for 300 frames and nothing happened; "
        "and there is no other way: no edges lead from home to next"
    )
    assert result.state.location.name == "room 0104" and len(result.recoveries) == 1
    # A bare list of edges has no goal to look for another way to.
    listed = Traveller(graph, list(graph.edges), tiles)
    for _ in range(700):
        game.step(listed.update(game))
    assert listed.done and listed.problem is not None and "no other way" not in listed.problem


def test_an_edge_that_takes_too_long_is_stopped_by_its_watchdog(
    house: tuple[House, FixedTiles], monkeypatch: pytest.MonkeyPatch
) -> None:
    game, tiles = house
    monkeypatch.setattr(journey, "_BUDGET", (0, 50))
    graph = parse_graph(ROOMS)
    trace = Trace()
    traveller = Traveller(graph, way(graph), tiles, trace=trace)
    for _ in range(60):
        game.step(traveller.update(game))
        if traveller.done:
            break
    assert traveller.done and traveller.problem is not None
    assert "not done within 50 frames" in traveller.problem
    assert traveller.recoveries == ["home -> next by door 0 was not done within 50 frames"]
    events = trace.take_events()
    assert events == [{"kind": "watchdog", "goal": "home -> next by door 0", "budget": 50}]
    assert game.frame <= 55
