"""Each enemy's tactic against the real game. Run with `pytest --emulator`.

The three scenarios with soldiers start from real savestates. Every other
enemy is written into an emptied room by the kits in `foes.py`, because no
savestate reaches where it lives. The game runs each of them as its own; the
room, the company it keeps and the way Link came to be there are not real.
"""

from collections.abc import Callable
from typing import Any

import pytest

from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.gamestate import GameState
from alttp_bot.harness import ScenarioReport, run_scenario
from alttp_bot.interact import do
from alttp_bot.scenarios import SCENARIOS, TACTIC_ERRANDS
from alttp_bot.states import StateLibrary
from alttp_bot.tactics import Battle, tactic
from alttp_bot.tiles import OverworldTables, TileReader
from foes import FOES
from tiers import bar

pytestmark = pytest.mark.needs_emulator

RUNS, NEEDED = 20, 18  # the issue asks for 90%


@pytest.fixture(scope="module")
def tables() -> OverworldTables:
    return OverworldTables.load(load_config().rom_path)


def did(report: ScenarioReport, run: int) -> list[dict[str, Any]]:
    events = [event for entry in report.results[run].log for event in entry.get("events", [])]
    return [event for event in events if event["kind"] == "did"]


@pytest.mark.parametrize("name", sorted(TACTIC_ERRANDS))
def test_each_enemy_is_dealt_with_18_times_in_20(
    foes: StateLibrary, emulator: BizHawkEmulator, library: StateLibrary, name: str
) -> None:
    wanted = bar(RUNS, NEEDED)
    report = run_scenario(emulator, library, SCENARIOS[name], repeat=wanted.runs)
    errors = [result.error for result in report.results if not result.success]
    assert report.successes >= wanted.needed, errors

    for run in range(wanted.runs):
        if not report.results[run].success:
            continue
        last = did(report, run)[-1]
        if name.startswith("avoid_"):
            assert last["lost"] == 0
            continue
        assert last["left"] == []
        if name in ("tactic_buzzblob", "tactic_red_eyegore", "tactic_green_eyegore"):
            # The bow, and not one swing of the sword.
            assert last["used"] == ["bow"]
            assert last["swings"] == 0
            assert last["arrows"] >= 1
        else:
            assert last["used"] == ["sword"]
            assert last["swings"] >= 1


def test_the_shield_and_the_stand_off_keep_link_whole(
    foes: StateLibrary, emulator: BizHawkEmulator, library: StateLibrary
) -> None:
    # Fought plainly, the archer cost 8 health a fight and the trooper 5, with a death in 20.
    for name in ("tactic_archer", "tactic_trooper"):
        wanted = bar(10, 9)
        report = run_scenario(emulator, library, SCENARIOS[name], repeat=wanted.runs)
        lost = [
            did(report, run)[-1]["lost"]
            for run in range(wanted.runs)
            if report.results[run].success
        ]
        assert len(lost) >= wanted.needed
        assert sum(lost) <= 16, (name, lost)


@pytest.mark.parametrize("name", sorted(FOES))
def test_each_kit_holds_the_enemy_it_names(
    foes: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], name: str
) -> None:
    state = GameState.read(emulator_at(name))
    enemies = [enemy for enemy in state.enemies if enemy.kind == FOES[name].kind]
    assert len(enemies) == 1
    assert tactic(enemies[0].kind) is not None
    assert state.link.health == state.link.max_health
    assert ("bow" in state.inventory.owned) == FOES[name].bow


@pytest.mark.parametrize("name", ["past_red_eyegore", "past_buzzblob", "past_antifairy"])
def test_an_enemy_link_cannot_fight_is_left_alone(
    foes: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
    name: str,
) -> None:
    emulator = emulator_at(name)
    battle = do(emulator, Battle(), TileReader(tables))
    assert isinstance(battle, Battle)
    assert battle.problem is None
    assert len(battle.left) == 1
    assert battle.swings == 0 and battle.arrows == 0
    assert battle.frames < 60
    state = GameState.read(emulator)
    assert state.link.health == state.link.max_health
