"""The escape from power-on on randomizer seeds. Run with `pytest --emulator --journeys`.

The seeds are the .sfc files in the config file's seeds folder (`rom` unless it
says otherwise), and docs/randomizer.md lists the ones the bot was checked on.
Where a seed's spoiler log is beside it, what each check gave is set beside the
log (docs/locations.md).
They are not in the repository, so with none there the test is skipped.
"""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from alttp_bot.bridge import Bridge
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.fullrun import RUNS, play
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Kit
from alttp_bot.locations import against_spoiler, load_locations, read_spoiler, spoiler_for
from alttp_bot.romrules import MANTLE_WITHOUT_LAMP, read_rules
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import load_graph

pytestmark = [pytest.mark.needs_emulator, pytest.mark.journey]

SEEDS = sorted(load_config().seeds_dir.glob("*.sfc")) if Path("config.toml").exists() else []


@pytest.fixture
def on_seed(bridge: Bridge) -> Iterator[Callable[[Path], BizHawkEmulator]]:
    """Load a seed in BizHawk, with its save data emptied. The seed's save data is
    put back afterwards, and then the configured ROM.

    The save data is the seed's own: it is read after the seed is loaded and
    written back before the ROM is changed, or BizHawk would keep the wrong one.
    """
    kept: bytes | None = None

    def load(seed: Path) -> BizHawkEmulator:
        nonlocal kept
        bridge.open_rom(seed)
        emulator = BizHawkEmulator(bridge)
        kept = emulator.read_save()
        emulator.write_save(bytes(len(kept)))
        return emulator

    try:
        yield load
    finally:
        if kept is not None:
            BizHawkEmulator(bridge).write_save(kept)
        bridge.open_rom(load_config().rom_path)


@pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")
@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: seed.stem.rsplit("_", 1)[-1])
def test_zelda_is_taken_to_the_sanctuary_on_a_seed(
    seed: Path,
    on_seed: Callable[[Path], BizHawkEmulator],
) -> None:
    emulator = on_seed(seed)
    rules = read_rules(seed)
    assert MANTLE_WITHOUT_LAMP in rules
    graph = load_graph(rules=rules)
    kit = Kit(TileReader(OverworldTables.load(seed)), graph, Entrances.load(seed))
    outcome = play(emulator, kit, RUNS["escape"])
    assert outcome.success, f"{outcome.problem} while: {' > '.join(outcome.failing)}"
    assert GameState.read(emulator).progress == 2
    # Issue 33: every place the bot checked gave what the seed's spoiler log says it holds.
    if spoiler_for(seed).is_file():
        spoiler = read_spoiler(spoiler_for(seed))
        compared = against_spoiler(outcome.finds, load_locations(), graph, spoiler)
        assert len(compared) >= 7, [str(each) for each in compared]
        assert [str(each) for each in compared if not each.agrees] == []
