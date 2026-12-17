"""A made-up console for the screens before the game: title, file select, name entry.

It goes as the real game was seen to:

- The title screen wants Start, and takes no notice of it for the first frames.
- The file select screen can be used a few frames after it comes up, and says
  which files are in use a few frames after that. The cursor goes round five
  lines: three files, copy and erase. A on an empty file asks for a name; A on
  one in use starts it. A randomizer seed's screen shows one file, and its
  cursor goes between that file and erase: `BootGame(lines=(0, 4))`.
- Name entry takes a letter for each A, and Start ends it if there is a letter.
- A started file loads, puts a text box up that wants A three times, and then
  has Link in bed until A is pressed.
- `BootGame(dead=True)` starts at the game over menu, with Link dying first.
  Its cursor goes between save and continue and save and quit; save and quit
  goes to the title screen. ("continue",) or ("quit",) is put in `pressed`.
- With `spawn`, a file in use is a game past Zelda's rescue: started, it asks
  where to start, Link's house or the sanctuary, and Link is up at once.
- `BootGame(playing=True)` starts with Link up in the game. Select there puts
  up the save menu, which takes no notice for its first frames, as the real
  one does for nearly a second. Its cursor goes between going on and save and
  quit; save and quit puts ("save",) in `pressed`, saves for a while, and goes
  to the title screen. With `menu=False`, Select does nothing, as at the very
  start of the game.

`pressed` lists what was chosen: ("name", file), ("start", file), ("copy",),
("erase",) or ("from", place), place 0 for the house and 1 for the sanctuary.
Buttons count when they go down, not while they are held.
"""

from collections.abc import Sequence
from pathlib import Path

from alttp_bot import memory_map as mm
from alttp_bot.emulator import WRAM_SIZE, Button, EmulatorError, MemoryRange, wram_offset

_DEAF = 20  # frames the title screen takes no notice
_UP = 5  # frames before a screen can be used
_LATE = 4  # frames more before the files in use are shown
_LOAD = 12
_BOXES = 3
_DYING = 30
_MENU_DEAF = 40  # frames the save menu takes no notice
_SAVING = 60


class BootGame:
    def __init__(
        self,
        used: Sequence[int] = (),
        lines: Sequence[int] = (0, 1, 2, 3, 4),
        spawn: bool = False,
        dead: bool = False,
        playing: bool = False,
        menu: bool = True,
    ) -> None:
        self._start = set(used)
        self.spawn = spawn
        self.dead = dead
        self.playing = playing
        self.has_menu = menu
        self.lines = list(lines)
        self.pressed: list[tuple[object, ...]] = []
        self.reset()

    def reset(self) -> None:
        self._frame = 0
        self.used = set(self._start)
        self.screen = "dying" if self.dead else "up" if self.playing else "title"
        self.age = 0
        self.menu = 0
        self.cursor = 0
        self.naming: int | None = None
        self.letters = 0
        self.started: int | None = None
        self.boxes = 0
        self.asleep = not self.playing
        self.choice = 0
        self._held = Button.NONE

    @property
    def frame(self) -> int:
        return self._frame

    def _go(self, screen: str) -> None:
        self.screen, self.age = screen, 0

    def _one(self, buttons: Button) -> None:
        self._frame += 1
        self.age += 1
        down = buttons & ~self._held
        self._held = buttons
        if self.screen == "dying":
            if self.age > _DYING:
                self._go("game over")
        elif self.screen == "game over":
            if self.age <= _UP:
                return
            if Button.DOWN in down or Button.UP in down:
                self.menu = 1 - self.menu
            if Button.A in down:
                self.pressed.append(("quit",) if self.menu else ("continue",))
                self.asleep = bool(self.menu)
                self._go("title" if self.menu else "up")
        elif self.screen == "title":
            if Button.START in down and self.age > _DEAF:
                self._go("files")
        elif self.screen == "files":
            if self.age <= _UP:
                return
            line = self.lines.index(self.cursor)
            if Button.DOWN in down:
                self.cursor = self.lines[(line + 1) % len(self.lines)]
            if Button.UP in down:
                self.cursor = self.lines[(line - 1) % len(self.lines)]
            if Button.A in down:
                if self.cursor == 3:
                    self.pressed.append(("copy",))
                elif self.cursor == 4:
                    self.pressed.append(("erase",))
                elif self.cursor in self.used:
                    self.pressed.append(("start", self.cursor))
                    self.started = self.cursor
                    self._go("spawn" if self.spawn else "loading")
                else:
                    self.pressed.append(("name", self.cursor))
                    self.naming, self.letters = self.cursor, 0
                    self._go("name")
        elif self.screen == "name":
            if self.age <= _UP:
                return
            if Button.A in down:
                self.letters += 1
            if Button.START in down and self.letters:
                assert self.naming is not None
                self.used.add(self.naming)
                self._go("files")
        elif self.screen == "spawn":
            if self.age <= _UP:
                return
            if Button.DOWN in down:
                self.choice = min(self.choice + 1, 1)
            if Button.UP in down:
                self.choice = max(self.choice - 1, 0)
            if Button.A in down:
                self.pressed.append(("from", self.choice))
                self.asleep = False
                self._go("up")
        elif self.screen == "loading":
            if self.age > _LOAD:
                self._go("text")
        elif self.screen == "text":
            if Button.A in down:
                self.boxes += 1
                if self.boxes >= _BOXES:
                    self._go("bed")
        elif self.screen == "bed" and Button.A in down and self.age > _UP:
            self.asleep = False
        elif self.screen == "up" and not self.asleep:
            if Button.SELECT in down and self.has_menu:
                self.choice = 0
                self._go("save menu")
        elif self.screen == "save menu":
            if self.age <= _MENU_DEAF:
                return
            if Button.DOWN in down:
                self.choice = 1
            if Button.UP in down:
                self.choice = 0
            if Button.A in down:
                if self.choice:
                    self.pressed.append(("save",))
                    self.asleep = True
                    self._go("saving")
                else:
                    self.pressed.append(("go on",))
                    self._go("up")
        elif self.screen == "saving" and self.age > _SAVING:
            self._go("title")

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        for _ in range(frames):
            self._one(buttons)

    def _ram(self) -> bytearray:
        ram = bytearray(WRAM_SIZE)

        def put(entry: mm.Entry, value: int, index: int = 0) -> None:
            at = entry.address - 0x7E0000 + index * entry.size
            ram[at : at + entry.size] = value.to_bytes(entry.size, "little")

        usable = self.age > _UP
        if self.screen in ("dying", "game over"):
            put(mm.MODE, mm.MODE_GAME_OVER)
            put(mm.SUBMODE, mm.GAME_OVER_MENU if self.screen == "game over" else 0x03)
            put(mm.GAME_OVER_CURSOR, self.menu)
        elif self.screen == "title":
            put(mm.MODE, mm.MODE_TITLE)
        elif self.screen == "files":
            put(mm.MODE, mm.MODE_FILE_SELECT)
            put(mm.SUBMODE, mm.FILE_SELECT_CHOOSING if usable else min(self.age, 3))
            put(mm.FILE_CURSOR, self.cursor)
            if self.age > _UP + _LATE:
                for slot in self.used:
                    put(mm.FILES_IN_USE, 1, slot)
        elif self.screen == "name":
            put(mm.MODE, mm.MODE_NAME_ENTRY)
            put(mm.SUBMODE, mm.NAME_ENTRY_TYPING if usable else 0)
        elif self.screen == "spawn":
            put(mm.MODE, mm.MODE_SPAWN_SELECT)
            put(mm.MESSAGE_CHOICE, self.choice)
        elif self.screen == "loading":
            put(mm.MODE, mm.MODE_LOAD_FILE)
        elif self.screen == "text":
            put(mm.MODE, mm.MODE_TEXT)
            put(mm.SUBMODE, mm.TEXT_DIALOG)
            put(mm.LINK_STATE, mm.LINK_ASLEEP)
        elif self.screen == "save menu":
            put(mm.MODE, mm.MODE_TEXT)
            put(mm.SUBMODE, mm.TEXT_SAVE_MENU)
            put(mm.MESSAGE_CHOICE, self.choice)
        elif self.screen == "saving":
            put(mm.MODE, mm.MODE_SAVE_AND_QUIT)
        else:
            put(mm.MODE, mm.MODE_DUNGEON)
            put(mm.LINK_STATE, mm.LINK_ASLEEP if self.asleep else mm.LINK_GROUND)
        return ram

    def read(self, address: int, length: int) -> bytes:
        offset = wram_offset(address, length)
        return bytes(self._ram()[offset : offset + length])

    def read_many(self, ranges: Sequence[MemoryRange]) -> list[bytes]:
        ram = self._ram()
        found = []
        for address, length in ranges:
            offset = wram_offset(address, length)
            found.append(bytes(ram[offset : offset + length]))
        return found

    def step_and_read(
        self, buttons: Button, ranges: Sequence[MemoryRange], frames: int = 1
    ) -> list[bytes]:
        self.step(buttons, frames)
        return self.read_many(ranges)

    def save_state(self, path: Path) -> None:
        raise EmulatorError("the made-up console has no savestates")

    def load_state(self, path: Path) -> None:
        raise EmulatorError("the made-up console has no savestates")

    def screenshot(self) -> bytes:
        raise EmulatorError("the made-up console has no picture")
