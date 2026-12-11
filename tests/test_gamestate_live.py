"""The game-state model against the real game. Run with `pytest --emulator`."""

import itertools
from pathlib import Path

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.emulator import BizHawkEmulator, Button, FakeEmulator, Recording
from alttp_bot.gamestate import STATE_RANGES, Facing, GameState, Plane
from alttp_bot.states import StateLibrary
from dumps import HOUSE

pytestmark = [pytest.mark.needs_emulator, pytest.mark.reference]

# Down the room, across to below the chest, up to it, open it, then wait for the text box.
CHEST_WALK = (
    [Button.DOWN] * 70
    + [Button.RIGHT] * 50
    + [Button.UP] * 20
    + [Button.A] * 2
    + [Button.NONE] * 60
)


def test_the_house_dump_matches_the_real_game(emulator: BizHawkEmulator) -> None:
    assert GameState.read(emulator) == HOUSE


def test_reads_every_savestate_in_the_library(
    emulator: BizHawkEmulator, library: StateLibrary
) -> None:
    assert library.entries()
    for entry in library.entries():
        library.load(emulator, entry.name)
        game = GameState.read(emulator)
        link = game.link
        assert 0 < link.health <= link.max_health, entry.name
        assert game.frame_counter == mm.FRAME_COUNTER.read(emulator), entry.name
        if not game.in_play:
            continue
        assert game.on_screen(link.position), entry.name
        if game.is_indoors:
            assert link.position.plane is Plane.UNDERWORLD
            assert link.position.room == game.location.room, entry.name
        else:
            assert link.position.plane is not Plane.UNDERWORLD


def test_follows_link_through_the_chest_and_out_of_the_door(
    emulator: BizHawkEmulator, house_state: Path
) -> None:
    states = [GameState.from_blocks(emulator.step_and_read(b, STATE_RANGES)) for b in CHEST_WALK]
    at_chest, opened, text = states[139], states[141], states[-1]
    assert at_chest.link.facing is Facing.UP and at_chest.can_act
    assert not at_chest.has("lamp") and not at_chest.room.chest_opened(0)
    assert opened.has("lamp") and opened.room.chest_opened(0)
    assert opened.cutscene and not opened.can_act
    assert not text.in_play
    # Positions never jump while walking around one room.
    steps = [a.link.position.distance_to(b.link.position) for a, b in itertools.pairwise(states)]
    assert max(steps) <= 3

    emulator.load_state(house_state)
    walk = [
        GameState.from_blocks(emulator.step_and_read(Button.DOWN, STATE_RANGES)) for _ in range(300)
    ]
    outside = walk[-1]
    assert not outside.is_indoors and outside.can_act
    assert outside.location.name == "overworld 2C"
    assert outside.link.position.screen == 0x2C
    assert outside.on_screen(outside.link.position)
    # Between leaving the room and standing outside, Link cannot act.
    planes = [game.link.position.plane for game in walk]
    change = planes.index(Plane.LIGHT_WORLD)
    assert not walk[change].can_act
    assert all(plane is Plane.LIGHT_WORLD for plane in planes[change:])


def test_round_trips_through_the_fake_emulator(
    emulator: BizHawkEmulator, house_state: Path, tmp_path: Path
) -> None:
    inputs = CHEST_WALK[110:]  # the last steps to the chest, opening it, and the text box
    emulator.step(Button.DOWN, 70)
    emulator.step(Button.RIGHT, 40)
    start = tmp_path / "start.State"
    emulator.save_state(start)
    real = [GameState.read(emulator)]
    real += [GameState.from_blocks(emulator.step_and_read(b, STATE_RANGES)) for b in inputs]

    emulator.load_state(start)
    Recording.capture(emulator, inputs).save(tmp_path / "chest.rec")
    fake = FakeEmulator(Recording.load(tmp_path / "chest.rec"))
    replayed = [GameState.read(fake)]
    replayed += [GameState.from_blocks(fake.step_and_read(b, STATE_RANGES)) for b in inputs]

    assert replayed == real
    assert len(set(replayed)) > 30, "the game should actually have been changing"
    assert replayed[-1].has("lamp") and not replayed[0].has("lamp")
