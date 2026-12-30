"""Goals, and the executor that carries them out and recovers when one fails.

A `Goal` says what is wanted: a test of whether it is so, what has to hold
before it can be started, a budget of frames, and what to do when it fails. A
goal is reached either by one `Task`, which presses buttons, or by `parts`,
which are goals in turn. That makes a tree, worked out a level at a time and
only when a goal's turn comes, from the game as it is by then. It is a small
hierarchical task network. See docs/goals.md for why, and not a behaviour tree.

`Executor` holds the stack of goals in hand, from the whole errand down to the
task pressing buttons now. Once a frame it:

1. answers the game over menu if Link has died, and then plans again;
2. lets an `Interrupt` take over: a fight, or getting health back. The task
   in hand is dropped, and made afresh from where Link is afterwards;
3. plans again if Link is somewhere he was not meant to be;
4. gives the task in hand its frame, and deals with a goal that is done, has
   failed or has run out of budget.

Planning again means going back to the outermost goal and working its parts
out afresh. A part that is already so is passed over, so nothing is done twice.
"""

import enum
import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property

from alttp_bot import memory_map as mm
from alttp_bot.bosses import boss_for
from alttp_bot.catalogue import Category, sprite_name
from alttp_bot.combat import Fighter
from alttp_bot.control import step
from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import Facing, GameState, Screen, Sprite
from alttp_bot.interact import (
    Action,
    Approach,
    Buy,
    Drops,
    Lift,
    OpenChest,
    Pull,
    Shift,
    StepOn,
    Strike,
    Talk,
    pickups,
)
from alttp_bot.items import Dig, KnockDown, LightTorch, Read, WakeBird
from alttp_bot.journey import Traveller
from alttp_bot.movement import BUTTON
from alttp_bot.pathfinding import Costs, Navigator, sprite_boxes
from alttp_bot.recovery import Watchdog
from alttp_bot.rooms import (
    Chest,
    ObjectKind,
    RoomObject,
    RoomObjects,
    read_dungeon_items,
    read_room,
)
from alttp_bot.runlog import Trace
from alttp_bot.screens import SANCTUARY, Reload, SaveAndQuit
from alttp_bot.states import StateLibrary
from alttp_bot.survival import Careful, Continue, Forager, blocker, low
from alttp_bot.tactics import (
    LONG_FIGHTS,
    PASSED_BY,
    WOKEN_BY_TOUCH,
    Battle,
    Swat,
    Weapon,
    swordsman,
    weapon,
)
from alttp_bot.threat import Shelter, Wary, body, gap
from alttp_bot.tiles import TileGrid, TileReader
from alttp_bot.transitions import Entrances, Exit
from alttp_bot.world import (
    CHANGES,
    OLD_MAN_RESCUED,
    Blocked,
    Clear,
    Fighting,
    Lighting,
    Sheltering,
    Shifting,
    Step,
    Striking,
    Swatting,
    Treading,
    WorldGraph,
    doors_opened,
    having,
)

type Point = tuple[int, int]


@dataclass(frozen=True)
class Kit:
    """What goals need to read the game and find their way, made once for a run."""

    tiles: TileReader
    graph: WorldGraph | None = None
    entrances: Entrances | None = None
    vanilla: bool = False
    """Count on what the unrandomized game gives on the way. Right only for a
    savestate of that game."""


def changes(emulator: Emulator) -> frozenset[str]:
    """The changes to the world the game's save data keeps, as events of the graph."""
    flags = emulator.read(mm.OVERWORLD_FLAGS.address, mm.OVERWORLD_FLAGS.count)
    found = {name for name, (screen, bit) in CHANGES.items() if flags[screen] & bit}
    if emulator.read(mm.NPC_FLAGS.address, 1)[0] & mm.NPC_OLD_MAN:
        found.add(OLD_MAN_RESCUED)
    return frozenset(found)


class Look:
    """What the executor sees on one frame. Goals and tasks are handed it."""

    def __init__(
        self,
        emulator: Emulator,
        state: GameState,
        grid: TileGrid | None,
        kit: Kit,
        have: frozenset[str] = frozenset(),
    ) -> None:
        self.emulator = emulator
        self.state = state
        self.grid = grid
        self.kit = kit
        self.have = have
        """Events of the world graph that have happened on this run."""

    @property
    def ready(self) -> bool:
        """Whether the place can be read and Link moved: nothing is decided until then."""
        return self.grid is not None and self.state.can_act

    @property
    def place(self) -> str:
        return self.state.location.name

    @cached_property
    def room(self) -> RoomObjects | None:
        """The room's doors, chests and pots. None outdoors, or before it can be read."""
        if self.grid is None or not self.state.is_indoors:
            return None
        return read_room(self.emulator, self.state, self.grid)

    @cached_property
    def opened(self) -> frozenset[str]:
        """The events of the graph's locked doors that the game says are open for
        good. A file played again after a death or a reset has doors opened
        before, with their keys spent: the way through needs no key now."""
        graph = self.kit.graph
        if graph is None or not self.state.can_act:
            return frozenset()
        doors = doors_opened(self.emulator, self.state, graph.door_rooms().values())
        return graph.opened(doors)

    @cached_property
    def changed(self) -> frozenset[str]:
        """The changes to the world the game keeps for good, as events: the dam's
        floodgate opened (`CHANGES`), and the old man brought home, after which a
        file can be started at his home."""
        return changes(self.emulator) if self.state.can_act else frozenset()

    @property
    def events(self) -> frozenset[str]:
        """The events of the graph that have happened: on this run, doors opened
        on any, and changes to the world."""
        return self.have | self.opened | self.changed

    @property
    def held(self) -> frozenset[str]:
        """What a route can count on: what Link has, and the events."""
        return having(self.state) | self.events

    @property
    def keys(self) -> int:
        """The small keys Link holds, of the dungeon he is in: a route counts them,
        one to each locked door still shut."""
        return self.state.inventory.keys or 0

    def toward(self, goal: str) -> tuple[frozenset[str], int]:
        """What a route to the region `goal` can count on, and the small keys it
        counts. Outside every dungeon the game shows no keys, so a route into one
        counts that dungeon's keys and big key from the save data (issue 88): out
        of the Eastern Palace's north room by save and quit, Link still held the
        key he took there, and the walk back to its dark room needed it."""
        held, keys = self.held, self.keys
        graph = self.kit.graph
        if graph is None or self.state.location.dungeon is not None:
            return held, keys
        dungeon = graph.region(goal).dungeon
        if dungeon is None:
            return held, keys
        items = read_dungeon_items(self.emulator, dungeon)
        held = held - {"small_key", "big_key"}
        held |= {"small_key"} if items.small_keys else frozenset()
        held |= {"big_key"} if items.big_key else frozenset()
        return held, items.small_keys

    @cached_property
    def region(self) -> str | None:
        """The region of the world graph Link is in, if there is a graph and he is in one."""
        if self.kit.graph is None or self.grid is None:
            return None
        found = self.kit.graph.locate(self.state, self.grid)
        return found.key if found else None


# --- tasks: the things that press buttons ---


class Task:
    """One thing done with the controller. The classes below are the things.

    `update` is called once a frame and gives the buttons to hold. When `done`
    is set, `problem` says what went wrong, or is None.
    """

    roams = False
    """Whether it is meant to take Link from one place to another. If not, the
    executor takes a change of place as something having gone wrong."""
    yields = True
    """Whether an interrupt may take over from it."""

    def __init__(self) -> None:
        self.done = False
        self.problem: str | None = None
        self.reason = "starting"
        self.have: frozenset[str] = frozenset()
        """Events of the world graph it has seen happen."""
        self.shown: tuple[int, ...] = ()
        """Items it saw and did not take, by their ids."""

    @property
    def heading(self) -> Point | None:
        """Where Link is walking to, if it knows: an enemy in the way there is fought."""
        return None

    def _fail(self, problem: str) -> Button:
        self.done, self.problem, self.reason = True, problem, problem
        return Button.NONE

    def update(self, look: Look) -> Button:
        raise NotImplementedError


class Act(Task):
    """An `Action` on something in the room, or a fight, as a task."""

    def __init__(self, doing: Action | Fighter) -> None:
        super().__init__()
        self.doing = doing
        self.yields = not isinstance(doing, Fighter | Battle)

    @property
    def heading(self) -> Point | None:
        heading: Point | None = getattr(self.doing, "heading", None)
        return heading

    def update(self, look: Look) -> Button:
        buttons = self.doing.update(look.state, look.grid)
        if getattr(self.doing, "reread", False):
            look.kit.tiles.invalidate()
        self.reason = self.doing.reason
        if self.doing.done:
            self.done, self.problem = True, self.doing.problem
            look.kit.tiles.invalidate()  # whatever it did may have changed the tiles
        return buttons


class Go(Task):
    """Travels to a region of the world graph, from wherever Link is.

    The route is planned on the first frame and followed with a `Traveller`,
    which gets unstuck and goes another way by itself. Every exit is taken
    keeping clear of enemies. Fighting them and getting health back are left
    to the executor's interrupts, unless `alone` is set.
    """

    roams = True

    def __init__(self, region: str, *, alone: bool = False, trace: Trace | None = None) -> None:
        super().__init__()
        self.region = region
        self.alone = alone
        self.trace = trace
        self.traveller: Traveller | None = None

    @property
    def heading(self) -> Point | None:
        return self.traveller.target if self.traveller is not None else None

    def _cross(self, exit_: Exit, room: RoomObjects | None, costs: Costs | None) -> Careful:
        return Careful(
            exit_, fight=self.alone, forage=self.alone, room=room, trace=self.trace, costs=costs
        )

    def update(self, look: Look) -> Button:
        graph = look.kit.graph
        if graph is None:
            return self._fail("there is no world graph to find the way with")
        if self.traveller is None:
            if not look.ready:
                self.reason = "waiting to look round"
                return Button.NONE
            if look.region is None:
                return self._fail(f"{look.place} is in no region of the graph")
            held, keys = look.toward(self.region)
            plan = graph.route(look.region, self.region, held, vanilla=look.kit.vanilla, keys=keys)
            if isinstance(plan, Blocked):
                return self._fail(str(plan))
            self.traveller = Traveller(
                graph,
                plan,
                look.kit.tiles,
                look.kit.entrances,
                look.events,
                self.trace,
                self._cross,
            )
        buttons = self.traveller.update(look.emulator, look.state)
        self.reason = self.traveller.reason
        self.have = self.traveller.have
        # Not stopped to fight while an edge says to go on past the enemies, while
        # the sword is charged for a spin attack, or once the bird is called.
        on = self.traveller
        self.yields = not (on.passing or on.charging or on.calling)
        if self.traveller.done:
            self.done, self.problem = True, self.traveller.problem
        return buttons


class Forage(Task):
    """Gets health back from the hearts and pots of the room, as a task."""

    yields = False

    def __init__(self, forager: Forager, room: RoomObjects | None) -> None:
        super().__init__()
        self.forager = forager
        self.room = room

    def update(self, look: Look) -> Button:
        buttons = self.forager.update(look.state, look.grid, self.room)
        if self.forager.reread:
            look.kit.tiles.invalidate()
        self.reason = f"getting health back: {self.forager.reason}"
        self.done = self.forager.done
        if self.forager.wary is not None:
            self.forager.wary.look(look.state, look.grid)
            return self.forager.wary.steer(look.state, look.grid, buttons)
        return buttons


class Shelters(Task):
    """Crosses a hall of thrown things from refuge to refuge, as a task in the room
    before a check (see `threat.Shelter`).

    Link starts from the refuge nearest him, so coming into the hall from its far
    end he does not walk back down it first.
    """

    yields = False  # an interrupt would walk him out into the lanes

    def __init__(self, sheltering: Sheltering) -> None:
        super().__init__()
        self.sheltering = sheltering
        self.shelter: Shelter | None = None

    def update(self, look: Look) -> Button:
        if self.shelter is None:
            link = look.state.link
            refuges = self.sheltering.refuges
            nearest = min(
                range(len(refuges)),
                key=lambda index: abs(refuges[index][0] - link.x) + abs(refuges[index][1] - link.y),
            )
            self.shelter = Shelter(refuges[nearest:], self.sheltering.lanes)
        buttons = self.shelter.update(look.state, look.grid)
        self.reason = self.shelter.reason
        if self.shelter.done:
            self.done, self.problem = True, self.shelter.problem
            look.kit.tiles.invalidate()
        return buttons


def nearest_start(look: Look, region: str) -> tuple[int, int] | None:
    """Where a file loaded again is best started for a region of the graph, as the
    line of the game's question, and the frames from quitting to that region. None
    if Link cannot start anywhere there is a way from, as with someone following."""
    graph = look.kit.graph
    if graph is None:
        return None
    held = having(look.state) | look.have | changes(look.emulator)
    ways = []
    for restart in graph.starts(look.region, held):
        plan = graph.route(restart.target, region, held, vanilla=look.kit.vanilla)
        if not isinstance(plan, Blocked):
            ways.append((restart.frames + plan.frames, restart.slot or 0))
    if not ways:
        return None
    frames, start = min(ways)
    return start, frames


class Restart(Task):
    """Saves and quits, and loads the file again to start at one of the game's
    starts: a way to get health back, as the game gives it with the file."""

    roams = True
    yields = False

    def __init__(self, start: int) -> None:
        super().__init__()
        self._quitting = SaveAndQuit(start)

    def update(self, look: Look) -> Button:
        buttons = self._quitting.update(look.emulator, look.state)
        self.reason = self._quitting.reason
        if self._quitting.done:
            self.done, self.problem = True, self._quitting.problem
            look.kit.tiles.invalidate()
        return buttons


class Revive(Task):
    """Answers the game over menu and waits to be back in the game, as a task.

    With `sanctuary`, it saves and quits, loads the same file again from the
    title screen, and starts at the sanctuary, or at `start`: save and continue
    would put Link back at his house, far from the middle of the world. A fairy
    in a bottle brings him back with no menu, and he goes on from where he fell.
    """

    roams = True
    yields = False

    def __init__(self, sanctuary: bool = False, start: int = SANCTUARY) -> None:
        super().__init__()
        self._continue = Continue(quit=sanctuary)
        self._reload = Reload(start)

    def update(self, look: Look) -> Button:
        state = look.state
        if not self._continue.done:
            quitting = self._continue.quit and state.screen is Screen.GAME_OVER
            cursor = mm.GAME_OVER_CURSOR.read(look.emulator) if quitting else 0
            buttons = self._continue.update(state, cursor)
            self.reason = self._continue.reason
            back = self._continue.revived or not self._continue.quit
            if self._continue.done and (self._continue.problem or back):
                self.done, self.problem = True, self._continue.problem
            return buttons
        buttons = self._reload.update(look.emulator, state)
        self.reason = self._reload.reason
        if self._reload.done:
            self.done, self.problem = True, self._reload.problem
        return buttons


class Then(Task):
    """Tasks done one after another. The first that fails ends it with its problem."""

    def __init__(self, *tasks: Task) -> None:
        super().__init__()
        self.tasks = list(tasks)
        self.roams = any(task.roams for task in tasks)
        self.yields = all(task.yields for task in tasks)

    @property
    def heading(self) -> Point | None:
        return self.tasks[0].heading if self.tasks else None

    def update(self, look: Look) -> Button:
        task = self.tasks[0]
        buttons = task.update(look)
        self.reason, self.have = task.reason, self.have | task.have
        if task.done:
            if task.problem is not None:
                self.done, self.problem = True, task.problem
            else:
                self.tasks.pop(0)
                self.done = not self.tasks
        return buttons


class Later(Task):
    """A task made only when its turn comes, from how things are then: as a
    chest that shows only once what is done before it is done."""

    def __init__(self, make: Callable[[Look], Task]) -> None:
        super().__init__()
        self.make = make
        self.task: Task | None = None

    @property
    def heading(self) -> Point | None:
        return self.task.heading if self.task is not None else None

    def update(self, look: Look) -> Button:
        if self.task is None:
            self.task = self.make(look)
        buttons = self.task.update(look)
        self.reason, self.have = self.task.reason, self.have | self.task.have
        if self.task.done:
            self.done, self.problem = True, self.task.problem
        return buttons


class Fault(Task):
    """Another task, made to fail after so many frames. It is for testing recovery."""

    def __init__(
        self, task: Task, after: int, problem: str = "a failure put in on purpose"
    ) -> None:
        super().__init__()
        self.task = task
        self.roams, self.yields = task.roams, task.yields
        self._left = after
        self._problem = problem

    @property
    def heading(self) -> Point | None:
        return self.task.heading

    def update(self, look: Look) -> Button:
        if self._left <= 0 and look.ready:
            return self._fail(self._problem)
        self._left -= 1
        buttons = self.task.update(look)
        self.reason, self.have = self.task.reason, self.task.have
        if self.task.done:
            self.done, self.problem = True, self.task.problem
        return buttons


# --- goals ---


class Handling(enum.Enum):
    """What to do about a goal that has failed."""

    RETRY = "try it again"
    """Start the goal afresh. With parts, they are worked out again from where Link is."""
    REPLAN = "plan again from the top"
    SKIP = "go on without it"
    FAIL = "give it up"
    """The goal it is a part of fails in turn."""


type Handler = Callable[[Look, str, int], Handling]
"""Given the look, what went wrong and how many times the goal has now failed."""


@dataclass(frozen=True)
class Goal:
    """Something wanted, and how to bring it about. Give it `task` or `parts`, not both.

    A goal whose `met` is already true when its turn comes is passed over. One
    whose task or parts have finished, but whose `met` is still false, has
    failed. Without `met`, finishing is all that is asked.
    """

    name: str
    """What shows in the goal stack. A `lasting` goal's name must be its own."""
    task: Callable[[Look], Task] | None = None
    """Makes the task that brings it about, from the game as it is when its turn comes."""
    parts: Callable[[Look], Sequence["Goal"]] | Sequence["Goal"] | None = None
    """The goals that bring it about, in order, or what works them out."""
    met: Callable[[Look], bool] | None = None
    """The test of success."""
    needs: Callable[[Look], str | None] | None = None
    """The precondition: what stops it being started, or None if nothing does."""
    budget: int = 3600
    """Frames one try may take, its parts included. Frames an interrupt takes do not count."""
    tries: int = 2
    """Times it may be tried in all before it is given up."""
    on_fail: Handler | None = None
    """The failure handler. Left out, the goal is tried again while it has tries left."""
    lasting: bool = False
    """Whether having done it once is enough for the rest of the run: an opened
    chest stays opened. A goal that is not lasting is tested each time, and is
    taken to be there to set up the lasting ones after it."""
    anywhere: bool = False
    """Whether it can be started, and tested, while Link cannot be moved: on
    the title screen, say. Any other goal waits until he can."""

    def __post_init__(self) -> None:
        if (self.task is None) == (self.parts is None):
            raise ValueError(f"goal {self.name!r} needs a task or parts, and not both")
        if self.budget < 1 or self.tries < 1:
            raise ValueError(f"goal {self.name!r} needs a budget and at least one try")


def _default(look: Look, problem: str, failures: int) -> Handling:
    return Handling.RETRY


def go_to(graph: WorldGraph, region: str, *, budget: int = 9000, tries: int = 2) -> Goal:
    """Be in a region of the world graph."""
    return Goal(
        f"go to {graph.region(region).name}",
        task=lambda look: Go(region),
        met=lambda look: look.region == region,
        budget=budget,
        tries=tries,
    )


APPROACHES = {
    ("room 0012", 0): Approach(via=((1272, 640), (1242, 640)), shift=-6),
    ("room 0075", 0): Approach(via=((2936, 3760),)),
}
"""Set ways to chests, by place and slot. The sanctuary's priest stands just
below and right of its chest, and does not move: the quickest way cuts in
beside him and is stopped. Link goes straight down past him, left, and up to
the chest from a little left of its middle, clear of him. The Desert Palace's big key
chest is between two walls that cannons slide along: standing aside from their
shots he never gets there, and straight up the middle none meets him."""


def pot_below(room: RoomObjects, chest: Chest) -> RoomObject | None:
    """A pot standing where Link has to be to open a chest, as in the tavern's back room.

    Only a pot on the chest's own layer: one on the floor under a bridge beside
    it is not in the way (the Eastern Palace's map chest)."""
    x, y, width, height = chest.box
    stand = (x + (width - 16) // 2, y + height, 16, 16)
    for thing in room.objects:
        tx, ty, tw, th = thing.box
        if (
            thing.present
            and thing.kind is ObjectKind.POT
            and min(thing.layer, 1) == min(chest.layer, 1)
            and tx < stand[0] + stand[2]
            and stand[0] < tx + tw
            and ty < stand[1] + stand[3]
            and stand[1] < ty + th
        ):
            return thing
    return None


_FIRST = 3600
"""Frames more for a chest with things to do first: a fight takes most of them."""


class Lights(Task):
    """Lights torches of the room, by their numbers, until all of them burn at once.
    One that has gone out meanwhile is lit again, so many times in all."""

    def __init__(self, torches: Sequence[int]) -> None:
        super().__init__()
        self.torches = tuple(torches)
        self._left = 3 * len(self.torches)
        self._one: LightTorch | None = None

    def update(self, look: Look) -> Button:
        if self._one is None:
            if look.room is None or look.grid is None:
                self.reason = "waiting to see the torches"
                return Button.NONE
            dark = [torch for torch in look.room.torches if torch.slot in self.torches]
            dark = [torch for torch in dark if not torch.lit]
            if not dark:
                self.done, self.reason = True, "all the torches burn"
                return Button.NONE
            if not self._left:
                return self._fail("the torches went out before the last was lit")
            self._left -= 1
            first = min(dark, key=lambda torch: self.torches.index(torch.slot))
            self._one = LightTorch(first)
        buttons = self._one.update(look.state, look.grid)
        if self._one.reread:
            look.kit.tiles.invalidate()
        self.reason = self._one.reason
        if self._one.done:
            problem, lit = self._one.problem, self._one.lit
            self._one = None
            look.kit.tiles.invalidate()
            if problem is not None and not lit and not self._left:
                return self._fail(problem)
        return buttons


_ENOUGH = 1200  # frames to fight those that need not all die


class Spared(Task):
    """A fight that may leave an enemy alive, as one in a gap in the Tower of Hera's
    room of torches that jumps back from every swing."""

    def __init__(self, fight: Task) -> None:
        super().__init__()
        self.fight = fight
        self.yields = fight.yields

    @property
    def heading(self) -> Point | None:
        return self.fight.heading

    def update(self, look: Look) -> Button:
        buttons = self.fight.update(look)
        self.done, self.reason = self.fight.done, self.fight.reason
        if self.fight.problem is not None:
            self.reason = f"{self.fight.problem}, and going on"
        return buttons


def step_task(step: Step) -> Task:
    """A thing to do first, as the graph names it, as a task in the room: a pot
    to lift, something to push or pull, a crystal switch to strike, torches to
    light, or a fight."""
    if isinstance(step, Clear):
        return Act(Lift(step.block, cut=step.cut, gone=True))
    if isinstance(step, Shifting):
        way = next(facing for facing, button in BUTTON.items() if button is step.way)
        return Act(Shift(step.at, way, pull=step.pull, far=step.far, rest=step.rest))
    if isinstance(step, Fighting):
        within = step.within
        wanted = None
        if within is not None:

            def wanted(sprite: Sprite) -> bool:
                return gap(sprite.box, within) == 0

        if not step.every:
            return Spared(Act(Battle(wanted, areas=step.areas, timeout=_ENOUGH)))
        return Act(Battle(wanted, areas=step.areas))
    if isinstance(step, Striking):
        return Act(Strike(step.at, step.up))
    if isinstance(step, Swatting):
        return Act(Swat(step.stands))
    if isinstance(step, Lighting):
        return Lights(step.torches)
    if isinstance(step, Sheltering):
        return Shelters(step)
    if isinstance(step, Treading):
        return Act(StepOn(step.tile))
    raise ValueError(f"{type(step).__name__} is not done in a room before a check")


def open_chest(
    graph: WorldGraph,
    region: str,
    slot: int = 0,
    *,
    fault: int | None = None,
    first: Sequence[Step] = (),
) -> Goal:
    """Open a chest of the room a region is in. What it gives is read from the game.

    A pot standing below the chest, where Link opens it from, is lifted first.
    `first` are things to do in the room before the chest shows, as in the
    Eastern Palace's big key room, where it shows once the enemies are dead and
    Link stands on the switch under a pot. With `fault`, the first try is made
    to fail after that many frames.
    """
    place = graph.region(region).place
    made = [0]

    def chest(look: Look) -> Task:
        room = look.room
        assert room is not None
        chosen = next(each for each in room.chests if each.slot == slot)
        task: Task = Act(OpenChest(chosen, approach=APPROACHES.get((place, slot))))
        pot = pot_below(room, chosen)
        if pot is not None:
            spot = (pot.position.x, pot.position.y)
            task = Then(Act(Lift(spot, pot.layer, name="the pot below the chest")), task)
        made[0] += 1
        return Fault(task, fault) if fault is not None and made[0] == 1 else task

    def before(look: Look) -> Task:
        return Then(*(step_task(each) for each in first), Later(chest))

    def needs(look: Look) -> str | None:
        if look.place != place:
            return f"Link is in {look.place}, not {place}"
        room = look.room
        if room is None or not any(each.slot == slot for each in room.chests):
            return f"there is no chest {slot} here"
        return None

    return Goal(
        f"open chest {slot} in {graph.region(region).name}",
        task=before if first else chest,
        met=lambda look: look.place == place and look.state.room.chest_opened(slot),
        needs=needs,
        budget=1200 + (_FIRST if first else 0),
        tries=3,
        lasting=True,
    )


def _people(look: Look) -> list[Sprite]:
    return [sprite for sprite in look.state.sprites if sprite.category is Category.NEUTRAL]


class Meet(Task):
    """Talks to someone of a sprite kind, walking toward where they stand first if
    they are not in sight: out of doors, people are put in the game only once
    the screen comes near them."""

    def __init__(
        self, person: int, stands: Point | None = None, faces: Facing | None = None
    ) -> None:
        super().__init__()
        self.person = person
        self.stands = stands
        self.faces = faces
        self.who = f"the {sprite_name(person)}"
        self.talk: Act | None = None
        self.navigator: Navigator | None = None

    @property
    def heading(self) -> Point | None:
        return self.talk.heading if self.talk is not None else self.stands

    def update(self, look: Look) -> Button:
        if self.talk is None:
            found = [each for each in _people(look) if each.kind == self.person]
            if found:
                self.talk = Act(Talk(found[0].slot, facing=self.faces, near=self.stands))
            elif self.stands is None:
                return self._fail(f"{self.who} is not here")
            elif look.grid is None or not look.state.can_act:
                self.reason = f"waiting to look for {self.who}"
                return Button.NONE
            else:
                if self.navigator is None:
                    self.navigator = Navigator(self.stands)
                buttons = self.navigator.update(look.state, look.grid, sprite_boxes(look.state))
                if self.navigator.reread:
                    look.kit.tiles.invalidate()
                if self.navigator.done:
                    x, y = self.stands
                    return self._fail(f"{self.who} was not in sight on the way to ({x},{y})")
                self.reason = f"looking for {self.who}: {self.navigator.reason}"
                return buttons
        buttons = self.talk.update(look)
        self.reason = self.talk.reason
        if self.talk.done:
            self.done, self.problem = True, self.talk.problem
        return buttons


def talk_to(
    graph: WorldGraph,
    region: str,
    person: int | None = None,
    stands: Point | None = None,
    faces: str | None = None,
) -> Goal:
    """Talk to whoever is in the room a region is in, to the end of what they say.

    With `person`, a sprite kind, talk to one of that kind, where others are
    about: the bottle merchant among Kakariko's townsfolk. With `stands` too,
    Link walks toward where they stand until they are in sight. With `faces`,
    up, down, left or right, Link talks to them facing that way only: the man in
    the cave on the lake's south shore answers only from below. A question is
    answered with the choice the game puts first, which buys what is for sale.
    What they give, if anything, is read from the game.
    """
    place = graph.region(region).place
    facing = Facing[faces.upper()] if faces is not None else None

    def needs(look: Look) -> str | None:
        if look.place != place:
            return f"Link is in {look.place}, not {place}"
        return None if person is not None or _people(look) else "there is nobody here to talk to"

    def task(look: Look) -> Task:
        if person is None:
            return Act(Talk(_people(look)[0].slot, facing=facing))
        return Meet(person, stands, facing)

    who = "whoever is" if person is None else f"the {sprite_name(person)}"
    return Goal(
        f"talk to {who} in {graph.region(region).name}",
        task=task,
        needs=needs,
        budget=2400 if stands is None else 6000,  # King Zora is a long wade away
        tries=3,
        lasting=True,
    )


class Escort(Task):
    """Sees someone home: talks to them so that they follow Link, walks toward a
    region with them behind him, and has what they give. The old man gives it on
    the mountain, a little before his door.

    A hit parts them from Link. They stand where they were, and Link goes back
    and talks to them again. It is worked out from the game on each frame, so a
    fight on the way, after which the task is made afresh, loses nothing.
    """

    roams = True

    def __init__(self, person: int, follower: int, region: str) -> None:
        super().__init__()
        self.person = person
        """The sprite kind they are while they stand by themselves."""
        self.follower = follower
        """Their number in `FOLLOWER` while they follow Link."""
        self.region = region
        """Where they are to be brought."""
        self.who = f"the {sprite_name(person)}"
        self._part: Go | Meet | None = None
        self._frames = 0
        self._given = False

    @property
    def heading(self) -> Point | None:
        return self._part.heading if self._part is not None else None

    def update(self, look: Look) -> Button:
        self._frames += 1
        following = look.state.follower == self.follower
        meeting = isinstance(self._part, Meet)
        if any(thing.kind == mm.ITEM_RECEIPT for thing in look.state.ancillae):
            self._given = True
        if look.state.screen is Screen.DIALOG and not meeting:
            # What they say on the way, on being parted from Link, and at the end.
            self.reason = f"listening to {self.who}"
            return Button.A if self._frames % sum(_TAP) < _TAP[0] else Button.NONE
        if not look.ready:
            if self._part is None:
                self.reason = f"waiting on {self.who}"
                return Button.NONE
        elif self._given:
            self.done, self.reason = True, f"brought {self.who} home"
            return Button.NONE
        elif following and not isinstance(self._part, Go):
            self._part = Go(self.region)
        elif not following and not meeting:
            self._part = Meet(self.person)
        assert self._part is not None
        buttons = self._part.update(look)
        self.reason, self.have = self._part.reason, self.have | self._part.have
        # A fight taken up once they have given it would lose that they have.
        self.yields = self._part.yields and not self._given
        if self._part.done:
            problem = self._part.problem
            self._part = None
            if problem is not None:
                return self._fail(problem)
        return buttons


def escort(graph: WorldGraph, region: str, person: int, follower: int, home: str) -> Goal:
    """Bring someone in the room a region is in home to another region: the old man
    of the dark cave up Death Mountain. What they give for it is read from the game."""
    there = graph.region(home)
    return Goal(
        f"bring the {sprite_name(person)} to {there.name}",
        task=lambda look: Escort(person, follower, home),
        budget=15000,
        tries=3,
        lasting=True,
    )


class Chain(Task):
    """Several tasks, one after another. It fails with the first that fails."""

    def __init__(self, *tasks: Task) -> None:
        super().__init__()
        self.tasks = list(tasks)
        self.roams = any(task.roams for task in tasks)
        self.yields = all(task.yields for task in tasks)

    @property
    def heading(self) -> Point | None:
        return self.tasks[0].heading if self.tasks else None

    def update(self, look: Look) -> Button:
        while self.tasks:
            task = self.tasks[0]
            if not task.done:
                buttons = task.update(look)
                self.reason, self.have = task.reason, self.have | task.have
                return buttons
            if task.problem:
                return self._fail(task.problem)
            self.tasks.pop(0)
        self.done = True
        return Button.NONE


def clear_room(graph: WorldGraph, region: str) -> Goal:
    """Fight what is in the room a region is in, and pick up what it leaves.

    What it leaves, a key say, is read from the game. Enemies the tactics say
    to keep away from are left alone.
    """
    place = graph.region(region).place

    def needs(look: Look) -> str | None:
        return None if look.place == place else f"Link is in {look.place}, not {place}"

    return Goal(
        f"fight what is in {graph.region(region).name} and pick up what it leaves",
        task=lambda look: Chain(Act(Battle()), Act(Drops())),
        needs=needs,
        budget=6000,
        tries=3,
        lasting=True,
    )


class Beat(Task):
    """Beats the boss of a room, takes what it leaves, and takes the prize.

    The fight is an action of its own (see `bosses`). What the boss leaves, an
    item standing where its heart container was, is picked up. Then the prize
    comes down, a pendant or a crystal: taking it plays a scene and takes Link
    out of the dungeon, which is the end. A boss beaten before leaves nothing
    to fight, and the rest goes on as after a win.
    """

    roams = True  # the prize takes Link out of the dungeon
    yields = False  # nothing is to be gone after in the middle of a boss fight

    def __init__(self, fight: Action, place: str) -> None:
        super().__init__()
        self.fight = fight
        self.place = place
        self.drops = Drops(wait=_PRIZE_WAIT, ignore=FAIRIES)
        self._waited = 0
        self._to_prize: Navigator | None = None

    def update(self, look: Look) -> Button:
        if look.place != self.place and look.ready:
            if not self.fight.done:
                # As off the edge of Moldorm's floor, down to the one below.
                return self._fail(f"Link is out of {self.place}, and the boss is not beaten")
            if look.state.location.dungeon is not None:
                # The prize would have put him outside. He fell before he had it, and
                # it comes down again once he is back.
                return self._fail(f"{PRIZE_LEFT} in {self.place}")
            # Out of the boss's room: the prize was taken, and the scene has played.
            self.done, self.reason = True, f"out of {self.place} with the prize"
            return Button.NONE
        if not self.fight.done:
            buttons = self.fight.update(look.state, look.grid)
            if getattr(self.fight, "reread", False):
                look.kit.tiles.invalidate()
            self.reason = self.fight.reason
            if self.fight.done and self.fight.problem:
                return self._fail(self.fight.problem)
            return buttons
        if look.state.screen is not Screen.PLAY and look.state.screen is not Screen.DIALOG:
            self.reason = "watching the prize be won"
            return Button.NONE
        if not self.drops.done:
            buttons = self.drops.update(look.state, look.grid)
            self.reason = f"taking what the boss left: {self.drops.reason}"
            if self.drops.reread:
                look.kit.tiles.invalidate()
            return buttons
        prize = next((thing for thing in look.state.ancillae if thing.kind == PRIZE), None)
        if prize is not None and look.grid is not None:
            # The pendant or crystal is drawn as an ancilla, not a sprite, so it is
            # walked onto: its position is its top left, as Link's is. Ten pixels above
            # that it is taken, and twelve it is not, so stop well onto it.
            spot = (prize.position.x, prize.position.y - 4)
            if self._to_prize is None or self._to_prize.goal != spot:
                self._to_prize = Navigator(spot, look.state.link.layer, tolerance=2)
            buttons = self._to_prize.update(look.state, look.grid, sprite_boxes(look.state))
            self.reason = f"going to take the prize: {self._to_prize.reason}"
            if self._to_prize.reread:
                look.kit.tiles.invalidate()
            if self._to_prize.done:
                self._to_prize = None
            return buttons
        # Everything that lies here is taken, and Link is still in the room: the
        # prize may be yet to come down, so look again.
        self._waited += 1
        if self._waited > _PRIZE_WAIT * 4:
            return self._fail("no prize came after the boss")
        self.drops = Drops(wait=_PRIZE_WAIT, ignore=FAIRIES)
        return Button.NONE


PRIZE_LEFT = "the boss is beaten, but the prize was left"
_PRIZE_WAIT = 120  # frames to wait for something more to come down after the boss
PRIZE = 0x29
"""The ancilla a pendant or a crystal is, lying in the boss's room once what the
boss left has been taken ("milestone item receipt"). Taking it plays the scene
of the prize won (`MODE_PENDANT_WON`), and puts Link outside the dungeon."""


def beat_boss(graph: WorldGraph, region: str) -> Goal:
    """Beat the boss in the room a region is in, take what it leaves, and take
    the prize, which takes Link out of the dungeon."""
    place = graph.region(region).place

    def needs(look: Look) -> str | None:
        if look.place != place:
            return f"Link is in {look.place}, not {place}"
        if boss_for(look.state.location.room) is None:
            return f"the bot does not know how to beat the boss of {place}"
        return None

    def task(look: Look) -> Task:
        fight = boss_for(look.state.location.room)
        assert fight is not None
        return Beat(fight, place)

    return Goal(
        f"beat the boss in {graph.region(region).name}",
        task=task,
        needs=needs,
        budget=20000,
        tries=2,
        lasting=True,
    )


_CORRECT_SWITCH = 0x04  # the sprite of the lever that does what a room's levers are for


def pull_switch(graph: WorldGraph, region: str) -> Goal:
    """Pull the lever in the room a region is in that the game calls the correct
    pull switch, as the one in the dam that opens the floodgate."""
    place = graph.region(region).place

    def lever(look: Look) -> Sprite | None:
        return next((s for s in look.state.sprites if s.kind == _CORRECT_SWITCH), None)

    def needs(look: Look) -> str | None:
        if look.place != place:
            return f"Link is in {look.place}, not {place}"
        return None if lever(look) is not None else "there is no lever here to pull"

    def task(look: Look) -> Task:
        found = lever(look)
        assert found is not None
        return Act(Pull(found.slot))

    return Goal(
        f"pull the lever in {graph.region(region).name}",
        task=task,
        needs=needs,
        budget=1800,
        tries=2,
        lasting=True,
    )


SHOP_BOMBS = (8112, 9112)
"""Where Link stands in Kakariko's shop to buy its ten bombs: below them on the
counter, the right-hand of its three things. Read in the game (issue 62)."""
BOMBS_PRICE = 50


def buy_bombs(graph: WorldGraph, region: str) -> Goal:
    """Buy the ten bombs on the counter of the shop a region is in.

    The game takes the price even when Link's bombs are full and gives none, so
    he buys only with room for them; the collect loop asks for this only when
    he holds fewer than the cracked walls ahead want.
    """
    place = graph.region(region).place

    def needs(look: Look) -> str | None:
        if look.place != place:
            return f"Link is in {look.place}, not {place}"
        if look.state.inventory.rupees < BOMBS_PRICE:
            return f"Link holds {look.state.inventory.rupees} rupees, not {BOMBS_PRICE}"
        return None

    return Goal(
        f"buy bombs in {graph.region(region).name}",
        task=lambda look: Act(Buy(SHOP_BOMBS, BOMBS_PRICE, "bombs")),
        needs=needs,
        budget=1800,
        tries=2,
        lasting=True,
    )


FAIRIES = frozenset({0xE3})  # the sprite of a fairy
FAIRY = 6
"""A bottle's contents when it holds a fairy, which brings Link back when he dies."""


class Spot(Task):
    """Walks toward where an item stands until it is in sight. Out of doors, it is
    put in the game only once the picture comes near it, and taken out again when
    the picture is far away."""

    def __init__(self, stands: Point) -> None:
        super().__init__()
        self.stands = stands
        self.navigator = Navigator(stands)

    @property
    def heading(self) -> Point | None:
        return self.stands

    def update(self, look: Look) -> Button:
        if look.grid is None or not look.state.can_act:
            self.reason = "waiting to look for what lies here"
            return Button.NONE
        x, y = self.stands
        if any(
            max(abs(sprite.position.x - x), abs(sprite.position.y - y)) <= _BESIDE
            for sprite in pickups(look.state)
        ):
            self.done, self.reason = True, "what lies here is in sight"
            return Button.NONE
        buttons = self.navigator.update(look.state, look.grid, sprite_boxes(look.state))
        if self.navigator.reread:
            look.kit.tiles.invalidate()
        if self.navigator.done:
            return self._fail(f"nothing was in sight on the way to ({x},{y})")
        self.reason = f"looking for what lies here: {self.navigator.reason}"
        return buttons


class Taking(Task):
    """Another task, to pick up a thing. If that fails but Link has more keys than
    the `keys` he had before, he walked over it on the way, in a fight say, and it
    was had."""

    def __init__(self, task: Task, keys: int) -> None:
        super().__init__()
        self.task = task
        self.roams = task.roams
        self.keys = keys

    @property
    def heading(self) -> Point | None:
        return self.task.heading

    def update(self, look: Look) -> Button:
        buttons = self.task.update(look)
        self.reason, self.have = self.task.reason, self.task.have
        self.yields = self.task.yields
        if self.task.done:
            self.done = True
            had = (look.state.inventory.keys or 0) > self.keys
            self.problem = None if had else self.task.problem
        return buttons


_BESIDE = 16  # how far from its spot an item may be and still be the one that stands there


def pick_up(
    graph: WorldGraph, region: str, stands: Point | None = None, first: Sequence[Step] = ()
) -> Goal:
    """Pick up what lies in the room a region is in: an item left standing there.

    What it was is read from the game. Something that cannot be walked to is
    left, and the goal fails, so that the check is tried again or given up. It
    fails too if nothing lay there. With `stands`, Link walks toward that spot
    until the item is in sight. `first` are things to do in the room before it can
    be got to, as for `open_chest`.
    Fairies are let be: they fly about, and the cave under the lumberjacks'
    tree has four.
    """
    place = graph.region(region).place
    keys: list[int] = []

    def needs(look: Look) -> str | None:
        return None if look.place == place else f"Link is in {look.place}, not {place}"

    def task(look: Look) -> Task:
        taking: Task = Act(Drops(strict=True, some=True, ignore=FAIRIES))
        if stands is not None:
            taking = Chain(Spot(stands), taking)
        if first:
            taking = Then(*(step_task(each) for each in first), taking)
        if not keys:  # an interrupt has the task made afresh: what he had first counts
            keys.append(look.state.inventory.keys or 0)
        return Taking(taking, keys[0])

    return Goal(
        f"pick up what lies in {graph.region(region).name}",
        task=task,
        needs=needs,
        budget=3000 + (_FIRST if first else 0),
        tries=2,
        lasting=True,
    )


def dig_up(graph: WorldGraph, region: str, stands: Point, faces: str) -> Goal:
    """Dig with the shovel where something is buried, and pick up what comes up.

    `stands` and `faces` say where Link stands to dig, and which way he faces.
    """
    place = graph.region(region).place

    def needs(look: Look) -> str | None:
        return None if look.place == place else f"Link is in {look.place}, not {place}"

    return Goal(
        f"dig in {graph.region(region).name}",
        task=lambda look: Act(Dig(stands, Facing[faces.upper()])),
        needs=needs,
        budget=3000,
        tries=2,
        lasting=True,
    )


def wake_bird(graph: WorldGraph, region: str) -> Goal:
    """Play the flute to the weathervane in Kakariko, so that it calls the bird from
    then on, and Link can fly (`world.WorldGraph.flights`)."""
    place = graph.region(region).place

    def needs(look: Look) -> str | None:
        if look.place != place:
            return f"Link is in {look.place}, not {place}"
        return None if look.state.inventory.flute else "Link has no flute"

    return Goal(
        "wake the bird in the weathervane",
        task=lambda look: Act(WakeBird()),
        needs=needs,
        met=lambda look: look.state.inventory.flute == mm.FLUTE_BIRD,
        budget=6000,
        tries=2,
        lasting=True,
    )


def read_tablet(graph: WorldGraph, region: str, stands: Point, faces: str) -> Goal:
    """Read a stone tablet with the book, and take what it gives. `stands` and
    `faces` say where Link stands to read it, and which way he faces."""
    place = graph.region(region).place

    def needs(look: Look) -> str | None:
        if look.place != place:
            return f"Link is in {look.place}, not {place}"
        if look.state.inventory.level("sword") < 2:
            return "the tablet gives nothing without a sword better than the first"
        return None

    return Goal(
        f"read the tablet in {graph.region(region).name}",
        task=lambda look: Act(Read(stands, Facing[faces.upper()])),
        needs=needs,
        budget=4000,
        tries=3,
        lasting=True,
    )


def knock_down(graph: WorldGraph, region: str, stands: Point, faces: str) -> Goal:
    """Run into what an item stands on with the boots, and take it once it is down:
    from `stands`, going `faces`."""
    place = graph.region(region).place

    def needs(look: Look) -> str | None:
        return None if look.place == place else f"Link is in {look.place}, not {place}"

    return Goal(
        f"knock down what stands in {graph.region(region).name}",
        task=lambda look: Act(KnockDown(stands, Facing[faces.upper()])),
        needs=needs,
        budget=3600,
        tries=3,
        lasting=True,
    )


def lift_pot(graph: WorldGraph, region: str, at: tuple[int, int]) -> Goal:
    """Lift and throw the pot at a spot of the room a region is in, and pick up what
    it had under it: a key, as in the Eastern Palace's dark room.

    `at` is the top left corner of the pot. A pot gone already was lifted on the
    way, for health: what it left is picked up, if it lies there still.
    """
    place = graph.region(region).place

    def needs(look: Look) -> str | None:
        return None if look.place == place else f"Link is in {look.place}, not {place}"

    def task(look: Look) -> Task:
        return Then(
            Act(Lift(at, name=f"the pot at ({at[0]},{at[1]})", gone=True)),
            Act(Drops(strict=True, ignore=FAIRIES)),
        )

    return Goal(
        f"lift the pot at ({at[0]},{at[1]}) in {graph.region(region).name}",
        task=task,
        needs=needs,
        budget=3000,
        tries=2,
        lasting=True,
    )


_SIGHT = 120  # frames to wait for a standing item to be drawn before giving up
_SCREEN = (256, 224)  # the picture, in pixels
_EDGE = 32
"""How far beyond the picture a standing item is still in sight. From the cave's
foot the tree's stands 16 pixels above the picture's top, and is drawn at its
edge."""


class Seeing(Task):
    """Looks at an item standing in sight, without going to it: what it is drawn as.

    On a randomizer seed the item a standing sprite shows is kept beside it
    (`SPRITE_SHOWS`) once it has been drawn, so it is read when the sprite has
    been on screen for a frame. That is what a player sees there, and no more:
    the seed's own table is not read.

    With `toward`, while nothing is in sight Link walks to that point, and looks
    from there: out of doors a sprite is put in the game only once the screen
    comes near it, as at the race game below its course.
    """

    def __init__(self, toward: Point | None = None) -> None:
        super().__init__()
        self.toward = toward
        self.navigator: Navigator | None = None
        self._frames = 0
        self._drawn: dict[int, int] = {}

    def _walking(self, look: Look) -> Button | None:
        """The buttons to walk on toward the point, or None once there or with none."""
        if self.toward is None or (self.navigator is not None and self.navigator.done):
            return None
        if look.grid is None or not look.state.can_act:
            return Button.NONE
        if self.navigator is None:
            self.navigator = Navigator(self.toward)
        buttons = self.navigator.update(look.state, look.grid, sprite_boxes(look.state))
        if self.navigator.reread:
            look.kit.tiles.invalidate()
        return None if self.navigator.done else buttons

    def update(self, look: Look) -> Button:
        if look.kit.vanilla:
            return self._fail("the unrandomized game keeps no item beside a standing sprite")
        walking = self._walking(look)
        if walking is None:
            self._frames += 1
        left, top = look.state.camera
        width, height = _SCREEN
        in_sight = [
            sprite
            for sprite in look.state.sprites
            if sprite.kind in mm.ITEMS_IN_SIGHT
            and left - _EDGE <= sprite.position.x < left + width + _EDGE
            and top - _EDGE <= sprite.position.y < top + height + _EDGE
        ]
        for sprite in in_sight:
            self._drawn[sprite.slot] = self._drawn.get(sprite.slot, 0) + 1
        drawn = [slot for slot in sorted(self._drawn) if self._drawn[slot] > 1]
        if drawn:
            shows = mm.SPRITE_SHOWS.read_all(look.emulator)
            items = tuple(shows[slot] for slot in drawn if shows[slot])
            if items:
                self.shown = items
                self.done, self.reason = True, "seen what stands there"
                return Button.NONE
        if walking is not None:
            self.reason = "walking on to look for what stands here"
            return walking
        if self._frames > _SIGHT:
            return self._fail("no item stands in sight here")
        self.reason = "looking for what stands here"
        return Button.NONE


def see_item(graph: WorldGraph, region: str) -> Goal:
    """See what item stands in a region's place, from the region: one that is in
    sight but out of reach, as on the ledge in the cave under the lumberjacks' tree.
    If none is in sight Link walks to the region's anchor, and looks from there."""
    place = graph.region(region).place
    anchor = graph.region(region).anchor

    def needs(look: Look) -> str | None:
        return None if look.place == place else f"Link is in {look.place}, not {place}"

    return Goal(
        f"see what stands in {graph.region(region).name}",
        task=lambda look: Seeing(anchor),
        needs=needs,
        budget=1500,
        tries=2,
        lasting=True,
    )


def fetch(
    graph: WorldGraph, region: str, back: str, slot: int = 0, *, fault: int | None = None
) -> Goal:
    """Go to a region, open a chest there, and come back: three goals in a row."""
    there, home = graph.region(region).name, graph.region(back).name
    return Goal(
        f"open the chest in {there} and come back to {home}",
        parts=(
            go_to(graph, region),
            open_chest(graph, region, slot, fault=fault),
            go_to(graph, back),
        ),
        budget=30000,
        tries=3,
    )


# --- interrupts ---

_THINK = 15  # frames between looks at whether health wants getting back
_ALERT = 4  # frames between looks at whether there is something to fight: guards run fast
_BLOCKING = 16  # frames between looks at whether an enemy stands in the only way: a whole _ALERT
_NEAR = 28  # pixels: an enemy this close is fought before anything else is gone on with
_LEASH = 72  # pixels: one fought for being close is let go once this far from where it began
FLYING_TILE, BEAMOS = 0x94, 0x61
_BEAM_REACH = 200  # pixels off that a beamos is still shooting at him
_NEARLY = 600  # frames to go that are not worth quitting over, however low Link is
_ROUNDABOUT = 3000  # frames longer that the way from a start may be than the way on
_REST = (60, 300)  # frames before the same interrupt may take over again: it worked, it did not


class Interrupt:
    """Something that can take over from the task in hand, and hand control back after.

    `wants` is called every frame that Link can be moved and the task allows
    it. It gives what to call the interruption and the task that deals with
    it, or None. `rest` is how many frames go by before it is asked again,
    after its task worked and after it did not.
    """

    rest: tuple[int, int] = _REST

    def wants(self, look: Look, task: Task | None) -> tuple[str, Task] | None:
        raise NotImplementedError


class Fight(Interrupt):
    """Combat. Fights an enemy for the sword that is close, or in the only way on.
    Outdoors only until it takes a hit: thrown back, it is out of the way, and the
    task goes on. Indoors until it is dead."""

    # A fight outdoors ends with the enemy hit, not dead: if it comes back, take it on at once.
    rest = (0, _REST[1])

    def __init__(self, near: int = _NEAR) -> None:
        self.near = near
        self.wary = Wary()
        self._frames = 0

    def wants(self, look: Look, task: Task | None) -> tuple[str, Task] | None:
        state, grid = look.state, look.grid
        self.wary.look(state, grid)
        self._frames += 1
        if grid is None or self._frames % _ALERT != 1:
            return None
        # A shut eye is waited for, but a sleeping statue only wakes when walked into.
        kinds = {
            sprite.slot: sprite.kind
            for sprite in state.enemies
            if not sprite.guarded or sprite.kind in WOKEN_BY_TOUCH
        }
        foes = [
            threat
            for threat in self.wary.threats
            if not threat.projectile
            and threat.slot in kinds
            and weapon(state, kinds[threat.slot]) is Weapon.SWORD
        ]
        if not foes:
            return None
        link = state.link
        mine = body(link.x, link.y)
        # Some are not worth a fight for being close, or not while he is walking on.
        left = LONG_FIGHTS | PASSED_BY if isinstance(task, Go) else LONG_FIGHTS
        close = min(
            foes,
            key=lambda threat: (kinds[threat.slot] in left, gap(mine, threat.box), threat.slot),
        )
        why = "is close"
        if gap(mine, close.box) > self.near or kinds[close.slot] in left:
            heading = task.heading if task is not None else None
            # Whether one is in the only way takes two plans, over the whole area
            # outdoors: look less often than at what is close.
            if heading is None or self._frames % _BLOCKING != 1:
                return None
            in_way = blocker(grid, link, heading, None, self.wary.threats)
            if in_way is None or in_way not in foes:
                return None
            close, why = in_way, "is in the only way"
        slot = close.slot
        # Outdoors one hit throws it back far enough to go on: no need to stay and
        # kill it. Indoors there is no room to get away, and it comes straight back.
        hit_and_run = not state.is_indoors
        # One fought for being close is let go once it is well away: Link is not to
        # chase it round the room when the way on is clear (issue 88). One in the
        # only way is fought until it is out of it.
        leash = _LEASH if why == "is close" else None
        fighter = swordsman(
            lambda sprite: sprite.slot == slot, spin=False, one_hit=hit_and_run, leash=leash
        )
        return f"fight the {close.name}, which {why}", Act(fighter)


class Mend(Interrupt):
    """Survival. With health low, picks up hearts and lifts the room's pots for more."""

    def __init__(self) -> None:
        self._spent: str | None = None  # the place it has had its one go at
        self._frames = 0

    def wants(self, look: Look, task: Task | None) -> tuple[str, Task] | None:
        state = look.state
        if look.place != self._spent:
            self._spent = None
        if not low(state.link) or look.place == self._spent or self.under_fire(state):
            return None
        self._frames += 1
        if self._frames % _THINK != 1:
            return None
        forager = Forager(Wary())
        if not forager.available(state, look.room):
            return None  # not from here: the pots may be on the room's other floor
        self._spent = look.place  # one go at a place: what is left after it did not help
        return "get health back", Forage(forager, look.room)

    @staticmethod
    def under_fire(state: GameState) -> bool:
        """Whether something shoots at Link here: the floor's tiles, or a beamos near.
        Lifting pots under that costs more than they give: he goes on, out of it."""
        x, y = state.link.x, state.link.y
        return any(
            sprite.kind == FLYING_TILE
            or (
                sprite.kind == BEAMOS
                and max(abs(sprite.centre.x - x), abs(sprite.centre.y - y)) < _BEAM_REACH
            )
            for sprite in state.enemies
        )


class Rest(Interrupt):
    """Survival. With health low on a journey outside the dungeons, and nothing here
    to get it back with, saves and quits and goes on from the nearest start. The
    game gives health back with the file, and the walk from there is the one Link
    would have after dying, without the death. Not when he is nearly there, when
    the way round is much longer, or with a fairy in a bottle to fall back on."""

    rest = (3000, 600)

    def __init__(self) -> None:
        self._low = 0

    def wants(self, look: Look, task: Task | None) -> tuple[str, Task] | None:
        state, graph = look.state, look.kit.graph
        if (
            not isinstance(task, Go)
            or graph is None
            or not low(state.link)
            or state.location.dungeon is not None
            or FAIRY in state.inventory.bottles
        ):
            self._low = 0
            return None
        self._low += 1
        # `Mend` is given its chance first: it looks every _THINK frames.
        if self._low % (3 * _THINK) != 0 or look.region is None:
            return None
        held, keys = look.toward(task.region)
        on = graph.route(look.region, task.region, held, vanilla=look.kit.vanilla, keys=keys)
        if isinstance(on, Blocked) or on.frames <= _NEARLY:
            return None
        found = nearest_start(look, task.region)
        if found is None or found[1] > on.frames + _ROUNDABOUT:
            return None
        return "save, quit and go on with health given back", Restart(found[0])


# --- checkpoints ---


class Checkpoints:
    """Saves a savestate each time a top-level goal is done, to start again from.

    Hand one to an `Executor` as `checkpoint`. Each is saved in the library as
    `<prefix>_<number>`, and its description lists the lasting goals done by
    then, which `achieved` reads back for the executor that carries on from it.

    Savestates are for trying things out quickly. A real run has none: it
    recovers through the game itself.
    """

    def __init__(self, library: StateLibrary, prefix: str = "checkpoint") -> None:
        self.library = library
        self.prefix = prefix
        self.saved: list[str] = []

    def __call__(self, emulator: Emulator, goal: str, achieved: frozenset[str]) -> None:
        name = f"{self.prefix}_{len(self.saved) + 1}"
        note = json.dumps({"after": goal, "achieved": sorted(achieved)})
        self.library.save(emulator, name, note)
        self.saved.append(name)

    def achieved(self, name: str) -> frozenset[str]:
        """The lasting goals that were done when a checkpoint was saved."""
        return frozenset(json.loads(self.library.get(name).description)["achieved"])


# --- the executor ---


class _Frame:
    """One goal on the stack, and how far along it is."""

    def __init__(self, goal: Goal) -> None:
        self.goal = goal
        self.failures = 0
        self.reset()

    def reset(self) -> None:
        self.started = False
        self.watchdog = Watchdog(self.goal.name, self.goal.budget)
        self.parts: list[Goal] | None = None
        self.index = 0
        self.task: Task | None = None
        self.place: str | None = None


_GUARD = 200  # goals that may be dealt with on one frame without a button being pressed
_TAP = (2, 6)  # a text box wants A pressed for 2 frames, then let go for 6


class Executor:
    """Carries a goal out, a frame at a time.

    Call `update` once a frame with the emulator and hold the buttons it
    gives. When `done` is set, `problem` is None if the goal was reached.
    `stack` is the goals in hand, outermost first, and a `trace` is kept up to
    date with it, so it shows in the overlay and in the log. `log` lists what
    happened to goals, with the frame, and the trace is given each as an event:
    `goal` when one starts, `goal_done`, `goal_failed`, `interrupt`, `resume`,
    `replan` and `checkpoint`.
    """

    def __init__(
        self,
        goal: Goal,
        kit: Kit,
        *,
        interrupts: Sequence[Interrupt] | None = None,
        lives: int = 3,
        replans: int = 6,
        trace: Trace | None = None,
        checkpoint: Callable[[Emulator, str, frozenset[str]], None] | None = None,
        achieved: Iterable[str] = (),
    ) -> None:
        self.goal = goal
        self.kit = kit
        self.interrupts = tuple(interrupts) if interrupts is not None else (Mend(), Fight(), Rest())
        self.lives = lives
        self.max_replans = replans
        self.trace = trace
        self.checkpoint = checkpoint
        self.achieved = set(achieved)
        """Names of the lasting goals done so far."""
        self.have: frozenset[str] = frozenset()
        self.done = False
        self.problem: str | None = None
        self.reason = "starting"
        self.frames = 0
        self.deaths = 0
        self.replans = 0
        self.interrupted = 0
        self.log: list[tuple[int, str, str]] = []
        self._stack = [_Frame(goal)]
        self._interrupt: tuple[str, Task, Interrupt | None] | None = None
        self._rested: dict[Interrupt, int] = {}
        self._tapped = 0

    # --- what it is doing ---

    @property
    def stack(self) -> tuple[str, ...]:
        """The goals in hand, outermost first, with an interruption last."""
        names = tuple(frame.goal.name for frame in self._stack)
        return (*names, f"interrupt: {self._interrupt[0]}") if self._interrupt else names

    def _note(self, kind: str, text: str, **details: object) -> None:
        self.log.append((self.frames, kind, text))
        if self.trace is not None:
            self.trace.event(kind, **details)

    def _show(self) -> None:
        if self.trace is not None:
            self.trace.set_goals(*self.stack)
            self.trace.decide(self.reason)

    # --- what happens to goals ---

    def _end(self, problem: str | None) -> None:
        self.done, self.problem = True, problem
        self.reason = problem or f"done: {self.goal.name}"
        self._stack.clear()

    def _complete(self, look: Look, *, how: str = "done") -> None:
        frame = self._stack.pop()
        goal = frame.goal
        if goal.lasting and how != "skipped":
            self.achieved.add(goal.name)
        self._note("goal_done", f"{goal.name}: {how}", goal=goal.name, how=how)
        if not self._stack:
            if self.checkpoint is not None and how == "done" and frame.parts is None:
                self._save(look, goal)
            return self._end(None)
        self._stack[-1].index += 1
        if len(self._stack) == 1 and how == "done":
            self._save(look, goal)

    def _save(self, look: Look, goal: Goal) -> None:
        if self.checkpoint is not None:
            self.checkpoint(look.emulator, goal.name, frozenset(self.achieved))
            self._note("checkpoint", f"saved after {goal.name}", after=goal.name)

    def _failed(self, look: Look, depth: int, problem: str) -> None:
        """The goal at `depth` in the stack has failed. Everything under it goes with it."""
        del self._stack[depth + 1 :]
        frame = self._stack[depth]
        goal = frame.goal
        frame.failures += 1
        handling = (goal.on_fail or _default)(look, problem, frame.failures)
        if handling is Handling.RETRY and frame.failures >= goal.tries:
            handling = Handling.FAIL
        self._note(
            "goal_failed",
            f"{goal.name}: {problem}; {handling.value}",
            goal=goal.name,
            problem=problem,
            handling=handling.value,
        )
        self.kit.tiles.invalidate()
        if handling is Handling.RETRY:
            frame.reset()
        elif handling is Handling.SKIP:
            self._complete(look, how="skipped")
        elif handling is Handling.REPLAN:
            self._replan(f"{goal.name}: {problem}")
        elif depth == 0:
            self._end(f"{goal.name}: {problem}")
        else:
            self._failed(look, depth - 1, f"{goal.name}: {problem}")

    def _replan(self, why: str) -> None:
        """Go back to the outermost goal and work it out afresh from where Link is."""
        self.replans += 1
        if self.replans > self.max_replans:
            return self._end(f"planned again {self.max_replans} times, and then: {why}")
        root = self._stack[0]
        del self._stack[1:]
        watchdog = root.watchdog
        root.reset()
        root.watchdog = watchdog  # the whole errand's budget is not given back
        self.kit.tiles.invalidate()
        self._note("replan", f"planning again: {why}", why=why)

    def _expand(self, look: Look, frame: _Frame) -> None:
        goal = frame.goal
        frame.started = True
        self._note("goal", goal.name, goal=goal.name)
        if goal.parts is not None:
            parts = goal.parts(look) if callable(goal.parts) else goal.parts
            frame.parts = list(parts)
            # A part that does not last is there to set up the lasting ones after
            # it. Once the last of those is done, it has nothing left to set up.
            lasting = [
                index
                for index, part in enumerate(frame.parts)
                if part.lasting and part.name in self.achieved
            ]
            frame.index = 0
            for index in range(lasting[-1] + 1 if lasting else 0):
                part = frame.parts[index]
                if part.lasting and part.name not in self.achieved:
                    break
                frame.index = index + 1
                how = "done before" if part.lasting else "no longer needed"
                self._note("goal_done", f"{part.name}: {how}", goal=part.name, how=how)
        else:
            assert goal.task is not None
            frame.task = goal.task(look)
            frame.place = frame.place or look.place

    # --- a frame ---

    def update(self, emulator: Emulator, state: GameState | None = None) -> Button:
        """The buttons for this frame. `state` is the game as the last step left
        it, if the caller has it; otherwise it is read."""
        if self.done:
            return Button.NONE
        self.frames += 1
        if state is None:
            state = GameState.read(emulator)
        look = Look(emulator, state, self.kit.tiles.update(emulator, state), self.kit, self.have)
        buttons = self._update(look)
        self._show()
        return buttons

    def _update(self, look: Look) -> Button:
        state = look.state
        dead = state.screen in (Screen.DYING, Screen.GAME_OVER)
        if dead and not (self._interrupt and isinstance(self._interrupt[1], Revive)):
            self.deaths += 1
            if self.deaths > self.lives:
                self._end(f"Link died {self.deaths} times")
                return Button.NONE
            # Once Zelda is in the sanctuary, Link starts again there rather than at
            # his house, or at the start nearest where he was going; but in a dungeon,
            # continuing puts him at its door.
            sanctuary = (
                state.progress >= mm.PROGRESS_ZELDA_RESCUED and state.location.dungeon is None
            )
            going = next(
                (f.task.region for f in reversed(self._stack) if isinstance(f.task, Go)), None
            )
            nearest = nearest_start(look, going) if sanctuary and going is not None else None
            start = nearest[0] if nearest is not None else SANCTUARY
            self._interrupt = ("Link died: continue", Revive(sanctuary, start), None)
            self.interrupted += 1
            self._note("interrupt", "Link died: continuing", what="died", deaths=self.deaths)

        if self._interrupt is not None:
            return self._interrupting(look)

        leaf = self._stack[-1]
        task = leaf.task
        # Swimming, Link has no sword and nowhere to stop: what comes is left behind.
        ashore = not state.link.swimming
        if look.ready and ashore and (task is None or task.yields):
            for interrupt in self.interrupts:
                if self.frames < self._rested.get(interrupt, 0):
                    continue
                found = interrupt.wants(look, task)
                if found is not None:
                    self._interrupt = (*found, interrupt)
                    self.interrupted += 1
                    self.reason = found[0]
                    self._note("interrupt", found[0], what=found[0])
                    return Button.NONE

        if task is not None and not task.roams and look.ready and look.place != leaf.place:
            self._replan(f"Link is in {look.place}, and was meant to be in {leaf.place}")
            return Button.NONE

        late = next((i for i, each in enumerate(self._stack) if each.watchdog.tick()), None)
        if late is not None:
            budget = self._stack[late].goal.budget
            self._failed(look, late, f"not done within {budget} frames")
            return Button.NONE
        return self._advance(look)

    def _interrupting(self, look: Look) -> Button:
        assert self._interrupt is not None
        what, task, source = self._interrupt
        buttons = task.update(look)
        self.reason = f"{what}: {task.reason}"
        if not task.done:
            return buttons
        self._interrupt = None
        self.kit.tiles.invalidate()
        if source is not None:
            self._rested[source] = self.frames + source.rest[1 if task.problem else 0]
        if isinstance(task, Revive):
            if task.problem:
                self._end(task.problem)
                return Button.NONE
            self._note("resume", f"back in {look.place}", after="died", place=look.place)
            self._replan(f"Link died, and is back in {look.place}")
            return Button.NONE
        # The task in hand was planned from where Link stood then. Make it afresh.
        leaf = self._stack[-1]
        if leaf.task is not None:
            leaf.task = None
            leaf.started = False
        self._note("resume", f"after: {what}", after=what, problem=task.problem or "")
        return Button.NONE

    def _wait(self, look: Look, reason: str) -> Button:
        """Wait for Link to be free, pressing past any text box that holds him, and
        any map: the flute's goes away only once a stop is picked."""
        if look.state.screen not in (Screen.DIALOG, Screen.MAP):
            self.reason = reason
            return Button.NONE
        # Someone speaks between one task and the next, as Zelda does on the way.
        box = look.state.screen is Screen.DIALOG
        self.reason = f"pressing past a {'text box' if box else 'map'}"
        self._tapped += 1
        return Button.A if (self._tapped - 1) % sum(_TAP) < _TAP[0] else Button.NONE

    def _advance(self, look: Look) -> Button:
        for _ in range(_GUARD):
            if not self._stack:
                return Button.NONE
            depth = len(self._stack) - 1
            frame = self._stack[depth]
            goal = frame.goal
            if not frame.started:
                if not look.ready and not goal.anywhere:
                    return self._wait(look, "waiting to look round")
                if goal.lasting and goal.name in self.achieved:
                    self._complete(look, how="done before")
                    continue
                if goal.met is not None and goal.met(look):
                    self._complete(look, how="so already")
                    continue
                why = goal.needs(look) if goal.needs is not None else None
                if why is not None:
                    self._failed(look, depth, f"cannot be started: {why}")
                    continue
                self._expand(look, frame)
            if frame.parts is not None:
                if frame.index < len(frame.parts):
                    self._stack.append(_Frame(frame.parts[frame.index]))
                    continue
            else:
                task = frame.task
                assert task is not None
                if not task.done:
                    buttons = task.update(look)
                    self.reason = task.reason
                    self.have = self.have | task.have
                    return buttons  # a task that has just finished is dealt with next frame
                if task.problem:
                    self._failed(look, depth, task.problem)
                    continue
            if goal.met is not None:
                if not look.ready and not goal.anywhere:
                    return self._wait(look, f"waiting to see whether it is so: {goal.name}")
                if not goal.met(look):
                    self._failed(look, depth, "it was carried out, but is not so")
                    continue
            self._complete(look)
        self._end("the goals went round in a circle without a button being pressed")
        return Button.NONE


def pursue(
    emulator: Emulator,
    executor: Executor,
    on_frame: Callable[[Button, Executor], None] | None = None,
) -> Executor:
    """Carry a goal out, stepping the game until it is reached or given up."""
    state: GameState | None = None
    while True:
        buttons = executor.update(emulator, state)
        if executor.done:
            return executor
        if on_frame:
            on_frame(buttons, executor)
        state = step(emulator, buttons)
