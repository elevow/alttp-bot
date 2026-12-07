"""Play from power-on to the first moment of the game where Link can be controlled."""

from alttp_bot.emulator import Button, Emulator, EmulatorError

# Work RAM addresses.
GAME_MODE = 0x7E0010  # main mode, then submode
LINK_Y = 0x7E0020
LINK_X = 0x7E0022

MODE_FILE_SELECT = 0x01
MODE_NAME_ENTRY = 0x04
MODE_DUNGEON = 0x07  # every indoor area, including Link's house
MODE_OVERWORLD = 0x09

LINKS_HOUSE = "links_house"
LINKS_HOUSE_DESCRIPTION = "New game: Link in his house at the start, free to move"


def game_mode(emulator: Emulator) -> tuple[int, int]:
    data = emulator.read(GAME_MODE, 2)
    return data[0], data[1]


def link_xy(emulator: Emulator) -> tuple[int, int]:
    y, x = emulator.read_many([(LINK_Y, 2), (LINK_X, 2)])
    return int.from_bytes(x, "little"), int.from_bytes(y, "little")


def _tap_until(emulator: Emulator, button: Button, *modes: int, limit: int = 400) -> int:
    for _ in range(limit):
        mode = game_mode(emulator)[0]
        if mode in modes:
            return mode
        emulator.step(button, 2)
        emulator.step(frames=10)
    raise EmulatorError(f"never reached game mode {modes}; stuck in {game_mode(emulator)}")


def start_new_game(emulator: Emulator) -> None:
    """Reset the console and play to Link standing in his house, free to move."""
    emulator.reset()
    _tap_until(emulator, Button.START, MODE_FILE_SELECT)
    # A reset keeps the cartridge's save data, so the first file may already exist
    # from an earlier run. If it does not, picking it leads to name entry first.
    if _tap_until(emulator, Button.A, MODE_NAME_ENTRY, MODE_DUNGEON) == MODE_NAME_ENTRY:
        emulator.step(Button.A, 2)  # one letter is enough for a name
        emulator.step(frames=20)
        _tap_until(emulator, Button.START, MODE_FILE_SELECT)
        _tap_until(emulator, Button.A, MODE_DUNGEON)
    # Sit through the opening dialog until a direction press actually moves Link.
    for _ in range(600):
        emulator.step(Button.A, 2)
        emulator.step(frames=20)
        if game_mode(emulator) == (MODE_DUNGEON, 0):
            before = link_xy(emulator)
            emulator.step(Button.RIGHT, 30)
            if link_xy(emulator) != before:
                return
    raise EmulatorError("Link never became controllable")
