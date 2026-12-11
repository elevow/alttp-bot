"""Down through the castle's dungeon to Zelda and out to the sanctuary, against the real game.

Run with `pytest --emulator`. The rescue starts from `castle_uncle`, the
moment after Link's uncle has given him the sword, and the escape from
`zelda_rescued`, the moment Zelda starts to follow him. The death is brought
about by the test. Everything else is the bot's own doing.
"""

from collections.abc import Callable

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.castle import escape, free_zelda
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Executor, Kit, pursue
from alttp_bot.harness import run_scenario
from alttp_bot.opening import Finds
from alttp_bot.scenarios import SCENARIOS
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import load_graph
from test_goals_live import die
from tiers import bar

pytestmark = pytest.mark.needs_emulator

RUNS, WANTED = 10, 9  # the issue's bar: Zelda freed in at least 9 runs of 10
TALK = "talk to whoever is in Zelda's cell"


def kit() -> Kit:
    rom = load_config().rom_path
    return Kit(TileReader(OverworldTables.load(rom)), load_graph(), Entrances.load(rom))


def chests(executor: Executor) -> list[str]:
    return [
        text
        for _, kind, text in executor.log
        if kind == "goal_done" and text.startswith("open chest") and text.endswith(": done")
    ]


@pytest.mark.journey
@pytest.mark.parametrize("name", ["free_zelda", "free_zelda_every_chest"])
def test_zelda_is_freed_from_the_post_sword_checkpoint(
    emulator: BizHawkEmulator, library: StateLibrary, name: str
) -> None:
    wanted = bar(RUNS, WANTED)
    report = run_scenario(emulator, library, SCENARIOS[name], repeat=wanted.runs)
    assert report.successes >= wanted.needed, [result.error for result in report.results]


def test_the_keys_come_from_what_the_bot_did_and_chests_wait_unless_asked(
    emulator_at: Callable[[str], BizHawkEmulator],
) -> None:
    emulator = emulator_at("castle_uncle")
    finds = Finds()
    executor = pursue(emulator, Executor(free_zelda(load_graph(), finds), kit()))
    assert executor.problem is None
    assert GameState.read(emulator).follower == mm.FOLLOWER_ZELDA
    got = [set(find.got) for find in finds.made]
    # What each fight left is read back from the game: two small keys and the big key.
    assert {"keys"} in got and {"big_key"} in got
    assert finds.made[-1].check == TALK
    assert chests(executor) == []


def test_with_every_chest_asked_for_each_chest_on_the_way_is_opened(
    emulator_at: Callable[[str], BizHawkEmulator],
) -> None:
    emulator = emulator_at("castle_uncle")
    finds = Finds()
    goal = free_zelda(load_graph(), finds, every_chest=True)
    executor = pursue(emulator, Executor(goal, kit()))
    assert executor.problem is None
    assert GameState.read(emulator).follower == mm.FOLLOWER_ZELDA
    opened = {find.check for find in finds.made if find.check.startswith("open chest")}
    assert len(opened) == 3, finds.made


def test_after_dying_in_the_dungeon_it_goes_on_to_zelda(
    emulator_at: Callable[[str], BizHawkEmulator],
) -> None:
    """The test kills Link in the room of pits, after the first key has been used."""
    emulator = emulator_at("castle_uncle")
    finds = Finds()
    killed: list[int] = []

    def kill(buttons: Button, executor: Executor) -> None:
        state = GameState.read(emulator)
        if not killed and state.location.name == "room 0082" and state.can_act:
            killed.append(executor.frames)
            die(emulator)

    executor = pursue(emulator, Executor(free_zelda(load_graph(), finds), kit()), kill)
    assert killed and executor.deaths == 1
    assert executor.problem is None, executor.log
    assert GameState.read(emulator).follower == mm.FOLLOWER_ZELDA


# --- the escape ---


@pytest.mark.journey
def test_zelda_is_taken_to_the_sanctuary_from_the_rescue_checkpoint(
    emulator: BizHawkEmulator, library: StateLibrary
) -> None:
    wanted = bar(RUNS, WANTED)
    report = run_scenario(emulator, library, SCENARIOS["escape"], repeat=wanted.runs)
    assert report.successes >= wanted.needed, [result.error for result in report.results]


def test_the_lamp_and_the_keys_on_the_way_out_are_read_from_what_was_done(
    emulator_at: Callable[[str], BizHawkEmulator],
) -> None:
    """The checkpoint has no lamp, and the shelf will not move without one."""
    emulator = emulator_at("zelda_rescued")
    assert "lamp" not in GameState.read(emulator).inventory.owned
    finds = Finds()
    executor = pursue(emulator, Executor(escape(load_graph(), finds), kit()))
    assert executor.problem is None, executor.log
    state = GameState.read(emulator)
    assert state.progress >= mm.PROGRESS_ZELDA_RESCUED and state.follower == 0
    got = [set(find.got) for find in finds.made]
    assert any("lamp" in each for each in got) and sum("keys" in each for each in got) >= 2
    assert finds.made[0].check.startswith("open chest")  # nothing else could be reached first
    # Down past the priest, left, and up: the chest above him is opened at last.
    assert state.location.name == "room 0012" and state.room.chest_opened(0)


@pytest.mark.parametrize("means", ["bombs", "boots"])
def test_with_bombs_or_the_boots_the_secret_rooms_chests_are_opened_on_the_way(
    emulator_at: Callable[[str], BizHawkEmulator], means: str
) -> None:
    """Issue 39: the wall on the left of the sewer room with the block gives way to
    a bomb or a run with the boots. Both are written into memory, as a seed might
    have given them by then, and hearts enough (test only)."""
    emulator = emulator_at("zelda_rescued")
    if means == "bombs":
        emulator.poke(mm.ENTRIES["bombs"].address, bytes([5]))
    else:
        emulator.poke(mm.ENTRIES["boots"].address, bytes([1]))
        abilities = emulator.read(mm.ABILITIES.address, 1)[0]
        emulator.poke(mm.ABILITIES.address, bytes([abilities | 0x04]))  # the run
    # Ten hearts, so that what is tested is the wall, not whether the fights on the
    # way leave the two hearts the room is tried with (`SECRET_HEALTH`).
    emulator.poke(mm.MAX_HEALTH.address, bytes([80]))
    emulator.poke(mm.HEALTH.address, bytes([80]))
    emulator.step(Button.NONE, 2)
    finds = Finds()
    executor = pursue(emulator, Executor(escape(load_graph(), finds, every_chest=True), kit()))
    assert executor.problem is None, executor.log
    state = GameState.read(emulator)
    assert state.progress >= mm.PROGRESS_ZELDA_RESCUED
    made = {find.check for find in finds.made}
    secret = {f"open chest {slot} in the sewer's secret room" for slot in range(3)}
    assert secret <= made, sorted(made)
    flags = emulator.read(mm.ROOM_FLAGS.address + 2 * 0x11, 2)
    word = flags[0] | flags[1] << 8
    assert word & 0x70 == 0x70  # the three chests, as the save data has them
    assert word & 0x4000  # and the wall, door 1, open for good
