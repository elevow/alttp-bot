"""Measure how fast the bot can step the emulator."""

import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from alttp_bot.emulator import BizHawkEmulator, Button, MemoryRange
from alttp_bot.memory_map import COLLISION_MAPS, LOW_MEMORY, SAVE_DATA

REAL_TIME_FPS = 60.0

# What the bot needs on a typical frame: Link, sprites, and other live game state in
# low memory, plus the save data block (inventory, health, progress).
TYPICAL_READ: tuple[MemoryRange, ...] = (LOW_MEMORY, SAVE_DATA)
# The same, plus both layers of a dungeon room's collision map.
HEAVY_READ: tuple[MemoryRange, ...] = (*TYPICAL_READ, COLLISION_MAPS)


@dataclass(frozen=True)
class Measurement:
    label: str
    bytes_read: int
    fps: float

    @property
    def times_real_time(self) -> float:
        return self.fps / REAL_TIME_FPS


def _stepping(
    emulator: BizHawkEmulator, label: str, ranges: tuple[MemoryRange, ...], frames: int
) -> Measurement:
    start = time.perf_counter()
    for i in range(frames):
        buttons = Button.RIGHT if i % 60 < 30 else Button.LEFT
        emulator.step_and_read(buttons, ranges)
    elapsed = time.perf_counter() - start
    return Measurement(label, sum(length for _, length in ranges), frames / elapsed)


def run_benchmark(emulator: BizHawkEmulator, frames: int = 600) -> list[Measurement]:
    """Time several ways of stepping, then put the emulator back as it was found."""
    with tempfile.TemporaryDirectory(prefix="alttp-bot-") as folder:
        state = Path(folder) / "before.State"
        emulator.save_state(state)
        emulator.set_speed(6400)
        try:
            start = time.perf_counter()
            emulator.step(frames=frames)
            bulk = Measurement("many frames per request", 0, frames / (time.perf_counter() - start))
            return [
                bulk,
                _stepping(emulator, "one frame per request", (), frames),
                _stepping(emulator, "one frame + typical read", TYPICAL_READ, frames),
                _stepping(emulator, "one frame + heavy read", HEAVY_READ, frames),
            ]
        finally:
            emulator.set_speed(100)
            emulator.load_state(state)


def format_results(results: list[Measurement]) -> str:
    lines = [f"{'':28}{'bytes read':>12}{'frames/s':>10}{'x real time':>13}"]
    for m in results:
        lines.append(f"{m.label:28}{m.bytes_read:>12,}{m.fps:>10.0f}{m.times_real_time:>13.1f}")
    return "\n".join(lines)
