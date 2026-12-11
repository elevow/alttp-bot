"""Sword combat in the real game. Run with `pytest --emulator`."""

from collections.abc import Callable

import pytest

from alttp_bot.combat import SWING, SWING_FRAMES, Fighter, SwordTables, fight, swing_box
from alttp_bot.config import load_config
from alttp_bot.control import step
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import Facing, GameState
from alttp_bot.harness import run_scenario
from alttp_bot.movement import BUTTON
from alttp_bot.scenarios import SCENARIOS
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import OverworldTables, TileReader

pytestmark = pytest.mark.needs_emulator

PASSAGE = "castle_uncle"  # Link with three hearts and the sword, and two green knife guards


@pytest.fixture(scope="module")
def tables() -> OverworldTables:
    return OverworldTables.load(load_config().rom_path)


@pytest.fixture(scope="module")
def sword() -> SwordTables:
    return SwordTables.load(load_config().rom_path)


def fights(
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
    name: str,
    count: int,
) -> list[Fighter]:
    """Fight from a savestate a number of times, each started on a different frame."""
    done = []
    for run in range(count):
        emulator = emulator_at(name)
        emulator.step(Button.NONE, 1 + run * 7)
        done.append(fight(emulator, TileReader(tables), timeout=3000))
    return done


@pytest.mark.reference
def test_the_measured_swing_is_the_hitbox_the_game_uses(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], sword: SwordTables
) -> None:
    for facing in Facing:
        emulator = emulator_at(PASSAGE)
        state = step(emulator, BUTTON[facing], 2)  # a step turns him
        state = step(emulator, Button.NONE, 2)
        assert state.link.facing is facing and sword.box(state.link) is None
        state = step(emulator, Button.B)
        for frame in range(SWING_FRAMES):
            link = state.link
            blade = swing_box(facing, link.x, link.y, frame)
            assert sword.box(link) == blade, (facing, frame)
            assert link.swinging or blade is None
            state = step(emulator, Button.NONE)
        assert not state.link.swinging and sword.box(state.link) is None
    assert set(SWING) == set(Facing)


@pytest.mark.reference
def test_a_spin_attack_charges_and_hits_all_round(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], sword: SwordTables
) -> None:
    emulator = emulator_at(PASSAGE)
    state = step(emulator, Button.B)
    held = 1
    while state.link.spin_charge < 0x30 and held < 100:
        state = step(emulator, Button.B)
        held += 1
    assert 55 <= held <= 65 and state.link.sword_step == 9 and state.can_act
    state = step(emulator, Button.NONE, 2)
    link = state.link
    assert not state.can_act and link.swinging
    assert sword.box(link) == (link.x - 14, link.y - 10, 44, 45)
    frames = 2
    while not state.can_act and frames < 80:
        state = step(emulator, Button.NONE)
        frames += 1
    assert 28 <= frames <= 40


def test_two_green_soldiers_are_beaten_nineteen_times_in_twenty(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    done = fights(emulator_at, tables, PASSAGE, 20)
    wins = [fighter for fighter in done if fighter.problem is None]
    assert len(wins) >= 19, [fighter.problem for fighter in done]
    lost = sum(fighter.lost for fighter in done) / len(done)
    assert lost <= 8, f"{lost / 8:.2f} hearts lost on average"
    # Two hits each kills them: a fight should not take many more swings than that.
    assert sum(fighter.swings for fighter in wins) / len(wins) <= 8


@pytest.mark.parametrize(
    ("name", "count", "needed"),
    [("castle_hall", 6, 5), ("castle_door", 6, 5), ("castle_throne", 6, 4)],
)
def test_guards_elsewhere_in_the_castle_are_beaten(
    fixtures: StateLibrary,
    emulator_at: Callable[[str], BizHawkEmulator],
    tables: OverworldTables,
    name: str,
    count: int,
    needed: int,
) -> None:
    done = fights(emulator_at, tables, name, count)
    wins = sum(fighter.problem is None for fighter in done)
    assert wins >= needed, [fighter.problem for fighter in done]


def test_a_fight_leaves_no_enemy_and_link_in_control(
    fixtures: StateLibrary, emulator_at: Callable[[str], BizHawkEmulator], tables: OverworldTables
) -> None:
    emulator = emulator_at(PASSAGE)
    before = GameState.read(emulator)
    assert len(before.enemies) == 2
    healths: dict[int, list[int]] = {}

    def watch(state: GameState, held: Button, fighter: Fighter) -> None:
        for enemy in state.enemies:
            seen = healths.setdefault(enemy.slot, [enemy.health])
            if seen[-1] != enemy.health:
                seen.append(enemy.health)
        if not state.can_act:
            assert held == Button.NONE  # nothing is pressed while he is out of the player's hands

    fighter = fight(emulator, TileReader(tables), spin=False, on_frame=watch)
    after = GameState.read(emulator)
    assert fighter.problem is None and fighter.reason == "no enemy is left"
    assert not after.enemies and after.can_act
    assert after.location.name == before.location.name
    assert list(healths.values()) == [[4, 2], [4, 2]]  # the fighter sword takes 2 of their 4
    assert fighter.spins == 0 and 4 <= fighter.swings <= 8


def test_the_fight_scenario_succeeds_and_logs_its_swings(
    fixtures: StateLibrary, emulator: BizHawkEmulator, library: StateLibrary
) -> None:
    report = run_scenario(emulator, library, SCENARIOS["fight_passage_guards"], repeat=3)
    assert report.successes == 3, [result.error for result in report.results]
    events = [event for entry in report.results[0].log for event in entry.get("events", [])]
    swings = [event for event in events if event["kind"] == "swing"]
    assert len(swings) >= 4 and swings[-1]["total"] == len(swings)
