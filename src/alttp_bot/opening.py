"""From power-on to the first sword: making a file, the opening, and looking for a sword.

The first part is the screens before the game: the title, the file select
screen and name entry. Each is a `Step` here, driven by what the game's memory
says is on screen, and each is a goal with a test of its own. A new file is
made in the first empty one of the three. The bot never erases a file: with
all three in use it stops and says so.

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
from alttp_bot.emulator import Button, Emulator, EmulatorError
from alttp_bot.gamestate import GameState, Screen
from alttp_bot.goals import (
    Executor,
    Go,
    Goal,
    Handling,
    Kit,
    Look,
    Task,
    clear_room,
    go_to,
    open_chest,
    pick_up,
    pursue,
    see_item,
    talk_to,
)
from alttp_bot.interact import changes
from alttp_bot.itemids import ITEM_IDS, item_name
from alttp_bot.runlog import Trace
from alttp_bot.world import Blocked, WorldGraph, having

FILES = 3
_PRESS = 2  # frames a button is held for a tap on these screens
_BEAT = 16  # frames from one tap to the next
_SETTLE = 10  # frames the file select screen is given before it is believed
_STEADY = 3  # frames of being in control that count as the game having let go
_STEP_LIMIT = 6000  # frames one step may take when run without an executor

_BEFORE_THE_GAME = (Screen.TITLE, Screen.FILE_SELECT, Screen.NAME_ENTRY)


HOUSE, SANCTUARY = 0, 1
"""The choices where to start a file loaded once Zelda is in the sanctuary."""
_STARTS = {HOUSE: "Link's house", SANCTUARY: "the sanctuary"}


@dataclass
class Boot:
    """What the steps before the game have to tell each other."""

    slot: int | None = None
    """The file being made, 0 to 2, once one has been chosen."""
    made: bool = False
    """Whether the game has shown that file as holding a game."""
    idle: int = 0
    """Frames to let go by on the file select screen before a file is chosen.
    The game's random numbers come out differently for each, so runs differ."""
    start: int = SANCTUARY
    """Where to start a file loaded once Zelda is in the sanctuary, when the game asks:
    `HOUSE` or `SANCTUARY`. The sanctuary is nearer the middle of the world."""


def files_in_use(emulator: Emulator) -> tuple[bool, ...]:
    """Which of the three files hold a game. Right only on the file select screen."""
    return tuple(flag != 0 for flag in mm.FILES_IN_USE.read_all(emulator))


def in_game(state: GameState) -> bool:
    """A file has been started: the screens before the game are behind."""
    return state.screen not in (*_BEFORE_THE_GAME, Screen.LOADING, Screen.UNKNOWN)


# --- the steps ---


class Step:
    """One thing done on the screens round the game. The classes below are the things.

    Call `update` once a frame with the emulator and the state read from it,
    and hold the buttons it gives. When `done` is set, `problem` says what
    went wrong, or is None.
    """

    def __init__(self) -> None:
        self.done = False
        self.problem: str | None = None
        self.reason = "starting"
        self._beat = 0

    def _tap(self, button: Button, why: str) -> Button:
        """Press a button for a moment, and again a quarter of a second on."""
        self.reason = why
        self._beat += 1
        return button if (self._beat - 1) % _BEAT < _PRESS else Button.NONE

    def _wait(self, why: str) -> Button:
        self.reason = why
        self._beat = 0
        return Button.NONE

    def _fail(self, problem: str) -> Button:
        self.done, self.problem, self.reason = True, problem, problem
        return Button.NONE

    def _finish(self, why: str) -> Button:
        self.done, self.reason = True, why
        return Button.NONE

    def update(self, emulator: Emulator, state: GameState) -> Button:
        raise NotImplementedError


def _choosing(state: GameState) -> bool:
    """The file select screen is up and the cursor can be moved."""
    return state.mode == mm.MODE_FILE_SELECT and state.submode == mm.FILE_SELECT_CHOOSING


class _OnFileSelect(Step):
    def __init__(self) -> None:
        super().__init__()
        self._shown = 0
        self._passed: list[int] = []  # where the cursor has been on its way to a file

    def _ready(self, state: GameState) -> bool:
        """The screen has been up long enough for what the game says of the files to be right.

        The game marks a file just named as in use a few frames after the
        cursor can be moved again.
        """
        self._shown = self._shown + 1 if _choosing(state) else 0
        return self._shown > _SETTLE

    def _pick(self, emulator: Emulator, slot: int, why: str) -> Button:
        """Move the cursor to a file and press A on it.

        It fails if the cursor comes back to where it has been without getting
        there: the randomizer's file select screen shows one file, and the cursor
        goes from it to "delete file" and back.
        """
        cursor = mm.FILE_CURSOR.read(emulator)
        if cursor == slot:
            self._passed = []
            return self._tap(Button.A, why)
        if not self._passed or self._passed[-1] != cursor:
            if cursor in self._passed:
                return self._fail(
                    f"the cursor cannot be moved to file {slot + 1} on this file select screen "
                    "(a randomizer seed has one file: if it is in use, the bot does not erase "
                    "it, so delete it on the file select screen to make room)"
                )
            self._passed.append(cursor)
        return self._tap(Button.DOWN if cursor < slot else Button.UP, f"moving to file {slot + 1}")


class LeaveTitle(Step):
    """Presses Start on the title screen until the file select screen is up."""

    def update(self, emulator: Emulator, state: GameState) -> Button:
        if state.screen is Screen.TITLE:
            return self._tap(Button.START, "pressing Start on the title screen")
        if state.screen is Screen.UNKNOWN:
            return self._wait("waiting for the title screen")
        return self._finish("past the title screen")


class CreateFile(_OnFileSelect):
    """Makes a new file in the first empty one of the three, and gives it a name.

    The name is one letter, the one the cursor starts on: A enters it and
    Start ends the name. It is done when the game is back on the file select
    screen and shows the file as holding a game.
    """

    def __init__(self, boot: Boot) -> None:
        super().__init__()
        self.boot = boot
        self._named = 0
        self._idled = 0

    def update(self, emulator: Emulator, state: GameState) -> Button:
        boot = self.boot
        if state.screen is Screen.NAME_ENTRY:
            self._shown = 0
            if boot.slot is None:
                return self._fail("the game is asking for a name, for a file that was not chosen")
            if state.submode != mm.NAME_ENTRY_TYPING:
                return self._wait("waiting to be able to enter a name")
            # A letter first, then Start. Both go on being pressed in turn, in case
            # the game was not yet listening: another letter does no harm.
            self._named += 1
            beat = (self._named - 1) % (2 * _BEAT)
            self.reason = f"entering a name for file {boot.slot + 1}"
            if beat < _PRESS:
                return Button.A
            return Button.START if _BEAT <= beat < _BEAT + _PRESS else Button.NONE
        if state.screen is not Screen.FILE_SELECT:
            self._shown = 0
            if in_game(state):
                return self._fail("the game started before a file was made")
            return self._wait("waiting for the file select screen")
        if not self._ready(state):
            return self._wait("waiting to be able to choose a file")
        if self._idled < boot.idle:
            self._idled += 1
            return self._wait("letting some time go by")
        used = files_in_use(emulator)
        if boot.slot is None:
            empty = [slot for slot in range(FILES) if not used[slot]]
            if not empty:
                return self._fail(
                    "all three files are in use, and the bot does not erase one: "
                    "erase one on the file select screen to make room"
                )
            boot.slot = empty[0]
        if used[boot.slot]:
            boot.made = True
            return self._finish(f"file {boot.slot + 1} is made")
        return self._pick(emulator, boot.slot, f"choosing file {boot.slot + 1}, which is empty")


class StartFile(_OnFileSelect):
    """Chooses the file that was made, and waits for the game to start."""

    def __init__(self, boot: Boot) -> None:
        super().__init__()
        self.boot = boot

    def update(self, emulator: Emulator, state: GameState) -> Button:
        slot = self.boot.slot
        if in_game(state):
            return self._finish("the game has started")
        if state.mode == mm.MODE_SPAWN_SELECT:
            # Once Zelda is in the sanctuary, a loaded file asks where to start.
            want, choice = self.boot.start, mm.MESSAGE_CHOICE.read(emulator)
            where = _STARTS[want]
            if choice == want:
                return self._tap(Button.A, f"starting at {where}")
            return self._tap(Button.DOWN if choice < want else Button.UP, f"choosing {where}")
        if slot is None or not self.boot.made:
            return self._fail("no file has been made to start")
        if state.screen is Screen.NAME_ENTRY:
            return self._fail(f"the game is asking for a name: file {slot + 1} was not made")
        if not self._ready(state):
            return self._wait("waiting for the file to load")
        return self._pick(emulator, slot, f"starting file {slot + 1}")


class GetUp(Step):
    """Presses past the opening's text, and gets Link out of bed when it is over."""

    def __init__(self) -> None:
        super().__init__()
        self._steady = 0

    def update(self, emulator: Emulator, state: GameState) -> Button:
        if state.can_act:
            self._steady += 1
            if self._steady >= _STEADY:
                return self._finish("Link is up")
            return self._wait("making sure Link is up")
        self._steady = 0
        if state.screen is Screen.DIALOG:
            return self._tap(Button.A, "pressing past the opening's text")
        if state.in_play and state.link.action == mm.LINK_ASLEEP:
            # He lies there until a button is pressed, once his uncle has gone.
            return self._tap(Button.A, "getting Link out of bed")
        return self._wait("waiting for the opening to finish")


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


def run_step(emulator: Emulator, doing: Step, limit: int = _STEP_LIMIT) -> None:
    """Carry one step out by itself, stepping the game. Raises if it fails or takes too long."""
    for _ in range(limit):
        buttons = doing.update(emulator, GameState.read(emulator))
        if doing.done:
            if doing.problem:
                raise EmulatorError(doing.problem)
            return
        emulator.step(buttons)
    raise EmulatorError(f"not done in {limit} frames: {doing.reason}")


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
    """Where that person stands: Link walks toward it until they are in sight."""

    def goal(self, graph: WorldGraph) -> Goal:
        if self.chest is not None:
            return open_chest(graph, self.region, self.chest)
        if self.see:
            return see_item(graph, self.region)
        if self.fight:
            return clear_room(graph, self.region)
        if self.pick:
            return pick_up(graph, self.region)
        if self.go:
            region = self.region
            return Goal(
                f"go into {graph.region(region).name}",
                task=lambda look: Go(region),
                budget=3000,
                tries=2,
                lasting=True,
            )
        return talk_to(graph, self.region, self.person, self.stands)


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


def unshown(got: dict[str, tuple[int, int]]) -> tuple[int, ...]:
    """What was had without being held up, from what changed: on the unrandomized
    game a heart piece is taken with only a text box. The fourth piece makes a
    heart, and the count goes back to none."""
    if "heart_pieces" in got:
        return (PIECE_OF_HEART,)
    return ()


class Noting(Task):
    """Another task, with what Link has read before and after it, to see what it gave."""

    def __init__(self, task: Task, check: str, finds: Finds, trace: Trace | None = None) -> None:
        super().__init__()
        self.task = task
        self.roams, self.yields = task.roams, task.yields
        self.check = check
        self.finds = finds
        self.trace = trace
        self._before: GameState | None = None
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

    def task(look: Look) -> Task:
        return Noting(make(look), goal.name, finds, trace)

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
