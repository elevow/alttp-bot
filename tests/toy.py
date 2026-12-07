"""A tiny made-up game for testing the harness without BizHawk."""

import json
from collections.abc import Sequence
from pathlib import Path

from alttp_bot.emulator import (
    WRAM_SIZE,
    Button,
    Emulator,
    EmulatorError,
    MemoryRange,
    wram_offset,
)
from alttp_bot.memory_map import LINK_X

X = LINK_X.address


class ToyEmulator:
    """Holding RIGHT moves `X` one step per frame, except on every fifth frame.

    That one frame-dependent rule stands in for the real game's randomness: how
    long a walk takes depends on which frame it starts on.
    """

    def __init__(self) -> None:
        self._frame = 0
        self.x = 0

    @property
    def frame(self) -> int:
        return self._frame

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        for _ in range(frames):
            self._frame += 1
            if Button.RIGHT in buttons and self._frame % 5:
                self.x += 1

    def read(self, address: int, length: int) -> bytes:
        offset = wram_offset(address, length)
        ram = bytearray(WRAM_SIZE)
        ram[X - 0x7E0000 : X - 0x7E0000 + 2] = self.x.to_bytes(2, "little")
        ram[0x1A] = self._frame & 0xFF
        return bytes(ram[offset : offset + length])

    def read_many(self, ranges: Sequence[MemoryRange]) -> list[bytes]:
        return [self.read(address, length) for address, length in ranges]

    def step_and_read(
        self, buttons: Button, ranges: Sequence[MemoryRange], frames: int = 1
    ) -> list[bytes]:
        self.step(buttons, frames)
        return self.read_many(ranges)

    def save_state(self, path: Path) -> None:
        path.write_text(json.dumps({"frame": self._frame, "x": self.x}))

    def load_state(self, path: Path) -> None:
        data = json.loads(path.read_text())
        self._frame, self.x = data["frame"], data["x"]

    def screenshot(self) -> bytes:
        raise EmulatorError("the toy has no picture")

    def reset(self) -> None:
        self._frame, self.x = 0, 0


def toy_x(emulator: Emulator) -> int:
    return int.from_bytes(emulator.read(X, 2), "little")
