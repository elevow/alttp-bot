"""The road from Link's house to Kakariko, against the real game (issue 47).

Run with `pytest --emulator`. It starts from `zelda_rescued`, plays the escape
to the sanctuary, goes to Kakariko by the Lost Woods, and then walks the road
round the south to the yard of Link's house and back: down the strip at the
foot of the field west of the house, west below the haunted grove, up through
the gap at its corner, and west and up into the village.

Nothing is written into memory. The graph has no restarts, so the way home is
walked, not saved and quit.
"""

from collections.abc import Callable

import pytest

from alttp_bot.castle import escape
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Executor, Kit, go_to, pursue
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import WorldGraph, load_graph

pytestmark = pytest.mark.needs_emulator

WHOLE = load_graph()
GRAPH = WorldGraph(WHOLE.regions, WHOLE.edges)
"""The graph without its restarts (issue 44): these journeys are there to walk."""
ROAD = ["overworld 2C", "overworld 2B", "overworld 33", "overworld 32", "overworld 2A"]
ROAD += ["overworld 29", "overworld 18"]
"""The areas from Link's yard to Kakariko, in order."""


def kit() -> Kit:
    rom = load_config().rom_path
    return Kit(TileReader(OverworldTables.load(rom)), GRAPH, Entrances.load(rom))


def walk(emulator: BizHawkEmulator, goal: str) -> list[str]:
    """Go to a region, and give the places passed through in order."""
    places: list[str] = []

    def note(buttons: object, executor: Executor) -> None:
        place = GameState.read(emulator).location.name
        if not places or places[-1] != place:
            places.append(place)

    went = pursue(emulator, Executor(go_to(GRAPH, goal), kit()), note)
    assert went.problem is None, went.log
    return places


def test_link_walks_the_road_from_kakariko_to_his_house_and_back(
    emulator_at: Callable[[str], BizHawkEmulator],
) -> None:
    emulator = emulator_at("zelda_rescued")
    assert pursue(emulator, Executor(escape(GRAPH), kit())).problem is None
    walk(emulator, "kakariko")
    assert walk(emulator, "house_yard") == ROAD[::-1]
    assert walk(emulator, "kakariko") == ROAD
