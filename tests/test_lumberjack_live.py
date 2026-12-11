"""The cave under the lumberjacks' tree, against the real game (issue 41).

Run with `pytest --emulator`. It starts from `zelda_rescued` and plays the
escape to the sanctuary first. Agahnim's defeat and the boots are written into
memory, as a seed might have had them by then (test only): the story value the
game sets as Link leaves Agahnim's tower, the hollow tree it opens with it, and
the boots with the run they give.
"""

from collections.abc import Callable

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.castle import escape
from alttp_bot.collect import START, Collecting, Progress, collect, place_targets
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.goals import Executor, Kit, go_to, pursue
from alttp_bot.itemlogic import load_logic
from alttp_bot.locations import by_name, load_locations
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import load_graph

pytestmark = pytest.mark.needs_emulator

GRAPH = load_graph()
TREE = by_name(load_locations())["Lumberjack Tree"]
LUMBERJACKS = 0x02  # the overworld screen
HOLLOW = 0x20  # the bit of a screen's OVERWORLD_FLAGS that puts its overlay on: the hole


def kit() -> Kit:
    rom = load_config().rom_path
    return Kit(TileReader(OverworldTables.load(rom)), GRAPH, Entrances.load(rom))


def test_once_agahnim_is_beaten_the_tree_is_run_into_and_the_cave_below_had(
    emulator_at: Callable[[str], BizHawkEmulator],
) -> None:
    emulator = emulator_at("zelda_rescued")
    assert pursue(emulator, Executor(escape(GRAPH), kit())).problem is None

    emulator.poke(mm.ENTRIES["boots"].address, bytes([1]))
    abilities = emulator.read(mm.ABILITIES.address, 1)[0]
    emulator.poke(mm.ABILITIES.address, bytes([abilities | 0x04]))  # the run
    emulator.step(Button.NONE, 2)

    # With the boots but Agahnim still about there is no way in, and the plan says why.
    without = pursue(emulator, Executor(go_to(GRAPH, "lumberjack_cave", tries=1), kit()))
    assert without.problem is not None and "agahnim_defeated" in str(without.log), without.log

    emulator.poke(mm.PROGRESS.address, bytes([mm.PROGRESS_AGAHNIM_DEFEATED]))
    flags = emulator.read(mm.OVERWORLD_FLAGS.address + LUMBERJACKS, 1)[0]
    emulator.poke(mm.OVERWORLD_FLAGS.address + LUMBERJACKS, bytes([flags | HOLLOW]))
    emulator.step(Button.NONE, 2)

    # The collect loop, with this one place: the logic opens it once Agahnim is
    # read as beaten, and the boots are counted as had from the start.
    work = Collecting(
        load_logic(),
        GRAPH,
        place_targets([TREE]),
        {TREE.name: TREE},
        Progress("unrandomized"),
        start=(*START, "PegasusBoots"),
    )
    executor = pursue(emulator, Executor(collect(work), kit()))
    assert executor.problem is None, executor.log
    assert TREE.collected(emulator)
    assert work.progress.seen.get(TREE.name, "Nothing") != "Nothing", work.progress.seen

    back = pursue(emulator, Executor(go_to(GRAPH, "sanctuary_yard"), kit()))
    assert back.problem is None, back.log
