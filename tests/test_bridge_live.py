"""Bridge tests that drive a real BizHawk. Run with `pytest --emulator`.

BizHawk is started if it is not already open, and is left open afterwards.
"""

from pathlib import Path

import pytest

from alttp_bot.bridge import Bridge, CommandError
from alttp_bot.launcher import SNES_CORE
from alttp_bot.memory_map import MODE_DUNGEON
from helpers import game_mode, link_xy

pytestmark = [pytest.mark.needs_emulator, pytest.mark.reference]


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


def test_write_changes_memory(bridge: Bridge, house_state: Path) -> None:
    bridge.load_file(house_state)
    spare = 0x1FFF0  # the far end of work RAM, which the game leaves alone
    bridge.write("WRAM", spare, bytes([1, 2, 0xFE]))
    assert bridge.read("WRAM", spare, 4) == bytes([1, 2, 0xFE, 0])
    with pytest.raises(CommandError, match="past the end"):
        bridge.write("WRAM", 0x1FFFF, bytes(2))
    with pytest.raises(CommandError, match="hex"):
        bridge.request([("write", "WRAM", 0, "0g")])
    bridge.load_file(house_state)
    assert bridge.read("WRAM", spare, 3) == bytes(3)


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
