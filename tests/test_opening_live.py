"""From power-on to the first sword, against the real game. Run with `pytest --emulator`.

A reset keeps the cartridge's save data, so each test empties it first, for
the file to be really made, and puts back what was there when it is over.
That is the tests' doing. The bot only ever reads which files are in use.
"""

from collections.abc import Callable, Iterator

import pytest

from alttp_bot.bridge import Bridge
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import GameState, Screen
from alttp_bot.goals import Executor, Kit
from alttp_bot.newgame import start_new_game
from alttp_bot.opening import play_opening
from alttp_bot.screens import (
    Boot,
    CreateFile,
    GetUp,
    LeaveTitle,
    StartFile,
    files_in_use,
    run_step,
)
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import having, load_graph
from test_goals_live import die
from tiers import bar

pytestmark = pytest.mark.needs_emulator

RUNS = 20
SAVE = "CARTRAM"  # the cartridge's save data, as BizHawk names it
PASSAGE = "room 0055"
CHEST = "open chest 0 in Link's house"
UNCLE = "talk to whoever is in the castle's secret passage"
PASSAGE_CHEST = "open chest 0 in the castle's secret passage"


@pytest.fixture
def empty_cartridge(bridge: Bridge) -> Iterator[Callable[[], None]]:
    """Call it to empty the save data. What was there is put back after the test."""
    size = bridge.domains()[SAVE]
    kept = bridge.read(SAVE, 0, size)

    def empty() -> None:
        bridge.write(SAVE, 0, bytes(size))

    try:
        yield empty
    finally:
        bridge.write(SAVE, 0, kept)


def kit() -> Kit:
    rom = load_config().rom_path
    return Kit(TileReader(OverworldTables.load(rom)), load_graph(), Entrances.load(rom))


@pytest.mark.journey
def test_from_a_cold_boot_link_reaches_his_uncle_and_has_a_sword(
    bridge: Bridge, empty_cartridge: Callable[[], None]
) -> None:
    """The issue's test: 20 runs out of 20."""
    emulator = BizHawkEmulator(bridge)
    failed, frames = [], []
    for run in range(bar(RUNS, RUNS).runs):
        empty_cartridge()
        opening = play_opening(emulator, kit(), idle=run * 37)
        state = GameState.read(emulator)
        frames.append(opening.executor.frames)
        got = {find.check: set(find.got) for find in opening.finds.made}
        if opening.problem is not None:
            failed.append(f"run {run}: {opening.problem}")
        elif "sword" not in having(state) or state.location.name != PASSAGE:
            failed.append(f"run {run}: ended in {state.location.name} with {sorted(having(state))}")
        elif opening.boot.slot != 0 or not opening.boot.made:
            failed.append(f"run {run}: the file made was {opening.boot.slot}")
        # What each place gave is what the unrandomized game has there. The bot was
        # not told: this is what it read back.
        elif {CHEST: got.get(CHEST), UNCLE: got.get(UNCLE)} != {
            CHEST: {"lamp"},
            UNCLE: {"sword", "shield"},
        } or PASSAGE_CHEST not in got:
            failed.append(f"run {run}: the checks gave {got}")
    assert failed == []
    assert len(set(frames)) > 1, "the runs were all alike, so they were one run twenty times"


@pytest.mark.reference
def test_the_file_is_made_in_the_first_empty_one(
    bridge: Bridge, empty_cartridge: Callable[[], None]
) -> None:
    emulator = BizHawkEmulator(bridge)
    empty_cartridge()
    slots = []
    for _ in range(3):
        emulator.reset()
        boot = Boot()
        for doing in (LeaveTitle(), CreateFile(boot), StartFile(boot), GetUp()):
            run_step(emulator, doing)
        assert GameState.read(emulator).can_act
        slots.append(boot.slot)
    assert slots == [0, 1, 2]
    emulator.reset()
    run_step(emulator, LeaveTitle())
    making = CreateFile(Boot())
    with pytest.raises(Exception, match="all three files are in use"):
        run_step(emulator, making)
    assert GameState.read(emulator).screen is Screen.FILE_SELECT
    emulator.step(frames=30)
    assert files_in_use(emulator) == (True, True, True)


@pytest.mark.reference
def test_start_new_game_leaves_link_free_to_move(
    bridge: Bridge, empty_cartridge: Callable[[], None]
) -> None:
    emulator = BizHawkEmulator(bridge)
    empty_cartridge()
    start_new_game(emulator)
    state = GameState.read(emulator)
    assert state.can_act and state.location.name == "room 0104"
    assert "sword" not in having(state)


def test_a_death_on_the_way_to_the_castle_is_come_back_from(
    bridge: Bridge, empty_cartridge: Callable[[], None]
) -> None:
    """The test kills Link outside. He wakes in his bed, and does not open the chest again."""
    emulator = BizHawkEmulator(bridge)
    empty_cartridge()
    killed: list[int] = []

    def kill(buttons: Button, executor: Executor) -> None:
        state = GameState.read(emulator)
        on_the_way = executor.stack[-1] == "go to the castle's secret passage"
        if not killed and on_the_way and state.can_act and not state.is_indoors:
            killed.append(executor.frames)
            die(emulator)

    opening = play_opening(emulator, kit(), on_frame=kill)
    executor = opening.executor
    assert killed and opening.problem is None
    assert executor.deaths == 1 and executor.replans == 1
    state = GameState.read(emulator)
    assert "sword" in having(state) and state.location.name == PASSAGE
    assert [find.check for find in opening.finds.made] == [CHEST, UNCLE, PASSAGE_CHEST]
    done = [text for _, kind, text in executor.log if kind == "goal_done"]
    assert done.count(f"{CHEST}: done") == 1
