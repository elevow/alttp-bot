"""Screens, waiting and text boxes against the real game. Run with `pytest --emulator`."""

import itertools

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.control import (
    WaitTimeout,
    advance_dialog,
    step,
    tap_until,
    wait_for_control,
    wait_until,
)
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import GameState, Screen
from alttp_bot.watch import events_in

pytestmark = [pytest.mark.needs_emulator, pytest.mark.reference]

TO_THE_CHEST = [Button.DOWN] * 70 + [Button.RIGHT] * 50 + [Button.UP] * 20 + [Button.A] * 2


def play(emulator: BizHawkEmulator, inputs: list[Button]) -> list[GameState]:
    """The state before the first input and after each one."""
    return [GameState.read(emulator)] + [step(emulator, buttons) for buttons in inputs]


def screens(states: list[GameState]) -> list[Screen]:
    """Each screen in turn, without repeats."""
    return [screen for screen, _ in itertools.groupby(game.screen for game in states)]


def kinds(states: list[GameState], *wanted: str) -> list[str]:
    return [event["kind"] for event in events_in(states) if event["kind"] in wanted]


def moves(emulator: BizHawkEmulator, direction: Button = Button.LEFT) -> bool:
    """Whether a direction press moves Link from where he is now."""
    before = GameState.read(emulator).link.position
    return step(emulator, direction, 4).link.position != before


def test_walking_through_a_door(emulator: BizHawkEmulator) -> None:
    walk = play(emulator, [Button.DOWN] * 250)
    assert screens(walk) == [Screen.PLAY, Screen.TRANSITION, Screen.PLAY]
    for before, after in itertools.pairwise(walk):
        # The place only changes while the screen says a transition is going on.
        if before.location.name != after.location.name:
            assert before.screen is after.screen is Screen.TRANSITION
        assert after.can_act is (after.screen is Screen.PLAY)
    changes = [event for event in events_in(walk) if event["kind"] in ("screen", "place")]
    assert changes == [
        {"kind": "screen", "from": "play", "to": "transition"},
        {"kind": "screen", "from": "transition", "to": "play"},
        {"kind": "place", "from": "room 0104", "to": "overworld 2C"},
    ]
    # He stands in the doorway, with walls to either side, so the way on is down.
    assert walk[-1].can_act and moves(emulator, Button.DOWN)


def test_link_cannot_act_while_hopping_off_a_ledge(emulator: BizHawkEmulator) -> None:
    wait_until(emulator, lambda game: not game.is_indoors and game.can_act, buttons=Button.DOWN)
    hop = wait_until(emulator, lambda game: not game.can_act, buttons=Button.DOWN)
    assert hop.screen is Screen.PLAY and hop.in_play
    assert hop.link.action == mm.LINK_HOP_SOUTH
    # Holding the other way does nothing until he lands.
    in_the_air = [step(emulator, Button.UP) for _ in range(30)]
    assert all(game.link.y >= hop.link.y and game.link.x == hop.link.x for game in in_the_air)
    assert max(game.link.height for game in in_the_air) > 30
    landed = wait_until(emulator, lambda game: game.can_act, 120, Button.UP)
    assert landed.link.y > hop.link.y + 40 and landed.link.height == 0
    assert moves(emulator)


def test_opening_a_chest(emulator: BizHawkEmulator) -> None:
    walk = play(emulator, TO_THE_CHEST)
    assert screens(walk) == [Screen.PLAY, Screen.CUTSCENE]
    walk.append(wait_until(emulator, lambda game: game.screen is Screen.DIALOG, 120))
    assert walk[-1].has("lamp")

    # The text stays up for as long as nothing is pressed.
    walk += [step(emulator) for _ in range(120)]
    assert walk[-1].screen is Screen.DIALOG

    walk.append(advance_dialog(emulator))
    walk.append(wait_for_control(emulator, 60))
    assert kinds(walk, "screen", "item") == ["screen", "item", "screen", "screen", "screen"]
    assert events_in(walk)[1] == {"kind": "item", "item": "lamp", "from": 0, "to": 1}
    assert screens(walk)[-2:] == [Screen.CUTSCENE, Screen.PLAY]
    # Getting past the text did not make Link do anything: he is where he was.
    assert walk[-1].link.position == walk[len(TO_THE_CHEST)].link.position
    assert moves(emulator)


def test_chest_frame_by_frame(emulator: BizHawkEmulator) -> None:
    walk = play(emulator, TO_THE_CHEST + [Button.NONE] * 80)
    assert screens(walk) == [Screen.PLAY, Screen.CUTSCENE, Screen.DIALOG]
    opened = next(index for index, game in enumerate(walk) if game.has("lamp"))
    assert opened == len(TO_THE_CHEST) - 1
    assert all(game.can_act for game in walk[:opened])
    assert not any(game.can_act for game in walk[opened:])


def test_item_menu(emulator: BizHawkEmulator) -> None:
    states = play(emulator, [Button.START] * 2 + [Button.NONE] * 100)
    assert screens(states) == [Screen.PLAY, Screen.ITEM_MENU]
    states += play(emulator, [Button.START] * 2)
    states.append(wait_until(emulator, lambda game: game.can_act, 120))
    assert screens(states) == [Screen.PLAY, Screen.ITEM_MENU, Screen.PLAY]
    assert kinds(states, "screen", "place", "damage", "item") == ["screen", "screen"]
    assert moves(emulator)


def test_dying(emulator: BizHawkEmulator) -> None:
    states = [GameState.read(emulator)]
    for _ in range(3):
        # Ask the game to take a heart, the way an enemy's touch does.
        emulator.poke(mm.DAMAGE_QUEUED.address, bytes([8]))
        states += [step(emulator, Button.LEFT) for _ in range(90)]
    assert [game.link.health for game in states[::90]] == [24, 16, 8, 0]
    # Blinking after a hit, Link can still act.
    assert states[30].can_act and states[30].link.invincible_timer > 0

    states.append(wait_until(emulator, lambda game: game.screen is Screen.GAME_OVER, 900))
    assert states[-1].link.health == 0
    states += [step(emulator) for _ in range(60)]  # the menu waits for an answer
    assert screens(states) == [Screen.PLAY, Screen.DYING, Screen.GAME_OVER]
    assert kinds(states, "damage", "died", "screen") == [
        "damage",
        "damage",
        "screen",
        "damage",
        "died",
        "screen",
    ]
    dead = next(index for index, game in enumerate(states) if game.screen is Screen.DYING)
    assert dead == 181
    assert all(game.can_act for game in states[:dead])
    assert not any(game.can_act for game in states[dead:])

    # The menu's first answer is to carry on: the game loads the file again.
    again = tap_until(emulator, Button.A, lambda game: game.screen is Screen.LOADING, 300)
    assert again.link.health == 24
    woken = wait_until(emulator, lambda game: game.screen is Screen.DIALOG, 600)
    assert woken.link.action == mm.LINK_ASLEEP and woken.is_indoors


def test_title_and_file_select(emulator: BizHawkEmulator) -> None:
    emulator.reset()
    # Straight after power-on the game has not set its memory up yet.
    assert GameState.read(emulator).screen is Screen.UNKNOWN
    seen = [wait_until(emulator, lambda game: game.screen is not Screen.UNKNOWN, 300).screen]

    def note(game: GameState) -> Screen:
        if game.screen is not seen[-1]:
            seen.append(game.screen)
        return game.screen

    tap_until(emulator, Button.START, lambda game: note(game) is Screen.FILE_SELECT, 3000)
    assert seen == [Screen.TITLE, Screen.FILE_SELECT]
    # The first file is there from when the savestate library was made, unless
    # the cartridge's save data was cleared, in which case this asks for a name.
    after = tap_until(
        emulator,
        Button.A,
        lambda game: note(game) in (Screen.LOADING, Screen.NAME_ENTRY),
        600,
    )
    if after.screen is Screen.NAME_ENTRY:
        pytest.skip("no saved file on the cartridge; name entry was reached and classified")
    wait_until(emulator, lambda game: note(game) is not Screen.LOADING, 600)
    assert seen[:3] == [Screen.TITLE, Screen.FILE_SELECT, Screen.LOADING]
    assert Screen.UNKNOWN not in seen


def test_wait_until_gives_up_on_the_real_game(emulator: BizHawkEmulator) -> None:
    start = emulator.frame
    with pytest.raises(WaitTimeout, match="for a text box; the game is on the play screen") as e:
        wait_until(emulator, lambda game: game.screen is Screen.DIALOG, 30, what="a text box")
    assert emulator.frame == start + 30
    assert e.value.state.location.name == "room 0104"
