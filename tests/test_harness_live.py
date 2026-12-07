"""The scenario runner against the real game. Run with `pytest --emulator`."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from alttp_bot.emulator import BizHawkEmulator, FakeEmulator, Recording
from alttp_bot.harness import run_scenario
from alttp_bot.newgame import LINKS_HOUSE, MODE_DUNGEON, MODE_OVERWORLD, game_mode
from alttp_bot.replay import Replay, play_replay
from alttp_bot.scenarios import SCENARIOS
from alttp_bot.states import StateLibrary

pytestmark = pytest.mark.needs_emulator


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
