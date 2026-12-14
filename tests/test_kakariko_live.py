"""Kakariko, against the real game (issue 43).

Run with `pytest --emulator`. It starts from `zelda_rescued`, plays the escape
to the sanctuary, and then the collect loop with the village's twelve places:

- the tavern's chest, in from the back door at the foot of an alley;
- the well's chests, dropped into off the ledge above;
- Blind's hideout, where seven pushes clear the blocks round four chests;
- and behind cracked walls, the well's top, Blind's top and the chicken
  house's back room.

Nothing is written into memory. The bombs come from the well's bottom chest
on the unrandomized game, three of them, one for each wall.
"""

from collections.abc import Callable

import pytest

from alttp_bot.castle import escape
from alttp_bot.collect import Collecting, Progress, collect, place_targets
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.goals import Executor, Kit, go_to, pursue
from alttp_bot.itemlogic import load_logic
from alttp_bot.locations import by_name, load_locations
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import load_graph

pytestmark = pytest.mark.needs_emulator

GRAPH = load_graph()
NAMES = (
    "Kakariko Tavern",
    "Kakariko Well - Top",
    "Kakariko Well - Left",
    "Kakariko Well - Middle",
    "Kakariko Well - Right",
    "Kakariko Well - Bottom",
    "Blind's Hideout - Top",
    "Blind's Hideout - Left",
    "Blind's Hideout - Right",
    "Blind's Hideout - Far Left",
    "Blind's Hideout - Far Right",
    "Chicken House",
)
PLACES = [by_name(load_locations())[name] for name in NAMES]


def kit(vanilla: bool = False) -> Kit:
    rom = load_config().rom_path
    return Kit(TileReader(OverworldTables.load(rom)), GRAPH, Entrances.load(rom), vanilla)


def test_every_place_in_kakariko_is_had_and_link_comes_back(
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
    assert [place.name for place in PLACES if not place.collected(emulator)] == []
    assert set(work.progress.seen) == set(NAMES)
    # The well's bottom chest gives the bombs the cracked walls take.
    assert work.progress.seen["Kakariko Well - Bottom"] == "ThreeBombs"

    back = pursue(emulator, Executor(go_to(GRAPH, "sanctuary_yard"), kit()))
    assert back.problem is None, back.log
