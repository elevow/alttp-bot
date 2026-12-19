"""The Eastern Palace from its entrance to the boss's door, on a randomizer seed
(issue 29). Run with `pytest --emulator --journeys`.

It starts from `eastern_lobby` in the library of seed 6v1abk3dv7, which is
Link in the palace's entrance after the escape. On that seed the lamp is in the
Tower of Hera and the bow with King Zora, so the test writes them into memory,
with thirty arrows: the palace's dark room needs the lamp, and its eyegores the
bow. Everything after that is played.

The way is the solver's: the key under a pot in the dark room opens the door to
the corridor round the cannonball hall; the big key's chest shows once its
room's enemies are dead and Link stands on the switch under its middle pot; the
big key opens the door north of the central room's sunken floor, where an enemy
carries the key to the stairs up; and upstairs a switch under a pot, a switch
by a doorway and a room of eyegores lead to the room before the boss.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from alttp_bot.collect import POT_KEYS
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Executor, Goal, Kit, go_to, pursue
from alttp_bot.locations import by_name, load_locations
from alttp_bot.rom import inspect_rom
from alttp_bot.romrules import read_rules
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import WorldGraph, having, load_graph
from test_randomizer_live import SEEDS, _code

pytestmark = [pytest.mark.needs_emulator, pytest.mark.journey]

SEED = next((seed for seed in SEEDS if _code(seed) == "6v1abk3dv7"), None)

LAMP, BOW, ARROWS = 0x7EF34A, 0x7EF340, 0x7EF377
"""Where the lamp, the bow and the arrows are kept: test only."""

_WALK = 20000  # frames for a walk across the palace, with a death or two on the way


def to_the_boss_door(graph: WorldGraph) -> Goal:
    """The palace's keys and big key, in turn, and then the room before the boss."""
    dark_key, north_key = POT_KEYS
    big_key = by_name(load_locations())["Eastern Palace - Big Key Chest"].check()
    assert big_key is not None
    return Goal(
        "go through the Eastern Palace to its boss's door",
        parts=(
            go_to(graph, dark_key.check.region, budget=_WALK),
            dark_key.check.goal(graph),
            go_to(graph, big_key.region, budget=_WALK),
            big_key.goal(graph),
            go_to(graph, north_key.check.region, budget=_WALK),
            north_key.check.goal(graph),
            go_to(graph, "palace_boss_door", budget=_WALK),
        ),
        budget=6 * _WALK,
        tries=1,
        anywhere=True,
    )


def at_the_lobby(emulator: BizHawkEmulator, seed: Path) -> None:
    """Load the seed's `eastern_lobby`, and give Link the lamp, the bow and arrows."""
    library = StateLibrary(load_config().states_dir / "seeds" / inspect_rom(seed).sha1[:12])
    if "eastern_lobby" not in library:
        pytest.skip(f"no savestate named 'eastern_lobby' in {library.root}")
    library.load(emulator, "eastern_lobby")
    emulator.poke(LAMP, bytes([1]))
    emulator.poke(BOW, bytes([2]))
    emulator.poke(ARROWS, bytes([30]))


@pytest.mark.skipif(SEED is None, reason="seed 6v1abk3dv7 is not in the seeds folder")
def test_link_goes_from_the_eastern_palace_entrance_to_its_boss_door(
    on_seed: Callable[[Path], BizHawkEmulator],
) -> None:
    assert SEED is not None
    emulator = on_seed(SEED)
    at_the_lobby(emulator, SEED)
    graph = load_graph(rules=read_rules(SEED))
    kit = Kit(TileReader(OverworldTables.load(SEED)), graph, Entrances.load(SEED))
    went = pursue(emulator, Executor(to_the_boss_door(graph), kit))
    deaths = [entry for entry in went.log if "died" in str(entry)]
    assert went.problem is None, "\n".join(map(str, [*deaths, *went.log[-60:]]))
    state = GameState.read(emulator)
    assert state.location.name == "room 00D8"
    assert {"bow", "big_key"} <= having(state)
