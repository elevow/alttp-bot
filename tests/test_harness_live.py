"""The scenario runner against the real game. Run with `pytest --emulator`."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from alttp_bot.emulator import BizHawkEmulator, FakeEmulator, Recording
from alttp_bot.harness import run_scenario
from alttp_bot.memory_map import LAMP, MODE_DUNGEON, MODE_OVERWORLD
from alttp_bot.newgame import LINKS_HOUSE, game_mode
from alttp_bot.overlay import Overlay
from alttp_bot.replay import Replay, play_replay
from alttp_bot.scenarios import SCENARIOS
from alttp_bot.states import StateLibrary

pytestmark = pytest.mark.needs_emulator


@pytest.mark.reference
def test_named_state_fixture(
    emulator_at: Callable[[str], BizHawkEmulator], house_state: Path, library: StateLibrary
) -> None:
    emulator = emulator_at(LINKS_HOUSE)
    assert emulator.frame == library.get(LINKS_HOUSE).frame
    assert game_mode(emulator) == (MODE_DUNGEON, 0)


def test_leave_house_succeeds_from_varied_starts(
    emulator: BizHawkEmulator, library: StateLibrary
) -> None:
    report = run_scenario(emulator, library, SCENARIOS["leave_house"], repeat=4)
    assert report.success_rate == 1.0
    assert game_mode(emulator) == (MODE_OVERWORLD, 0)
    endings = {result.replay.final_wram_sha256 for result in report.results}
    assert len(endings) == 4, "each repeat should have played out differently"


@pytest.mark.reference
def test_failures_are_saved_and_replay_exactly(
    emulator: BizHawkEmulator, library: StateLibrary, tmp_path: Path
) -> None:
    too_short = replace(SCENARIOS["leave_house"], frame_budget=100)
    report = run_scenario(emulator, library, too_short, repeat=2)
    assert report.successes == 0
    failures = report.save_replays(tmp_path)
    assert len(failures) == 2

    replay = Replay.load(failures[1])
    assert replay.frames == 107
    assert play_replay(emulator, library, replay)
    assert game_mode(emulator)[0] != MODE_OVERWORLD


@pytest.mark.reference
def test_a_scenario_run_feeds_the_fake_emulator(
    emulator: BizHawkEmulator, library: StateLibrary
) -> None:
    scenario = SCENARIOS["leave_house"]
    replay = run_scenario(emulator, library, scenario).results[0].replay
    library.load(emulator, replay.state)
    fake = FakeEmulator(Recording.capture(emulator, replay.per_frame()))

    assert not scenario.success(fake)
    fake.step(frames=replay.frames)
    assert scenario.success(fake)


@pytest.mark.reference
def test_log_records_where_link_went(emulator: BizHawkEmulator, library: StateLibrary) -> None:
    result = run_scenario(emulator, library, SCENARIOS["leave_house"]).results[0]
    events = [event for entry in result.log for event in entry.get("events", [])]
    assert {"kind": "place", "from": "room 0104", "to": "overworld 2C"} in events
    assert events[-1] == {"kind": "result", "success": True}
    assert result.log[1]["goals"] == ["leave Link's house"]
    assert result.log[-1]["state"]["place"] == "overworld 2C"


@pytest.mark.reference
def test_log_records_what_came_out_of_the_chest(
    emulator: BizHawkEmulator, library: StateLibrary
) -> None:
    report = run_scenario(emulator, library, SCENARIOS["open_house_chest"], repeat=2)
    assert report.success_rate == 1.0
    for result in report.results:
        found = [e for entry in result.log for e in entry.get("events", []) if e["kind"] == "item"]
        assert found == [{"kind": "item", "item": "lamp", "from": 0, "to": 1}]

    # A log line leads back to its moment in the game: just before the chest opens.
    result = report.results[1]
    opening = next(entry for entry in result.log if entry["decision"] == "open it")
    library.load(emulator, result.replay.state)
    for buttons in list(result.replay.per_frame())[: opening["i"] - 1]:
        emulator.step(buttons)
    assert emulator.frame == opening["frame"] - 1
    assert LAMP.read(emulator) == 0


@pytest.mark.reference
def test_overlay_is_drawn_on_the_game_and_can_be_captured(
    emulator: BizHawkEmulator, library: StateLibrary
) -> None:
    plain = emulator.screenshot(overlay=True)
    overlay = Overlay(emulator.bridge)
    run_scenario(emulator, library, SCENARIOS["open_house_chest"], overlay=overlay)
    emulator.step()  # drawings appear with the next frame
    drawn = emulator.screenshot(overlay=True)
    assert drawn != plain
    without = emulator.screenshot()

    overlay.clear()
    emulator.step()
    assert emulator.screenshot(overlay=True) != drawn
    assert emulator.screenshot() == without, "the plain picture never includes the overlay"
