"""The scenarios the bot is tested against. Later issues add one per behaviour."""

from alttp_bot.emulator import Button, Emulator
from alttp_bot.harness import Controller, Scenario
from alttp_bot.newgame import LINKS_HOUSE, MODE_OVERWORLD, game_mode

SCENARIOS: dict[str, Scenario] = {}


def register(scenario: Scenario) -> Scenario:
    if scenario.name in SCENARIOS:
        raise ValueError(f"scenario '{scenario.name}' is already registered")
    SCENARIOS[scenario.name] = scenario
    return scenario


def _hold(buttons: Button) -> Controller:
    return lambda emulator: buttons


def _on_overworld(emulator: Emulator) -> bool:
    return game_mode(emulator) == (MODE_OVERWORLD, 0)


# The door is straight below where Link stands, so this needs no intelligence. It
# exists to exercise the harness against the real game until real behaviours do.
register(
    Scenario(
        name="leave_house",
        description="Walk out of Link's house onto the overworld",
        state=LINKS_HOUSE,
        behaviour=lambda: _hold(Button.DOWN),
        success=_on_overworld,
        frame_budget=600,
    )
)
