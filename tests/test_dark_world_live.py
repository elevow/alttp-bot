"""Travel in and between the two worlds on randomizer seeds (issue 72). Run with
`pytest --emulator --journeys`; `--reliability` makes the issue's ten trips on each.

Link plays the escape. What the seed gives by the time it opens the Dark World, in
places the bot can have, is written into memory (test only): it is worked out from the
spoiler log. Then the collect loop is asked for one place after another, drawn at random
from every piece of ground of both worlds that is open to him, and each trip starts where
the last one ended, with the health it left him. No route is written down for any of it.
"""

import random
from collections.abc import Callable
from pathlib import Path

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.collect import SWITCHES, Collecting, Progress, Target, collect
from alttp_bot.control import step
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Executor, Kit, pursue
from alttp_bot.itemlogic import load_logic
from alttp_bot.opening import Check
from alttp_bot.runlog import Trace
from alttp_bot.world import Plan, having
from test_randomizer_live import SEEDS, _code, _kit, escaped, escapes  # noqa: F401
from tiers import bar

pytestmark = [pytest.mark.needs_emulator, pytest.mark.journey]

HEARTS = 8
ABILITIES = {"boots": 0x04, "flippers": 0x02}
"""What the game keeps apart from the item, as bits of `memory_map.ABILITIES`."""
OWNED = {
    "Rv2lBbp2Gl": {
        **{"gloves": 1, "hammer": 1, "moon_pearl": 1, "mirror": 2, "flippers": 1, "lamp": 1},
        **{"flute": 2, "sword": 1, "shield": 2, "armor": 1, "ice_rod": 1, "fire_rod": 1},
    },
    "DvW0e82Ayd": {
        **{"gloves": 2, "hammer": 1, "moon_pearl": 1, "mirror": 2, "flippers": 1, "lamp": 1},
        **{"flute": 1, "boots": 1, "sword": 3, "armor": 2, "ice_rod": 1, "fire_rod": 1},
        "cape": 1,
    },
}
"""What each seed gives before the Dark World, by its spoiler log. On the first the
flute has still to be played to the weathervane, which the loop does by itself; on the
second its place in the menu is the shovel's."""


def _give(emulator: BizHawkEmulator, items: dict[str, int]) -> None:
    """Test only: what the seed gives by then, and eight hearts, all full."""
    for name, count in items.items():
        emulator.poke(mm.ENTRIES[name].address, bytes([count]))
    able = emulator.read(mm.ABILITIES.address, 1)[0]
    for name, bit in ABILITIES.items():
        able |= bit if name in items else 0
    emulator.poke(mm.ABILITIES.address, bytes([able]))
    for entry in (mm.MAX_HEALTH, mm.HEALTH):
        emulator.poke(entry.address, bytes([8 * HEARTS]))
    step(emulator)


def open_ground(kit: Kit, emulator: BizHawkEmulator) -> list[str]:
    """The regions outdoors, in either world, that Link has a way to from where he is."""
    graph = kit.graph
    assert graph is not None
    state = GameState.read(emulator)
    here = graph.locate(state, kit.tiles.update(emulator, state))
    assert here is not None, state.location
    held = having(state)
    return [
        key
        for key, region in graph.regions.items()
        if region.area is not None
        and not region.water
        and key != here.key
        and isinstance(graph.route(here.key, key, held), Plan)
    ]


def trip(kit: Kit, emulator: BizHawkEmulator, region: str) -> tuple[Executor, bool]:
    """The collect loop with one thing to do: get to a region."""
    target = Target(f"get to {region}", Check(region, go=True))
    assert kit.graph is not None
    bird = [each for each in SWITCHES if each.check.wake]
    work = Collecting(load_logic(), kit.graph, [target, *bird], {}, Progress("trip"))
    work.trace = Trace()
    executor = pursue(emulator, Executor(collect(work), kit, trace=work.trace))
    return executor, target.name in work.made


@pytest.mark.parametrize("code", list(OWNED))
def test_link_travels_between_any_two_open_regions_9_times_in_10(
    code: str,
    escaped: Callable[[Path], BizHawkEmulator],  # noqa: F811
) -> None:
    seed = next((seed for seed in SEEDS if _code(seed) == code), None)
    if seed is None:
        pytest.skip(f"no seed {code} in the seeds folder")
    emulator, kit = escaped(seed), _kit(seed)
    _give(emulator, OWNED[code])
    draw = random.Random(code)
    wanted = bar(10, 9)
    failures: list[str] = []
    for run in range(wanted.runs):
        # Every other trip is into the Dark World, so that a few runs cross both ways.
        assert kit.graph is not None
        ground = [
            key
            for key in open_ground(kit, emulator)
            if kit.graph.region(key).dark is (run % 2 == 0)
        ]
        region = draw.choice(sorted(ground))
        executor, there = trip(kit, emulator, region)
        after = GameState.read(emulator)
        print(
            f"trip {run} to {region}: {'there' if there else executor.problem or 'given up'}, "
            f"{executor.frames} frames, {executor.deaths} deaths, health {after.link.health}, "
            f"at {after.location.name}"
        )
        if not there:
            failures.append(f"trip {run} to {region}: {executor.problem}, {executor.log[-8:]}")
    assert wanted.runs - len(failures) >= wanted.needed, failures
