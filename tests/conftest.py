from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from alttp_bot.bridge import Bridge
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.fixtures import build_fixtures
from alttp_bot.launcher import connect
from alttp_bot.newgame import LINKS_HOUSE, LINKS_HOUSE_DESCRIPTION, start_new_game
from alttp_bot.rom import verify_rom
from alttp_bot.states import StateLibrary


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--emulator",
        action="store_true",
        default=False,
        help="run tests that need a live BizHawk instance",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--emulator"):
        return
    skip = pytest.mark.skip(reason="needs a live emulator; pass --emulator to run")
    for item in items:
        if "needs_emulator" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def bridge() -> Iterator[Bridge]:
    """A connection to real BizHawk, started if needed and left open afterwards."""
    config = load_config()
    verify_rom(config.rom_path)
    with connect(config) as connection:
        connection.set_speed(6400)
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
