"""BizHawkEmulator tests against the real game. Run with `pytest --emulator`."""

import hashlib
from pathlib import Path

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.benchmark import REAL_TIME_FPS, run_benchmark
from alttp_bot.emulator import (
    WRAM_SIZE,
    WRAM_START,
    BizHawkEmulator,
    Button,
    Emulator,
    FakeEmulator,
    Recording,
)

pytestmark = [pytest.mark.needs_emulator, pytest.mark.reference]

LINK_Y = mm.LINK_Y.address
LINK_X = mm.LINK_X.address
WATCHED = [(WRAM_START, 0x400), mm.SAVE_DATA]


def link_x(emulator: Emulator) -> int:
    return int.from_bytes(emulator.read(LINK_X, 2), "little")


def wander(frame: int) -> Button:
    """A fixed input pattern that walks Link around and swings at things."""
    directions = (Button.RIGHT, Button.DOWN, Button.LEFT, Button.UP)
    buttons = directions[(frame // 40) % 4]
    if frame % 25 == 0:
        buttons |= Button.B
    return buttons


def play(emulator: BizHawkEmulator, frames: int) -> list[str]:
    """Step one frame at a time and fingerprint what the bot would see on each."""
    seen = []
    for i in range(frames):
        data = emulator.step_and_read(wander(i), WATCHED)
        seen.append(hashlib.sha256(b"".join(data)).hexdigest())
    return seen


def test_600_frames_without_desync(emulator: BizHawkEmulator, house_state: Path) -> None:
    start = emulator.frame
    first = play(emulator, 600)
    assert emulator.frame == start + 600
    assert emulator.bridge.framecount() == start + 600
    end_of_first = emulator.read(WRAM_START, WRAM_SIZE)

    emulator.load_state(house_state)
    assert emulator.frame == start
    second = play(emulator, 600)

    assert second == first
    assert emulator.read(WRAM_START, WRAM_SIZE) == end_of_first
    assert len(set(first)) > 100, "the game should actually have been changing"


def test_buttons_reach_the_game(emulator: BizHawkEmulator) -> None:
    x = link_x(emulator)
    emulator.step(Button.RIGHT, frames=30)
    assert link_x(emulator) > x
    x = link_x(emulator)
    emulator.step(Button.LEFT, frames=30)
    assert link_x(emulator) < x
    x = link_x(emulator)
    emulator.step(frames=30)
    assert link_x(emulator) == x


def test_read_many_matches_single_reads(emulator: BizHawkEmulator) -> None:
    y, x = emulator.read_many([(LINK_Y, 2), (LINK_X, 2)])
    assert y == emulator.read(LINK_Y, 2)
    assert x == emulator.read(LINK_X, 2)
    with pytest.raises(ValueError, match="outside work RAM"):
        emulator.read(0x008000, 1)


def test_state_files_round_trip(emulator: BizHawkEmulator, tmp_path: Path) -> None:
    emulator.step(Button.DOWN, frames=20)
    frame, before = emulator.frame, emulator.read(WRAM_START, WRAM_SIZE)
    emulator.save_state(tmp_path / "here.State")
    emulator.step(Button.RIGHT, frames=50)
    emulator.load_state(tmp_path / "here.State")
    assert emulator.frame == frame
    assert emulator.read(WRAM_START, WRAM_SIZE) == before


def test_screenshot_is_a_png_of_the_game_screen(emulator: BizHawkEmulator) -> None:
    png = emulator.screenshot()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = int.from_bytes(png[16:20]), int.from_bytes(png[20:24])
    assert (width, height) == (256, 224)


def test_reset(emulator: BizHawkEmulator) -> None:
    emulator.reset()
    assert emulator.frame == 0


def test_fake_replays_what_the_real_emulator_did(
    emulator: BizHawkEmulator, house_state: Path, tmp_path: Path
) -> None:
    inputs = [wander(i) for i in range(90)]
    start = emulator.frame
    recording = Recording.capture(emulator, inputs)
    recording.save(tmp_path / "wander.rec")

    fake = FakeEmulator(Recording.load(tmp_path / "wander.rec"))
    emulator.load_state(house_state)
    assert fake.frame == emulator.frame == start
    for buttons in inputs:
        assert fake.step_and_read(buttons, WATCHED) == emulator.step_and_read(buttons, WATCHED)
    assert fake.frame == emulator.frame == start + 90


def test_stepping_is_faster_than_real_time(emulator: BizHawkEmulator) -> None:
    frame = emulator.frame
    results = run_benchmark(emulator, frames=300)
    assert emulator.frame == frame, "the benchmark should put the emulator back"
    typical = next(m for m in results if "typical" in m.label)
    assert typical.fps > 1.5 * REAL_TIME_FPS
