"""Shared helpers for tests that drive the real game."""

from alttp_bot.bridge import Bridge

GAME_MODE = 0x10  # WRAM: main mode, then submode
LINK_POSITION = 0x20  # WRAM: Y then X, two bytes each, little-endian
MODE_DUNGEON = 0x07


def game_mode(bridge: Bridge) -> tuple[int, int]:
    data = bridge.read("WRAM", GAME_MODE, 2)
    return data[0], data[1]


def link_xy(bridge: Bridge) -> tuple[int, int]:
    data = bridge.read("WRAM", LINK_POSITION, 4)
    return int.from_bytes(data[2:4], "little"), int.from_bytes(data[0:2], "little")
