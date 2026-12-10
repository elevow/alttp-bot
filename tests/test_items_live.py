"""The item menu and the four items in the real game. Run with `pytest --emulator`.

Only the lamp is Link's own here: `passage_lamp` is made by a recorded route
that opens the chest at home. The boomerang, the bow and the bombs are
written into memory by the test kits, because nothing can yet play far
enough to get them.
"""

from collections.abc import Callable
from typing import Any

import pytest

from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.gamestate import GameState
from alttp_bot.harness import ScenarioReport, run_scenario
from alttp_bot.interact import do
from alttp_bot.items import Bomb, Equip, LightTorch, Shoot, Throw
from alttp_bot.rooms import read_room
from alttp_bot.scenarios import ITEM_ERRANDS, SCENARIOS
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import OverworldTables, TileReader
from tiers import bar

pytestmark = pytest.mark.needs_emulator

RUNS, NEEDED = 20, 19


@pytest.fixture(scope="module")
def tables() -> OverworldTables:
    return OverworldTables.load(load_config().rom_path)


def did(report: ScenarioReport, run: int) -> list[dict[str, Any]]:
    events = [event for entry in report.results[run].log for event in entry.get("events", [])]
    return [event for event in events if event["kind"] == "did"]


@pytest.mark.parametrize("name", sorted(ITEM_ERRANDS))
def test_each_item_works_19_times_in_20(
    kits: StateLibrary, emulator: BizHawkEmulator, library: StateLibrary, name: str
) -> None:
    wanted = bar(RUNS, NEEDED)
    report = run_scenario(emulator, library, SCENARIOS[name], repeat=wanted.runs)
    errors = [result.error for result in report.results if not result.success]
    assert report.successes >= wanted.needed, errors
    assert min(result.frames for result in report.results if result.success) > 60

    for run in range(wanted.runs):
        if not report.results[run].success:
            continue
        events = did(report, run)
        last = events[-1]
        if name == "light_torch":
            # The magic came from the pots, and lighting spent 4 of it.
            assert last["what"] == "lit the torch"
            before, after = last["got"]["magic"]
            assert before - after == 4
        if name == "equip_items":
            assert [event["what"] for event in events] == [
                "put the bow on Y",
                "put the boomerang on Y",
                "put the bombs on Y",
                "put the lamp on Y",
            ]
        if name == "boomerang_heart":
            assert last["what"] == "the boomerang brought the heart in"
        if name == "stun_guard":
            assert last["what"].startswith("stunned the")
        if name == "shoot_guard":
            before, after = last["got"]["arrows"]
            assert 1 <= before - after <= 3 and "with an arrow" in last["what"]
        if name in ("bomb_and_retreat", "bomb_thrown"):
            assert last["got"] == {"bombs": [5, 4]} and last["what"] == "the bomb went off"


def test_the_lamp_in_the_passage_is_links_own(
    kits: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    emulator = emulator_at("passage_lamp")
    tiles = TileReader(tables)
    state = GameState.read(emulator)
    assert state.inventory.owned == {"lamp": 1, "sword": 1, "shield": 1}
    assert state.equipped == "lamp" and state.inventory.magic == 0
    grid = tiles.update(emulator, state)
    assert grid is not None
    (torch,) = read_room(emulator, state, grid).torches
    assert not torch.lit
    # He has had no magic yet, so the lamp cannot light anything, and he does not walk over.
    action = do(emulator, LightTorch(torch), tiles)
    assert action.problem == "Link has 0 magic, and the lamp needs 4" and action.frames == 1


def test_each_item_is_equipped_and_the_game_agrees(
    kits: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    emulator = emulator_at("kit_house")
    tiles = TileReader(tables)
    for item in ("bombs", "bow", "lamp", "boomerang", "bombs"):
        action = do(emulator, Equip(item), tiles)
        assert isinstance(action, Equip) and action.problem is None, (item, action.problem)
        state = GameState.read(emulator)
        assert state.equipped == item and state.menu_cursor == item
        assert state.can_act and not state.menu_open
        assert action.moves <= 2  # four items: never more than two steps either way
    again = do(emulator, Equip("bombs"), tiles)
    assert again.frames == 1 and again.reason == "the bombs is already on Y"
    assert do(emulator, Equip("hookshot"), tiles).problem == "Link has no hookshot"


def test_nothing_owned_means_nothing_to_equip_or_use(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    emulator = emulator_at("links_house")
    tiles = TileReader(tables)
    assert GameState.read(emulator).equipped is None
    assert do(emulator, Equip("lamp"), tiles).problem == "Link has no lamp"
    assert do(emulator, Bomb(), tiles).problem == "Link has no bombs"
    assert do(emulator, Shoot(0), tiles).problem == "Link has no bow"
    assert do(emulator, Throw(0), tiles).problem == "Link has no boomerang"
