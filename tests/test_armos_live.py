"""The Eastern Palace boss, the Armos Knights, from its room (issue 30). Run with
`pytest --emulator --journeys`; `--reliability` plays the issue's ten fights.

It starts from `eastern_boss` in the library of seed 6v1abk3dv7: Link just in
the boss's room, played there from `eastern_lobby` with the lamp, the bow and
thirty arrows written in (see test_eastern_live.py), and the room before
cleared with arrows, his health kept full while it was (test only). He comes
in with 23 arrows and four full hearts. Arrows are never bought: those are all
he has. The knights sleep for 254 frames whatever Link does, so the fights
start a few frames apart and still play out alike.

A win is the fight won, what the boss left taken, and the pendant taken, which
puts Link outside the palace with the pendant of courage.
"""

from collections.abc import Callable
from functools import partial
from pathlib import Path

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.bosses import ArmosKnights
from alttp_bot.config import load_config
from alttp_bot.control import step
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Beat, Executor, beat_boss, pursue
from alttp_bot.locations import by_name, load_locations
from alttp_bot.rom import inspect_rom
from alttp_bot.states import StateLibrary
from test_randomizer_live import SEEDS, _code, _kit
from tiers import bar

pytestmark = [pytest.mark.needs_emulator, pytest.mark.journey]

SEED = next((seed for seed in SEEDS if _code(seed) == "6v1abk3dv7"), None)
BOSS = by_name(load_locations())["Eastern Palace - Boss"]


def _note(buttons: Button, executor: Executor, *, seen: list[Beat]) -> None:
    """Keep the boss task, to read what the fight took once it is over."""
    task = executor._stack[-1].task if executor._stack else None
    if isinstance(task, Beat) and not seen:
        seen.append(task)


def at_the_boss(emulator: BizHawkEmulator, seed: Path) -> None:
    library = StateLibrary(load_config().states_dir / "seeds" / inspect_rom(seed).sha1[:12])
    if "eastern_boss" not in library:
        pytest.skip(f"no savestate named 'eastern_boss' in {library.root}")
    library.load(emulator, "eastern_boss")


@pytest.mark.skipif(SEED is None, reason="seed 6v1abk3dv7 is not in the seeds folder")
def test_link_beats_the_armos_knights_and_takes_the_pendant_9_times_in_10(
    on_seed: Callable[[Path], BizHawkEmulator], tmp_path: Path
) -> None:
    assert SEED is not None
    emulator = on_seed(SEED)
    at_the_boss(emulator, SEED)
    start = tmp_path / "boss.State"
    emulator.save_state(start)
    kit = _kit(SEED)
    assert kit.graph is not None and BOSS.region is not None
    wanted = bar(10, 9)
    failures: list[str] = []
    for run in range(wanted.runs):
        emulator.load_state(start)
        step(emulator, frames=1 + 7 * run)  # a little different each time
        before = GameState.read(emulator)
        executor = Executor(beat_boss(kit.graph, BOSS.region), kit, lives=0)
        seen: list[Beat] = []
        pursue(emulator, executor, partial(_note, seen=seen))
        after = GameState.read(emulator)
        report = getattr(seen[0].fight, "report", {}) if seen else {}
        pendant = mm.PENDANTS.read(emulator) & mm.PENDANT_GREEN != 0
        fine = (
            executor.problem is None
            and BOSS.collected(emulator)
            and pendant
            and not after.location.indoors
            and after.inventory.arrows <= before.inventory.arrows  # none bought
        )
        print(
            f"run {run}: {'won' if fine else executor.problem}, arrows "
            f"{before.inventory.arrows} to {after.inventory.arrows}, health "
            f"{before.link.health} to {after.link.health}, at {after.location}, {report}"
        )
        if not fine:
            failures.append(f"run {run}: {executor.problem}, {executor.log[-12:]}")
    assert wanted.runs - len(failures) >= wanted.needed, failures


@pytest.mark.skipif(SEED is None, reason="seed 6v1abk3dv7 is not in the seeds folder")
def test_the_fight_alone_records_what_it_took(
    on_seed: Callable[[Path], BizHawkEmulator],
) -> None:
    """One fight with nothing after it, for the numbers: arrows, hits, leaps, health."""
    from alttp_bot.interact import do
    from alttp_bot.tiles import OverworldTables, TileReader

    assert SEED is not None
    emulator = on_seed(SEED)
    at_the_boss(emulator, SEED)
    fight = ArmosKnights()
    do(emulator, fight, TileReader(OverworldTables.load(SEED)))
    print(fight.report)
    assert fight.problem is None, fight.reason
