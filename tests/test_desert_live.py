"""The Desert Palace and its boss, the Lanmolas, on a randomizer seed (issue 67). Run with
`pytest --emulator --journeys`; `--reliability` plays the issue's ten runs of each.

On seed 6v1abk3dv7 the logic opens the whole palace. Link plays the escape and walks
to the palace's door. What the seed gives by then, in places the bot can have without
the palace, is written into memory (test only): the glove, the boots, the Book of
Mudora, the fire rod, a second sword, a second mail, a fairy in a bottle and six hearts.
All from the door on is played by the collect loop, with no route written down for it.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.collect import POT_KEYS, START, Collecting, Progress, collect, place_targets
from alttp_bot.control import step
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Executor, Kit, beat_boss, go_to, pursue
from alttp_bot.itemids import ITEM_IDS, ids_of
from alttp_bot.itemlogic import load_logic, read_seed
from alttp_bot.locations import load_locations, spoiler_for
from alttp_bot.runlog import Trace
from test_randomizer_live import SEEDS, _code, _kit, escaped, escapes  # noqa: F401
from tiers import bar

pytestmark = [pytest.mark.needs_emulator, pytest.mark.journey]

DESERT_SEED = next((seed for seed in SEEDS if _code(seed) == "6v1abk3dv7"), None)
PALACE = tuple(location for location in load_locations() if location.area == "Desert Palace")
KEYS = tuple(key for key in POT_KEYS if key.dungeon == "Desert Palace")
OWNED = {"gloves": 1, "boots": 1, "book": 1, "fire_rod": 1, "armor": 2, "sword": 2}
KNOWN = (*START, "ProgressiveGlove", "PegasusBoots", "BookOfMudora", "FireRod")
DASHES = 0x04  # the ability the boots give
HEARTS = 6
FAIRY = 6


def _fill(emulator: BizHawkEmulator) -> None:
    """Test only: six hearts, all full."""
    for entry in (mm.MAX_HEALTH, mm.HEALTH):
        emulator.poke(entry.address, bytes([8 * HEARTS]))
    emulator.poke(mm.MAGIC.address, bytes([128]))
    step(emulator)


def _at_the_door(emulator: BizHawkEmulator, kit: Kit) -> None:
    """Across the desert after the escape, to the statue before the palace."""
    assert kit.graph is not None
    for name, count in OWNED.items():
        emulator.poke(mm.ENTRIES[name].address, bytes([count]))
    abilities = emulator.read(mm.ABILITIES.address, 1)[0]
    emulator.poke(mm.ABILITIES.address, bytes([abilities | DASHES]))
    _fill(emulator)
    way = pursue(emulator, Executor(go_to(kit.graph, "desert", budget=60_000), kit))
    assert way.problem is None, way.log
    emulator.poke(mm.BOTTLE_CONTENTS.address, bytes([FAIRY]))
    _fill(emulator)


@pytest.mark.skipif(DESERT_SEED is None, reason="no seed 6v1abk3dv7 in the seeds folder")
def test_the_loop_clears_the_desert_palace_8_times_in_10(
    escaped: Callable[[Path], BizHawkEmulator],  # noqa: F811
    tmp_path: Path,
) -> None:
    """From before the door the loop takes all six places, the palace's keys in their
    turn and the Lanmolas among them, and the prize. It may end in the east, whose
    places it can have after the boss."""
    seed = DESERT_SEED
    assert seed is not None
    emulator, kit = escaped(seed), _kit(seed)
    assert kit.graph is not None
    _at_the_door(emulator, kit)
    start = tmp_path / "door.State"
    emulator.save_state(start)
    placement = {}
    if spoiler_for(seed).is_file():
        placement = read_seed(spoiler_for(seed), load_logic()).placement
    wanted = bar(10, 8)
    failures: list[str] = []
    for run in range(wanted.runs):
        emulator.load_state(start)
        step(emulator, frames=1 + 7 * run)  # a little different each time
        places = {place.name: place for place in PALACE}
        targets = [*place_targets(PALACE), *KEYS]
        work = Collecting(load_logic(), kit.graph, targets, places, Progress("seed"), start=KNOWN)
        work.trace = Trace()
        executor = pursue(emulator, Executor(collect(work), kit))
        left = [place.name for place in PALACE if not place.collected(emulator)]
        after = GameState.read(emulator)
        wrong = [
            name
            for name, got in work.progress.seen.items()
            if name in placement and ITEM_IDS[got] not in ids_of(placement[name])
        ]
        fine = executor.problem is None and not left and not wrong and after.inventory.pendants > 0
        given_up = [
            f"{event['target']}: {event['problem']}"
            for event in work.trace.take_events()
            if event["kind"] == "given up"
        ]
        print(
            f"run {run}: {'cleared' if fine else executor.problem}, {executor.frames} frames, "
            f"{executor.deaths} deaths, left {left}, wrong {wrong}, at {after.location}"
        )
        if not fine:
            failures.append(f"run {run}: {executor.problem}, left {left}, gave up {given_up}")
    assert wanted.runs - len(failures) >= wanted.needed, failures


@pytest.mark.skipif(DESERT_SEED is None, reason="no seed 6v1abk3dv7 in the seeds folder")
def test_link_beats_the_lanmolas_and_takes_the_prize_9_times_in_10(
    escaped: Callable[[Path], BizHawkEmulator],  # noqa: F811
    tmp_path: Path,
) -> None:
    """From their room's door, with the three keys on the way had from their pots."""
    seed = DESERT_SEED
    assert seed is not None
    emulator, kit = escaped(seed), _kit(seed)
    assert kit.graph is not None
    _at_the_door(emulator, kit)
    emulator.poke(mm.BIG_KEYS.address, b"\xff\xff")  # test only: the keys are the other test's
    for key in KEYS:
        for goal in (go_to(kit.graph, key.check.region), key.check.goal(kit.graph)):
            got = pursue(emulator, Executor(goal, kit))
            assert got.problem is None, got.log
    up = pursue(emulator, Executor(go_to(kit.graph, "desert_boss", budget=60_000), kit))
    assert up.problem is None, up.log
    _fill(emulator)
    start = tmp_path / "boss.State"
    emulator.save_state(start)
    boss = next(place for place in PALACE if place.kind == "boss")
    wanted = bar(10, 9)
    failures: list[str] = []
    for run in range(wanted.runs):
        emulator.load_state(start)
        step(emulator, frames=1 + 7 * run)
        executor = pursue(emulator, Executor(beat_boss(kit.graph, "desert_boss"), kit, lives=0))
        state = GameState.read(emulator)
        fine = executor.problem is None and boss.collected(emulator) and not state.location.indoors
        print(
            f"run {run}: {'won' if fine else executor.problem}, "
            f"health {state.link.health}, at {state.location}"
        )
        if not fine:
            failures.append(f"run {run}: {executor.problem}, {executor.log[-12:]}")
    assert wanted.runs - len(failures) >= wanted.needed, failures
