"""The bonk rocks west of the sanctuary, against the real game (issue 40).

Run with `pytest --emulator`. It starts from `zelda_rescued` and plays the
escape to the sanctuary first. The boots are written into memory, as a seed
might have given them by then (test only).
"""

from collections.abc import Callable

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.castle import escape
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Executor, Goal, Kit, go_to, open_chest, pursue
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import load_graph

pytestmark = pytest.mark.needs_emulator

GRAPH = load_graph()


def kit() -> Kit:
    rom = load_config().rom_path
    return Kit(TileReader(OverworldTables.load(rom)), GRAPH, Entrances.load(rom))


def test_with_the_boots_the_rocks_are_run_through_and_the_caves_chest_opened(
    emulator_at: Callable[[str], BizHawkEmulator],
) -> None:
    emulator = emulator_at("zelda_rescued")
    assert pursue(emulator, Executor(escape(GRAPH), kit())).problem is None
    assert GameState.read(emulator).progress >= mm.PROGRESS_ZELDA_RESCUED

    # Without the boots there is no way in: the plan stops short and says why.
    without = pursue(emulator, Executor(go_to(GRAPH, "bonk_cave", tries=1), kit()))
    assert without.problem is not None and "boots" in str(without.log), without.log

    emulator.poke(mm.ENTRIES["boots"].address, bytes([1]))
    abilities = emulator.read(mm.ABILITIES.address, 1)[0]
    emulator.poke(mm.ABILITIES.address, bytes([abilities | 0x04]))  # the run
    emulator.step(Button.NONE, 2)
    there_and_back = Goal(
        "the bonk rocks and back",
        parts=(
            go_to(GRAPH, "bonk_cave"),
            open_chest(GRAPH, "bonk_cave"),
            go_to(GRAPH, "sanctuary_yard"),
        ),
        budget=20000,
    )
    executor = pursue(emulator, Executor(there_and_back, kit()))
    assert executor.problem is None, executor.log
    state = GameState.read(emulator)
    assert state.location.name == "overworld 13"
    flags = emulator.read(mm.ROOM_FLAGS.address + 2 * 0x124, 2)
    assert (flags[0] | flags[1] << 8) & 0x10  # the cave's chest, as the save data has it
