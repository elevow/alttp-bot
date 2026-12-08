"""The scenarios the bot is tested against. Later issues add one per behaviour."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from alttp_bot.combat import Fighter
from alttp_bot.config import load_config
from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import Facing, GameState
from alttp_bot.harness import Controller, Scenario
from alttp_bot.journey import Clearing, Traveller
from alttp_bot.memory_map import MODE_OVERWORLD, ROOM_ITEMS_TAKEN
from alttp_bot.movement import Mover, Outcome, Point, Turner
from alttp_bot.newgame import LINKS_HOUSE, game_mode
from alttp_bot.pathfinding import NavGrid, Navigator, Reach, Spot, sprite_boxes
from alttp_bot.rooms import RoomObjects, read_room
from alttp_bot.runlog import Trace
from alttp_bot.survival import HEART, Careful, Persistent
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Crossing, Entrances, Exit, ExitKind, find_exits
from alttp_bot.world import Blocked, Clear, WorldGraph, having, load_graph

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
    told = 0

    def controller(emulator: Emulator) -> Button:
        nonlocal navigator, after, told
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
        if navigator.reread:
            reader.invalidate()
        for recovery in navigator.recoveries[told:]:
            trace.event("stuck", what=recovery.what, at=list(recovery.at), why=recovery.why)
        told = len(navigator.recoveries)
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


@dataclass(frozen=True)
class Through:
    """One leg of a tour: which exit to take, and the place it should lead to."""

    kind: ExitKind
    arrives: str
    slot: int | None = None
    """For a door, its number in the room."""
    button: Button | None = None
    """For anything else, the direction Link walks to go through, if that matters."""
    at: Point | None = None
    """Where the exit is, when there are several of a kind and the nearest is not the one."""

    def choose(self, exits: Sequence[Exit]) -> Exit | None:
        """The first exit that fits, which is the quickest to get to."""
        for exit_ in exits:
            if exit_.kind is not self.kind:
                continue
            if self.slot not in (None, exit_.slot) or self.button not in (None, exit_.button):
                continue
            if self.at not in (None, exit_.at):
                continue
            return exit_
        return None


def touring(trace: Trace, legs: Sequence[Through | Clear]) -> Controller:
    """A controller that goes through one exit after another.

    Each leg's exit is found from what the room or area holds when Link gets
    there. Arriving anywhere but where the leg says raises, which fails the
    attempt. It reads the overworld's tiles and doorways from the ROM.
    """
    rom = load_config().rom_path
    reader, entrances = TileReader(OverworldTables.load(rom)), Entrances.load(rom)
    crossing: Crossing | None = None
    clearing: Clearing | None = None
    index = 0

    def controller(emulator: Emulator) -> Button:
        nonlocal crossing, clearing, index
        if index >= len(legs):
            trace.decide("the tour is over")
            return Button.NONE
        leg = legs[index]
        state = GameState.read(emulator)
        grid = reader.update(emulator, state)
        if crossing is None and clearing is None:
            if grid is None or not state.can_act:
                trace.decide("waiting to look for the way out")
                return Button.NONE
            link = state.link
            reach = NavGrid(grid).reach((link.x, link.y, link.layer))
            if isinstance(leg, Clear):
                clearing = Clearing(leg, reach)
                trace.set_goals(f"leg {index + 1} of {len(legs)}", f"clear the bush at {leg.block}")
        if clearing is not None:
            buttons = clearing.update(state, grid)
            if clearing.reread:
                reader.invalidate()
            trace.decide(clearing.reason)
            if clearing.done:
                if clearing.problem:
                    raise RuntimeError(f"leg {index + 1}: {clearing.problem}")
                clearing, index = None, index + 1
                reader.invalidate()  # the tiles under the bush have changed
            return buttons
        assert isinstance(leg, Through)
        if crossing is None:
            assert grid is not None
            room = read_room(emulator, state, grid) if state.is_indoors else None
            exit_ = leg.choose(find_exits(reach, state, room, entrances))
            if exit_ is None:
                raise RuntimeError(f"leg {index + 1}: no {leg.kind.value} to take from here")
            crossing = Crossing(exit_)
            trace.set_goals(f"leg {index + 1} of {len(legs)}: to {leg.arrives}", str(exit_))
        buttons = crossing.update(state, grid, sprite_boxes(state) if grid else ())
        if crossing.reread:
            reader.invalidate()
        trace.decide(crossing.reason)
        trace.overlay.target(crossing.exit.spot[0] + 8, crossing.exit.spot[1] + 16)
        if crossing.done:
            arrival = crossing.arrival(state)
            if not arrival.arrived or arrival.place != leg.arrives:
                raise RuntimeError(f"leg {index + 1}, meant for {leg.arrives}: {arrival}")
            crossing, index = None, index + 1
        return buttons

    return controller


def travelling(
    trace: Trace, goal: str, *, vanilla: bool = True, graph: WorldGraph | None = None
) -> Controller:
    """A controller that finds which region Link is in, plans a route to `goal` and follows it.

    The route is planned across the world graph from wherever the savestate
    starts. `vanilla` counts on what the unrandomized game gives on the way,
    which is right for a savestate of that game. A journey that ends anywhere
    but the goal raises, which fails the attempt, and what was done about being
    stuck is in the log as `stuck`, `retry`, `reroute` and `watchdog` events.
    """
    rom = load_config().rom_path
    reader, entrances = TileReader(OverworldTables.load(rom)), Entrances.load(rom)
    world = graph or load_graph()
    traveller: Traveller | None = None

    def controller(emulator: Emulator) -> Button:
        nonlocal traveller
        if traveller is None:
            state = GameState.read(emulator)
            grid = reader.update(emulator, state)
            if grid is None or not state.can_act:
                trace.decide("waiting to look round")
                return Button.NONE
            here = world.locate(state, grid)
            if here is None:
                raise RuntimeError(f"{state.location.name} is in no region of the graph")
            plan = world.route(here.key, goal, having(state), vanilla=vanilla)
            if isinstance(plan, Blocked):
                raise RuntimeError(str(plan))
            traveller = Traveller(world, plan, reader, entrances, trace=trace)
        buttons = traveller.update(emulator)
        edge = traveller.edge
        step = f"edge {traveller.taken + 1} of {len(traveller.edges)}: {edge}" if edge else "there"
        trace.set_goals(f"travel to {goal}", step)
        trace.decide(traveller.reason)
        if traveller.target is not None:
            trace.overlay.target(traveller.target[0] + 8, traveller.target[1] + 16)
        if traveller.problem:
            raise RuntimeError(traveller.problem)
        return buttons

    return controller


def fighting(trace: Trace, *, spin: bool = True) -> Controller:
    """A controller that fights every enemy in the room with the sword.

    A fight that ends with an enemy left, or with Link dead, raises, which
    fails the attempt. Swings and spins are in the log as `swing` and `spin`
    events, and health lost as `hurt`.
    """
    reader = TileReader(OverworldTables.load(load_config().rom_path))
    fighter = Fighter(spin=spin)
    counted = [0, 0, 0]

    def controller(emulator: Emulator) -> Button:
        state = GameState.read(emulator)
        buttons = fighter.update(state, reader.update(emulator, state))
        target = fighter.target
        trace.set_goals("kill every enemy in the room", f"the {target.name}" if target else "none")
        trace.decide(fighter.reason)
        now = [fighter.swings, fighter.spins, fighter.lost]
        for kind, before, after in zip(("swing", "spin", "hurt"), counted, now, strict=True):
            if after > before:
                trace.event(kind, total=after)
        counted[:] = now
        if target is not None and not fighter.done:
            trace.overlay.target(target.centre.x, target.centre.y)
        if fighter.problem:
            raise RuntimeError(fighter.problem)
        return buttons

    return controller


def carefully(trace: Trace, legs: Sequence[tuple[Point, str]], *, fight: bool = True) -> Controller:
    """A controller that takes one exit after another, keeping Link alive on the way.

    Each leg is where an exit is and the place it should lead to. It uses
    `Careful`: the way keeps clear of enemies, one standing in the only way is
    fought, and with health low hearts are looked for first. With `fight` off,
    a swing of the sword raises, which fails the attempt. What is chosen is in
    the log as `choice` events, health got back as `recovered`, and steps out
    of an enemy's way as `dodge`.
    """
    rom = load_config().rom_path
    reader, entrances = TileReader(OverworldTables.load(rom)), Entrances.load(rom)
    careful: Careful | None = None
    index = 0
    told = [0]

    def controller(emulator: Emulator) -> Button:
        nonlocal careful, index
        if index >= len(legs):
            trace.decide("there")
            return Button.NONE
        at, arrives = legs[index]
        state = GameState.read(emulator)
        grid = reader.update(emulator, state)
        if careful is None:
            if grid is None or not state.can_act:
                trace.decide("waiting to look for the way out")
                return Button.NONE
            link = state.link
            reach = NavGrid(grid).reach((link.x, link.y, link.layer))
            room = read_room(emulator, state, grid) if state.is_indoors else None
            exits = [each for each in find_exits(reach, state, room, entrances) if each.at == at]
            if not exits:
                raise RuntimeError(f"leg {index + 1}: no exit at {at} can be reached from here")
            careful = Careful(exits[0], fight=fight, room=room, trace=trace)
            told[0] = 0
            trace.set_goals(f"leg {index + 1} of {len(legs)}: to {arrives}, alive", str(exits[0]))
        buttons = careful.update(state, grid)
        if careful.reread:
            reader.invalidate()
        trace.decide(careful.reason)
        dodging = careful.wary.dodging
        if dodging is not None and (told[0] == 0 or careful.dodges - told[0] >= 30):
            trace.event("dodge", of=dodging.name, frames=careful.dodges)
            told[0] = careful.dodges
        if not fight and Button.B in buttons:
            raise RuntimeError("swung the sword in a crossing that was to be made without fighting")
        trace.overlay.target(careful.exit.spot[0] + 8, careful.exit.spot[1] + 16)
        if careful.done:
            arrival = careful.arrival(state)
            if not arrival.arrived or arrival.place != arrives:
                raise RuntimeError(f"leg {index + 1}, meant for {arrives}: {arrival}")
            careful, index = None, index + 1
        return buttons

    return controller


def persisting(trace: Trace, goal: str, *, die_first: bool = False) -> Controller:
    """A controller that travels to a region of the world graph, and carries on after dying.

    With `die_first`, Link stands still until something has killed him once,
    so that there is a death to carry on from. A `continued` event is logged
    when he is back in the game.
    """
    rom = load_config().rom_path
    reader, entrances = TileReader(OverworldTables.load(rom)), Entrances.load(rom)
    journey = Persistent(load_graph(), goal, reader, entrances, vanilla=True, trace=trace)

    def controller(emulator: Emulator) -> Button:
        buttons = journey.update(emulator)
        trace.set_goals(f"travel to {goal}", f"deaths so far: {journey.deaths}")
        trace.decide(journey.reason)
        if journey.problem:
            raise RuntimeError(journey.problem)
        if die_first and journey.deaths == 0:
            trace.decide("standing still until something kills Link")
            return Button.NONE
        return buttons

    return controller


def _recovered(emulator: Emulator) -> bool:
    state = GameState.read(emulator)
    return state.location.name == _CASTLE and state.can_act and state.link.health >= 2 * HEART


def no_enemy_left(emulator: Emulator) -> bool:
    """A success test: Link is alive and in control, and no enemy in the room is."""
    state = GameState.read(emulator)
    return state.can_act and state.link.health > 0 and not state.enemies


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


_HALL, _WEST, _EAST, _CASTLE = "room 0061", "room 0060", "room 0062", "overworld 1B"
CASTLE_TOUR = (
    Through(ExitKind.ENTRANCE, _HALL),  # in at the castle's front door
    Through(ExitKind.STAIRS, "room 0051"),  # up to the throne room
    Through(ExitKind.STAIRS, _HALL),
    Through(ExitKind.DOOR, _WEST, slot=3),  # off the landing
    Through(ExitKind.DOOR, _CASTLE, slot=3),  # out onto the castle wall
    Through(ExitKind.ENTRANCE, _WEST),  # and back in
    Through(ExitKind.DOOR, _HALL, slot=2),
    Through(ExitKind.DOOR, _EAST, slot=1),  # down off the landing and across the hall
    Through(ExitKind.DOOR, _HALL, slot=0),
    Through(ExitKind.DOOR, _EAST, slot=1),
    Through(ExitKind.DOOR, "room 0052", slot=1),
)


_HOUSE, _HOME, _PASSAGE = "room 0104", "overworld 2C", "room 0055"
TOUR = (
    Through(ExitKind.DOOR, _HOME),  # out of Link's house
    Through(ExitKind.EDGE, "overworld 2B", button=Button.LEFT),
    Through(ExitKind.EDGE, _HOME, button=Button.RIGHT),
    Through(ExitKind.ENTRANCE, _HOUSE),  # back in at his own door
    Through(ExitKind.DOOR, _HOME),
    Through(ExitKind.EDGE, _CASTLE, button=Button.UP),  # into the castle's large area
    Clear((2432, 1696)),  # the bush over the secret passage
    Through(ExitKind.HOLE, _PASSAGE),
    Through(ExitKind.DOOR, _CASTLE, slot=1),  # past the uncle and out into the garden
    Clear((2256, 1808), cut=True),  # a bush in the garden's hedge
    Through(ExitKind.ENTRANCE, _HALL, at=(2032, 1776)),  # the castle's front door
    Through(ExitKind.STAIRS, "room 0051"),  # up to the throne room
    Through(ExitKind.STAIRS, _HALL),
    Through(ExitKind.DOOR, _WEST, slot=0),
)


def _tour_castle(trace: Trace) -> Controller:
    return touring(trace, CASTLE_TOUR)


def _tour(trace: Trace) -> Controller:
    return touring(trace, TOUR)


def _in_place(name: str) -> Callable[[Emulator], bool]:
    def test(emulator: Emulator) -> bool:
        state = GameState.read(emulator)
        return state.location.name == name and state.can_act

    return test


def _travel_to_castle(trace: Trace) -> Controller:
    return travelling(trace, "castle_hall")


for _name, _state, _what, _budget in (
    ("fight_passage_guards", "castle_uncle", "the two knife guards in the castle's passage", 1500),
    ("fight_hall_guards", "castle_hall", "the three guards in the castle's hall", 2400),
    ("fight_courtyard_guards", "castle_door", "the three guards in the castle's courtyard", 2400),
    ("fight_throne_guards", "castle_throne", "the two blue guards in the throne room", 2400),
):
    register(
        Scenario(
            name=_name,
            description=f"Kill {_what} with the sword",
            state=_state,
            behaviour=fighting,
            success=no_enemy_left,
            frame_budget=_budget,
        )
    )
register(
    Scenario(
        name="sneak_through_hall",
        description="Cross the castle's hall past its three guards to the stairs at the far "
        "end, without swinging the sword",
        state="castle_hall",
        behaviour=lambda trace: carefully(trace, [((760, 3104), "room 0051")], fight=False),
        success=_in_place("room 0051"),
        frame_budget=1500,
    )
)
register(
    Scenario(
        name="careful_through_west",
        description="Through the room west of the hall to its south door, fighting the blue "
        "guard that stands on the only way",
        state="castle_west",
        behaviour=lambda trace: carefully(trace, [((384, 3552), _CASTLE)]),
        success=_in_place(_CASTLE),
        frame_budget=2400,
    )
)
register(
    Scenario(
        name="recover_on_the_way",
        description="From the throne room with a heart and a half, go out through the room "
        "west of the hall, getting health back from its pots on the way",
        state="castle_throne",
        behaviour=lambda trace: carefully(
            trace,
            [((760, 3016), _HALL), ((544, 3208), _WEST), ((384, 3552), _CASTLE)],
        ),
        success=_recovered,
        frame_budget=5000,
    )
)
register(
    Scenario(
        name="continue_after_death",
        description="Die in the throne room, continue from the game over menu, and travel on "
        "to the room west of the hall",
        state="castle_throne",
        behaviour=lambda trace: persisting(trace, "castle_west", die_first=True),
        success=_in_place(_WEST),
        frame_budget=4000,
    )
)
register(
    Scenario(
        name="travel_to_castle",
        description="Plan a route across the world graph from Link's bed into the castle's "
        "hall and follow it, getting unstuck or going another way as needed",
        state=LINKS_HOUSE,
        behaviour=_travel_to_castle,
        success=_in_place(_HALL),
        frame_budget=9000,
    )
)
register(
    Scenario(
        name="tour",
        description="Twelve exits in a row from Link's house to the castle: doors, area edges, "
        "his own doorway, the hole under the bush, the castle's front door and a staircase",
        state=LINKS_HOUSE,
        behaviour=_tour,
        success=_in_place(_WEST),  # the tour's last room, and it is in no other leg
        frame_budget=12000,
    )
)
register(
    Scenario(
        name="tour_castle",
        description="Eleven exits in a row round the castle: its front door, a staircase up "
        "and down, doors between rooms, out onto the wall and back in",
        state="castle_door",
        behaviour=_tour_castle,
        success=_in_place("room 0052"),  # the tour's last room, and it enters no other way
        frame_budget=7000,
    )
)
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
