"""Tests that drive a real BizHawk. Run with `pytest --emulator`.

BizHawk is started if it is not already open, and is left open afterwards.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest

from alttp_bot.bridge import Bridge, CommandError
from alttp_bot.config import load_config
from alttp_bot.launcher import SNES_CORE, connect
from alttp_bot.rom import verify_rom

pytestmark = pytest.mark.needs_emulator

GAME_MODE = 0x10  # WRAM: main mode, then submode
LINK_POSITION = 0x20  # WRAM: Y then X, two bytes each, little-endian
MODE_FILE_SELECT = 0x01
MODE_NAME_ENTRY = 0x04
MODE_DUNGEON = 0x07


def game_mode(bridge: Bridge) -> tuple[int, int]:
    data = bridge.read("WRAM", GAME_MODE, 2)
    return data[0], data[1]


def link_xy(bridge: Bridge) -> tuple[int, int]:
    data = bridge.read("WRAM", LINK_POSITION, 4)
    return int.from_bytes(data[2:4], "little"), int.from_bytes(data[0:2], "little")


def tap_until(bridge: Bridge, button: str, *modes: int, limit: int = 400) -> int:
    """Tap a button until the game is in one of the given main modes; return which."""
    for _ in range(limit):
        mode = game_mode(bridge)[0]
        if mode in modes:
            return mode
        bridge.advance(2, [button])
        bridge.advance(10)
    pytest.fail(f"never reached game mode {modes}; stuck in {game_mode(bridge)}")


@pytest.fixture(scope="session")
def bridge() -> Iterator[Bridge]:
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


def test_hello_describes_the_game(bridge: Bridge) -> None:
    assert bridge.hello.fields["system"] == "SNES"
    assert bridge.hello.fields["core"] == SNES_CORE
    assert "Zelda no Densetsu" in bridge.info()["rom_name"]


def test_memory_domains(bridge: Bridge) -> None:
    domains = bridge.domains()
    assert domains["WRAM"] == 0x20000
    assert domains["CARTROM"] == 0x100000


def test_emulator_only_advances_when_asked(bridge: Bridge) -> None:
    start = bridge.framecount()
    bridge.ping()
    bridge.read("WRAM", 0, 0x100)
    assert bridge.framecount() == start
    assert bridge.advance(7) == start + 7
    assert bridge.advance(0) == start + 7


def test_batched_request(bridge: Bridge) -> None:
    start = bridge.framecount()
    frame, low, high = bridge.request(
        [("advance", 1, ""), ("read", "WRAM", 0, 0x1000), ("read", "WRAM", 0x1F000, 0x1000)]
    )
    assert int(frame) == start + 1
    assert len(bytes.fromhex(low)) == len(bytes.fromhex(high)) == 0x1000


def test_bad_commands_are_rejected_without_losing_the_connection(bridge: Bridge) -> None:
    start = bridge.framecount()
    with pytest.raises(CommandError, match="unknown memory domain"):
        bridge.read("NOPE", 0, 1)
    with pytest.raises(CommandError, match="out of range"):
        bridge.read("WRAM", 0x1FFFF, 2)
    with pytest.raises(CommandError, match="unknown command"):
        bridge.request([("advance", 5, ""), ("frobnicate",), ("advance", 5, "")])
    # The command before the bad one ran; the one after it did not.
    assert bridge.framecount() == start + 5


def test_holding_right_moves_link(bridge: Bridge, house_state: Path) -> None:
    bridge.load_file(house_state)
    x0, _ = link_xy(bridge)
    bridge.advance(60, ["Right"])
    x1, _ = link_xy(bridge)
    assert x1 > x0


def test_savestates_replay_identically(bridge: Bridge, house_state: Path) -> None:
    bridge.load_file(house_state)
    bridge.save_slot(9)
    frame = bridge.framecount()
    bridge.advance(45, ["Down"])
    bridge.advance(45, ["Left"])
    first = (link_xy(bridge), bridge.read("WRAM", 0, 0x2000))

    bridge.load_slot(9)
    assert bridge.framecount() == frame
    bridge.advance(45, ["Down"])
    bridge.advance(45, ["Left"])
    assert (link_xy(bridge), bridge.read("WRAM", 0, 0x2000)) == first


def test_missing_savestate_is_an_error(bridge: Bridge, tmp_path: Path) -> None:
    with pytest.raises(CommandError, match="could not load"):
        bridge.load_file(tmp_path / "missing.State")


def test_screenshot(bridge: Bridge, house_state: Path, tmp_path: Path) -> None:
    bridge.load_file(house_state)
    path = tmp_path / "shot.png"
    bridge.screenshot(path)
    assert path.read_bytes().startswith(b"\x89PNG")


def test_draw_commands_are_accepted(bridge: Bridge) -> None:
    bridge.draw_clear()
    bridge.draw_box(100, 60, 140, 100, 0xFFFF0000, 0x4000FF00)
    bridge.draw_line(0, 0, 255, 223, 0xFFFFFF00)
    bridge.draw_text(4, 4, "alttp-bot", background=0xC0000000)
    bridge.advance(1)
    bridge.draw_clear()


def test_reset_restarts_the_console(bridge: Bridge, house_state: Path) -> None:
    bridge.load_file(house_state)
    bridge.reset()
    assert bridge.framecount() == 0
    assert game_mode(bridge)[0] != MODE_DUNGEON
