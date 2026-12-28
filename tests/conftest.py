import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.bridge import Bridge
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.fixtures import build_fixtures
from alttp_bot.launcher import connect
from alttp_bot.newgame import LINKS_HOUSE, LINKS_HOUSE_DESCRIPTION, start_new_game
from alttp_bot.rom import verify_rom
from alttp_bot.states import StateLibrary
from foes import build_foes
from newfailures import NewFailures, read_known
from pickup import PickUp
from tiers import set_reliability


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--emulator",
        action="store_true",
        default=False,
        help="run tests that need a live BizHawk instance",
    )
    parser.addoption(
        "--reliability",
        action="store_true",
        default=False,
        help="with --emulator, repeat scenarios as often as the issues' bars ask (hours)",
    )
    parser.addoption(
        "--journeys",
        action="store_true",
        default=False,
        help="with --emulator, also play the long end-to-end journeys",
    )
    parser.addoption(
        "--reference",
        action="store_true",
        default=False,
        help="with --emulator, also check the fixed facts read from the game and the plumbing",
    )
    parser.addoption(
        "--stop-after-new",
        type=int,
        default=0,
        metavar="N",
        help="stop after N failed tests that are not in tests/known_failures.txt",
    )
    parser.addoption(
        "--failures-to",
        type=Path,
        metavar="FILE",
        help="write each failure and its reason to FILE as it happens",
    )
    parser.addoption(
        "--pick-up-from",
        type=Path,
        metavar="FILE",
        help="start at the first test FILE lists, go round to the ones before it, "
        "and keep in FILE those not yet run",
    )


def pytest_configure(config: pytest.Config) -> None:
    set_reliability(config.getoption("--reliability"))
    limit, path = config.getoption("--stop-after-new"), config.getoption("--failures-to")
    if limit or path:
        config.pluginmanager.register(NewFailures(read_known(), limit, path))
    if left := config.getoption("--pick-up-from"):
        config.pluginmanager.register(PickUp(left))


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if not config.getoption("--emulator"):
        skip = pytest.mark.skip(reason="needs a live emulator; pass --emulator to run")
        for item in items:
            if "needs_emulator" in item.keywords:
                item.add_marker(skip)
        return
    journeys = config.getoption("--journeys") or config.getoption("--reliability")
    reference = config.getoption("--reference") or config.getoption("--reliability")
    long = pytest.mark.skip(reason="a long journey; pass --journeys or --reliability to run")
    fixed = pytest.mark.skip(
        reason="a fixed fact read from the game; pass --reference or --reliability to run"
    )
    for item in items:
        if "journey" in item.keywords and not journeys:
            item.add_marker(long)
        if "reference" in item.keywords and not reference:
            item.add_marker(fixed)


@pytest.fixture(scope="session")
def bridge() -> Iterator[Bridge]:
    """A connection to real BizHawk, started if needed and left open afterwards.
    It runs as fast as it can, or at the percent the SPEED variable gives, to watch."""
    config = load_config()
    verify_rom(config.rom_path)
    with connect(config) as connection:
        connection.set_speed(int(os.environ.get("SPEED", "6400")))
        yield connection
        connection.draw_clear()
        connection.set_speed(100)


@pytest.fixture(scope="session")
def library() -> StateLibrary:
    """The savestate library named in the config file."""
    return StateLibrary(load_config().states_dir)


@pytest.fixture(scope="session")
def house_state(bridge: Bridge, library: StateLibrary) -> Path:
    """The `links_house` savestate, played from power-on the first time it is needed."""
    if LINKS_HOUSE not in library:
        emu = BizHawkEmulator(bridge)
        start_new_game(emu)
        library.save(emu, LINKS_HOUSE, LINKS_HOUSE_DESCRIPTION)
    return library.path(LINKS_HOUSE)


@pytest.fixture(scope="session")
def fixtures(bridge: Bridge, library: StateLibrary, house_state: Path) -> StateLibrary:
    """The library with every fixture savestate in it, built from the routes if missing."""
    build_fixtures(BizHawkEmulator(bridge), library)
    return library


# Test kits: fixture savestates with items written into memory. Link cannot get the
# boomerang, the bow or bombs by playing yet, so tests of using them start from these.
# Each is a base savestate, then the inventory slots to set, then arrows.
KITS: dict[str, tuple[str, dict[str, int], int]] = {
    "kit_house": ("links_house", {"lamp": 1, "bow": 2, "boomerang": 1, "bombs": 5}, 10),
    "kit_passage": ("castle_heart", {"bow": 2, "boomerang": 1}, 10),
}


def build_kits(emulator: BizHawkEmulator, library: StateLibrary, force: bool = False) -> None:
    for name, (base, slots, arrows) in KITS.items():
        if name in library and not force:
            continue
        library.load(emulator, base)
        emulator.step(Button.NONE, 2)
        for item, value in slots.items():
            emulator.poke(mm.ENTRIES[item].address, bytes([value]))
        emulator.poke(mm.ARROWS.address, bytes([arrows]))
        emulator.step(Button.NONE, 2)
        items = ", ".join(slots)
        library.save(
            emulator, name, f"A test kit: '{base}' with {items} and arrows written into memory"
        )


@pytest.fixture(scope="session")
def kits(bridge: Bridge, fixtures: StateLibrary) -> StateLibrary:
    """The library with the test kits in it as well."""
    build_kits(BizHawkEmulator(bridge), fixtures)
    return fixtures


@pytest.fixture(scope="session")
def foes(bridge: Bridge, fixtures: StateLibrary) -> StateLibrary:
    """The library with a kit for each enemy the tactics are tried against."""
    build_foes(BizHawkEmulator(bridge), fixtures)
    return fixtures


@pytest.fixture
def emulator(bridge: Bridge, house_state: Path) -> BizHawkEmulator:
    """The real game, with Link standing in his house."""
    emu = BizHawkEmulator(bridge)
    emu.load_state(house_state)
    return emu


@pytest.fixture
def emulator_at(bridge: Bridge, library: StateLibrary) -> Callable[[str], BizHawkEmulator]:
    """Load a named savestate: `emulator_at("eastern_lobby")` returns the game at that point.

    The test is skipped if the library has no state of that name.
    """

    def load(name: str) -> BizHawkEmulator:
        if name not in library:
            pytest.skip(f"no savestate named '{name}' in {library.root}")
        emu = BizHawkEmulator(bridge)
        library.load(emu, name)
        return emu

    return load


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
