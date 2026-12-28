"""The screens round the game: the title, the file select screen, name entry,
choosing where to start, and the save menu.

Each is a `Step`, driven by what the game's memory says is on screen. A new
file is made in the first empty one of the three; the bot never erases one.
`SaveAndQuit` saves the game from the save menu and loads the same file again,
which puts Link back at the start he chooses: his house, or the sanctuary once
Zelda is there. `Reload` is its second half, also used after a death.
"""

from dataclasses import dataclass

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button, Emulator, EmulatorError
from alttp_bot.gamestate import GameState, Screen

FILES = 3
_PRESS = 2  # frames a button is held for a tap on these screens
_BEAT = 16  # frames from one tap to the next
_SETTLE = 10  # frames the file select screen is given before it is believed
_STEADY = 3  # frames of being in control that count as the game having let go
_STEP_LIMIT = 6000  # frames one step may take when run without an executor

_BEFORE_THE_GAME = (Screen.TITLE, Screen.FILE_SELECT, Screen.NAME_ENTRY)


HOUSE, SANCTUARY, MOUNTAIN_CAVE = 0, 1, 2
"""The choices where to start a file loaded once Zelda is in the sanctuary. The last,
the old man's home, is there once he has been brought home."""
_STARTS = {HOUSE: "Link's house", SANCTUARY: "the sanctuary", MOUNTAIN_CAVE: "the mountain cave"}


@dataclass
class Boot:
    """What the steps before the game have to tell each other."""

    slot: int | None = None
    """The file being made, 0 to 2, once one has been chosen."""
    made: bool = False
    """Whether the game has shown that file as holding a game."""
    idle: int = 0
    """Frames to let go by on the file select screen before a file is chosen.
    The game's random numbers come out differently for each, so runs differ."""
    start: int = SANCTUARY
    """Where to start a file loaded once Zelda is in the sanctuary, when the game asks:
    `HOUSE` or `SANCTUARY`. The sanctuary is nearer the middle of the world."""


def files_in_use(emulator: Emulator) -> tuple[bool, ...]:
    """Which of the three files hold a game. Right only on the file select screen."""
    return tuple(flag != 0 for flag in mm.FILES_IN_USE.read_all(emulator))


def in_game(state: GameState) -> bool:
    """A file has been started: the screens before the game are behind."""
    return state.screen not in (*_BEFORE_THE_GAME, Screen.LOADING, Screen.UNKNOWN)


# --- the steps ---


class Step:
    """One thing done on the screens round the game. The classes below are the things.

    Call `update` once a frame with the emulator and the state read from it,
    and hold the buttons it gives. When `done` is set, `problem` says what
    went wrong, or is None.
    """

    def __init__(self) -> None:
        self.done = False
        self.problem: str | None = None
        self.reason = "starting"
        self._beat = 0

    def _tap(self, button: Button, why: str) -> Button:
        """Press a button for a moment, and again a quarter of a second on."""
        self.reason = why
        self._beat += 1
        return button if (self._beat - 1) % _BEAT < _PRESS else Button.NONE

    def _wait(self, why: str) -> Button:
        self.reason = why
        self._beat = 0
        return Button.NONE

    def _fail(self, problem: str) -> Button:
        self.done, self.problem, self.reason = True, problem, problem
        return Button.NONE

    def _finish(self, why: str) -> Button:
        self.done, self.reason = True, why
        return Button.NONE

    def update(self, emulator: Emulator, state: GameState) -> Button:
        raise NotImplementedError


def _choosing(state: GameState) -> bool:
    """The file select screen is up and the cursor can be moved."""
    return state.mode == mm.MODE_FILE_SELECT and state.submode == mm.FILE_SELECT_CHOOSING


class _OnFileSelect(Step):
    def __init__(self) -> None:
        super().__init__()
        self._shown = 0
        self._passed: list[int] = []  # where the cursor has been on its way to a file

    def _ready(self, state: GameState) -> bool:
        """The screen has been up long enough for what the game says of the files to be right.

        The game marks a file just named as in use a few frames after the
        cursor can be moved again.
        """
        self._shown = self._shown + 1 if _choosing(state) else 0
        return self._shown > _SETTLE

    def _pick(self, emulator: Emulator, slot: int, why: str) -> Button:
        """Move the cursor to a file and press A on it.

        It fails if the cursor comes back to where it has been without getting
        there: the randomizer's file select screen shows one file, and the cursor
        goes from it to "delete file" and back.
        """
        cursor = mm.FILE_CURSOR.read(emulator)
        if cursor == slot:
            self._passed = []
            return self._tap(Button.A, why)
        if not self._passed or self._passed[-1] != cursor:
            if cursor in self._passed:
                return self._fail(
                    f"the cursor cannot be moved to file {slot + 1} on this file select screen "
                    "(a randomizer seed has one file: if it is in use, the bot does not erase "
                    "it, so delete it on the file select screen to make room)"
                )
            self._passed.append(cursor)
        return self._tap(Button.DOWN if cursor < slot else Button.UP, f"moving to file {slot + 1}")


class LeaveTitle(Step):
    """Presses Start on the title screen until the file select screen is up."""

    def update(self, emulator: Emulator, state: GameState) -> Button:
        if state.screen is Screen.TITLE:
            return self._tap(Button.START, "pressing Start on the title screen")
        if state.screen is Screen.UNKNOWN:
            return self._wait("waiting for the title screen")
        return self._finish("past the title screen")


class CreateFile(_OnFileSelect):
    """Makes a new file in the first empty one of the three, and gives it a name.

    The name is one letter, the one the cursor starts on: A enters it and
    Start ends the name. It is done when the game is back on the file select
    screen and shows the file as holding a game.
    """

    def __init__(self, boot: Boot) -> None:
        super().__init__()
        self.boot = boot
        self._named = 0
        self._idled = 0

    def update(self, emulator: Emulator, state: GameState) -> Button:
        boot = self.boot
        if state.screen is Screen.NAME_ENTRY:
            self._shown = 0
            if boot.slot is None:
                return self._fail("the game is asking for a name, for a file that was not chosen")
            if state.submode != mm.NAME_ENTRY_TYPING:
                return self._wait("waiting to be able to enter a name")
            # A letter first, then Start. Both go on being pressed in turn, in case
            # the game was not yet listening: another letter does no harm.
            self._named += 1
            beat = (self._named - 1) % (2 * _BEAT)
            self.reason = f"entering a name for file {boot.slot + 1}"
            if beat < _PRESS:
                return Button.A
            return Button.START if _BEAT <= beat < _BEAT + _PRESS else Button.NONE
        if state.screen is not Screen.FILE_SELECT:
            self._shown = 0
            if in_game(state):
                return self._fail("the game started before a file was made")
            return self._wait("waiting for the file select screen")
        if not self._ready(state):
            return self._wait("waiting to be able to choose a file")
        if self._idled < boot.idle:
            self._idled += 1
            return self._wait("letting some time go by")
        used = files_in_use(emulator)
        if boot.slot is None:
            empty = [slot for slot in range(FILES) if not used[slot]]
            if not empty:
                return self._fail(
                    "all three files are in use, and the bot does not erase one: "
                    "erase one on the file select screen to make room"
                )
            boot.slot = empty[0]
        if used[boot.slot]:
            boot.made = True
            return self._finish(f"file {boot.slot + 1} is made")
        return self._pick(emulator, boot.slot, f"choosing file {boot.slot + 1}, which is empty")


class StartFile(_OnFileSelect):
    """Chooses the file that was made, and waits for the game to start."""

    def __init__(self, boot: Boot) -> None:
        super().__init__()
        self.boot = boot

    def update(self, emulator: Emulator, state: GameState) -> Button:
        slot = self.boot.slot
        if in_game(state):
            return self._finish("the game has started")
        if state.mode == mm.MODE_SPAWN_SELECT:
            # Once Zelda is in the sanctuary, a loaded file asks where to start.
            want, choice = self.boot.start, mm.MESSAGE_CHOICE.read(emulator)
            where = _STARTS[want]
            if choice == want:
                return self._tap(Button.A, f"starting at {where}")
            return self._tap(Button.DOWN if choice < want else Button.UP, f"choosing {where}")
        if slot is None or not self.boot.made:
            return self._fail("no file has been made to start")
        if state.screen is Screen.NAME_ENTRY:
            return self._fail(f"the game is asking for a name: file {slot + 1} was not made")
        if not self._ready(state):
            return self._wait("waiting for the file to load")
        return self._pick(emulator, slot, f"starting file {slot + 1}")


class GetUp(Step):
    """Presses past the opening's text, and gets Link out of bed when it is over."""

    def __init__(self) -> None:
        super().__init__()
        self._steady = 0

    def update(self, emulator: Emulator, state: GameState) -> Button:
        if state.can_act:
            self._steady += 1
            if self._steady >= _STEADY:
                return self._finish("Link is up")
            return self._wait("making sure Link is up")
        self._steady = 0
        if state.screen is Screen.DIALOG:
            return self._tap(Button.A, "pressing past the opening's text")
        if state.in_play and state.link.action == mm.LINK_ASLEEP:
            # He lies there until a button is pressed, once his uncle has gone.
            return self._tap(Button.A, "getting Link out of bed")
        return self._wait("waiting for the opening to finish")


_RELOAD = 3600  # frames from the title screen to being back in the game before giving up
_CHOOSE = 30  # frames the file select screen is up before what it says of the files is read


class Reload(Step):
    """From the title screen, loads the file just saved and waits to be back in control.

    The file is the one the cursor is on, which the game leaves on the file
    saved; or else the first in use. Once Zelda is in the sanctuary the game
    asks where to start, and `start` answers: `HOUSE` or `SANCTUARY`. Before
    that it does not ask, and Link starts where the game puts him.
    """

    def __init__(self, start: int = SANCTUARY) -> None:
        super().__init__()
        self._leave = LeaveTitle()
        self._start = StartFile(Boot(made=True, start=start))
        self._shown = 0
        self._steady = 0
        self._frames = 0

    def update(self, emulator: Emulator, state: GameState) -> Button:
        self._frames += 1
        if self._frames > _RELOAD:
            return self._fail(f"not back in the game {_RELOAD} frames after saving and quitting")
        if not self._leave.done:
            buttons = self._leave.update(emulator, state)
            self.reason = self._leave.reason
            return buttons
        boot = self._start.boot
        if boot.slot is None:
            self._shown = self._shown + 1 if _choosing(state) else 0
            if self._shown < _CHOOSE:
                return self._wait("waiting to be able to choose the file")
            used, cursor = files_in_use(emulator), mm.FILE_CURSOR.read(emulator)
            boot.slot = (
                cursor
                if cursor < FILES and used[cursor]
                else next((slot for slot, in_use in enumerate(used) if in_use), None)
            )
            if boot.slot is None:
                return self._fail("no file holds a game to go on with")
        if not self._start.done:
            buttons = self._start.update(emulator, state)
            self.reason = self._start.reason
            if self._start.problem:
                return self._fail(self._start.problem)
            return buttons
        self._steady = self._steady + 1 if state.can_act else 0
        if self._steady >= _STEADY:
            return self._finish(f"back in {state.location.name}")
        return self._wait("waiting to be put back in the game")


SAVE_AND_QUIT = 1
"""The save menu's line that saves and goes back to the title screen. Line 0 goes on playing."""
_MENU = 600  # frames from asking for the save menu to the game quitting before giving up


class SaveAndQuit(Step):
    """Saves and quits from the save menu, and loads the same file again: a quick
    way back to Link's house, or to the sanctuary once Zelda is there.

    Select opens the menu wherever Link can act, but not at the very start of
    the game. The menu does not listen for its first second or so, so Down and
    A are tapped until they take. Everything Link has is saved, and his health
    is made up to three hearts. With someone following him, the game would
    start him where it starts them, so this is for when he is alone.
    """

    def __init__(self, start: int = SANCTUARY) -> None:
        super().__init__()
        self.reload = Reload(start)
        self._quit = False
        self._frames = 0

    def update(self, emulator: Emulator, state: GameState) -> Button:
        if state.mode == mm.MODE_SAVE_AND_QUIT:
            # The reload starts from the title screen, which comes once this is over.
            self._quit = True
            return self._wait("saving and quitting")
        if self._quit or state.screen is Screen.TITLE:
            self._quit = True
            buttons = self.reload.update(emulator, state)
            self.reason = self.reload.reason
            if self.reload.done:
                self.done, self.problem = True, self.reload.problem
            return buttons
        self._frames += 1
        if self._frames > _MENU:
            return self._fail(f"the game did not save and quit within {_MENU} frames")
        if state.mode == mm.MODE_TEXT and state.submode == mm.TEXT_SAVE_MENU:
            if mm.MESSAGE_CHOICE.read(emulator) != SAVE_AND_QUIT:
                return self._tap(Button.DOWN, "moving to save and quit")
            return self._tap(Button.A, "choosing to save and quit")
        if state.can_act:
            return self._tap(Button.SELECT, "opening the save menu")
        return self._wait("waiting to open the save menu")


def run_step(emulator: Emulator, doing: Step, limit: int = _STEP_LIMIT) -> None:
    """Carry one step out by itself, stepping the game. Raises if it fails or takes too long."""
    for _ in range(limit):
        buttons = doing.update(emulator, GameState.read(emulator))
        if doing.done:
            if doing.problem:
                raise EmulatorError(doing.problem)
            return
        emulator.step(buttons)
    raise EmulatorError(f"not done in {limit} frames: {doing.reason}")
