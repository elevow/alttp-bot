"""The single actions in the real game. Run with `pytest --emulator`."""

from collections.abc import Callable
from typing import Any

import pytest

from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import Facing, GameState
from alttp_bot.harness import ScenarioReport, run_scenario
from alttp_bot.interact import Collect, Lift, OpenChest, Talk, Unlock, do, liftables, pickups
from alttp_bot.rooms import DoorKind, read_room
from alttp_bot.scenarios import ERRANDS, SCENARIOS
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import OverworldTables, Terrain, TileReader
from tiers import bar

pytestmark = pytest.mark.needs_emulator

RUNS, NEEDED = 20, 19  # the issue asks for 95% over 20 runs


@pytest.fixture(scope="module")
def tables() -> OverworldTables:
    return OverworldTables.load(load_config().rom_path)


def did(report: ScenarioReport, run: int = 0) -> list[dict[str, Any]]:
    """The `did` events of one attempt: one for each action it carried out."""
    events = [event for entry in report.results[run].log for event in entry.get("events", [])]
    return [event for event in events if event["kind"] == "did"]


@pytest.mark.parametrize("name", sorted(ERRANDS))
def test_each_action_works_19_times_in_20(
    fixtures: StateLibrary, emulator: BizHawkEmulator, library: StateLibrary, name: str
) -> None:
    wanted = bar(RUNS, NEEDED)
    report = run_scenario(emulator, library, SCENARIOS[name], repeat=wanted.runs)
    errors = [result.error for result in report.results if not result.success]
    assert report.successes >= wanted.needed, errors
    # No attempt may count as done before it has done anything.
    assert min(result.frames for result in report.results if result.success) > 20

    for run in range(wanted.runs):
        if not report.results[run].success:
            continue
        events = did(report, run)
        gained = {item for event in events for item in event["got"]}
        if name in ("chest_in_house", "talk_to_uncle"):
            # What was given is read from the game. Something was: which thing is not assumed.
            assert len(events) == 1 and events[0]["got"], events
        if name == "lift_house_pots":
            assert len(events) == 3 and all("under" in event for event in events)
        if name == "lift_bushes":
            assert len(events) == 4 and all("on diggable ground" in e["under"] for e in events)
        if name == "cut_bushes":
            assert len(events) == 2 and all(e["what"].startswith("under") for e in events)
        if name == "lift_sign":
            assert len(events) == 1 and events[0]["what"].startswith("under the sign")
        if name in ("key_from_guard", "cell_room"):
            assert "keys" in gained
        if name == "unlock_cells_door":
            assert events[0]["got"] == {"keys": [1, 0]}
        if name == "cell_room":
            assert [e["what"].split()[0] for e in events] == ["picked", "opened", "opened"]


def test_the_house_chest_gives_what_the_game_says_it_gave(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    emulator = emulator_at("links_house")
    tiles = TileReader(tables)
    state = GameState.read(emulator)
    grid = tiles.update(emulator, state)
    assert grid is not None
    room = read_room(emulator, state, grid)
    before = state.inventory.owned
    action = do(emulator, OpenChest(room.chests[0]), tiles)
    assert isinstance(action, OpenChest) and action.problem is None and action.opened
    after = GameState.read(emulator)
    assert after.can_act and after.room.chest_opened(0)
    # `got` is exactly what his inventory gained.
    new = {name for name in after.inventory.owned if name not in before}
    assert new and new == {name for name in action.got if name in after.inventory.owned}

    again = do(emulator, OpenChest(room.chests[0]), tiles)
    assert again.problem == "the chest is already open"


def test_house_pots_in_a_row_come_free_one_at_a_time(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    emulator = emulator_at("links_house")
    tiles = TileReader(tables)
    state = GameState.read(emulator)
    grid = tiles.update(emulator, state)
    assert grid is not None
    pots = sorted(read_room(emulator, state, grid).pots, key=lambda pot: pot.position.y)
    assert len(pots) == 3
    top = do(emulator, Lift((pots[0].position.x, pots[0].position.y), name="the pot"), tiles)
    assert top.problem == "no way to the pot"  # the two below it are in the way
    for pot in reversed(pots):
        lift = do(emulator, Lift((pot.position.x, pot.position.y), name="the pot"), tiles)
        assert isinstance(lift, Lift) and lift.problem is None and lift.under is not None
        assert lift.under.tile is Terrain.FLOOR
    state = GameState.read(emulator)
    grid = tiles.update(emulator, state)
    assert grid is not None and read_room(emulator, state, grid).pots == ()


def test_pots_in_the_west_room_show_what_was_under_them(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    emulator = emulator_at("castle_west")
    tiles = TileReader(tables)
    state = GameState.read(emulator)
    grid = tiles.update(emulator, state)
    assert grid is not None
    health = state.link.health
    found = []
    for pot in read_room(emulator, state, grid).pots:
        lift = do(emulator, Lift((pot.position.x, pot.position.y), pot.layer), tiles)
        assert isinstance(lift, Lift) and lift.problem is None and lift.under is not None
        found += list(lift.under.sprites)
    # Something was under at least one, and what Link gained is what the game says he gained.
    assert found
    assert GameState.read(emulator).link.health >= health


def test_a_sign_is_read_from_below_and_lifted_from_the_side(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    emulator = emulator_at("castle_gate")
    tiles = TileReader(tables)
    grid = tiles.update(emulator, GameState.read(emulator))
    assert grid is not None
    (sign,) = liftables(grid, signs=True)
    below = do(emulator, Lift(sign, facing=Facing.UP, name="the sign"), tiles)
    assert below.problem == "the sign did not come up"  # A read it; the text was pressed past
    assert GameState.read(emulator).can_act
    side = do(emulator, Lift(sign, name="the sign"), tiles)
    assert isinstance(side, Lift) and side.problem is None and side.lifted
    grid = tiles.update(emulator, GameState.read(emulator))
    assert grid is not None and liftables(grid, signs=True) == []


def test_cutting_needs_the_sword(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    emulator = emulator_at("house_door")  # before the uncle: no sword yet
    tiles = TileReader(tables)
    state = GameState.read(emulator)
    grid = tiles.update(emulator, state)
    assert grid is not None and "sword" not in state.inventory.owned
    bush = min(
        liftables(grid), key=lambda at: abs(at[0] - state.link.x) + abs(at[1] - state.link.y)
    )
    cut = do(emulator, Lift(bush, cut=True), tiles)
    assert cut.problem == "Link has no sword to cut with"
    assert GameState.read(emulator).link.position == state.link.position


def test_the_heart_in_the_passage_is_collected(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    emulator = emulator_at("castle_heart")
    tiles = TileReader(tables)
    (heart,) = pickups(GameState.read(emulator))
    assert heart.name == "heart"
    action = do(emulator, Collect(heart.slot), tiles)
    assert isinstance(action, Collect) and action.problem is None and action.taken
    assert pickups(GameState.read(emulator)) == []
    assert do(emulator, Collect(heart.slot), tiles).problem is not None  # nothing is there now


def test_the_locked_door_needs_the_key(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    for name, keys in (("castle_cells", 0), ("castle_cells_key", 1)):
        emulator = emulator_at(name)
        tiles = TileReader(tables)
        state = GameState.read(emulator)
        grid = tiles.update(emulator, state)
        assert grid is not None and state.inventory.keys == keys
        (door,) = read_room(emulator, state, grid).closed_doors
        assert door.kind is DoorKind.SMALL_KEY
        action = do(emulator, Unlock(door), tiles)
        assert isinstance(action, Unlock)
        if keys:
            assert action.problem is None and action.opened and action.got == {"keys": (1, 0)}
            state = GameState.read(emulator)
            grid = tiles.update(emulator, state)
            assert grid is not None and read_room(emulator, state, grid).closed_doors == ()
        else:
            assert action.problem == "the door needs a small key, and Link has none"
            assert action.frames == 1


@pytest.mark.reference
def test_the_uncle_speaks_when_touched_and_gives_what_the_game_says(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    emulator = emulator_at("secret_passage")
    emulator.step(Button.NONE, 2)
    tiles = TileReader(tables)
    state = GameState.read(emulator)
    uncle = next(sprite for sprite in state.sprites if "uncle" in sprite.name)
    action = do(emulator, Talk(uncle.slot), tiles)
    assert isinstance(action, Talk) and action.problem is None and action.spoke
    after = GameState.read(emulator)
    assert after.can_act
    assert set(action.got) == set(after.inventory.owned) - set(state.inventory.owned)
    assert action.got  # he gave something
