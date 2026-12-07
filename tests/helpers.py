"""Shared helpers for tests that drive the real game."""

from alttp_bot.bridge import Bridge
from alttp_bot.emulator import WRAM_START
from alttp_bot.memory_map import LINK_Y, MODE

# The bridge addresses work RAM from 0, not from the console's $7E0000.
GAME_MODE = MODE.address - WRAM_START  # main mode, then submode
LINK_POSITION = LINK_Y.address - WRAM_START  # Y then X, two bytes each, little-endian


def game_mode(bridge: Bridge) -> tuple[int, int]:
    data = bridge.read("WRAM", GAME_MODE, 2)
    return data[0], data[1]


def link_xy(bridge: Bridge) -> tuple[int, int]:
    data = bridge.read("WRAM", LINK_POSITION, 4)
    return int.from_bytes(data[2:4], "little"), int.from_bytes(data[0:2], "little")
