"""The emulator as the rest of the bot sees it.

Decision code depends only on the `Emulator` protocol. `BizHawkEmulator` runs the real
game; `FakeEmulator` replays recorded memory so tests need no emulator at all.
"""

import enum
import json
import tempfile
import zlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Protocol, Self

from alttp_bot.bridge import Bridge, advance_command
from alttp_bot.config import Config
from alttp_bot.launcher import connect

# The console's work RAM, by its address on the SNES bus. Community memory maps
# for the game use these addresses, so the bot does too.
WRAM_START = 0x7E0000
WRAM_SIZE = 0x20000
WRAM_END = WRAM_START + WRAM_SIZE

type MemoryRange = tuple[int, int]
"""An (address, length) pair."""


class EmulatorError(Exception):
    """The emulator could not do what was asked."""


class Button(enum.Flag):
    """Buttons on the SNES controller. Combine with `|`, e.g. `Button.RIGHT | Button.B`."""

    NONE = 0
    B = enum.auto()
    Y = enum.auto()
    SELECT = enum.auto()
    START = enum.auto()
    UP = enum.auto()
    DOWN = enum.auto()
    LEFT = enum.auto()
    RIGHT = enum.auto()
    A = enum.auto()
    X = enum.auto()
    L = enum.auto()
    R = enum.auto()


def _bridge_names(buttons: Button) -> list[str]:
    return [str(button.name).capitalize() for button in buttons]


def wram_offset(address: int, length: int) -> int:
    """Translate a bus address to an offset into work RAM, checking the whole range fits."""
    if length < 1:
        raise ValueError(f"length must be at least 1, got {length}")
    if not (address >= WRAM_START and address + length <= WRAM_END):
        raise ValueError(
            f"${address:06X}+{length} is outside work RAM (${WRAM_START:06X}-${WRAM_END - 1:06X})"
        )
    return address - WRAM_START


class Emulator(Protocol):
    """A frame-stepped SNES. It never advances except inside `step` or `step_and_read`."""

    @property
    def frame(self) -> int:
        """Frames emulated since power-on, as of the current state."""
        ...

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        """Run frames with the given buttons held throughout."""
        ...

    def read(self, address: int, length: int) -> bytes:
        """Read work RAM at a bus address ($7E0000-$7FFFFF)."""
        ...

    def read_many(self, ranges: Sequence[MemoryRange]) -> list[bytes]:
        """Read several ranges at once, all from the same frame."""
        ...

    def step_and_read(
        self, buttons: Button, ranges: Sequence[MemoryRange], frames: int = 1
    ) -> list[bytes]:
        """Step, then read. This is the bot's main loop, and costs one round trip."""
        ...

    def save_state(self, path: Path) -> None:
        """Save the complete emulator state to a file."""
        ...

    def load_state(self, path: Path) -> None:
        """Restore a state written by `save_state` on the same kind of emulator."""
        ...

    def screenshot(self) -> bytes:
        """The current game picture as PNG data."""
        ...

    def reset(self) -> None:
        """Power-cycle the console."""
        ...


SAVE_DOMAIN = "CARTRAM"
"""The cartridge's save data, as BizHawk names it."""


class BizHawkEmulator:
    """The real game, running in BizHawk and driven over the Lua bridge."""

    def __init__(self, bridge: Bridge) -> None:
        self.bridge = bridge
        self._frame = bridge.framecount()

    @classmethod
    def open(cls, config: Config) -> Self:
        """Connect to BizHawk, starting it if it is not already running."""
        return cls(connect(config))

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Disconnect. BizHawk stays open, paused, with its state intact."""
        self.bridge.close()

    @property
    def frame(self) -> int:
        return self._frame

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        self._frame = self.bridge.advance(frames, _bridge_names(buttons))

    def read(self, address: int, length: int) -> bytes:
        return self.bridge.read("WRAM", wram_offset(address, length), length)

    def poke(self, address: int, data: bytes) -> None:
        """Change the game's memory, to set up a situation for a test.

        This is not part of the `Emulator` interface, so code written against
        that interface, which is all of the bot's playing code, cannot cheat.
        """
        self.bridge.write("WRAM", wram_offset(address, len(data)), data)

    def read_many(self, ranges: Sequence[MemoryRange]) -> list[bytes]:
        return self.bridge.read_many(
            ("WRAM", wram_offset(address, length), length) for address, length in ranges
        )

    def step_and_read(
        self, buttons: Button, ranges: Sequence[MemoryRange], frames: int = 1
    ) -> list[bytes]:
        reads = [
            ("read", "WRAM", wram_offset(address, length), length) for address, length in ranges
        ]
        frame, *data = self.bridge.request(
            [advance_command(frames, _bridge_names(buttons)), *reads],
            timeout=self.bridge.advance_timeout(frames),
        )
        self._frame = int(frame)
        return [bytes.fromhex(item) for item in data]

    def save_state(self, path: Path) -> None:
        self.bridge.save_file(path)

    def load_state(self, path: Path) -> None:
        self._frame = self.bridge.load_file(path)

    def screenshot(self, overlay: bool = False) -> bytes:
        """The game picture, or with `overlay` BizHawk's window picture with the drawings."""
        with tempfile.TemporaryDirectory(prefix="alttp-bot-") as folder:
            path = Path(folder) / "screenshot.png"
            self.bridge.screenshot(path, overlay)
            return path.read_bytes()

    def reset(self) -> None:
        self._frame = self.bridge.reset()

    def rom(self) -> tuple[str, str]:
        """The loaded ROM's name and hash, as BizHawk gives them."""
        info = self.bridge.info()
        return info.get("rom_name", ""), info.get("rom_hash", "").lower()

    def read_save(self) -> bytes:
        """The cartridge's save data: the three files."""
        return self.bridge.read(SAVE_DOMAIN, 0, self.bridge.domains()[SAVE_DOMAIN])

    def write_save(self, data: bytes) -> None:
        """Put save data back as it was. For runs and tests, never while the bot plays."""
        self.bridge.write(SAVE_DOMAIN, 0, data)

    def set_speed(self, percent: int) -> None:
        """100 is real time; 6400 is as fast as BizHawk will go."""
        self.bridge.set_speed(percent)


_RECORDING_MAGIC = b"alttp-bot recording 1\n"


def _xor(a: bytes, b: bytes) -> bytes:
    return (int.from_bytes(a, "little") ^ int.from_bytes(b, "little")).to_bytes(len(a), "little")


@dataclass(frozen=True)
class Recording:
    """Work RAM captured on consecutive frames, with the input that led to each one.

    `frames[0]` is the starting point; `inputs[i]` was held while stepping from
    `frames[i]` to `frames[i + 1]`.
    """

    frames: tuple[bytes, ...]
    inputs: tuple[Button, ...] = ()
    first_frame: int = 0

    def __post_init__(self) -> None:
        if not self.frames:
            raise ValueError("a recording needs at least one frame")
        if any(len(frame) != WRAM_SIZE for frame in self.frames):
            raise ValueError(f"every frame must be all of work RAM ({WRAM_SIZE} bytes)")
        if self.inputs and len(self.inputs) != len(self.frames) - 1:
            raise ValueError("a recording needs exactly one input per step between frames")

    @classmethod
    def capture(cls, emulator: Emulator, inputs: Iterable[Button] = ()) -> Self:
        """Record the emulator's current frame, then one more for each input played."""
        everything = [(WRAM_START, WRAM_SIZE)]
        first_frame = emulator.frame
        frames = emulator.read_many(everything)
        played = []
        for buttons in inputs:
            frames += emulator.step_and_read(buttons, everything)
            played.append(buttons)
        return cls(tuple(frames), tuple(played), first_frame)

    def save(self, path: Path) -> None:
        # Consecutive frames are nearly identical, so store each as its difference
        # from the one before; the result compresses to a small fraction of the size.
        header = {"first_frame": self.first_frame, "inputs": [b.value for b in self.inputs]}
        body = [json.dumps(header).encode() + b"\n", self.frames[0]]
        body += [_xor(a, b) for a, b in zip(self.frames, self.frames[1:], strict=False)]
        path.write_bytes(_RECORDING_MAGIC + zlib.compress(b"".join(body), level=6))

    @classmethod
    def load(cls, path: Path) -> Self:
        data = path.read_bytes()
        if not data.startswith(_RECORDING_MAGIC):
            raise EmulatorError(f"{path} is not a recording")
        raw_header, _, body = zlib.decompress(data[len(_RECORDING_MAGIC) :]).partition(b"\n")
        header = json.loads(raw_header)
        if len(body) % WRAM_SIZE:
            raise EmulatorError(f"{path} is damaged")
        frames = [body[:WRAM_SIZE]]
        for at in range(WRAM_SIZE, len(body), WRAM_SIZE):
            frames.append(_xor(frames[-1], body[at : at + WRAM_SIZE]))
        inputs = tuple(Button(value) for value in header["inputs"])
        return cls(tuple(frames), inputs, header["first_frame"])


class FakeEmulator:
    """Replays a `Recording`. Stepping moves through its frames whatever buttons are held.

    The buttons passed to each step are kept in `inputs_seen`, so a test can check
    what the code under test tried to press.
    """

    def __init__(self, recording: Recording) -> None:
        self.recording = recording
        self._index = 0
        self.inputs_seen: list[Button] = []

    @property
    def frame(self) -> int:
        return self.recording.first_frame + self._index

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        if frames < 0:
            raise ValueError("cannot step backwards")
        if self._index + frames >= len(self.recording.frames):
            raise EmulatorError(
                f"stepped past the end of the recording ({len(self.recording.frames)} frames)"
            )
        self._index += frames
        self.inputs_seen += [buttons] * frames

    def read(self, address: int, length: int) -> bytes:
        offset = wram_offset(address, length)
        return self.recording.frames[self._index][offset : offset + length]

    def read_many(self, ranges: Sequence[MemoryRange]) -> list[bytes]:
        return [self.read(address, length) for address, length in ranges]

    def step_and_read(
        self, buttons: Button, ranges: Sequence[MemoryRange], frames: int = 1
    ) -> list[bytes]:
        self.step(buttons, frames)
        return self.read_many(ranges)

    def save_state(self, path: Path) -> None:
        path.write_text(json.dumps({"fake_emulator_index": self._index}))

    def load_state(self, path: Path) -> None:
        try:
            index = json.loads(path.read_text())["fake_emulator_index"]
        except (OSError, ValueError, KeyError, TypeError):
            raise EmulatorError(f"could not load state {path}") from None
        if not 0 <= index < len(self.recording.frames):
            raise EmulatorError(f"state {path} belongs to a different recording")
        self._index = index

    def screenshot(self) -> bytes:
        raise EmulatorError("a recording has no picture")

    def reset(self) -> None:
        """Go back to the start of the recording."""
        self._index = 0
