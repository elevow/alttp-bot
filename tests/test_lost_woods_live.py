"""The Lost Woods, against the real game (issue 42).

Run with `pytest --emulator`. It starts from `zelda_rescued`, plays the escape
to the sanctuary, and then the collect loop with the woods' two places: the
mushroom, in a patch shut in by bushes, and what stands at the top of the
thieves' hideout, reached down a hole under a bush. Nothing is written into
memory: the woods need nothing.
"""

from collections.abc import Callable

import pytest

from alttp_bot.castle import escape
from alttp_bot.collect import Collecting, Progress, collect, place_targets
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Executor, Kit, go_to, pursue
from alttp_bot.itemlogic import load_logic
from alttp_bot.locations import by_name, load_locations
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import load_graph

pytestmark = pytest.mark.needs_emulator

GRAPH = load_graph()
PLACES = [by_name(load_locations())[name] for name in ("Mushroom", "Lost Woods Hideout")]


def kit(vanilla: bool = False) -> Kit:
    rom = load_config().rom_path
    return Kit(TileReader(OverworldTables.load(rom)), GRAPH, Entrances.load(rom), vanilla)


def test_the_mushroom_and_the_hideout_are_had_and_link_comes_back(
    emulator_at: Callable[[str], BizHawkEmulator],
) -> None:
    emulator = emulator_at("zelda_rescued")
    assert pursue(emulator, Executor(escape(GRAPH), kit())).problem is None

    work = Collecting(
        load_logic(),
        GRAPH,
        place_targets(PLACES),
        {place.name: place for place in PLACES},
        Progress("unrandomized"),
    )
    executor = pursue(emulator, Executor(collect(work), kit(vanilla=True)))
    assert executor.problem is None, executor.log
    mushroom, hideout = PLACES
    assert hideout.collected(emulator)
    # The unrandomized game keeps no flag for the mushroom: Link holds it.
    assert GameState.read(emulator).inventory.owned.get("powder") == 1
    assert work.progress.seen == {mushroom.name: "Mushroom", hideout.name: "PieceOfHeart"}

    back = pursue(emulator, Executor(go_to(GRAPH, "sanctuary_yard"), kit()))
    assert back.problem is None, back.log
