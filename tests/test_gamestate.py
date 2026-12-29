"""The game-state model, tested on memory built from values the real game held."""

import dataclasses
from collections.abc import Sequence
from pathlib import Path

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button, FakeEmulator, MemoryRange, Recording
from alttp_bot.gamestate import (
    STATE_ENTRIES,
    STATE_RANGES,
    Facing,
    GameState,
    Plane,
    Position,
)
from dumps import (
    CHEST_TEXT_VALUES,
    GUARD_VALUES,
    HOUSE,
    HOUSE_VALUES,
    OUTSIDE_VALUES,
    memory,
    state,
    wram,
)
from toy import ToyEmulator


def test_link_in_his_house() -> None:
    assert (HOUSE.mode, HOUSE.submode, HOUSE.frame_counter) == (0x07, 0x00, 0x98)
    link = HOUSE.link
    assert link.position == Position(Plane.UNDERWORLD, 2431, 8540)
    assert (link.x, link.y, link.height) == (2431, 8540, 0)
    assert link.facing is Facing.RIGHT
    assert (link.health, link.max_health, link.hearts) == (24, 24, 3.0)
    assert (link.layer, link.action, link.bunny, link.dashing) == (0, 0, False, False)
    assert link.body == (2431, 8548, 16, 16)

    place = HOUSE.location
    assert (place.indoors, place.room, place.dungeon, place.floor) == (True, 0x0104, None, 0)
    assert place.plane is Plane.UNDERWORLD
    assert place.name == "room 0104"
    assert HOUSE.camera == (0x0900, 0x2110)
    assert HOUSE.sprites == ()
    assert HOUSE.room.chest_opened(0) is False
    assert HOUSE.inventory.keys is None
    assert HOUSE.inventory.owned == {}


def test_a_sprite_that_cannot_be_hurt_now_is_guarded() -> None:
    """Issue 29: an eyegore with its eye shut has bit 0x40 of SPR0PROPA set."""
    values = {**GUARD_VALUES, mm.SPRITE_GUARD.at(2): mm.SPRITE_GUARDED | 0x01}
    sprites = {sprite.slot: sprite for sprite in GameState.parse(memory(values)).sprites}
    assert (sprites[1].guarded, sprites[2].guarded) == (False, True)


def test_helpers() -> None:
    assert HOUSE.is_indoors
    assert HOUSE.hearts == 3.0
    assert state(health=20).hearts == 2.5
    assert HOUSE.can_act and HOUSE.in_play
    assert not HOUSE.has("lamp")
    assert state(lamp=1).has("lamp")
    assert state(bombs=7).inventory.level("bombs") == 7
    assert state(sword=2, lamp=1).inventory.owned == {"lamp": 1, "sword": 2}
    with pytest.raises(KeyError, match="no item called 'lantern'"):
        HOUSE.has("lantern")
    assert HOUSE.on_screen(HOUSE.link.position)
    assert not HOUSE.on_screen(HOUSE.link.position.moved(400, 0))
    assert not HOUSE.on_screen(Position(Plane.LIGHT_WORLD, 2431, 8540))


def test_outside_and_in_a_text_box() -> None:
    outside = state(OUTSIDE_VALUES)
    assert not outside.is_indoors
    assert outside.location.name == "overworld 2C"
    assert outside.link.position == Position(Plane.LIGHT_WORLD, 0x08B8, 0x0B3F)
    assert outside.link.facing is Facing.DOWN
    assert outside.can_act

    text = state(CHEST_TEXT_VALUES)
    assert (text.mode, text.submode, text.cutscene) == (mm.MODE_TEXT, 2, True)
    assert not text.can_act and not text.in_play
    assert text.has("lamp")
    assert text.room.chest_opened(0) and not text.room.chest_opened(1)
    with pytest.raises(ValueError):
        text.room.chest_opened(5)

    # A cutscene alone, or a transition alone, is enough to stop Link acting.
    assert not state(cutscene=1).can_act
    assert not state(submode=1).can_act
    assert not state(mode=mm.MODE_TRANSITION).can_act

    # Left in the pit handler with no pit near, Link still walks.
    assert state(link_state=mm.LINK_PIT).can_act
    assert not state(link_state=mm.LINK_PIT, pit_fall=1).can_act
    assert not state(link_state=mm.LINK_PIT, pit_fall=2).can_act
    assert not state(link_state=mm.LINK_RECOIL).can_act


def test_values_the_game_stores_oddly() -> None:
    castle = state(dungeon=mm.DUNGEON_HYRULE_CASTLE, keys=1, floor=0xFF, link_z=12, facing=4)
    assert castle.location.dungeon == mm.DUNGEON_HYRULE_CASTLE
    assert castle.inventory.keys == 1
    assert castle.location.floor == -1
    assert castle.link.height == 12
    assert castle.link.facing is Facing.LEFT
    assert state(OUTSIDE_VALUES, overworld_screen=0x6C).location.plane is Plane.DARK_WORLD


def test_positions_are_comparable_across_rooms_and_screens() -> None:
    link = HOUSE.link.position
    assert link.cell == (4, 16)
    assert link.local == (383, 348)
    assert link.room == HOUSE.location.room == 0x0104

    # Rooms sit side by side on one grid, so a step across a doorway is a small distance.
    next_door = Position(Plane.UNDERWORLD, 2560 + 8, 8540)
    assert next_door.room == 0x0105
    assert link.distance_to(next_door) == 137.0
    assert link.moved(3, 4).distance_to(link) == 5.0

    outside = state(OUTSIDE_VALUES).link.position
    assert outside.screen == 0x2C
    assert Position(Plane.DARK_WORLD, outside.x, outside.y).screen == 0x6C
    assert outside.moved(512, 0).screen == 0x2D
    with pytest.raises(ValueError, match="no distance between"):
        link.distance_to(outside)


def test_states_are_immutable_values() -> None:
    assert state() == HOUSE
    assert hash(state()) == hash(HOUSE)
    assert state(health=16) != HOUSE
    with pytest.raises(dataclasses.FrozenInstanceError):
        HOUSE.mode = 9  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        HOUSE.link.health = 0  # type: ignore[misc]


def test_built_from_one_batched_read() -> None:
    class Counting(ToyEmulator):
        def __init__(self) -> None:
            super().__init__()
            self.calls: list[int] = []

        def read_many(self, ranges: Sequence[MemoryRange]) -> list[bytes]:
            self.calls.append(len(ranges))
            return [ToyEmulator.read(self, address, length) for address, length in ranges]

        def read(self, address: int, length: int) -> bytes:
            raise AssertionError("a game state must not read memory piece by piece")

    toy = Counting()
    game = GameState.read(toy)
    assert toy.calls == [len(STATE_RANGES)]
    assert game.location.name == "overworld 00"

    # The blocks are few and small, and hold every entry the state is built from.
    assert len(STATE_RANGES) < len(STATE_ENTRIES) / 3
    assert sum(length for _, length in STATE_RANGES) < 1000
    view = mm.MemoryView.blank(STATE_RANGES)
    for entry in STATE_ENTRIES:
        view.raw(entry)


def test_stepping_and_reading_in_one_round_trip() -> None:
    toy = ToyEmulator()
    game = GameState.from_blocks(toy.step_and_read(Button.RIGHT, STATE_RANGES, frames=3))
    assert (game.link.x, game.frame_counter) == (3, 3)
    assert game == GameState.read(toy)


def test_round_trip_through_the_fake_emulator(tmp_path: Path) -> None:
    dumps = (HOUSE_VALUES, CHEST_TEXT_VALUES, OUTSIDE_VALUES)
    recording = Recording(tuple(wram(values) for values in dumps), first_frame=2200)
    recording.save(tmp_path / "walk.rec")
    fake = FakeEmulator(Recording.load(tmp_path / "walk.rec"))

    seen = [GameState.read(fake)]
    seen += [GameState.from_blocks(fake.step_and_read(Button.NONE, STATE_RANGES)) for _ in "12"]
    assert seen == [state(values) for values in dumps]
    assert [game.can_act for game in seen] == [True, False, True]


def test_memory_view() -> None:
    assert mm.plan_ranges([mm.LINK_Y, mm.LINK_X, mm.MODE]) == [(0x7E0010, 0x14)]
    assert mm.plan_ranges([mm.MODE, mm.HEALTH]) == [mm.MODE.range, mm.HEALTH.range]
    assert mm.plan_ranges([mm.MODE, mm.LINK_X], gap=4) == [mm.MODE.range, mm.LINK_X.range]

    view = memory(HOUSE_VALUES)
    assert view.value(mm.ROOM) == 0x0104
    assert view.values(mm.INVENTORY) == (0,) * 28
    changed = view.with_values({mm.INVENTORY.at(3): 5})
    assert changed.values(mm.INVENTORY)[3] == 5
    assert changed != view and view == memory(HOUSE_VALUES)
    with pytest.raises(KeyError, match="world is not in the memory"):
        view.value(mm.WORLD)
    with pytest.raises(ValueError, match="is a table"):
        view.with_values({mm.INVENTORY: 1})
    with pytest.raises(ValueError, match="do not match"):
        mm.MemoryView(STATE_RANGES, [b""])


def test_describe() -> None:
    lines = state(CHEST_TEXT_VALUES, rupees=5).describe().splitlines()
    assert lines[0] == "mode     0E/02  dialog  (cannot act)"
    assert lines[1] == "place    room 0104  (underworld)"
    assert lines[2] == "Link     (2502,8632) facing up, layer 0, action 00"
    assert lines[3] == "health   3 of 3 hearts"
    assert lines[4] == "items    lamp 1"
    assert lines[5] == "counts   rupees 5, keys -, arrows 0, magic 0"
    assert "dungeon 02 floor 0" in state(dungeon=2, keys=0).describe()
