"""Play from power-on to the first moment of the game where Link can be controlled."""

from alttp_bot.emulator import Button, Emulator, EmulatorError
from alttp_bot.memory_map import LINK_X, LINK_Y, MODE, SUBMODE, read_values
from alttp_bot.opening import Boot, CreateFile, GetUp, LeaveTitle, StartFile, run_step

LINKS_HOUSE = "links_house"
LINKS_HOUSE_DESCRIPTION = "New game: Link in his house at the start, free to move"


def game_mode(emulator: Emulator) -> tuple[int, int]:
    mode, submode = read_values(emulator, MODE, SUBMODE)
    return mode, submode


def link_xy(emulator: Emulator) -> tuple[int, int]:
    x, y = read_values(emulator, LINK_X, LINK_Y)
    return x, y


def start_new_game(emulator: Emulator) -> None:
    """Reset the console and play to Link standing by his bed, free to move.

    A reset keeps the cartridge's save data. The game is started in a new file,
    the first of the three that is empty, and this fails if none is.
    """
    emulator.reset()
    boot = Boot()
    for doing in (LeaveTitle(), CreateFile(boot), StartFile(boot), GetUp()):
        run_step(emulator, doing)
    before = link_xy(emulator)
    emulator.step(Button.RIGHT, 30)  # a step away from the bed
    if link_xy(emulator) == before:
        raise EmulatorError("Link never became controllable")
