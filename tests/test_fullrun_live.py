"""A whole run from power-on, against the real game. Run with `pytest --emulator`.

The issue's bar, 8 of 10 runs, is measured with `alttp-bot run escape --repeat 10`
and written in docs/runs.md: ten runs take over an hour. This plays one, and with
--reliability checks that its replay brings the game back to exactly where it ended.
"""

from collections.abc import Callable

import pytest

from alttp_bot.bridge import Bridge
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.fullrun import RUNS, play
from alttp_bot.gamestate import GameState
from alttp_bot.replay import play_replay
from alttp_bot.states import StateLibrary
from test_opening_live import empty_cartridge, kit  # noqa: F401  (a fixture)
from tiers import reliability

pytestmark = pytest.mark.needs_emulator


@pytest.mark.journey
def test_from_power_on_zelda_is_taken_to_the_sanctuary_and_the_replay_reproduces_it(
    bridge: Bridge,
    library: StateLibrary,
    empty_cartridge: Callable[[], None],  # noqa: F811
) -> None:
    emulator = BizHawkEmulator(bridge)
    empty_cartridge()
    outcome = play(emulator, kit(), RUNS["escape"])
    assert outcome.success, f"{outcome.problem} while: {' > '.join(outcome.failing)}"
    assert GameState.read(emulator).progress == 2
    assert outcome.replay.save_data == bytes(len(outcome.replay.save_data))
    if reliability():  # playing it back takes as long again
        assert play_replay(emulator, library, outcome.replay)
