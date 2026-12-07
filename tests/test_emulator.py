import re
from pathlib import Path

import pytest

from alttp_bot.emulator import (
    WRAM_SIZE,
    WRAM_START,
    Button,
    Emulator,
    EmulatorError,
    FakeEmulator,
    Recording,
    _bridge_names,
    wram_offset,
)


def ram(marker: int) -> bytes:
    """A work RAM image that is all zero except for a marker byte at $7E0010."""
    data = bytearray(WRAM_SIZE)
    data[0x10] = marker
    data[-1] = marker
    return bytes(data)


@pytest.fixture
def recording() -> Recording:
    return Recording(
        frames=(ram(1), ram(2), ram(3), ram(4)),
        inputs=(Button.RIGHT, Button.RIGHT | Button.B, Button.NONE),
        first_frame=500,
    )


def test_buttons_combine_and_map_to_bridge_names() -> None:
    assert _bridge_names(Button.NONE) == []
    assert _bridge_names(Button.RIGHT | Button.B | Button.SELECT) == ["B", "Select", "Right"]
    assert {name for b in Button for name in _bridge_names(b)} == {
        *("Up", "Down", "Left", "Right", "Select", "Start"),
        *("A", "B", "X", "Y", "L", "R"),
    }


def test_wram_offset() -> None:
    assert wram_offset(0x7E0000, 1) == 0
    assert wram_offset(0x7EF36D, 1) == 0xF36D
    assert wram_offset(0x7F2000, 0x2000) == 0x12000
    assert wram_offset(0x7FFFFF, 1) == 0x1FFFF


@pytest.mark.parametrize(
    ("address", "length"),
    [(0x10, 1), (0x7DFFFF, 2), (0x7FFFFF, 2), (0x800000, 1), (0x7E0000, 0)],
)
def test_wram_offset_rejects_ranges_outside_work_ram(address: int, length: int) -> None:
    with pytest.raises(ValueError, match=r"work RAM|length"):
        wram_offset(address, length)


def test_fake_reads_the_current_frame(recording: Recording) -> None:
    fake = FakeEmulator(recording)
    assert fake.frame == 500
    assert fake.read(0x7E0010, 1) == b"\x01"
    assert fake.read_many([(0x7E0010, 2), (0x7FFFFF, 1)]) == [b"\x01\x00", b"\x01"]


def test_fake_steps_through_the_recording(recording: Recording) -> None:
    fake = FakeEmulator(recording)
    fake.step(Button.LEFT)
    assert (fake.frame, fake.read(0x7E0010, 1)) == (501, b"\x02")
    assert fake.step_and_read(Button.A, [(0x7E0010, 1)], frames=2) == [b"\x04"]
    assert fake.inputs_seen == [Button.LEFT, Button.A, Button.A]


def test_fake_refuses_to_run_off_the_end(recording: Recording) -> None:
    fake = FakeEmulator(recording)
    fake.step(frames=3)
    with pytest.raises(EmulatorError, match="past the end"):
        fake.step()
    assert fake.frame == 503


def test_fake_savestates_and_reset(recording: Recording, tmp_path: Path) -> None:
    fake = FakeEmulator(recording)
    fake.step(frames=2)
    fake.save_state(tmp_path / "s")
    fake.step()
    fake.load_state(tmp_path / "s")
    assert fake.read(0x7E0010, 1) == b"\x03"
    fake.reset()
    assert fake.read(0x7E0010, 1) == b"\x01"
    with pytest.raises(EmulatorError, match="could not load"):
        fake.load_state(tmp_path / "missing")


def test_fake_has_no_picture(recording: Recording) -> None:
    with pytest.raises(EmulatorError):
        FakeEmulator(recording).screenshot()


def test_recording_round_trips_through_a_file(recording: Recording, tmp_path: Path) -> None:
    path = tmp_path / "walk.rec"
    recording.save(path)
    assert Recording.load(path) == recording
    # Four frames of work RAM are half a megabyte; the file should be tiny.
    assert path.stat().st_size < 2000


def test_recording_can_be_captured_from_any_emulator(recording: Recording) -> None:
    source: Emulator = FakeEmulator(recording)
    copy = Recording.capture(source, [Button.UP, Button.DOWN])
    assert copy.frames == recording.frames[:3]
    assert copy.inputs == (Button.UP, Button.DOWN)
    assert copy.first_frame == 500


def test_recording_rejects_bad_shapes() -> None:
    with pytest.raises(ValueError, match="at least one frame"):
        Recording(frames=())
    with pytest.raises(ValueError, match="all of work RAM"):
        Recording(frames=(b"short",))
    with pytest.raises(ValueError, match="one input per step"):
        Recording(frames=(ram(1), ram(2)), inputs=(Button.A, Button.B))


def test_loading_a_file_that_is_not_a_recording(tmp_path: Path) -> None:
    path = tmp_path / "x.rec"
    path.write_bytes(b"not a recording")
    with pytest.raises(EmulatorError, match="not a recording"):
        Recording.load(path)


def test_wram_start_matches_the_bus_address() -> None:
    assert WRAM_START == 0x7E0000


def test_playing_code_never_changes_memory() -> None:
    """`poke` and the bridge's `write` are for setting up tests; nothing under src may call them."""
    source = Path(__file__).parent.parent / "src" / "alttp_bot"
    callers = [
        path.name
        for path in sorted(source.glob("*.py"))
        if path.name not in ("emulator.py", "bridge.py")
        and re.search(r"\.poke\(|bridge\.write\(", path.read_text(encoding="utf-8"))
    ]
    assert callers == []
    assert not hasattr(FakeEmulator, "poke")
