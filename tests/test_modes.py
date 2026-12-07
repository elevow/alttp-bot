"""Classifying the screen, on memory built from values the real game held."""

import itertools

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.gamestate import GameState, Screen
from alttp_bot.watch import Watcher, events_between, events_in
from dumps import (
    CHEST_TEXT_VALUES,
    DYING_VALUES,
    HOPPING_VALUES,
    HOUSE,
    HOUSE_VALUES,
    OUTSIDE_VALUES,
    frames,
    state,
)


def runs(states: list[GameState]) -> list[tuple[Screen, int]]:
    """Each screen in turn, with how many frames it lasted."""
    return [(screen, len(list(group))) for screen, group in itertools.groupby(states, screen_of)]


def screen_of(game: GameState) -> Screen:
    return game.screen


@pytest.mark.parametrize(
    ("mode", "submode", "screen"),
    [
        (0x00, 0, Screen.TITLE),
        (0x14, 0, Screen.TITLE),
        (0x01, 0, Screen.FILE_SELECT),
        (0x02, 0, Screen.FILE_SELECT),
        (0x03, 0, Screen.FILE_SELECT),
        (0x1B, 0, Screen.FILE_SELECT),
        (0x04, 0, Screen.NAME_ENTRY),
        (0x05, 0, Screen.LOADING),
        (0x06, 0, Screen.TRANSITION),
        (0x07, 0x00, Screen.PLAY),
        (0x07, 0x01, Screen.TRANSITION),
        (0x07, 0x02, Screen.TRANSITION),
        (0x07, 0x07, Screen.FALLING),
        (0x07, 0x0F, Screen.TRANSITION),
        (0x07, 0x14, Screen.FALLING),
        (0x08, 2, Screen.TRANSITION),
        (0x09, 0x00, Screen.PLAY),
        (0x09, 0x07, Screen.TRANSITION),  # 07 means falling only indoors
        (0x09, 0x0A, Screen.TRANSITION),
        (0x0B, 0x00, Screen.PLAY),
        (0x0E, 0x01, Screen.ITEM_MENU),
        (0x0E, 0x02, Screen.DIALOG),
        (0x0E, 0x03, Screen.MAP),
        (0x0E, 0x07, Screen.MAP),
        (0x0E, 0x0A, Screen.MAP),
        (0x0E, 0x0B, Screen.SAVE_MENU),
        (0x0E, 0x04, Screen.CUTSCENE),
        (0x0E, 0x06, Screen.UNKNOWN),
        (0x0F, 1, Screen.TRANSITION),
        (0x10, 1, Screen.TRANSITION),
        (0x11, 0, Screen.FALLING),
        (0x12, 0x01, Screen.DYING),
        (0x12, 0x08, Screen.DYING),
        (0x12, 0x09, Screen.GAME_OVER),
        (0x12, 0x0B, Screen.CUTSCENE),  # a fairy is bringing Link back
        (0x13, 0, Screen.CUTSCENE),
        (0x17, 0, Screen.SAVE_MENU),
        (0x1A, 0, Screen.CUTSCENE),
        (0x0C, 0, Screen.UNKNOWN),
        (0x40, 0, Screen.UNKNOWN),
    ],
)
def test_screen_from_mode(mode: int, submode: int, screen: Screen) -> None:
    game = state(mode=mode, submode=submode)
    assert game.screen is screen
    assert game.can_act is (screen is Screen.PLAY)


def test_every_mode_the_game_has_is_classified() -> None:
    unused = {0x0C, 0x0D}
    for mode in range(0x1C):
        # The text mode shows nothing in particular until its submode says what.
        submode = mm.TEXT_DIALOG if mode == mm.MODE_TEXT else 0
        known = state(mode=mode, submode=submode).screen is not Screen.UNKNOWN
        assert known is (mode not in unused), f"mode {mode:02X}"


def test_screens_within_play() -> None:
    assert HOUSE.screen is Screen.PLAY
    assert state(cutscene=1).screen is Screen.CUTSCENE
    assert state(link_state=mm.LINK_ASLEEP).screen is Screen.CUTSCENE
    assert state(link_state=mm.LINK_ITEM_HELD_UP).screen is Screen.CUTSCENE
    # At the edge of a pit Link can still walk away; past it he cannot.
    edge = state(link_state=mm.LINK_PIT, pit_fall=1)
    assert edge.screen is Screen.PLAY and not edge.link.falling
    falling = state(link_state=mm.LINK_PIT, pit_fall=2)
    assert falling.screen is Screen.FALLING and falling.link.falling
    assert state(CHEST_TEXT_VALUES).screen is Screen.DIALOG
    assert state(DYING_VALUES).screen is Screen.DYING


def test_can_act_only_when_the_buttons_move_link() -> None:
    assert HOUSE.can_act
    for free in (mm.LINK_SWIMMING, mm.LINK_ON_ICE, mm.LINK_DASHING, mm.LINK_BUNNY):
        assert state(link_state=free).can_act
    hopping = state(HOPPING_VALUES)
    assert hopping.screen is Screen.PLAY and hopping.in_play and not hopping.can_act
    assert not state(link_state=mm.LINK_RECOIL, recoil=1).can_act
    assert not state(recoil=1).can_act
    assert not state(hurt_timer=12).can_act
    assert not state(link_state=mm.LINK_PIT, pit_fall=1).can_act
    assert not state(link_state=mm.LINK_SPIN_ATTACK).can_act
    assert not state(link_state=mm.LINK_ASLEEP).can_act
    # Blinking after a hit does not stop Link acting.
    assert state(invincible_timer=0x3A, health=16).can_act


# The three walks below are the real game's, frame for frame: the modes and how
# long each lasted were read from it, and the live tests check them against it.


def test_walking_out_of_the_door_frame_by_frame() -> None:
    walk = frames(
        (95, HOUSE_VALUES, {}),
        (2, HOUSE_VALUES, {"mode": 0x0F}),
        (33, HOUSE_VALUES, {"mode": 0x0F, "submode": 1}),
        (42, HOUSE_VALUES, {"mode": 0x08}),
        (7, OUTSIDE_VALUES, {"mode": 0x08, "submode": 1}),
        (18, OUTSIDE_VALUES, {"mode": 0x08, "submode": 2}),
        (1, OUTSIDE_VALUES, {"mode": 0x10}),
        (35, OUTSIDE_VALUES, {"mode": 0x10, "submode": 1}),
        (16, OUTSIDE_VALUES, {"submode": 0x0A}),
        (66, OUTSIDE_VALUES, {}),
        (11, HOPPING_VALUES, {}),
        (4, HOPPING_VALUES, {"hurt_timer": 1}),
    )
    assert runs(walk) == [(Screen.PLAY, 95), (Screen.TRANSITION, 154), (Screen.PLAY, 81)]
    assert [game.can_act for game in walk] == [True] * 95 + [False] * 154 + [True] * 66 + [
        False
    ] * 15
    assert events_in(walk) == [
        {"kind": "screen", "from": "play", "to": "transition"},
        {"kind": "screen", "from": "transition", "to": "play"},
        {"kind": "place", "from": "room 0104", "to": "overworld 2C"},
    ]


def test_a_place_is_reported_on_arrival_not_on_the_way() -> None:
    # While it loads the outside, the game names a screen Link never stands on.
    loading = state(OUTSIDE_VALUES, mode=0x08, overworld_screen=0x9F)
    assert loading.location.name == "overworld 9F"
    assert events_between(HOUSE, loading) == [
        {"kind": "screen", "from": "play", "to": "transition"}
    ]
    watcher = Watcher(HOUSE)
    assert watcher.update(loading)[1:] == []
    assert watcher.place == "room 0104"
    assert watcher.update(state(OUTSIDE_VALUES))[1:] == [
        {"kind": "place", "from": "room 0104", "to": "overworld 2C"}
    ]
    assert watcher.place == "overworld 2C"
    assert events_in([HOUSE]) == events_in([]) == []


def test_opening_a_chest_frame_by_frame() -> None:
    at_chest = {"link_x": 0x09C6, "link_y": 0x21B8, "facing": 0}
    opened = {"room_items_taken": 1, "lamp": 1}
    walk = frames(
        (140, HOUSE_VALUES, at_chest),
        (59, HOUSE_VALUES, {**at_chest, **opened, "cutscene": 1}),
        (144, CHEST_TEXT_VALUES, {}),
        (1, CHEST_TEXT_VALUES, {"mode": 0x07, "submode": 0}),
        (20, HOUSE_VALUES, {**at_chest, **opened}),
    )
    assert runs(walk) == [
        (Screen.PLAY, 140),
        (Screen.CUTSCENE, 59),
        (Screen.DIALOG, 144),
        (Screen.CUTSCENE, 1),
        (Screen.PLAY, 20),
    ]
    assert [game.can_act for game in walk] == [True] * 140 + [False] * 204 + [True] * 20
    assert events_in(walk) == [
        {"kind": "screen", "from": "play", "to": "cutscene"},
        {"kind": "item", "item": "lamp", "from": 0, "to": 1},
        {"kind": "screen", "from": "cutscene", "to": "dialog"},
        {"kind": "screen", "from": "dialog", "to": "cutscene"},
        {"kind": "screen", "from": "cutscene", "to": "play"},
    ]


def test_dying_frame_by_frame() -> None:
    asleep = {"mode": 0x07, "submode": 0x0F, "link_state": mm.LINK_ASLEEP}
    death = frames(
        (1, HOUSE_VALUES, {}),
        (90, HOUSE_VALUES, {"health": 16, "invincible_timer": 0x3A}),
        (90, HOUSE_VALUES, {"health": 8, "invincible_timer": 0x3A}),
        (1, DYING_VALUES, {}),
        (33, DYING_VALUES, {"submode": 2}),
        (36, DYING_VALUES, {"submode": 3}),
        (1, DYING_VALUES, {"submode": 0}),
        (80, DYING_VALUES, {"submode": 4}),
        (179, DYING_VALUES, {"submode": 5}),
        (1, DYING_VALUES, {"submode": 6}),
        (91, DYING_VALUES, {"submode": 7}),
        (15, DYING_VALUES, {"submode": 8}),
        (353, DYING_VALUES, {"submode": 9}),
        (1, DYING_VALUES, {"submode": 9, "health": 24}),
        (79, HOUSE_VALUES, {"mode": 0x05}),
        (36, HOUSE_VALUES, asleep),
        (5, HOUSE_VALUES, {**asleep, "mode": 0x0E, "submode": 2}),
    )
    assert runs(death) == [
        (Screen.PLAY, 181),
        (Screen.DYING, 437),
        (Screen.GAME_OVER, 354),
        (Screen.LOADING, 79),
        (Screen.TRANSITION, 36),
        (Screen.DIALOG, 5),
    ]
    assert [game.can_act for game in death] == [True] * 181 + [False] * 911
    assert events_in(death) == [
        {"kind": "damage", "amount": 8},
        {"kind": "damage", "amount": 8},
        {"kind": "screen", "from": "play", "to": "dying"},
        {"kind": "damage", "amount": 8},
        {"kind": "died"},
        {"kind": "screen", "from": "dying", "to": "game over"},
        {"kind": "heal", "amount": 24},
        {"kind": "screen", "from": "game over", "to": "loading"},
        {"kind": "screen", "from": "loading", "to": "transition"},
        {"kind": "screen", "from": "transition", "to": "dialog"},
    ]


def test_key_events() -> None:
    assert events_between(
        state(dungeon=mm.DUNGEON_HYRULE_CASTLE, keys=0),
        state(dungeon=mm.DUNGEON_HYRULE_CASTLE, keys=1),
    ) == [{"kind": "key", "keys": 1}]
    assert events_between(
        state(dungeon=mm.DUNGEON_HYRULE_CASTLE, keys=2),
        state(dungeon=mm.DUNGEON_HYRULE_CASTLE, keys=1),
    ) == [{"kind": "key_used", "keys": 1}]
    # Walking into a dungeon shows that dungeon's keys; none were picked up or spent.
    assert events_between(HOUSE, state(dungeon=mm.DUNGEON_HYRULE_CASTLE, keys=1)) == []
    assert (
        events_between(state(dungeon=mm.DUNGEON_HYRULE_CASTLE, keys=1), state(dungeon=4, keys=0))
        == []
    )
    assert events_between(state(dungeon=mm.DUNGEON_HYRULE_CASTLE, keys=1), HOUSE) == []


def test_dying_is_reported_once() -> None:
    dying = state(DYING_VALUES)
    assert {"kind": "died"} in events_between(state(health=8), dying)
    assert events_between(dying, state(DYING_VALUES, submode=2)) == []
