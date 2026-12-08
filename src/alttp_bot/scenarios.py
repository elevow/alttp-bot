"""The scenarios the bot is tested against. Later issues add one per behaviour."""

from collections.abc import Callable, Sequence
from typing import Protocol

from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import Facing, GameState
from alttp_bot.harness import Controller, Scenario
from alttp_bot.memory_map import MODE_OVERWORLD, ROOM_ITEMS_TAKEN
from alttp_bot.movement import Mover, Outcome, Point, Turner
from alttp_bot.newgame import LINKS_HOUSE, game_mode
from alttp_bot.pathfinding import NavGrid, Navigator, Reach, Spot, sprite_boxes
from alttp_bot.rooms import RoomObjects, read_room
from alttp_bot.runlog import Trace
from alttp_bot.tiles import TileReader

SCENARIOS: dict[str, Scenario] = {}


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


class Step(Protocol):
    """One thing to do, asked for buttons each frame until it is done. `Mover` is one."""

    reason: str

    @property
    def done(self) -> bool: ...

    def update(self, state: GameState) -> Button: ...


class Press:
    """Hold buttons for a number of frames."""

    def __init__(self, buttons: Button, frames: int, reason: str) -> None:
        self.buttons, self.frames, self.reason = buttons, frames, reason

    @property
    def done(self) -> bool:
        return self.frames < 0

    def update(self, state: GameState) -> Button:
        self.frames -= 1
        return Button.NONE if self.done else self.buttons


def in_turn(trace: Trace, steps: Sequence[Step]) -> Controller:
    """A controller that does each step in turn, then waits.

    A walk that ends anywhere but its last waypoint raises, which fails the attempt.
    """
    remaining = list(steps)

    def controller(emulator: Emulator) -> Button:
        state = GameState.read(emulator)
        while remaining:
            current = remaining[0]
            buttons = current.update(state)
            if not current.done:
                trace.decide(current.reason)
                return buttons
            if isinstance(current, Mover) and current.outcome is not Outcome.ARRIVED:
                raise RuntimeError(f"the walk ended early: {current.reason}")
            if isinstance(current, Turner) and not current.turned:
                raise RuntimeError(f"Link did not turn to face {current.facing.name.lower()}")
            remaining.pop(0)
        trace.decide("finished; waiting")
        return Button.NONE

    return controller


def finding(
    trace: Trace, choose: Callable[[Reach, RoomObjects], Spot | None], then: Sequence[Step] = ()
) -> Controller:
    """A controller that finds its own way to a spot in the room, then does the steps.

    `choose` is given what Link can reach and what is in the room, and picks the
    spot. Nothing about the room is written into the scenario. Having no spot
    to go to, or failing to get there, raises, which fails the attempt.
    """
    reader = TileReader()
    navigator: Navigator | None = None
    after: Controller | None = None

    def controller(emulator: Emulator) -> Button:
        nonlocal navigator, after
        if after is not None:
            return after(emulator)
        state = GameState.read(emulator)
        grid = reader.update(emulator, state)
        if navigator is None:
            if grid is None:
                trace.decide("waiting for the room")
                return Button.NONE
            link = state.link
            reach = NavGrid(grid).reach((link.x, link.y, link.layer))
            spot = choose(reach, read_room(emulator, state, grid))
            if spot is None:
                raise RuntimeError("nothing to go to can be reached from here")
            navigator = Navigator(spot.point, spot.layer)
        buttons = navigator.update(state, grid, sprite_boxes(state))
        trace.decide(navigator.reason)
        trace.overlay.path([(state.link.x, state.link.y + 16), *_feet(navigator.path)])
        trace.overlay.target(navigator.goal[0] + 8, navigator.goal[1] + 16)
        if navigator.done:
            if navigator.outcome is not Outcome.ARRIVED:
                raise RuntimeError(f"did not get there: {navigator.reason}")
            after = in_turn(trace, then)
            return after(emulator)
        return buttons

    return controller


def _feet(points: Sequence[Point]) -> list[Point]:
    """Link's positions moved to the middle of his body, where a drawn path reads best."""
    return [(x + 8, y + 16) for x, y in points]


def link_within(
    x: int, y: int, pixels: int, layer: int | None = None
) -> Callable[[Emulator], bool]:
    """A success test: Link is within `pixels` of a point on both axes, and can act."""

    def test(emulator: Emulator) -> bool:
        state = GameState.read(emulator)
        if layer is not None and state.link.layer != layer:
            return False
        return state.can_act and max(abs(state.link.x - x), abs(state.link.y - y)) <= pixels

    return test


def _on_overworld(emulator: Emulator) -> bool:
    return game_mode(emulator) == (MODE_OVERWORLD, 0)


def _leave_house(trace: Trace) -> Controller:
    trace.set_goals("leave Link's house")
    return scripted(trace, [("the door is straight below: walk down", Button.DOWN, 600)])


def _chest_opened(emulator: Emulator) -> bool:
    return ROOM_ITEMS_TAKEN.read(emulator) & 1 != 0  # bit 0 is the room's first chest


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


# A lap of the open floor of Link's house, round the table's west side and along
# the south wall, ending at a spot the lap has not crossed before.
HOUSE_LAP: tuple[Point, ...] = (
    (2431, 8598),
    (2352, 8590),
    (2420, 8590),
    (2420, 8636),
    (2488, 8636),
    (2436, 8636),
    (2400, 8556),
)
# To the floor below the chest, then up against it.
HOUSE_CHEST_PATH: tuple[Point, ...] = ((2431, 8636), (2496, 8636), (2496, 8632))


def _walk_house(trace: Trace) -> Controller:
    trace.set_goals("walk a lap of Link's house")
    return in_turn(trace, [Mover(HOUSE_LAP), Press(Button.NONE, 2, "standing still")])


def _walk_to_house_chest(trace: Trace) -> Controller:
    trace.set_goals("check every location in Link's house", "open the chest")
    return in_turn(
        trace,
        [
            Mover(HOUSE_CHEST_PATH),
            Turner(Facing.UP),
            Press(Button.A, 2, "open the chest"),
        ],
    )


register(
    Scenario(
        name="walk_house",
        description="Walk a lap of Link's house through seven waypoints",
        state=LINKS_HOUSE,
        behaviour=_walk_house,
        success=link_within(*HOUSE_LAP[-1], 2),
        frame_budget=600,
    )
)
register(
    Scenario(
        name="walk_to_house_chest",
        description="Walk to the chest in Link's house, face it and open it",
        state=LINKS_HOUSE,
        behaviour=_walk_to_house_chest,
        success=_chest_opened,
        frame_budget=400,
    )
)


def _the_chest(reach: Reach, room: RoomObjects) -> Spot | None:
    chests = reach.things(room).chests
    return chests[0][1] if chests else None


def _find_house_chest(trace: Trace) -> Controller:
    trace.set_goals("check every location in Link's house", "open the chest")
    return finding(trace, _the_chest, [Turner(Facing.UP), Press(Button.A, 2, "open the chest")])


def _door(slot: int) -> Callable[[Reach, RoomObjects], Spot | None]:
    def choose(reach: Reach, room: RoomObjects) -> Spot | None:
        for door, spot in reach.things(room).doors:
            if door.slot == slot:
                return spot
        return None

    return choose


def _cross_castle_west(trace: Trace) -> Controller:
    trace.set_goals("cross the room west of the castle's hall", "reach the north door")
    return finding(trace, _door(0))


def _climb_to_hall_landing(trace: Trace) -> Controller:
    trace.set_goals("reach the landing over the castle's hall", "reach its west door")
    return finding(trace, _door(3))


register(
    Scenario(
        name="find_house_chest",
        description="Find the chest in Link's house, plan a way to it and open it",
        state=LINKS_HOUSE,
        behaviour=_find_house_chest,
        success=_chest_opened,
        frame_budget=400,
    )
)
register(
    Scenario(
        name="cross_castle_west",
        description="From the east door of the room west of the hall to its north door, "
        "which is down a staircase on the room's other layer",
        state="castle_west",
        behaviour=_cross_castle_west,
        success=link_within(376, 3144, 2, layer=1),
        frame_budget=1200,
    )
)
register(
    Scenario(
        name="climb_to_hall_landing",
        description="From the castle's front door up a staircase to the west door on the landing",
        state="castle_hall",
        behaviour=_climb_to_hall_landing,
        success=link_within(552, 3192, 2),
        frame_budget=900,
    )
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
