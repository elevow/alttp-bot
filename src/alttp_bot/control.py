"""Step the game until something is true, and get past text boxes.

Everything above single button presses is built on `wait_until`: it steps the
game one frame at a time, reads a `GameState` after each, and stops at the
first one a test accepts. A wait always has a frame limit, so a bot that is
wrong about the game fails with a message and never hangs.
"""

from collections.abc import Callable

from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import STATE_RANGES, GameState, Screen

DEFAULT_TIMEOUT = 600  # frames: ten seconds of game time
DIALOG_TIMEOUT = 3600

# A text box wants a fresh press of A for each page: hold for 2 frames, let go for 6.
_TAP_HOLD, _TAP_GAP = 2, 6


class WaitTimeout(TimeoutError):
    """The game never reached what was waited for. `state` is where it was instead."""

    def __init__(self, message: str, state: GameState) -> None:
        super().__init__(message)
        self.state = state


def step(emulator: Emulator, buttons: Button = Button.NONE, frames: int = 1) -> GameState:
    """Run frames with the buttons held and return the state after the last one."""
    return GameState.from_blocks(emulator.step_and_read(buttons, STATE_RANGES, frames))


def _timeout(frames: int, what: str, state: GameState) -> WaitTimeout:
    return WaitTimeout(
        f"waited {frames} frames for {what}; the game is on the {state.screen.value} screen, "
        f"mode {state.mode:02X}/{state.submode:02X}, at {state.location.name}",
        state,
    )


def wait_until(
    emulator: Emulator,
    predicate: Callable[[GameState], bool],
    timeout: int = DEFAULT_TIMEOUT,
    buttons: Button = Button.NONE,
    what: str = "",
) -> GameState:
    """Step the game, holding `buttons`, until `predicate` accepts a state, and return it.

    The state the game is in already is tested first, so no frame runs if it
    passes. After `timeout` frames without success this raises `WaitTimeout`,
    naming `what` was waited for.
    """
    state = GameState.read(emulator)
    for _ in range(timeout):
        if predicate(state):
            return state
        state = step(emulator, buttons)
    if predicate(state):
        return state
    raise _timeout(timeout, what or getattr(predicate, "__name__", "a condition"), state)


def tap_until(
    emulator: Emulator,
    button: Button,
    predicate: Callable[[GameState], bool],
    timeout: int = DEFAULT_TIMEOUT,
    what: str = "",
) -> GameState:
    """Like `wait_until`, but pressing `button` again and again, as menus and text need."""
    state = GameState.read(emulator)
    for frame in range(timeout):
        if predicate(state):
            return state
        held = frame % (_TAP_HOLD + _TAP_GAP) < _TAP_HOLD
        state = step(emulator, button if held else Button.NONE)
    if predicate(state):
        return state
    raise _timeout(timeout, what or getattr(predicate, "__name__", "a condition"), state)


def advance_dialog(emulator: Emulator, timeout: int = DIALOG_TIMEOUT) -> GameState:
    """Get past the text box on screen, without reading it, and return the state after it.

    It presses A until the box is gone, and stops pressing on that frame, so
    the press never reaches Link. Where the text asks a question this takes the
    answer the game offers first. If no text box is up, nothing is pressed.
    """
    return tap_until(
        emulator,
        Button.A,
        lambda game: game.screen is not Screen.DIALOG,
        timeout,
        "the text to end",
    )


def wait_for_control(emulator: Emulator, timeout: int = DIALOG_TIMEOUT) -> GameState:
    """Wait until Link can act, getting past any text boxes that come up on the way."""
    state = GameState.read(emulator)
    taps = 0
    for _ in range(timeout):
        if state.can_act:
            return state
        buttons = Button.NONE
        if state.screen is Screen.DIALOG:
            if taps % (_TAP_HOLD + _TAP_GAP) < _TAP_HOLD:
                buttons = Button.A
            taps += 1
        else:
            taps = 0
        state = step(emulator, buttons)
    if state.can_act:
        return state
    raise _timeout(timeout, "Link to be able to act", state)
