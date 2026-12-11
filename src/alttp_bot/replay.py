"""Replays: a run stored as its starting savestate plus the buttons held on every frame.

The emulator is deterministic, so that is enough to reproduce a run exactly.
"""

import hashlib
import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Self

from alttp_bot.emulator import (
    WRAM_SIZE,
    WRAM_START,
    BizHawkEmulator,
    Button,
    Emulator,
    EmulatorError,
    MemoryRange,
)
from alttp_bot.states import StateLibrary, file_sha256

_FORMAT = "alttp-bot replay 1"

POWER_ON = "power-on"
"""The `state` of a replay that starts with the console reset, not from a savestate.
Such a replay carries the save data it started with."""

type InputRun = tuple[Button, int]
"""Buttons, and how many frames in a row they were held."""


class ReplayError(Exception):
    """A replay file is unreadable, or does not belong to the savestate on hand."""


def wram_sha256(emulator: Emulator) -> str:
    """A fingerprint of all of work RAM, for checking two runs ended up the same."""
    return hashlib.sha256(emulator.read(WRAM_START, WRAM_SIZE)).hexdigest()


@dataclass(frozen=True)
class Replay:
    state: str
    """Name of the savestate the run started from."""
    state_sha256: str
    inputs: tuple[InputRun, ...]
    final_wram_sha256: str = ""
    scenario: str = ""
    success: bool | None = None
    note: str = ""
    save_data: bytes = b""
    """The cartridge's save data at the start, for a replay from power-on."""
    rom: str = ""
    """For a replay from power-on, the ROM it was made on: its name and hash."""

    @property
    def frames(self) -> int:
        return sum(count for _, count in self.inputs)

    def per_frame(self) -> Iterator[Button]:
        for buttons, count in self.inputs:
            for _ in range(count):
                yield buttons

    def save(self, path: Path) -> None:
        data: dict[str, object] = {
            "format": _FORMAT,
            "scenario": self.scenario,
            "state": self.state,
            "state_sha256": self.state_sha256,
            "success": self.success,
            "note": self.note,
            "frames": self.frames,
            "final_wram_sha256": self.final_wram_sha256,
            "inputs": [[buttons.value, count] for buttons, count in self.inputs],
        }
        if self.save_data:
            data["save"] = self.save_data.hex()
        if self.rom:
            data["rom"] = self.rom
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> Self:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["format"] != _FORMAT:
                raise ValueError
            return cls(
                state=data["state"],
                state_sha256=data["state_sha256"],
                inputs=tuple((Button(value), int(count)) for value, count in data["inputs"]),
                final_wram_sha256=data["final_wram_sha256"],
                scenario=data["scenario"],
                success=data["success"],
                note=data["note"],
                save_data=bytes.fromhex(data.get("save", "")),
                rom=data.get("rom", ""),
            )
        except OSError as exc:
            raise ReplayError(f"could not read {path}: {exc.strerror}") from None
        except (ValueError, KeyError, TypeError):
            raise ReplayError(f"{path} is not a replay file") from None


class InputRecorder:
    """An `Emulator` that passes everything through and remembers the buttons of every frame."""

    def __init__(self, emulator: Emulator) -> None:
        self.emulator = emulator
        self.inputs: list[InputRun] = []
        self.frames = 0

    def _record(self, buttons: Button, frames: int) -> None:
        if frames <= 0:
            return
        self.frames += frames
        if self.inputs and self.inputs[-1][0] == buttons:
            self.inputs[-1] = (buttons, self.inputs[-1][1] + frames)
        else:
            self.inputs.append((buttons, frames))

    @property
    def frame(self) -> int:
        return self.emulator.frame

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        self.emulator.step(buttons, frames)
        self._record(buttons, frames)

    def read(self, address: int, length: int) -> bytes:
        return self.emulator.read(address, length)

    def read_many(self, ranges: Sequence[MemoryRange]) -> list[bytes]:
        return self.emulator.read_many(ranges)

    def step_and_read(
        self, buttons: Button, ranges: Sequence[MemoryRange], frames: int = 1
    ) -> list[bytes]:
        data = self.emulator.step_and_read(buttons, ranges, frames)
        self._record(buttons, frames)
        return data

    def save_state(self, path: Path) -> None:
        self.emulator.save_state(path)

    def load_state(self, path: Path) -> None:
        raise EmulatorError("cannot load a state while a run is being recorded")

    def screenshot(self) -> bytes:
        return self.emulator.screenshot()

    def reset(self) -> None:
        raise EmulatorError("cannot reset while a run is being recorded")

    def finish(self, replay: Replay) -> Replay:
        """Fill in what was recorded: the inputs and where the run ended up."""
        return replace(
            replay, inputs=tuple(self.inputs), final_wram_sha256=wram_sha256(self.emulator)
        )


def rom_text(name: str, sha1: str) -> str:
    """A ROM as a replay names it."""
    return f"{name} (SHA-1 {sha1})"


def start_replay(emulator: Emulator, library: StateLibrary, replay: Replay) -> None:
    """Load the savestate a replay starts from, refusing one that has since changed.

    A replay from power-on puts the save data back as it was and resets the console.
    """
    if replay.state == POWER_ON:
        if not isinstance(emulator, BizHawkEmulator):
            raise ReplayError("a replay from power-on needs the real game")
        if replay.rom and rom_text(*emulator.rom()) != replay.rom:
            raise ReplayError(
                f"this replay was made on {replay.rom}, and BizHawk is running "
                f"{rom_text(*emulator.rom())}: pass that ROM with --rom"
            )
        emulator.write_save(replay.save_data)
        emulator.reset()
        return
    path = library.path(replay.state)
    if file_sha256(path) != replay.state_sha256:
        raise ReplayError(
            f"savestate '{replay.state}' has changed since this replay was made, "
            "so the replay would not reproduce"
        )
    emulator.load_state(path)


def play_replay(emulator: Emulator, library: StateLibrary, replay: Replay) -> bool:
    """Play a replay on the emulator. True if it ended exactly where the original run did."""
    start_replay(emulator, library, replay)
    for buttons, count in replay.inputs:
        emulator.step(buttons, count)
    return wram_sha256(emulator) == replay.final_wram_sha256
