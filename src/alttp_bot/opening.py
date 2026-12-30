"""From power-on to the first sword: making a file, the opening, and looking for a sword.

The first part is the screens before the game: the title, the file select
screen and name entry. Each is a `Step` of `screens`, made a goal here with a
test of its own. A new file is made in the first empty one of the three. The
bot never erases a file: with all three in use it stops and says so.

The second part is played without knowing what is where. The chest in Link's
house and the man in the castle's passage are `Check`s: places where something
may be had. `find` goes to each that can be reached with what Link has, does
what the place asks, and reads from the game what was got, into `Finds`. It
stops when Link has what was wanted, wherever it came from. In the game as it
was sold that is the lamp from the chest and the sword from Link's uncle. In a
randomized one it is whatever was put there, and the same code finds out.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import GameState, Screen
from alttp_bot.goals import (
    Executor,
    Go,
    Goal,
    Handling,
    Kit,
    Look,
    Task,
    beat_boss,
    buy_bombs,
    clear_room,
    dig_up,
    escort,
    go_to,
    knock_down,
    lift_pot,
    open_chest,
    pick_up,
    pull_switch,
    pursue,
    read_tablet,
    see_item,
    talk_to,
    wake_bird,
)
from alttp_bot.interact import changes
from alttp_bot.itemids import ITEM_IDS, item_name
from alttp_bot.runlog import Trace
from alttp_bot.screens import Boot, CreateFile, GetUp, LeaveTitle, StartFile, Step, in_game
from alttp_bot.world import Blocked, WorldGraph, having
from alttp_bot.world import Step as FirstStep

# --- the screens before the game, as goals ---


class Stepping(Task):
    """A `Step` as a task, for the executor."""

    roams = True  # these screens are no place
    yields = False

    def __init__(self, doing: Step) -> None:
        super().__init__()
        self.doing = doing

    def update(self, look: Look) -> Button:
        buttons = self.doing.update(look.emulator, look.state)
        self.reason = self.doing.reason
        if self.doing.done:
            self.done, self.problem = True, self.doing.problem
        return buttons


def boot_goals(boot: Boot) -> tuple[Goal, ...]:
    """The goals that take the game from power-on to Link standing by his bed."""
    return (
        Goal(
            "leave the title screen",
            task=lambda look: Stepping(LeaveTitle()),
            met=lambda look: look.state.screen not in (Screen.TITLE, Screen.UNKNOWN),
            budget=1800,
            anywhere=True,
        ),
        Goal(
            "make a new file and name it",
            task=lambda look: Stepping(CreateFile(boot)),
            met=lambda look: boot.made or in_game(look.state),
            budget=1800,
            tries=1,  # a second try would make a second file
            anywhere=True,
        ),
        Goal(
            "start the new file",
            task=lambda look: Stepping(StartFile(boot)),
            met=lambda look: in_game(look.state),
            budget=1800,
            tries=1,
            anywhere=True,
        ),
        Goal(
            "sit through the opening and get up",
            task=lambda look: Stepping(GetUp()),
            met=lambda look: look.state.can_act,
            budget=6000,
            anywhere=True,
        ),
    )


def resume_goals(boot: Boot) -> tuple[Goal, ...]:
    """The goals that take the game from power-on into a file made before, `boot.slot`,
    to where Link can act."""
    return (
        Goal(
            "leave the title screen",
            task=lambda look: Stepping(LeaveTitle()),
            met=lambda look: look.state.screen not in (Screen.TITLE, Screen.UNKNOWN),
            budget=1800,
            anywhere=True,
        ),
        Goal(
            "go on with the file",
            task=lambda look: Stepping(StartFile(boot)),
            met=lambda look: in_game(look.state),
            budget=1800,
            tries=1,
            anywhere=True,
        ),
        Goal(
            "get going",
            task=lambda look: Stepping(GetUp()),
            met=lambda look: look.state.can_act,
            budget=6000,
            anywhere=True,
        ),
    )


# --- looking for something ---


@dataclass(frozen=True)
class Check:
    """A place where something may be had, and what has to be done there to have it.

    It says where and how, and never what: that is read from the game after.
    """

    region: str
    """The region of the world graph it is in."""
    chest: int | None = None
    """The chest to open, by its slot in the room."""
    fight: bool = False
    """Fight what is in the room and pick up what it leaves. With neither this
    nor a chest nor `go`, there is someone to talk to."""
    go: bool = False
    """Only get there: arriving is what makes it, as at the sanctuary, where
    a scene plays on the way in."""
    pick: bool = False
    """Pick up what lies in the room, as the item standing in the cave under the
    lumberjacks' tree."""
    see: bool = False
    """Only see what stands in the room, without having it: as the tree's item
    from the cave's foot, before Agahnim is beaten."""
    person: int | None = None
    """For a talk, the sprite kind of whom to talk to, where others are about."""
    stands: tuple[int, int] | None = None
    """Where that person stands, or for `pick` the item: Link walks toward it until
    they are in sight."""
    faces: str | None = None
    """For a talk, the way Link faces to talk, for someone who speaks only from one side."""
    pull: bool = False
    """Pull the room's lever, as the dam's that opens the floodgate."""
    pot: tuple[int, int] | None = None
    """Lift the pot at this spot and pick up what was under it, as the key in a
    pot of the Eastern Palace's dark room."""
    first: tuple[FirstStep, ...] = ()
    """For a chest or something to `pick`, what to do in the room before it shows or
    can be got to (see `open_chest`)."""
    buy: bool = False
    """Buy bombs at the shop's counter in the room (#62)."""
    boss: bool = False
    """Beat the boss in the room, and take what it leaves and the prize (#30)."""

    escort: str | None = None
    """Bring `person` from here home, to this region: the old man of the dark cave."""
    dig: bool = False
    """Dig with the shovel, standing at `stands` and facing `faces`."""
    read: bool = False
    """Read the stone tablet with the book, standing at `stands` and facing `faces`."""

    wake: bool = False
    """Play the flute to Kakariko's weathervane, which frees the bird in it."""

    dash: bool = False
    """Run with the boots into what the item stands on, from `stands`, going `faces`."""

    def goal(self, graph: WorldGraph) -> Goal:
        if self.wake:
            return wake_bird(graph, self.region)
        if self.dash:
            assert self.stands is not None and self.faces is not None
            return knock_down(graph, self.region, self.stands, self.faces)
        if self.dig:
            assert self.stands is not None and self.faces is not None
            return dig_up(graph, self.region, self.stands, self.faces)
        if self.read:
            assert self.stands is not None and self.faces is not None
            return read_tablet(graph, self.region, self.stands, self.faces)
        if self.chest is not None:
            return open_chest(graph, self.region, self.chest, first=self.first)
        if self.pot is not None:
            return lift_pot(graph, self.region, self.pot)
        if self.see:
            return see_item(graph, self.region)
        if self.fight:
            return clear_room(graph, self.region)
        if self.pick:
            return pick_up(graph, self.region, self.stands, self.first)
        if self.pull:
            return pull_switch(graph, self.region)
        if self.buy:
            return buy_bombs(graph, self.region)
        if self.boss:
            return beat_boss(graph, self.region)
        if self.escort is not None:
            assert self.person is not None
            follower = mm.FOLLOWS_AS[self.person]
            return escort(graph, self.region, self.person, follower, self.escort)
        if self.go:
            region = self.region
            return Goal(
                f"go into {graph.region(region).name}",
                task=lambda look: Go(region),
                budget=3000,
                tries=2,
                lasting=True,
            )
        return talk_to(graph, self.region, self.person, self.stands, self.faces)


OPENING_CHECKS = (
    Check("links_house", chest=0),
    Check("secret_passage"),
    Check("secret_passage", chest=0),  # past the uncle, in his room
)
"""The checks that can be reached at the start of the game with nothing in hand."""


@dataclass(frozen=True)
class Find:
    """What one check gave."""

    check: str
    """The name of the goal that made it."""
    place: str
    got: dict[str, tuple[int, int]]
    """What Link has that he did not, each as (before, after). See `interact.changes`."""
    items: tuple[int, ...] = ()
    """The id of each item the game handed over, in turn (see `itemids`). This says
    which item it was where `got` cannot: rupees, bombs and keys of a kind."""

    def __str__(self) -> str:
        got = ", ".join(self.got) or "nothing"
        if self.items:
            got += f" ({', '.join(item_name(item) for item in self.items)})"
        return f"{self.check}: {got}"


@dataclass
class Finds:
    """What each check gave, in the order they were made."""

    made: list[Find] = field(default_factory=list)

    @property
    def checked(self) -> frozenset[str]:
        return frozenset(find.check for find in self.made)

    @property
    def got(self) -> frozenset[str]:
        """The names of everything a check gave."""
        return frozenset(name for find in self.made for name in find.got)


_NOT_GOT = frozenset({"health", "magic"})  # these change by themselves
PIECE_OF_HEART = ITEM_IDS["PieceOfHeart"]
SMALL_KEY = ITEM_IDS["Key"]


def unshown(got: dict[str, tuple[int, int]]) -> tuple[int, ...]:
    """What was had without being held up, from what changed: on the unrandomized
    game a heart piece is taken with only a text box. The fourth piece makes a
    heart, and the count goes back to none. A small key lying on the floor, as in
    the cage under the Tower of Hera, is had by walking over it."""
    if "heart_pieces" in got:
        return (PIECE_OF_HEART,)
    before, after = got.get("keys", (0, 0))
    return (SMALL_KEY,) if after > before else ()


class Noting(Task):
    """Another task, with what Link has read before and after it, to see what it gave."""

    def __init__(
        self,
        task: Task,
        check: str,
        finds: Finds,
        trace: Trace | None = None,
        before: GameState | None = None,
    ) -> None:
        super().__init__()
        self.task = task
        self.roams, self.yields = task.roams, task.yields
        self.check = check
        self.finds = finds
        self.trace = trace
        self._before = before
        self._items: list[int] = []
        self._showing = False

    @property
    def heading(self) -> tuple[int, int] | None:
        return self.task.heading

    def update(self, look: Look) -> Button:
        if self._before is None:
            self._before = look.state
        # An item held up is one handed over: its id is read once, as it goes up.
        showing = any(thing.kind == mm.ITEM_RECEIPT for thing in look.state.ancillae)
        if showing and not self._showing:
            self._items.append(look.state.received)
        self._showing = showing
        buttons = self.task.update(look)
        self.reason, self.have = self.task.reason, self.task.have
        self.yields = self.task.yields
        if self.task.done:
            self.done, self.problem = True, self.task.problem
            if self.problem is None:
                got = changes(self._before, look.state)
                got = {name: pair for name, pair in got.items() if name not in _NOT_GOT}
                items = tuple(self._items) or self.task.shown or unshown(got)
                self.finds.made.append(Find(self.check, look.place, got, items))
                if self.trace is not None:
                    names = [item_name(item) for item in items]
                    self.trace.event("found", check=self.check, got=sorted(got), items=names)
        return buttons


def noted(goal: Goal, finds: Finds, trace: Trace | None = None) -> Goal:
    """A check's goal, with what it gives written into `finds`."""
    make = goal.task
    assert make is not None
    before: list[GameState] = []

    def task(look: Look) -> Task:
        if not before:  # an interrupt has the task made afresh: he may have it by then
            before.append(look.state)
        return Noting(make(look), goal.name, finds, trace, before[0])

    return replace(goal, task=task)


def find(
    graph: WorldGraph,
    want: str,
    checks: Sequence[Check],
    finds: Finds,
    *,
    budget: int = 30000,
    name: str | None = None,
    every_chest: bool = False,
    trace: Trace | None = None,
) -> Goal:
    """Have something, by making checks until one has given it.

    The next check is chosen when its turn comes, from what Link has by then:
    the first in `checks` not yet made that can be reached. Chests come last:
    one is opened only when no fight or talk is left that can be reached,
    unless `every_chest` is set. `want` is a name as `world.having` gives
    them: an item, a key, or `zelda_following`.
    """

    def held(look: Look) -> bool:
        return want in having(look.state)

    def coming(look: Look) -> Goal | None:
        if look.region is None:
            return None
        have = look.held
        open_ = [
            check
            for check in checks
            if check.goal(graph).name not in finds.checked
            and not isinstance(
                graph.route(look.region, check.region, have, keys=look.keys), Blocked
            )
        ]
        if not every_chest:
            open_.sort(key=lambda check: check.chest is not None)  # stable: order kept otherwise
        return noted(open_[0].goal(graph), finds, trace) if open_ else None

    def needs(look: Look) -> str | None:
        if look.region is None:
            return f"{look.place} is in no region of the graph"
        if coming(look) is None:
            return f"no check is left that can be reached, and Link has no {want}"
        return None

    def parts(look: Look) -> Sequence[Goal]:
        check = coming(look)
        assert check is not None
        region = next(each.region for each in checks if each.goal(graph).name == check.name)
        again = f"{name}: go on" if name else f"go on looking for a {want}"
        return (go_to(graph, region), check, look_for(again))

    def look_for(called: str) -> Goal:
        return Goal(called, parts=parts, met=held, needs=needs, budget=budget, tries=3)

    return look_for(name or f"find a {want}")


def sweep(
    graph: WorldGraph,
    checks: Sequence[Check],
    finds: Finds,
    *,
    name: str,
    budget: int = 20000,
    trace: Trace | None = None,
) -> Goal:
    """Make every check in `checks` not yet made that can be reached, in order.

    It is for the checks left once what was looked for has been found, so that
    none is passed by: with the randomizer, any of them may hold what is needed
    later. A check that fails twice is given up on and the rest are made.
    """
    given_up: set[str] = set()

    def left(look: Look) -> list[Check]:
        if look.region is None:
            return []
        have = look.held
        return [
            check
            for check in checks
            if check.goal(graph).name not in finds.checked | given_up
            and not isinstance(
                graph.route(look.region, check.region, have, keys=look.keys), Blocked
            )
        ]

    def give_up(called: str) -> Callable[[Look, str, int], Handling]:
        def handle(look: Look, problem: str, failures: int) -> Handling:
            if failures < 2:
                return Handling.RETRY
            given_up.add(called)
            return Handling.SKIP

        return handle

    def parts(look: Look) -> Sequence[Goal]:
        check = left(look)[0]
        goal = check.goal(graph)
        made = replace(noted(goal, finds, trace), on_fail=give_up(goal.name))
        return (go_to(graph, check.region), made, again())

    def again() -> Goal:
        return Goal(name, parts=parts, met=lambda look: not left(look), budget=budget, tries=3)

    return again()


def first_sword(
    graph: WorldGraph,
    boot: Boot | None = None,
    finds: Finds | None = None,
    *,
    checks: Sequence[Check] = OPENING_CHECKS,
    trace: Trace | None = None,
) -> Goal:
    """From power-on: make a file, get up, and make checks until Link has a sword.

    Then the checks left that can be reached are made too, such as the chest
    past the uncle: none is passed by.
    """
    boot = boot if boot is not None else Boot()
    finds = finds if finds is not None else Finds()
    return Goal(
        "start a new game and find a sword",
        parts=(
            *boot_goals(boot),
            find(graph, "sword", checks, finds, every_chest=True, trace=trace),
            sweep(graph, checks, finds, name="make the checks left nearby", trace=trace),
        ),
        budget=60000,
        tries=1,
        anywhere=True,
    )


@dataclass(frozen=True)
class Opening:
    """How one run from power-on went."""

    executor: Executor
    boot: Boot
    finds: Finds

    @property
    def problem(self) -> str | None:
        return self.executor.problem


def play_opening(
    emulator: Emulator,
    kit: Kit,
    *,
    trace: Trace | None = None,
    on_frame: Callable[[Button, Executor], None] | None = None,
    idle: int = 0,
) -> Opening:
    """Reset the console and play to the first sword. See `Boot` for `idle`."""
    if kit.graph is None:
        raise ValueError("the opening needs a world graph to find its way")
    boot, finds = Boot(idle=idle), Finds()
    emulator.reset()
    goal = first_sword(kit.graph, boot, finds, trace=trace)
    executor = pursue(emulator, Executor(goal, kit, trace=trace), on_frame)
    return Opening(executor, boot, finds)
