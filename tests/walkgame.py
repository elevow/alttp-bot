"""A made-up game where Link walks as the real one was measured to, for testing movement.

Straight, he covers 1.5 pixels a frame as 1, 2, 1, 2 going right or down and as
2, 1, 2, 1 going left or up, starting again after any frame he stands still or
changes direction. Diagonally he covers 1 pixel on each axis. Walls stop him on
one axis and leave the other free. There is no sliding round corners.
"""

from collections.abc import Sequence

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button, MemoryRange
from alttp_bot.gamestate import STATE_RANGES
from dumps import HOUSE_VALUES, memory
from toy import ToyEmulator

type Box = tuple[int, int, int, int]

START = (2400, 8600)


class WalkGame(ToyEmulator):
    def __init__(self, walls: Sequence[Box] = (), start: tuple[int, int] = START) -> None:
        super().__init__()
        self.px, self.py = start
        # The picture stays put, as in a room that fits one screen, with Link's start in the middle.
        self.camera = (max(0, start[0] - 120), max(0, start[1] - 112))
        self.walls = list(walls)
        """Boxes that Link's body, the 16 by 16 pixels from (x, y + 8), cannot enter."""
        self.facing = mm.FACING_DOWN
        self.values: dict[mm.Entry, int] = {}
        """Entries to change in what the game reports, such as a text box."""
        self.frozen = 0
        """Frames for which Link is thrown back and cannot be moved."""
        self.held: list[Button] = []
        self.path: list[tuple[int, int]] = [start]
        self._heading = (0, 0)
        self._run = 0

    def _free(self, x: int, y: int) -> bool:
        return not any(
            x < wx + ww and wx < x + 16 and y + 8 < wy + wh and wy < y + 24
            for wx, wy, ww, wh in self.walls
        )

    def _walk(self, dx: int, dy: int) -> None:
        for _ in range(abs(dx)):
            if not self._free(self.px + (1 if dx > 0 else -1), self.py):
                break
            self.px += 1 if dx > 0 else -1
        for _ in range(abs(dy)):
            if not self._free(self.px, self.py + (1 if dy > 0 else -1)):
                break
            self.py += 1 if dy > 0 else -1

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        for _ in range(frames):
            self._frame += 1
            self.held.append(buttons)
            if self.frozen:
                self.frozen -= 1
                buttons = Button.NONE
            h = (Button.RIGHT in buttons) - (Button.LEFT in buttons)
            v = (Button.DOWN in buttons) - (Button.UP in buttons)
            if (h, v) != self._heading:
                self._heading, self._run = (h, v), 0
            if h and v:
                self._walk(h, v)
                wanted = {
                    mm.FACING_RIGHT if h > 0 else mm.FACING_LEFT,
                    mm.FACING_DOWN if v > 0 else mm.FACING_UP,
                }
                if self.facing not in wanted:
                    self.facing = mm.FACING_DOWN if v > 0 else mm.FACING_UP
            elif h or v:
                forward = h > 0 or v > 0
                pixels = (1, 2)[self._run % 2] if forward else (2, 1)[self._run % 2]
                self._run += 1
                self._walk(h * pixels, v * pixels)
                if h:
                    self.facing = mm.FACING_RIGHT if h > 0 else mm.FACING_LEFT
                else:
                    self.facing = mm.FACING_DOWN if v > 0 else mm.FACING_UP
            self.path.append((self.px, self.py))

    def read_many(self, ranges: Sequence[MemoryRange]) -> list[bytes]:
        assert list(ranges) == STATE_RANGES
        values = {
            **HOUSE_VALUES,
            mm.LINK_X: self.px,
            mm.LINK_Y: self.py,
            mm.FACING: self.facing,
            mm.FRAME_COUNTER: self._frame & 0xFF,
            mm.RECOIL: 1 if self.frozen else 0,
            mm.CAMERA_X: self.camera[0],
            mm.CAMERA_Y: self.camera[1],
            **self.values,
        }
        return list(memory(values).blocks)

    def read(self, address: int, length: int) -> bytes:
        raise AssertionError("movement reads the game only through GameState")
