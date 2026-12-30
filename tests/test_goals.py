"""Goals and the executor, on the made-up game: order, failure, interrupts, death, checkpoints."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from alttp_bot import goals
from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button
from alttp_bot.gamestate import GameState, Plane, Position, Screen
from alttp_bot.goals import (
    FAIRY,
    Act,
    Chain,
    Checkpoints,
    Escort,
    Executor,
    Fault,
    Fight,
    Go,
    Goal,
    Handling,
    Interrupt,
    Kit,
    Look,
    Mend,
    Rest,
    Restart,
    Spot,
    Task,
    Then,
    nearest_start,
    pot_below,
    pursue,
)
from alttp_bot.interact import Drops, Lift, OpenChest, Shift
from alttp_bot.rooms import Chest, ObjectKind, RoomFlags, RoomObject, RoomObjects
from alttp_bot.runlog import Trace
from alttp_bot.screens import MOUNTAIN_CAVE, SANCTUARY
from alttp_bot.states import StateLibrary
from alttp_bot.tactics import Battle, Pass
from alttp_bot.tiles import TileReader
from alttp_bot.world import (
    Clear,
    Fighting,
    Sheltering,
    Shifting,
    Waiting,
    WorldGraph,
    having,
    load_graph,
)
from dumps import HOUSE_VALUES, ancilla, state
from fightgame import Enemy
from goalgame import CELLAR, HOUSE, GoalGame, Tiles
from test_combat import ARENA
from test_pathfinding import at
from test_threat import CORRIDOR

START = at(19, 14)
FAR = at(30, 6)
ROOMS = {HOUSE: "room 0104", CELLAR: "room 0055"}


class Wait(Task):
    """Stands still for so many frames, then is done, with a problem if given one."""

    def __init__(self, frames: int = 3, problem: str | None = None) -> None:
        super().__init__()
        self.left = frames
        self._problem = problem

    def update(self, look: Look) -> Button:
        self.left -= 1
        self.reason = f"waiting, {self.left} to go"
        if self.left <= 0:
            self.done, self.problem = True, self._problem
        return Button.NONE


def kit(game: GoalGame) -> Kit:
    return Kit(cast(TileReader, Tiles(game)))


def run(
    game: GoalGame,
    executor: Executor,
    frames: int = 6000,
    each: Callable[[int], None] | None = None,
) -> list[tuple[str, ...]]:
    """Carry a goal out on the made-up game. Gives each goal stack it showed, once."""
    stacks: list[tuple[str, ...]] = []
    for index in range(frames):
        buttons = executor.update(game)
        if executor.stack and (not stacks or stacks[-1] != executor.stack):
            stacks.append(executor.stack)
        if executor.done:
            return stacks
        if each is not None:
            each(index)
        game.step(buttons)
    raise AssertionError(f"not done after {frames} frames: {executor.reason}")


def kinds(executor: Executor, kind: str) -> list[str]:
    return [text for _, found, text in executor.log if found == kind]


def waiting(name: str, made: list[str] | None = None, **more: object) -> Goal:
    def task(look: Look) -> Task:
        if made is not None:
            made.append(name)
        return Wait()

    return Goal(name, task=task, **more)  # type: ignore[arg-type]


def walk_to(spot: tuple[int, int], name: str) -> Goal:
    def there(look: Look) -> bool:
        link = look.state.link
        return max(abs(link.x - spot[0]), abs(link.y - spot[1])) <= 4

    return Goal(name, task=lambda look: Act(Pass(spot)), met=there)


def chest_goal(game: GoalGame, fault: int | None = None) -> Goal:
    """Open the made-up game's chest. With `fault`, the first try is made to fail."""
    thing = game.put("chest", 30, 3)
    made = [0]

    def task(look: Look) -> Task:
        made[0] += 1
        opening: Task = Act(OpenChest(game.chest(thing)))
        return Fault(opening, fault) if fault is not None and made[0] == 1 else opening

    return Goal(
        "open the chest",
        task=task,
        met=lambda look: look.state.room.chest_opened(0),
        tries=3,
        lasting=True,
    )


def errand(game: GoalGame, fault: int | None = None) -> Goal:
    return Goal(
        "fetch what is in the chest",
        parts=(
            walk_to(FAR, "go to the chest"),
            chest_goal(game, fault),
            walk_to(START, "come back"),
        ),
        budget=6000,
        tries=3,
    )


# --- what a goal is ---


def test_a_goal_has_a_task_or_parts_and_not_both() -> None:
    with pytest.raises(ValueError, match="a task or parts"):
        Goal("nothing")
    with pytest.raises(ValueError, match="a task or parts"):
        Goal("both", task=lambda look: Wait(), parts=())
    with pytest.raises(ValueError, match="a budget"):
        Goal("no time", task=lambda look: Wait(), budget=0)


# --- order ---


def test_parts_are_done_in_order_and_the_stack_shows_where_it_is() -> None:
    game = GoalGame(ARENA, START)
    made: list[str] = []
    inner = Goal("b", parts=(waiting("b1", made), waiting("b2", made)))
    trace = Trace()
    executor = Executor(Goal("all", parts=(waiting("a", made), inner)), kit(game), trace=trace)
    stacks = run(game, executor)
    assert executor.problem is None
    assert made == ["a", "b1", "b2"]
    assert stacks == [("all", "a"), ("all", "b", "b1"), ("all", "b", "b2")]
    assert kinds(executor, "goal") == ["all", "a", "b", "b1", "b2"]
    assert kinds(executor, "goal_done") == [
        f"{name}: done" for name in ("a", "b1", "b2", "b", "all")
    ]
    events = [event["kind"] for event in trace.take_events()]
    assert events.count("goal") == 5 and events.count("goal_done") == 5


def test_the_trace_is_given_the_stack_and_what_is_being_done() -> None:
    game = GoalGame(ARENA, START)
    trace = Trace()
    executor = Executor(Goal("all", parts=(waiting("a"),)), kit(game), trace=trace)
    executor.update(game)
    assert trace.goals == ("all", "a")
    assert trace.decision == "waiting, 2 to go"


def test_parts_can_be_worked_out_when_the_goals_turn_comes() -> None:
    game = GoalGame(ARENA, START)
    seen: list[int] = []

    def parts(look: Look) -> Sequence[Goal]:
        seen.append(look.state.link.x)
        return [waiting("only")]

    executor = Executor(Goal("all", parts=parts), kit(game))
    run(game, executor)
    assert executor.problem is None and seen == [START[0]]


def test_a_goal_that_is_already_so_is_passed_over() -> None:
    game = GoalGame(ARENA, START)
    made: list[str] = []
    goal = Goal("all", parts=(waiting("a", made, met=lambda look: True), waiting("b", made)))
    executor = Executor(goal, kit(game))
    run(game, executor)
    assert made == ["b"]
    assert "a: so already" in kinds(executor, "goal_done")


def test_nothing_is_decided_until_link_can_be_moved() -> None:
    game = GoalGame(ARENA, START)
    game._hold(10)
    game.step()
    made: list[str] = []
    executor = Executor(waiting("a", made), kit(game))
    executor.update(game)
    assert made == [] and executor.reason == "waiting to look round"
    run(game, executor)
    assert made == ["a"]


# --- failure ---


def test_what_a_goal_needs_is_checked_before_it_is_started() -> None:
    game = GoalGame(ARENA, START)
    made: list[str] = []
    goal = waiting("a", made, needs=lambda look: "no key", tries=1)
    executor = Executor(goal, kit(game))
    run(game, executor)
    assert made == []
    assert executor.problem == "a: cannot be started: no key"


def test_a_goal_that_fails_is_tried_again_while_it_has_tries_left() -> None:
    game = GoalGame(ARENA, START)
    tasks = [Wait(problem="slipped"), Wait(problem="slipped again"), Wait()]
    executor = Executor(Goal("a", task=lambda look: tasks.pop(0), tries=3), kit(game))
    run(game, executor)
    assert executor.problem is None and tasks == []
    assert kinds(executor, "goal_failed") == [
        "a: slipped; try it again",
        "a: slipped again; try it again",
    ]


def test_a_goal_out_of_tries_fails_the_goal_it_is_part_of() -> None:
    game = GoalGame(ARENA, START)
    made: list[str] = []

    def task(look: Look) -> Task:
        made.append("a")
        return Wait(problem="slipped")

    part = Goal("a", task=task, tries=2)
    executor = Executor(Goal("all", parts=(part,), tries=2), kit(game))
    run(game, executor)
    # Two tries at the part, twice over: the whole is tried again as well.
    assert made == ["a"] * 4
    assert executor.problem == "all: a: slipped"


def test_a_task_that_finishes_without_the_goal_being_so_has_failed() -> None:
    game = GoalGame(ARENA, START)
    executor = Executor(waiting("a", met=lambda look: False, tries=1), kit(game))
    run(game, executor)
    assert executor.problem == "a: it was carried out, but is not so"


def test_a_goal_that_runs_out_of_budget_has_failed() -> None:
    game = GoalGame(ARENA, START)
    goal = Goal("a", task=lambda look: Wait(10_000), budget=50, tries=1)
    executor = Executor(goal, kit(game))
    run(game, executor)
    assert executor.problem == "a: not done within 50 frames"
    assert 50 <= executor.frames <= 53


def test_an_outer_goals_budget_takes_its_parts_with_it() -> None:
    game = GoalGame(ARENA, START)
    part = Goal("a", task=lambda look: Wait(10_000), budget=5000)
    executor = Executor(Goal("all", parts=(part,), budget=40, tries=1), kit(game))
    run(game, executor)
    assert executor.problem == "all: not done within 40 frames"


def test_a_failure_handler_can_go_on_without_the_goal() -> None:
    game = GoalGame(ARENA, START)
    made: list[str] = []
    seen: list[tuple[str, int]] = []

    def skip(look: Look, problem: str, failures: int) -> Handling:
        seen.append((problem, failures))
        return Handling.SKIP

    broken = Goal("a", task=lambda look: Wait(problem="slipped"), on_fail=skip, lasting=True)
    executor = Executor(Goal("all", parts=(broken, waiting("b", made))), kit(game))
    run(game, executor)
    assert executor.problem is None and made == ["b"]
    assert seen == [("slipped", 1)]
    assert "a" not in executor.achieved  # it was not done, only left


def test_a_failure_handler_can_give_up_at_once_or_plan_again() -> None:
    game = GoalGame(ARENA, START)
    broken = Goal(
        "a", task=lambda look: Wait(problem="slipped"), on_fail=lambda *_: Handling.FAIL, tries=9
    )
    executor = Executor(Goal("all", parts=(broken,), tries=1), kit(game))
    run(game, executor)
    assert executor.problem == "all: a: slipped"

    made: list[str] = []
    again = Goal("c", task=lambda look: Wait(problem="slipped"), on_fail=lambda *_: Handling.REPLAN)
    executor = Executor(Goal("all", parts=(waiting("b", made), again)), kit(game), replans=2)
    run(game, executor)
    assert made == ["b"] * 3  # once, and once more for each time it planned again
    assert executor.replans == 3
    assert executor.problem == "planned again 2 times, and then: c: slipped"


def test_goals_that_go_round_in_a_circle_are_stopped() -> None:
    game = GoalGame(ARENA, START)
    executor = Executor(Goal("a", parts=(), met=lambda look: False, tries=10_000), kit(game))
    executor.update(game)
    assert executor.done and executor.problem is not None and "circle" in executor.problem


# --- the three steps ---


def test_tasks_one_after_another_end_with_the_first_that_fails() -> None:
    look = cast(Look, None)
    both = Then(Wait(2), Wait(3))
    for _ in range(4):
        both.update(look)
        assert not both.done
    both.update(look)
    assert both.done and both.problem is None
    stopped = Then(Wait(1, "it broke"), Wait(3))
    stopped.update(look)
    assert stopped.done and stopped.problem == "it broke"


def test_a_task_made_later_is_made_on_its_first_frame() -> None:
    look = cast(Look, None)
    made: list[int] = []

    def make(seen: Look) -> Task:
        made.append(1)
        return Wait(2)

    later = Then(Wait(1), goals.Later(make))
    later.update(look)
    assert made == []  # the chest it stands for may not have shown yet
    later.update(look)
    later.update(look)
    assert made == [1] and later.done and later.problem is None


def test_the_steps_the_graph_names_before_a_check_are_tasks() -> None:
    lift = goals.step_task(Clear((4480, 5840)))
    assert isinstance(lift, Act) and isinstance(lift.doing, Lift)
    assert lift.doing.block == (4480, 5840) and lift.doing.gone  # lifted for health is fine
    push = goals.step_task(Shifting((4480, 5880), Button.UP, far=48))
    assert isinstance(push, Act) and isinstance(push.doing, Shift)
    assert (push.doing.far, push.doing.pull) == (48, False)
    fight = goals.step_task(Fighting())
    assert isinstance(fight, Act) and isinstance(fight.doing, Battle)
    hall = goals.step_task(Sheltering(((4904, 5980), (4848, 5768)), (4872, 4888)))
    assert isinstance(hall, goals.Shelters) and not hall.yields
    with pytest.raises(ValueError, match="Waiting is not done in a room"):
        goals.step_task(Waiting(10))


def test_a_pot_below_a_chest_is_the_one_in_the_way() -> None:
    # The tavern's back room: pots above and below the chest, which opens from below.
    def where(x: int, y: int) -> Position:
        return Position(Plane.UNDERWORLD, x, y)

    chest = Chest(0, where(1584, 8328), 0, False, False)

    def pots(*spots: tuple[int, int, bool]) -> RoomObjects:
        things = tuple(
            RoomObject(slot, ObjectKind.POT, where(x, y), 0, present)
            for slot, (x, y, present) in enumerate(spots)
        )
        return RoomObjects(0x103, (), (chest,), things, (), (), RoomFlags(0))

    tavern = pots((1584, 8312, True), (1584, 8344, True), (1584, 8384, True))
    assert pot_below(tavern, chest) == tavern.objects[1]
    assert pot_below(pots((1584, 8312, True), (1584, 8344, False)), chest) is None
    assert pot_below(pots((1600, 8344, True)), chest) is None  # beside where Link stands


def test_three_steps_go_there_open_a_chest_and_come_back() -> None:
    game = GoalGame(ARENA, START)
    executor = Executor(errand(game), kit(game))
    stacks = run(game, executor)
    assert executor.problem is None
    assert game.opened == 1
    assert max(abs(game.px - START[0]), abs(game.py - START[1])) <= 4
    assert [stack[-1] for stack in stacks] == ["go to the chest", "open the chest", "come back"]
    assert executor.achieved == {"open the chest"}


def test_three_steps_get_past_a_failure_put_in_the_middle() -> None:
    game = GoalGame(ARENA, START)
    executor = Executor(errand(game, fault=2), kit(game))
    run(game, executor)
    assert executor.problem is None and game.opened == 1
    assert kinds(executor, "goal_failed") == [
        "open the chest: a failure put in on purpose; try it again"
    ]
    assert kinds(executor, "goal").count("open the chest") == 2
    assert max(abs(game.px - START[0]), abs(game.py - START[1])) <= 4


def test_pursue_steps_the_game_until_the_goal_is_reached() -> None:
    game = GoalGame(ARENA, START)
    seen: list[tuple[str, ...]] = []
    executor = pursue(
        game, Executor(errand(game), kit(game)), lambda buttons, doing: seen.append(doing.stack)
    )
    assert executor.done and executor.problem is None and game.opened == 1
    assert seen[0] == ("fetch what is in the chest", "go to the chest")


# --- interrupts ---


class Once(Interrupt):
    """Takes over once, on a given frame, for a few frames."""

    def __init__(self, frame: int, problem: str | None = None) -> None:
        self.frame = frame
        self.problem = problem
        self.asked = 0

    def wants(self, look: Look, task: Task | None) -> tuple[str, Task] | None:
        self.asked += 1
        return ("look about", Wait(5, self.problem)) if self.asked == self.frame else None


def test_an_interrupt_takes_over_and_hands_control_back() -> None:
    game = GoalGame(ARENA, START)
    made: list[str] = []
    goal = Goal("all", parts=(walk_to(FAR, "go"), waiting("after", made)))
    executor = Executor(goal, kit(game), interrupts=[Once(20)])
    stacks = run(game, executor)
    assert executor.problem is None and made == ["after"]
    assert ("all", "go", "interrupt: look about") in stacks
    assert kinds(executor, "interrupt") == ["look about"]
    assert kinds(executor, "resume") == ["after: look about"]
    assert executor.interrupted == 1
    # The walk was made afresh afterwards, and still got there.
    assert kinds(executor, "goal").count("go") == 2
    assert max(abs(game.px - FAR[0]), abs(game.py - FAR[1])) <= 4


def test_frames_an_interrupt_takes_do_not_count_against_the_goal() -> None:
    game = GoalGame(ARENA, START)

    class Long(Once):
        def wants(self, look: Look, task: Task | None) -> tuple[str, Task] | None:
            self.asked += 1
            return ("look about", Wait(200)) if self.asked == self.frame else None

    goal = Goal("a", task=lambda look: Wait(30), budget=60, tries=1)
    executor = Executor(goal, kit(game), interrupts=[Long(10)])
    run(game, executor)
    assert executor.problem is None and executor.frames > 200


def test_a_task_that_does_not_yield_is_not_interrupted() -> None:
    game = GoalGame(ARENA, START)

    class Busy(Wait):
        yields = False

    interrupt = Once(1)
    executor = Executor(Goal("a", task=lambda look: Busy(20)), kit(game), interrupts=[interrupt])
    run(game, executor)
    # It was asked before the task was made, and never while it ran.
    assert executor.problem is None and interrupt.asked == 1 and executor.interrupted == 1


def test_an_enemy_that_comes_close_is_fought_and_then_the_walk_goes_on() -> None:
    game = GoalGame(ARENA, START, [Enemy(0, START[0] + 60, START[1] - 30, speed=0.4)])
    executor = Executor(walk_to(FAR, "go"), kit(game))
    stacks = run(game, executor)
    assert executor.problem is None
    assert game.enemies == []
    assert any(stack[-1].startswith("interrupt: fight the") for stack in stacks)
    assert kinds(executor, "interrupt")[0].endswith("which is close")
    assert max(abs(game.px - FAR[0]), abs(game.py - FAR[1])) <= 4


def test_outdoors_the_walk_goes_on_once_an_enemy_close_by_has_been_hit() -> None:
    # Too tough to kill quickly. A hit throws it back, and that is enough to go on.
    enemy = Enemy(0, START[0] + 60, START[1] - 30, health=40, speed=0.4)
    game = GoalGame(ARENA, START, [enemy])
    game.outdoors = True
    executor = Executor(walk_to(FAR, "go"), kit(game))
    run(game, executor)
    assert executor.problem is None and game.enemies == [enemy]
    assert 1 <= enemy.hits < 20
    assert max(abs(game.px - FAR[0]), abs(game.py - FAR[1])) <= 4


def test_indoors_an_enemy_close_by_is_fought_until_it_is_dead() -> None:
    # In a room there is no getting away: one hit and it would only come back.
    enemy = Enemy(0, START[0] + 60, START[1] - 30, health=8, speed=0.4)
    game = GoalGame(ARENA, START, [enemy])
    executor = Executor(walk_to(FAR, "go"), kit(game))
    run(game, executor)
    assert executor.problem is None and game.enemies == []
    assert enemy.hits >= 2 and executor.interrupted == 1  # one fight, to the end


def test_indoors_an_enemy_that_runs_off_is_not_chased() -> None:
    """Issue 88: one close by is gone for, but once it is well away the fight is
    let go and the walk goes on. Link is not to chase it round the room."""
    enemy = Enemy(0, START[0] - 24, START[1], health=40, speed=-2.0)  # it runs from him, untouched
    game = GoalGame(ARENA, START, [enemy])
    executor = Executor(walk_to(FAR, "go"), kit(game))
    run(game, executor)
    assert executor.problem is None and game.enemies == [enemy]
    assert executor.interrupted >= 1
    assert max(abs(game.px - FAR[0]), abs(game.py - FAR[1])) <= 4


def test_an_enemy_far_off_but_in_the_only_way_is_fought() -> None:
    start, end = at(1, 1), at(22, 1)
    guard = at(14, 1)
    game = GoalGame(CORRIDOR, start, [Enemy(0, guard[0], guard[1] + 8, speed=0)])
    executor = Executor(walk_to(end, "go"), kit(game))
    run(game, executor)
    assert executor.problem is None and game.enemies == []
    assert kinds(executor, "interrupt")[0].endswith("which is in the only way")
    assert executor.log[0][0] == 1 and executor.log[1][1] == "interrupt"
    assert executor.log[1][0] < 20  # from where he stood: he did not walk up to it first
    assert max(abs(game.px - end[0]), abs(game.py - end[1])) <= 4


def test_a_sleeping_armos_in_the_only_way_is_gone_up_to_and_fought() -> None:
    # Asleep it cannot be hurt and never moves, so waiting for it is no good: walked
    # into, it wakes, and then the sword works on it.
    start, end = at(1, 1), at(22, 1)
    spot = at(14, 1)
    armos = Enemy(0, spot[0], spot[1] + 8, speed=0, kind=0x51, eye=16)
    game = GoalGame(CORRIDOR, start, [armos])
    game.step()
    assert GameState.read(game).enemies[0].guarded
    executor = Executor(walk_to(end, "go"), kit(game))
    run(game, executor)
    assert executor.problem is None and game.enemies == []
    assert kinds(executor, "interrupt")[0] == "fight the armos statue, which is in the only way"
    assert max(abs(game.px - end[0]), abs(game.py - end[1])) <= 4


def test_without_the_fight_interrupt_the_enemy_is_left_alone() -> None:
    game = GoalGame(ARENA, START, [Enemy(0, START[0] + 200, START[1] + 60, speed=0)])
    executor = Executor(walk_to(FAR, "go"), kit(game), interrupts=[])
    run(game, executor)
    assert executor.problem is None and len(game.enemies) == 1 and executor.interrupted == 0


def test_fight_leaves_an_enemy_that_is_far_and_not_in_the_way() -> None:
    game = GoalGame(ARENA, START, [Enemy(0, START[0] - 120, START[1] + 60, speed=0)])
    executor = Executor(walk_to(FAR, "go"), kit(game), interrupts=[Fight()])
    run(game, executor)
    assert executor.problem is None and len(game.enemies) == 1


def test_fight_does_nothing_without_a_sword() -> None:
    game = GoalGame(ARENA, START, [Enemy(0, START[0] + 20, START[1], speed=0)])
    game.sword = False
    game.step()
    executor = Executor(waiting("a"), kit(game), interrupts=[Fight()])
    run(game, executor)
    assert executor.interrupted == 0


def test_with_health_low_hearts_are_picked_up_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(goals, "read_room", lambda *_: None)  # the made-up room has no pots
    game = GoalGame(ARENA, START, health=8)
    game.hearts.append((3, START[0] - 40, START[1]))
    game.step()
    executor = Executor(walk_to(FAR, "go"), kit(game), interrupts=[Mend()])
    stacks = run(game, executor)
    assert executor.problem is None
    assert game.health == 16 and game.hearts == []
    assert ("go", "interrupt: get health back") in stacks
    assert executor.interrupted == 1  # with nothing more to be had here, it does not ask again


# --- items out of doors ---


class FarItem(GoalGame):
    """A heart piece that is put in the game only once Link is near where it stands."""

    lies = (6, 6)  # its column and row

    shown: object = None

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        x, y = at(*self.lies)
        if self.shown is None and max(abs(self.px - x), abs(self.py - y)) < 60:
            self.shown = self.drop("heart piece", *self.lies)
        super().step(buttons, frames)


def test_an_item_out_of_sight_is_walked_toward_and_never_taken_for_had() -> None:
    """On a seed Link reached Zora's Ledge before the item there was in the game, and
    picked up nothing: the check was made, the place not had, and it was chosen
    again without end."""
    start, lies = at(26, 14), at(*FarItem.lies)
    game = FarItem(ARENA, start)
    run(game, blind := Executor(Goal("blind", task=lambda look: Act(taking())), kit(game)))
    assert blind.problem is not None and "nothing to pick up" in blind.problem
    game = FarItem(ARENA, start)
    seen = Executor(Goal("go", task=lambda look: Chain(Spot(lies), Act(taking()))), kit(game))
    run(game, seen)
    assert seen.problem is None and game.shown is not None and game.loot == []

    empty = GoalGame(ARENA, start)
    none = Executor(Goal("go", task=lambda look: Spot(lies)), kit(empty))
    run(empty, none)
    assert none.problem is not None and "nothing was in sight on the way to" in none.problem


def taking() -> Drops:
    return Drops(strict=True, some=True)


# --- dying ---


def test_after_dying_it_plans_again_and_does_not_do_twice_what_lasts() -> None:
    game = GoalGame(ARENA, START)
    executor = Executor(errand(game), kit(game))

    def kill(index: int) -> None:
        if executor.stack[-1] == "come back" and game.deaths == 0 and game.health > 0:
            game.health = 0

    stacks = run(game, executor, each=kill)
    assert executor.problem is None
    assert executor.deaths == 1 and game.deaths == 1
    assert game.opened == 1
    assert any(stack[-1] == "interrupt: Link died: continue" for stack in stacks)
    assert kinds(executor, "replan") == [
        f"planning again: Link died, and is back in {ROOMS[HOUSE]}"
    ]
    # The chest was opened before he died. Going to it again would be for nothing.
    assert kinds(executor, "goal").count("go to the chest") == 1
    assert kinds(executor, "goal").count("open the chest") == 1
    passed = kinds(executor, "goal_done")
    assert "go to the chest: no longer needed" in passed and "open the chest: done before" in passed


def test_dying_before_the_lasting_goal_is_done_means_doing_it_all_again() -> None:
    game = GoalGame(ARENA, START)
    executor = Executor(errand(game), kit(game))

    def kill(index: int) -> None:
        if index == 30:
            game.health = 0

    run(game, executor, each=kill)
    assert executor.problem is None and game.opened == 1 and executor.deaths == 1
    assert kinds(executor, "goal").count("go to the chest") == 2


def test_it_gives_up_after_dying_too_often() -> None:
    game = GoalGame(ARENA, START)
    executor = Executor(
        Goal("a", task=lambda look: Wait(10_000), budget=90_000), kit(game), lives=1
    )

    def kill(index: int) -> None:
        if index % 200 == 20:
            game.health = 0

    run(game, executor, each=kill)
    assert executor.problem == "Link died 2 times"


# --- being somewhere else ---


def test_being_put_in_another_room_means_planning_again() -> None:
    game = GoalGame(ARENA, START)

    def in_house(look: Look) -> bool:
        return look.place == ROOMS[HOUSE]

    class Back(Task):
        roams = True

        def update(self, look: Look) -> Button:
            game.room = HOUSE
            self.done = True
            return Button.NONE

    made: list[str] = []
    goal = Goal(
        "all",
        parts=(
            Goal("be in the house", task=lambda look: Back(), met=in_house),
            waiting("stand here", made),
        ),
    )
    executor = Executor(goal, kit(game))

    def move(index: int) -> None:
        if index == 1:
            game.room = CELLAR
            game.step()

    stacks = run(game, executor, each=move)
    assert executor.problem is None
    assert kinds(executor, "replan") == [
        f"planning again: Link is in {ROOMS[CELLAR]}, and was meant to be in {ROOMS[HOUSE]}"
    ]
    assert ("all", "be in the house") in stacks
    assert made == ["stand here"] * 2


def test_a_task_that_roams_may_change_rooms() -> None:
    game = GoalGame(ARENA, START)

    class Roam(Wait):
        roams = True

    executor = Executor(Goal("a", task=lambda look: Roam(10)), kit(game))

    def move(index: int) -> None:
        if index == 2:
            game.room = CELLAR
            game.step()

    run(game, executor, each=move)
    assert executor.problem is None and executor.replans == 0


# --- what lasts ---


def test_goals_done_on_an_earlier_run_are_passed_over() -> None:
    game = GoalGame(ARENA, START)
    made: list[str] = []
    goal = Goal(
        "all",
        parts=(
            waiting("go there", made),
            waiting("take it", made, lasting=True),
            waiting("come back", made),
        ),
    )
    executor = Executor(goal, kit(game), achieved=["take it"])
    run(game, executor)
    assert made == ["come back"]


def test_a_lasting_goal_not_yet_done_keeps_what_sets_it_up() -> None:
    game = GoalGame(ARENA, START)
    made: list[str] = []
    goal = Goal(
        "all",
        parts=(
            waiting("first", made, lasting=True),
            waiting("go there", made),
            waiting("second", made, lasting=True),
            waiting("go on", made),
            waiting("third", made, lasting=True),
        ),
    )
    executor = Executor(goal, kit(game), achieved=["second"])
    run(game, executor)
    # `first` is before the last one done and was never done, so it stops the passing over.
    assert made == ["first", "go there", "go on", "third"]


# --- checkpoints ---


def test_a_checkpoint_is_taken_as_each_top_level_goal_is_done() -> None:
    game = GoalGame(ARENA, START)
    saved: list[tuple[str, frozenset[str]]] = []
    inner = Goal("b", parts=(waiting("b1"), waiting("b2", lasting=True)))
    goal = Goal("all", parts=(waiting("a", met=lambda look: True), inner, waiting("c")))
    executor = Executor(
        goal, kit(game), checkpoint=lambda emulator, name, done: saved.append((name, done))
    )
    run(game, executor)
    # Not for `a`, which was so already, and not for the parts of `b`.
    assert saved == [("b", frozenset({"b2"})), ("c", frozenset({"b2"}))]
    assert kinds(executor, "checkpoint") == ["saved after b", "saved after c"]


def test_checkpoints_are_savestates_that_say_what_was_done(tmp_path: Path) -> None:
    game = GoalGame(ARENA, START)
    library = StateLibrary(tmp_path)
    checkpoints = Checkpoints(library, "errand")
    goal = Goal("all", parts=(waiting("a", lasting=True), waiting("b")))
    executor = Executor(goal, kit(game), checkpoint=checkpoints)
    run(game, executor)
    assert checkpoints.saved == ["errand_1", "errand_2"]
    assert "errand_1" in library and "errand_2" in library
    assert checkpoints.achieved("errand_1") == {"a"}

    # Carrying on from the first one: what was done is not done again.
    made: list[str] = []
    again = Goal("all", parts=(waiting("a", made, lasting=True), waiting("b", made)))
    executor = Executor(again, kit(game), achieved=checkpoints.achieved("errand_1"))
    run(game, executor)
    assert made == ["b"]


# --- chains, and fighting a room ---


def test_a_chain_runs_its_tasks_in_turn_and_stops_at_the_first_failure() -> None:
    game = GoalGame(ARENA, START)
    first, second = Wait(3), Wait(2)
    chain = goals.Chain(first, second)
    executor = Executor(Goal("both", task=lambda look: chain), kit(game), interrupts=())
    run(game, executor)
    assert executor.problem is None and first.done and second.done

    broken = goals.Chain(Wait(2, problem="it broke"), Wait(2))
    executor = Executor(Goal("both", task=lambda look: broken, tries=1), kit(game), interrupts=())
    run(game, executor)
    assert executor.problem == "both: it broke"


def test_fighting_a_room_needs_link_to_be_in_it() -> None:
    graph = goals_graph()
    goal = goals.clear_room(graph, "castle_cells_1")
    assert goal.lasting and goal.needs is not None
    assert goal.name == (
        "fight what is in the castle dungeon, first floor down and pick up what it leaves"
    )
    here = cast(Look, SimpleNamespace(place="room 0072"))
    there = cast(Look, SimpleNamespace(place="room 0104"))
    assert goal.needs(here) is None
    assert goal.needs(there) == "Link is in room 0104, not room 0072"


def goals_graph() -> WorldGraph:
    return load_graph()


# --- text boxes between tasks ---


def test_a_text_box_that_holds_link_between_tasks_is_pressed_past() -> None:
    game = GoalGame(ARENA, START)
    executor = Executor(waiting("a"), kit(game))
    talking = cast(Look, SimpleNamespace(state=SimpleNamespace(screen=Screen.DIALOG)))
    pressed = [executor._wait(talking, "waiting to look round") for _ in range(16)]
    assert pressed[:2] == [Button.A, Button.A] and pressed[2:8] == [Button.NONE] * 6
    assert pressed[8] == Button.A and executor.reason == "pressing past a text box"
    # The flute's map stays up until a stop is picked, whoever called the bird.
    flown = cast(Look, SimpleNamespace(state=SimpleNamespace(screen=Screen.MAP)))
    assert Button.A in [executor._wait(flown, "waiting to look round") for _ in range(8)]
    assert executor.reason == "pressing past a map"
    held = cast(Look, SimpleNamespace(state=SimpleNamespace(screen=Screen.CUTSCENE)))
    assert executor._wait(held, "waiting to look round") == Button.NONE
    assert executor.reason == "waiting to look round"


# --- seeing someone home ---

OLD_MAN = 0xAD


class Part(Task):
    """Stands in for the walk home and for talking to someone: goes on until told."""

    def __init__(self, what: str) -> None:
        super().__init__()
        self.reason = what

    def update(self, look: Look) -> Button:
        return Button.UP


def seeing_home(monkeypatch: pytest.MonkeyPatch) -> tuple[Escort, list[Part]]:
    """An escort, and the walks home and talks it makes, in order."""
    made: list[Part] = []

    class Home(Part):
        def __init__(self, region: str) -> None:
            super().__init__(f"home to {region}")
            made.append(self)

    class Talking(Part):
        def __init__(self, person: int) -> None:
            super().__init__(f"talk to {person:02X}")
            made.append(self)

    monkeypatch.setattr(goals, "Go", Home)
    monkeypatch.setattr(goals, "Meet", Talking)
    return Escort(OLD_MAN, mm.FOLLOWER_OLD_MAN, "old_man_home"), made


def seen(follower: int = 0, *, ready: bool = True, given: bool = False) -> Look:
    values = {**HOUSE_VALUES, mm.FOLLOWER: follower}
    if given:
        values |= ancilla(0, mm.ITEM_RECEIPT, 100, 100)
    return cast(Look, SimpleNamespace(state=state(values), ready=ready, place="room 00F0"))


def test_the_old_man_is_talked_to_brought_home_and_talked_to_again_when_a_hit_parts_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    escort, made = seeing_home(monkeypatch)
    follows = seen(mm.FOLLOWER_OLD_MAN)
    assert escort.update(seen()) is Button.UP
    escort.update(follows)
    escort.update(follows)
    assert [part.reason for part in made] == ["talk to AD", "home to old_man_home"]
    escort.update(seen())  # a hit has parted them
    escort.update(follows)
    assert [part.reason for part in made[2:]] == ["talk to AD", "home to old_man_home"]
    assert escort.roams and escort.yields and not escort.done


def test_the_old_man_is_home_once_he_has_handed_over_what_he_has(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """He gives it before his door, on the mountain. A fight taken up right after
    would make the task afresh, and it would look for him again."""
    escort, _ = seeing_home(monkeypatch)
    escort.update(seen(mm.FOLLOWER_OLD_MAN))
    escort.update(seen(given=True, ready=False))
    assert not escort.done and not escort.yields
    escort.update(seen())
    assert escort.done and escort.problem is None


def test_an_escort_fails_when_whoever_it_is_for_is_not_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    escort, made = seeing_home(monkeypatch)
    escort.update(seen())
    made[0].done, made[0].problem = True, "the old man is not here"
    escort.update(seen())
    assert escort.done and escort.problem == "the old man is not here"


# --- starting again for the health ---


def abroad(
    region: str = "mountain",
    *,
    health: int = 8,
    rescued: bool = True,
    follower: int = 0,
    bottle: int = 0,
    dungeon: int | None = None,
) -> Look:
    """Link somewhere on Death Mountain or in the castle, five hearts to his name."""
    values = {
        **HOUSE_VALUES,
        mm.HEALTH: health,
        mm.MAX_HEALTH: 40,
        mm.PROGRESS: mm.PROGRESS_ZELDA_RESCUED,
        mm.FOLLOWER: follower,
        mm.ENTRIES["gloves"]: 1,
        mm.ENTRIES["lamp"]: 1,
    }
    seen = state(values)
    seen = replace(
        seen,
        inventory=replace(seen.inventory, bottles=(bottle,)),
        location=replace(seen.location, dungeon=dungeon),
    )

    def read(address: int, count: int) -> bytes:
        home = mm.NPC_OLD_MAN if rescued and address == mm.NPC_FLAGS.address else 0
        return bytes([home] * count)

    held = having(seen) | ({"old_man_rescued"} if rescued else set())
    kit = SimpleNamespace(graph=GRAPH, vanilla=False)
    look = SimpleNamespace(
        state=seen,
        kit=kit,
        region=region,
        have=frozenset(),
        emulator=SimpleNamespace(read=read),
        toward=lambda goal: (held, 0),
    )
    return cast(Look, look)


GRAPH = load_graph()


def test_the_nearest_start_is_the_mountain_only_once_the_old_man_is_home() -> None:
    to = "spectacle_cave"
    found = nearest_start(abroad(), to)
    assert found is not None and found[0] == MOUNTAIN_CAVE
    before = nearest_start(abroad(rescued=False), to)
    assert before is not None and before[0] == SANCTUARY and before[1] > found[1]
    # With someone following him, Link would lose them.
    assert nearest_start(abroad(follower=mm.FOLLOWER_OLD_MAN), to) is None


def rests(look: Look, task: Task | None = None) -> Task | None:
    rest = Rest()
    for _ in range(100):
        found = rest.wants(look, task or Go("spectacle_cave"))
        if found is not None:
            return found[1]
    return None


def test_low_on_a_journey_link_quits_and_starts_again_with_health_given_back() -> None:
    """On seed Rv2lBbp2Gl Link went on from the old man's door with under two hearts,
    and died on the way up."""
    assert isinstance(rests(abroad()), Restart)
    assert rests(abroad(health=24)) is None
    assert rests(abroad(bottle=FAIRY)) is None  # a fairy brings him back where he falls
    assert rests(abroad(dungeon=4)) is None  # he would be put out of the dungeon
    assert rests(abroad(follower=mm.FOLLOWER_OLD_MAN)) is None
    assert rests(abroad(), Wait()) is None  # what is at hand is finished first
    assert rests(abroad("spectacle_cave")) is None  # he is there


# --- torches, a thing walked over, and a boss's prize ---


def _torches(*lit: bool) -> Look:
    torches = tuple(SimpleNamespace(slot=slot, lit=each) for slot, each in enumerate(lit))
    kit_ = SimpleNamespace(tiles=SimpleNamespace(invalidate=lambda: None))
    look = SimpleNamespace(state=state(), room=SimpleNamespace(torches=torches), grid=1, kit=kit_)
    return cast(Look, look)


def test_torches_are_lit_in_turn_and_one_that_goes_out_is_lit_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue 68: the chest with the Tower of Hera's big key shows once four burn at once."""
    lit: list[int] = []

    class Light:
        reread, reason, problem, lit, done = False, "lighting", None, True, True

        def __init__(self, torch: SimpleNamespace) -> None:
            lit.append(torch.slot)

        def update(self, state: GameState, grid: object) -> Button:
            return Button.Y

    monkeypatch.setattr(goals, "LightTorch", Light)
    lights = goals.Lights((1, 0))
    lights.update(_torches(False, False))
    lights.update(_torches(False, True))
    lights.update(_torches(True, False))  # the first has gone out
    assert lit == [1, 0, 1] and not lights.done
    lights.update(_torches(True, True))
    assert lights.done and lights.problem is None
    lights = goals.Lights((0,))
    for _ in range(5):
        lights.update(_torches(False))
    assert lights.done and "went out" in str(lights.problem)


class Failing(Task):
    def update(self, look: Look) -> Button:
        return self._fail("nothing was there")


def test_a_key_walked_over_in_a_fight_was_picked_up_all_the_same() -> None:
    look = cast(Look, SimpleNamespace(state=state(keys=1)))
    had = goals.Taking(Failing(), 0)
    had.update(look)
    assert had.done and had.problem is None
    not_had = goals.Taking(Failing(), 1)
    not_had.update(look)
    assert not_had.done and not_had.problem == "nothing was there"


def test_a_fall_from_a_beaten_bosss_room_is_not_the_prize_won() -> None:
    fight = SimpleNamespace(done=True, problem=None, reason="")
    for dungeon, left in ((0x14, True), (0xFF, False)):
        beat = goals.Beat(cast(Any, fight), "room 0007")
        beat.update(
            cast(Look, SimpleNamespace(state=state(dungeon=dungeon), place="room 0017", ready=True))
        )
        assert beat.done
        assert (beat.problem is not None and goals.PRIZE_LEFT in beat.problem) is left


def test_one_enemy_that_will_not_die_may_be_left() -> None:
    """In the Tower of Hera a stalfos in a gap jumped back from every swing, and Link
    gave the chest up with it, though the torches could have been lit."""
    assert isinstance(goals.step_task(Fighting(every=False)), goals.Spared)
    look = cast(Look, SimpleNamespace())
    spared = goals.Spared(Failing())
    spared.update(look)
    assert spared.done and spared.problem is None and "nothing was there" in spared.reason


def test_link_walks_well_onto_the_prize() -> None:
    """At twelve pixels above its corner he stood by the crystal and never had it."""
    prize = SimpleNamespace(kind=goals.PRIZE, position=SimpleNamespace(x=2200, y=8400))
    look = SimpleNamespace(
        state=SimpleNamespace(
            screen=Screen.PLAY, ancillae=(prize,), link=state().link, sprites=(), location=None
        ),
        place="room 0007",
        ready=True,
        grid=object(),
    )
    fight = SimpleNamespace(done=True, problem=None, reason="")
    beat = goals.Beat(cast(Any, fight), "room 0007")
    beat.drops = cast(Any, SimpleNamespace(done=True))
    walked: list[tuple[tuple[int, int], int]] = []

    class Walk:
        goal, reason, reread, done = (0, 0), "", False, False

        def __init__(self, goal: tuple[int, int], layer: int, tolerance: int) -> None:
            walked.append((goal, tolerance))

        def update(self, *_: object) -> Button:
            return Button.UP

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(goals, "Navigator", Walk)
        patch.setattr(goals, "sprite_boxes", lambda _: ())
        assert beat.update(cast(Look, look)) is Button.UP
    ((_, y), tolerance) = walked[0]
    assert abs(y - 8400) + tolerance <= 10
