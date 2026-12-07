"""Waiting for the game and getting past text boxes, on small made-up games."""

from collections.abc import Sequence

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
from alttp_bot.emulator import Button, MemoryRange
from alttp_bot.gamestate import STATE_RANGES, GameState, Screen
from dumps import CHEST_TEXT_VALUES, HOUSE_VALUES, memory
from toy import ToyEmulator


class TextBoxGame(ToyEmulator):
    """A text box of several pages over Link's house.

    Each page takes a few frames to write and then wants a fresh press of A.
    After the last page Link is held for a moment, and then he can act. The
    game counts every frame A is held while Link could act on it.
    """

    WRITE_FRAMES = 5
    HOLD_FRAMES = 3

    def __init__(self, pages: int = 3, delay: int = 0) -> None:
        super().__init__()
        self.delay = delay  # frames of cutscene before the text box opens
        self.pages = pages
        self.writing = self.WRITE_FRAMES
        self.hold = self.HOLD_FRAMES
        self.a_was_down = False
        self.stray_presses = 0
        self.held: list[Button] = []

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        for _ in range(frames):
            self._frame += 1
            self.held.append(buttons)
            a_down = Button.A in buttons
            if self.delay:
                self.delay -= 1
            elif self.pages:
                if self.writing:
                    self.writing -= 1
                elif a_down and not self.a_was_down:
                    self.pages -= 1
                    self.writing = self.WRITE_FRAMES
            elif self.hold:
                self.hold -= 1
            elif a_down:
                self.stray_presses += 1
            self.a_was_down = a_down

    def values(self) -> dict[mm.Entry, int]:
        if self.delay:
            return {**HOUSE_VALUES, mm.CUTSCENE: 1}
        if self.pages:
            return CHEST_TEXT_VALUES
        if self.hold:
            return {**HOUSE_VALUES, mm.CUTSCENE: 1}
        return HOUSE_VALUES

    def read_many(self, ranges: Sequence[MemoryRange]) -> list[bytes]:
        assert list(ranges) == STATE_RANGES
        view = memory({**self.values(), mm.FRAME_COUNTER: self._frame & 0xFF})
        return list(view.blocks)


def test_step_returns_the_state_after_the_frames() -> None:
    toy = ToyEmulator()
    game = step(toy, Button.RIGHT, 3)
    assert (game.link.x, toy.frame) == (3, 3)
    assert step(toy) == GameState.read(toy)


def test_wait_until_stops_on_the_first_frame_that_passes() -> None:
    toy = ToyEmulator()
    game = wait_until(toy, lambda g: g.link.x >= 8, buttons=Button.RIGHT)
    assert game.link.x == 8
    assert toy.frame == 9  # the toy stands still on every fifth frame
    assert game == GameState.read(toy)


def test_wait_until_runs_no_frame_when_already_true() -> None:
    toy = ToyEmulator()
    assert wait_until(toy, lambda g: g.link.x == 0).link.x == 0
    assert toy.frame == 0


def test_wait_until_times_out_with_the_state_it_reached() -> None:
    toy = ToyEmulator()

    def at_the_far_wall(game: GameState) -> bool:
        return game.link.x >= 100

    with pytest.raises(WaitTimeout, match="waited 20 frames for at_the_far_wall") as caught:
        wait_until(toy, at_the_far_wall, timeout=20, buttons=Button.RIGHT)
    assert toy.frame == 20
    assert caught.value.state.link.x == 16
    assert "mode 00/00, at overworld 00" in str(caught.value)
    assert isinstance(caught.value, TimeoutError)

    with pytest.raises(WaitTimeout, match="for the far wall; the game is on the title screen"):
        wait_until(toy, at_the_far_wall, timeout=1, what="the far wall")
    # The last frame allowed still counts.
    assert wait_until(ToyEmulator(), lambda g: g.link.x == 4, 4, Button.RIGHT).link.x == 4


def test_tap_until_presses_and_lets_go() -> None:
    game = TextBoxGame(pages=0)
    game.hold = 0
    tap_until(game, Button.A, lambda g: g.frame_counter == 16)
    pressed = [Button.A in buttons for buttons in game.held]
    assert pressed == ([True] * 2 + [False] * 6) * 2


def test_advance_dialog_gets_past_every_page() -> None:
    game = TextBoxGame(pages=3)
    assert GameState.read(game).screen is Screen.DIALOG
    after = advance_dialog(game)
    assert after.screen is Screen.CUTSCENE  # the text is gone; Link is still held
    assert game.pages == 0
    assert game.held[-1] == Button.A  # it stopped on the frame the box closed
    assert wait_until(game, lambda g: g.can_act).can_act
    assert game.stray_presses == 0


def test_advance_dialog_does_nothing_without_a_text_box() -> None:
    game = TextBoxGame(pages=0)
    assert advance_dialog(game).screen is Screen.CUTSCENE
    assert game.held == []


def test_advance_dialog_gives_up() -> None:
    game = TextBoxGame(pages=50)
    with pytest.raises(WaitTimeout, match="for the text to end; the game is on the dialog screen"):
        advance_dialog(game, timeout=40)
    assert game.frame == 40


def test_wait_for_control_gets_past_text_on_the_way() -> None:
    game = TextBoxGame(pages=2, delay=10)
    assert wait_for_control(game).can_act
    assert game.pages == 0 and game.stray_presses == 0
    assert not any(Button.A in buttons for buttons in game.held[:10])

    with pytest.raises(WaitTimeout, match="for Link to be able to act"):
        wait_for_control(TextBoxGame(pages=50), timeout=30)
