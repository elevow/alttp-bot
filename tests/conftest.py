from collections.abc import Iterator
from pathlib import Path

import pytest

from alttp_bot.bridge import Bridge
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.launcher import connect
from alttp_bot.rom import verify_rom
from helpers import MODE_DUNGEON, MODE_FILE_SELECT, MODE_NAME_ENTRY, game_mode, link_xy, tap_until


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
def house_state(bridge: Bridge, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A savestate with Link standing in his house, free to move. Played from power-on."""
    bridge.reset()
    tap_until(bridge, "Start", MODE_FILE_SELECT)
    # A reset keeps the cartridge's save data, so the first file may already exist
    # from an earlier run. If it does not, picking it leads to name entry first.
    if tap_until(bridge, "A", MODE_NAME_ENTRY, MODE_DUNGEON) == MODE_NAME_ENTRY:
        bridge.advance(2, ["A"])  # one letter is enough for a name
        bridge.advance(20)
        tap_until(bridge, "Start", MODE_FILE_SELECT)
        tap_until(bridge, "A", MODE_DUNGEON)
    # Sit through the opening dialog until a direction press actually moves Link.
    for _ in range(600):
        bridge.advance(2, ["A"])
        bridge.advance(20)
        if game_mode(bridge) == (MODE_DUNGEON, 0):
            before = link_xy(bridge)
            bridge.advance(30, ["Right"])
            if link_xy(bridge) != before:
                break
    else:
        pytest.fail("Link never became controllable")
    path = tmp_path_factory.mktemp("states") / "house.State"
    bridge.save_file(path)
    return path


@pytest.fixture
def emulator(bridge: Bridge, house_state: Path) -> BizHawkEmulator:
    """The real game, with Link standing in his house."""
    emu = BizHawkEmulator(bridge)
    emu.load_state(house_state)
    return emu
