"""The debugging aids: game snapshots and events, the run log, the overlay, and GIFs."""

import io
import json
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from alttp_bot.bridge import Command
from alttp_bot.capture import save_gif
from alttp_bot.emulator import Button
from alttp_bot.memory_map import INVENTORY, ITEM_NAMES
from alttp_bot.overlay import LAYERS, Overlay, parse_layers
from alttp_bot.runlog import (
    HEARTBEAT,
    LogError,
    RunLog,
    Trace,
    button_names,
    entry_at,
    format_log,
    log_path_for,
    read_log,
    write_log,
)
from alttp_bot.watch import SNAPSHOT_RANGES, Snapshot, events_between
from toy import ToyEmulator

HOUSE = Snapshot(
    mode=0x07,
    submode=0,
    indoors=True,
    x=2431,
    y=8540,
    area=0x2C,
    room=0x0104,
    camera_x=2304,
    camera_y=8464,
    max_health=24,
    health=24,
    items=bytes(len(ITEM_NAMES)),
)


class Drawn:
    """Stands in for the bridge and keeps what was sent to it."""

    def __init__(self) -> None:
        self.requests: list[list[Command]] = []

    def request(self, commands: Iterable[Command], timeout: float | None = None) -> list[str]:
        self.requests.append(list(commands))
        return []


# Snapshots and events


def test_snapshot_ranges_cover_every_item_slot() -> None:
    assert SNAPSHOT_RANGES[-1] == INVENTORY.range == (INVENTORY.address, len(ITEM_NAMES))


def test_snapshot_is_parsed_from_memory() -> None:
    items = bytearray(len(ITEM_NAMES))
    items[0x0A] = 1
    data = [
        bytes([0x07]),
        bytes([0x00]),
        bytes([1]),
        (8540).to_bytes(2, "little"),
        (2431).to_bytes(2, "little"),
        (0x2C).to_bytes(2, "little"),
        (0x0104).to_bytes(2, "little"),
        (2304).to_bytes(2, "little"),
        (8464).to_bytes(2, "little"),
        bytes([24]),
        bytes([24]),
        bytes(items),
    ]
    snapshot = Snapshot.parse(data)
    assert snapshot == replace(HOUSE, items=bytes(items))
    assert snapshot.place == "room 0104"
    assert snapshot.summary() == {
        "mode": "07/00",
        "place": "room 0104",
        "x": 2431,
        "y": 8540,
        "health": 24,
    }
    assert replace(snapshot, indoors=False).place == "overworld 2C"
    assert Snapshot.read(ToyEmulator()).place == "overworld 00"


def test_events_between_snapshots() -> None:
    assert events_between(HOUSE, HOUSE) == []
    assert events_between(HOUSE, replace(HOUSE, x=2440)) == []

    outside = replace(HOUSE, mode=0x09, indoors=False)
    assert events_between(HOUSE, outside) == [
        {"kind": "mode", "from": "07", "to": "09"},
        {"kind": "place", "from": "room 0104", "to": "overworld 2C"},
    ]
    assert events_between(HOUSE, replace(HOUSE, health=16)) == [{"kind": "damage", "amount": 8}]
    assert events_between(replace(HOUSE, health=16), HOUSE) == [{"kind": "heal", "amount": 8}]

    items = bytearray(len(ITEM_NAMES))
    items[0x0A] = 1
    assert events_between(HOUSE, replace(HOUSE, items=bytes(items))) == [
        {"kind": "item", "item": "lamp", "from": 0, "to": 1}
    ]


# The run log


def test_log_keeps_changes_and_a_heartbeat() -> None:
    log, trace = RunLog(), Trace()
    trace.set_goals("escape", "leave the house")
    trace.decide("walk down")
    for i in range(1, 2 * HEARTBEAT + 1):
        if i == 40:
            trace.decide("walk right")
        buttons = Button.DOWN if i < 40 else Button.RIGHT
        log.record(i, 1000 + i, buttons, trace, replace(HOUSE, y=8540 + i))
    assert [entry["i"] for entry in log.entries] == [1, HEARTBEAT, 40, 2 * HEARTBEAT]

    first = log.entries[0]
    assert first == {
        "i": 1,
        "frame": 1001,
        "buttons": "Down",
        "goals": ["escape", "leave the house"],
        "decision": "walk down",
        "state": {"mode": "07/00", "place": "room 0104", "x": 2431, "y": 8541, "health": 24},
    }
    assert log.entries[2]["decision"] == "walk right"
    json.dumps(log.entries)  # every entry can be written as JSON


def test_log_records_game_and_behaviour_events() -> None:
    log, trace = RunLog(), Trace()
    log.record(0, 100, Button.NONE, trace, HOUSE, force=True)
    log.record(1, 101, Button.NONE, trace, HOUSE)
    trace.event("stuck", tries=3)
    log.record(2, 102, Button.NONE, trace, replace(HOUSE, health=20))
    # Frame 1 changed nothing, so it has no entry.
    assert [entry["i"] for entry in log.entries] == [0, 2]
    assert log.entries[1]["events"] == [
        {"kind": "damage", "amount": 4},
        {"kind": "stuck", "tries": 3},
    ]
    assert "events" not in log.entries[0]

    # A second record on the same frame adds to the entry instead of repeating it.
    log.record(2, 102, Button.NONE, trace, replace(HOUSE, health=20), [{"kind": "result"}], True)
    assert len(log.entries) == 2
    assert log.entries[1]["events"][-1] == {"kind": "result"}


def test_button_names() -> None:
    assert button_names(Button.NONE) == "-"
    assert button_names(Button.RIGHT | Button.B) == "B+Right"


def test_log_files(tmp_path: Path) -> None:
    replay = tmp_path / "runs" / "walk-003-fail.replay.json"
    path = log_path_for(replay)
    assert path == tmp_path / "runs" / "walk-003-fail.log.jsonl"

    entries = [{"i": 0, "decision": "a"}, {"i": 5, "decision": "b"}, {"i": 9, "decision": "c"}]
    write_log(path, entries)
    assert read_log(path) == entries
    assert len(path.read_text().splitlines()) == 3

    assert entry_at(entries, 0) == entries[0]
    assert entry_at(entries, 7) == entries[1]
    assert entry_at(entries, 500) == entries[2]
    assert entry_at([], 3) is None

    with pytest.raises(LogError, match="could not read"):
        read_log(tmp_path / "absent.log.jsonl")
    (tmp_path / "junk.jsonl").write_text("[1, 2]\n")
    with pytest.raises(LogError, match="not a run log"):
        read_log(tmp_path / "junk.jsonl")


def test_log_timeline_shows_changes_and_events() -> None:
    log, trace = RunLog(), Trace()
    trace.set_goals("leave the house")
    trace.decide("walk down")
    log.record(0, 100, Button.NONE, trace, HOUSE, force=True)
    for i in range(1, 2 * HEARTBEAT + 1):
        after = replace(HOUSE, health=16) if i >= 45 else HOUSE
        log.record(i, 100 + i, Button.DOWN, trace, after)

    rows = format_log(log.entries).splitlines()
    assert len(rows) == 3  # the start, the damage, and the last line
    assert rows[0].split()[0] == "1"
    assert "leave the house | walk down" in rows[0]
    assert "** damage(amount=8)" in rows[1]
    assert "i=45" in rows[1]
    assert len(format_log(log.entries, everything=True).splitlines()) == len(log.entries)


# The overlay


def test_overlay_draws_in_screen_coordinates() -> None:
    drawn = Drawn()
    overlay = Overlay(drawn)
    overlay.set_camera(2304, 8464)
    overlay.hud(["escape", "leave the house"], "walk down", "Down")
    overlay.box(2431, 8548, 16, 16)
    overlay.path([(2431, 8548), (2431, 8640), (2500, 8640)])
    overlay.target(2500, 8640)
    overlay.collision([(2304, 8464)])
    overlay.flush()

    (commands,) = drawn.requests
    assert commands[0] == ("draw_clear",)
    texts = [c for c in commands if c[0] == "draw_text"]
    assert [(c[1], c[2], c[5]) for c in texts] == [
        (1, 1, "escape"),
        (5, 9, "leave the house"),
        (1, 17, "walk down"),
        (1, 25, "Down"),
    ]
    assert ("draw_box", 127, 84, 142, 99, "FFFF4040", "") in commands
    lines = [c[1:5] for c in commands if c[0] == "draw_line"]
    assert lines[:2] == [(127, 84, 127, 176), (127, 176, 196, 176)]
    assert len(lines) == 4  # two path segments and the two strokes of the target cross
    assert ("draw_box", 0, 0, 7, 7, "50FF4040", "50FF4040") in commands


def test_overlay_replaces_the_previous_frame() -> None:
    drawn = Drawn()
    overlay = Overlay(drawn)
    overlay.text(1, 1, "one")
    overlay.flush()
    overlay.flush()  # nothing new: this clears what was there
    overlay.flush()  # nothing to clear either, so nothing is sent
    assert [len(commands) for commands in drawn.requests] == [2, 1]


def test_overlay_layers_can_be_switched_off() -> None:
    drawn = Drawn()
    overlay = Overlay(drawn, layers=["goals"])
    overlay.hud(["escape"])
    overlay.box(10, 10, 16, 16)
    overlay.path([(0, 0), (50, 50)])
    overlay.target(20, 20)
    overlay.collision([(0, 0)])
    overlay.flush()
    assert [command[0] for command in drawn.requests[0]] == ["draw_clear", "draw_text"]


def test_overlay_skips_what_is_off_screen() -> None:
    drawn = Drawn()
    overlay = Overlay(drawn)
    overlay.box(5000, 5000, 16, 16)
    overlay.path([(-500, -500), (-400, -400)])
    overlay.flush()
    assert drawn.requests == []


def test_overlay_without_a_bridge_does_nothing() -> None:
    overlay = Overlay()
    assert not overlay.active
    overlay.hud(["escape"], "walk down")
    overlay.box(10, 10, 16, 16)
    overlay.flush()
    overlay.clear()
    assert Trace().overlay.active is False


def test_parse_layers() -> None:
    assert parse_layers("all") == frozenset(LAYERS)
    assert parse_layers("goals, path") == {"goals", "path"}
    with pytest.raises(ValueError, match="unknown overlay layer"):
        parse_layers("goals,sparkles")


# GIFs


def png(colour: tuple[int, int, int]) -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (256, 224), colour).save(data, format="PNG")
    return data.getvalue()


def test_gif_plays_at_real_time_speed(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "run.gif"
    save_gif([png((255, 0, 0)), png((0, 255, 0)), png((0, 0, 255))], path, frame_step=4)
    with Image.open(path) as gif:
        assert gif.size == (256, 224)
        assert getattr(gif, "n_frames", 1) == 3
        assert gif.info["duration"] == 70  # four frames at 60 per second, to the nearest 10 ms
    with pytest.raises(ValueError, match="at least one"):
        save_gif([], path)
