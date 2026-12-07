"""Game memory built by hand, for testing code that reads the game without BizHawk.

The numbers are what the real game held at these moments, read from it through
the memory map. Only the bytes a `GameState` reads are kept, so no game data is
stored in the repository.
"""

from alttp_bot import memory_map as mm
from alttp_bot.emulator import WRAM_SIZE, wram_offset
from alttp_bot.gamestate import STATE_RANGES, GameState

# Link standing in his house at the start of the game, facing right.
HOUSE_VALUES: dict[mm.Entry, int] = {
    mm.MODE: 0x07,
    mm.SUBMODE: 0x00,
    mm.FRAME_COUNTER: 0x98,
    mm.INDOORS: 1,
    mm.LINK_X: 0x097F,
    mm.LINK_Y: 0x215C,
    mm.LINK_Z: 0xFFFF,
    mm.FACING: 0x06,
    mm.ROOM: 0x0104,
    mm.DUNGEON: 0xFF,
    mm.CAMERA_X: 0x0900,
    mm.CAMERA_Y: 0x2110,
    mm.MAX_HEALTH: 0x18,
    mm.HEALTH: 0x18,
    mm.KEYS: 0xFF,
}

# Just after walking out of the front door.
OUTSIDE_VALUES: dict[mm.Entry, int] = {
    **HOUSE_VALUES,
    mm.MODE: 0x09,
    mm.FRAME_COUNTER: 0x61,
    mm.INDOORS: 0,
    mm.LINK_X: 0x08B8,
    mm.LINK_Y: 0x0B3F,
    mm.FACING: 0x02,
    mm.OVERWORLD_SCREEN: 0x2C,
    mm.CAMERA_X: 0x0832,
    mm.CAMERA_Y: 0x0AE1,
}

# The text box after opening the chest in the house.
CHEST_TEXT_VALUES: dict[mm.Entry, int] = {
    **HOUSE_VALUES,
    mm.MODE: 0x0E,
    mm.SUBMODE: 0x02,
    mm.FRAME_COUNTER: 0x5D,
    mm.CUTSCENE: 1,
    mm.LINK_X: 0x09C6,
    mm.LINK_Y: 0x21B8,
    mm.FACING: 0x00,
    mm.ROOM_ITEMS_TAKEN: 0x01,
    mm.LAMP: 1,
}


def memory(values: dict[mm.Entry, int]) -> mm.MemoryView:
    return mm.MemoryView.blank(STATE_RANGES).with_values(values)


def state(base: dict[mm.Entry, int] = HOUSE_VALUES, **changes: int) -> GameState:
    """A game state from one of the dumps above, with entries changed by name.

    `state(health=16, lamp=1)` is the house with two hearts and the lamp.
    """
    values = {**base, **{mm.ENTRIES[name]: value for name, value in changes.items()}}
    return GameState.parse(memory(values))


HOUSE = state()


def wram(values: dict[mm.Entry, int]) -> bytes:
    """All of work RAM, zero except for the given entries: one frame of a `Recording`."""
    ram = bytearray(WRAM_SIZE)
    for entry, value in values.items():
        offset = wram_offset(*entry.range)
        ram[offset : offset + entry.size] = value.to_bytes(entry.size, "little")
    return bytes(ram)
