"""The Tower of Hera and its boss, Moldorm, on a randomizer seed (issue 68). Run with
`pytest --emulator --journeys`; `--reliability` plays the issue's ten runs of each.

On seed Rv2lBbp2Gl the logic opens the whole tower. Link plays the escape and
climbs Death Mountain to the tower's door. What the seed gives by then is written
into memory (test only): the glove, the lamp, the mirror and the hammer, and seven
hearts, which are those of the places open before the tower. All from the door on is
played by the collect loop, with no route written down for it.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.collect import START, Collecting, Progress, collect, place_targets
from alttp_bot.control import step
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Executor, Kit, beat_boss, go_to, pursue
from alttp_bot.itemids import ITEM_IDS, ids_of
from alttp_bot.itemlogic import load_logic, read_seed
from alttp_bot.locations import load_locations, spoiler_for
from alttp_bot.runlog import Trace
from test_randomizer_live import MOUNTAIN_SEED, _kit, escaped, escapes  # noqa: F401
from tiers import bar

pytestmark = [pytest.mark.needs_emulator, pytest.mark.journey]

TOWER = tuple(location for location in load_locations() if location.area == "Tower of Hera")
OWNED = {"gloves": 1, "lamp": 1, "mirror": 2, "hammer": 1}
KNOWN = (*START, "ProgressiveGlove", "Lamp", "MagicMirror", "Hammer")
HEARTS = 7


def _fill(emulator: BizHawkEmulator) -> None:
    """Test only: seven hearts, all full."""
    for entry in (mm.MAX_HEALTH, mm.HEALTH):
        emulator.poke(entry.address, bytes([8 * HEARTS]))
    step(emulator)


def _at_the_door(emulator: BizHawkEmulator, kit: Kit) -> None:
    """Up the mountain after the escape, and in at the tower's door."""
    assert kit.graph is not None
    for name, count in OWNED.items():
        emulator.poke(mm.ENTRIES[name].address, bytes([count]))
    emulator.poke(mm.MAGIC.address, bytes([128]))
    _fill(emulator)
    climb = pursue(emulator, Executor(go_to(kit.graph, "hera_entrance", budget=60_000), kit))
    assert climb.problem is None, climb.log
    _fill(emulator)


@pytest.mark.skipif(MOUNTAIN_SEED is None, reason="no seed Rv2lBbp2Gl in the seeds folder")
def test_the_loop_clears_the_tower_of_hera_8_times_in_10(
    escaped: Callable[[Path], BizHawkEmulator],  # noqa: F811
    tmp_path: Path,
) -> None:
    """From the tower's door the loop takes all six places, its keys in their turn
    and Moldorm among them, and the prize, which puts Link outside."""
    seed = MOUNTAIN_SEED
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
        places = {place.name: place for place in TOWER}
        targets = place_targets(TOWER)
        work = Collecting(load_logic(), kit.graph, targets, places, Progress("seed"), start=KNOWN)
        work.trace = Trace()
        executor = pursue(emulator, Executor(collect(work), kit))
        left = [place.name for place in TOWER if not place.collected(emulator)]
        after = GameState.read(emulator)
        wrong = [
            name
            for name, got in work.progress.seen.items()
            if name in placement and ITEM_IDS[got] not in ids_of(placement[name])
        ]
        fine = executor.problem is None and not left and not wrong and not after.location.indoors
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


@pytest.mark.skipif(MOUNTAIN_SEED is None, reason="no seed Rv2lBbp2Gl in the seeds folder")
def test_link_beats_moldorm_and_takes_the_prize_9_times_in_10(
    escaped: Callable[[Path], BizHawkEmulator],  # noqa: F811
    tmp_path: Path,
) -> None:
    """From the passage below its floor. A fall off its edge is no loss: he climbs back
    and fights on, as the game has it. A death is one."""
    seed = MOUNTAIN_SEED
    assert seed is not None
    emulator, kit = escaped(seed), _kit(seed)
    assert kit.graph is not None
    _at_the_door(emulator, kit)
    emulator.poke(mm.BIG_KEYS.address, b"\xff\xff")  # test only: the climb is the other test's
    up = pursue(emulator, Executor(go_to(kit.graph, "hera_boss", budget=60_000), kit))
    assert up.problem is None, up.log
    _fill(emulator)
    start = tmp_path / "boss.State"
    emulator.save_state(start)
    boss = next(place for place in TOWER if place.kind == "boss")
    wanted = bar(10, 9)
    failures: list[str] = []
    for run in range(wanted.runs):
        emulator.load_state(start)
        step(emulator, frames=1 + 7 * run)
        falls = 0
        while True:
            executor = pursue(emulator, Executor(beat_boss(kit.graph, "hera_boss"), kit, lives=0))
            state = GameState.read(emulator)
            if executor.problem is None or executor.deaths or falls == 3:
                break
            falls += 1
            back = pursue(emulator, Executor(go_to(kit.graph, "hera_boss"), kit, lives=0))
            if back.problem is not None:
                break
        state = GameState.read(emulator)
        fine = executor.problem is None and boss.collected(emulator) and not state.location.indoors
        print(
            f"run {run}: {'won' if fine else executor.problem}, {falls} falls, "
            f"health {state.link.health}, at {state.location}"
        )
        if not fine:
            failures.append(f"run {run}: {executor.problem}, {executor.log[-12:]}")
    assert wanted.runs - len(failures) >= wanted.needed, failures
