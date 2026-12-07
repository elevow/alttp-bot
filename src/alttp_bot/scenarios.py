"""The scenarios the bot is tested against. Later issues add one per behaviour."""

from collections.abc import Sequence

from alttp_bot.emulator import Button, Emulator
from alttp_bot.harness import Controller, Scenario
from alttp_bot.newgame import LINKS_HOUSE, MODE_OVERWORLD, game_mode
from alttp_bot.runlog import Trace

SCENARIOS: dict[str, Scenario] = {}

# Bit 0 is set once the first chest of the current room has been opened.
ROOM_CHESTS_OPENED = 0x7E0403


def register(scenario: Scenario) -> Scenario:
    if scenario.name in SCENARIOS:
        raise ValueError(f"scenario '{scenario.name}' is already registered")
    SCENARIOS[scenario.name] = scenario
    return scenario


def scripted(trace: Trace, steps: Sequence[tuple[str, Button, int]]) -> Controller:
    """A controller that plays fixed steps of (reason, buttons, frames), then waits.

    This is a stand-in for real behaviours: it cannot react to anything.
    """
    frames = [(reason, buttons) for reason, buttons, count in steps for _ in range(count)]
    position = 0

    def controller(emulator: Emulator) -> Button:
        nonlocal position
        if position >= len(frames):
            trace.decide("script finished; waiting")
            return Button.NONE
        reason, buttons = frames[position]
        position += 1
        trace.decide(reason)
        return buttons

    return controller


def _on_overworld(emulator: Emulator) -> bool:
    return game_mode(emulator) == (MODE_OVERWORLD, 0)


def _leave_house(trace: Trace) -> Controller:
    trace.set_goals("leave Link's house")
    return scripted(trace, [("the door is straight below: walk down", Button.DOWN, 600)])


def _chest_opened(emulator: Emulator) -> bool:
    return emulator.read(ROOM_CHESTS_OPENED, 1)[0] & 1 != 0


def _open_house_chest(trace: Trace) -> Controller:
    trace.set_goals("check every location in Link's house", "open the chest")
    return scripted(
        trace,
        [
            ("walk down, left of the table", Button.DOWN, 70),
            ("walk right to below the chest", Button.RIGHT, 50),
            ("walk up to the chest", Button.UP, 20),
            ("open it", Button.A, 2),
        ],
    )


# These two need no intelligence. They exist to exercise the harness against the
# real game until real behaviours do.
register(
    Scenario(
        name="leave_house",
        description="Walk out of Link's house onto the overworld",
        state=LINKS_HOUSE,
        behaviour=_leave_house,
        success=_on_overworld,
        frame_budget=600,
    )
)
register(
    Scenario(
        name="open_house_chest",
        description="Open the chest in Link's house (a fixed input script)",
        state=LINKS_HOUSE,
        behaviour=_open_house_chest,
        success=_chest_opened,
        frame_budget=300,
    )
)
