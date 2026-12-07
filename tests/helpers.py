"""Shared helpers for tests that drive the real game."""

import pytest

from alttp_bot.bridge import Bridge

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
