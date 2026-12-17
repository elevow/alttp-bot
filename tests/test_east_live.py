"""The way east of the castle, against the real game (issue 52).

Run with `pytest --emulator`. It starts from `zelda_rescued`, plays the escape
to the sanctuary, and walks home the east way: past the graveyard, down the
river's east bank east of the castle, and west into Link's yard. Then it goes
on to the Eastern Palace and back to the yard.

Nothing is written into memory, and Link has no flippers: the river is not swum.
The graph has no restarts, so the way home is walked.
"""

from collections.abc import Callable

import pytest

from alttp_bot.castle import escape
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Executor, go_to, pursue
from test_road_live import GRAPH, kit

pytestmark = pytest.mark.needs_emulator

HOME = ["room 0012", "overworld 13", "overworld 14", "overworld 15", "overworld 1D"]
HOME += ["overworld 25", "overworld 2D", "overworld 2C"]
"""The places from the sanctuary to Link's yard, in order."""
PALACE = ["overworld 2C", "overworld 2D", "overworld 2E", "overworld 1E", "room 00C9"]
"""The places from Link's yard into the Eastern Palace, in order."""


def walk(emulator: BizHawkEmulator, goal: str) -> list[str]:
    """Go to a region, and give the places passed through in order.

    The special areas (numbered from 80) are left out: the game names one,
    96, for a few frames as Link comes out of the sanctuary.
    """
    places: list[str] = []

    def note(buttons: object, executor: Executor) -> None:
        place = GameState.read(emulator).location.name
        kind, _, number = place.partition(" ")
        if kind == "overworld" and int(number, 16) >= 0x80:
            return
        if not places or places[-1] != place:
            places.append(place)

    went = pursue(emulator, Executor(go_to(GRAPH, goal), kit()), note)
    assert went.problem is None, went.log
    return places


def test_link_walks_home_from_the_sanctuary_by_the_river_east_of_the_castle(
    emulator_at: Callable[[str], BizHawkEmulator],
) -> None:
    emulator = emulator_at("zelda_rescued")
    assert pursue(emulator, Executor(escape(GRAPH), kit())).problem is None
    assert walk(emulator, "house_yard") == HOME
    assert walk(emulator, "palace_lobby") == PALACE
    assert walk(emulator, "house_yard") == ["room 00C9", *PALACE[-2::-1]]
