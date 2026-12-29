"""The screens before the game, on a made-up console, and choosing what to check next."""

from types import SimpleNamespace
from typing import cast

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button, Emulator, EmulatorError
from alttp_bot.gamestate import GameState, Screen
from alttp_bot.goals import Act, Executor, Fault, Goal, Kit, Look, Revive, Task
from alttp_bot.interact import OpenChest
from alttp_bot.itemids import ITEM_IDS
from alttp_bot.newgame import start_new_game
from alttp_bot.opening import (
    OPENING_CHECKS,
    Check,
    Find,
    Finds,
    boot_goals,
    find,
    first_sword,
    noted,
    unshown,
)
from alttp_bot.screens import (
    HOUSE,
    SANCTUARY,
    Boot,
    CreateFile,
    GetUp,
    LeaveTitle,
    SaveAndQuit,
    StartFile,
    Step,
    in_game,
    run_step,
)
from alttp_bot.tiles import TileReader
from alttp_bot.world import Blocked, having, load_graph
from bootgame import BootGame
from dumps import state
from goalgame import GoalGame
from test_combat import ARENA
from test_goals import START, kinds, run
from test_goals import kit as game_kit

GRAPH = load_graph()


class NoTiles:
    """A tile reader for screens with no tiles to read."""

    def update(self, emulator: object, state: GameState) -> None:
        return None

    def invalidate(self) -> None:
        pass


def boot(game: BootGame) -> Boot:
    """Carry the steps before the game out, one after another."""
    made = Boot()
    for doing in (LeaveTitle(), CreateFile(made), StartFile(made), GetUp()):
        run_step(game, doing, limit=600)
    return made


# --- the steps ---


def test_a_new_file_is_made_named_and_started() -> None:
    game = BootGame()
    made = boot(game)
    assert (made.slot, made.made) == (0, True)
    assert game.pressed == [("name", 0), ("start", 0)]
    assert game.letters >= 1
    assert GameState.read(game).can_act


def test_the_first_empty_file_is_the_one_made() -> None:
    game = BootGame(used=[0, 1])
    made = boot(game)
    assert made.slot == 2
    assert game.pressed == [("name", 2), ("start", 2)]
    assert game.started == 2


def test_a_file_in_use_is_never_started_or_erased() -> None:
    game = BootGame(used=[1])
    boot(game)
    assert game.pressed == [("name", 0), ("start", 0)]
    assert game.used == {0, 1}


def test_with_every_file_in_use_it_stops_and_says_so() -> None:
    game = BootGame(used=[0, 1, 2])
    run_step(game, LeaveTitle(), limit=600)
    with pytest.raises(EmulatorError, match=r"all three files are in use.*does not erase"):
        run_step(game, CreateFile(Boot()), limit=600)
    assert game.pressed == []
    assert game.used == {0, 1, 2}


def test_a_file_the_cursor_cannot_reach_is_given_up_at_once() -> None:
    """A seed's screen has one file. With it in use, the bot says so and erases nothing."""
    game = BootGame(used=[0], lines=(0, 4))
    run_step(game, LeaveTitle(), limit=600)
    with pytest.raises(EmulatorError, match=r"cannot be moved to file 2"):
        run_step(game, CreateFile(Boot()), limit=600)
    assert game.pressed == []
    assert game.used == {0}


def test_the_new_file_is_not_named_twice() -> None:
    """The game says a file is in use a few frames late. It is waited for."""
    game = BootGame()
    made = Boot()
    run_step(game, LeaveTitle(), limit=600)
    run_step(game, CreateFile(made), limit=600)
    assert game.pressed == [("name", 0)]
    assert game.screen == "files"


def test_time_can_be_let_go_by_before_a_file_is_chosen() -> None:
    frames = []
    for idle in (0, 90):
        game = BootGame()
        run_step(game, LeaveTitle(), limit=600)
        run_step(game, CreateFile(Boot(idle=idle)), limit=600)
        frames.append(game.frame)
    assert frames[1] - frames[0] == 90


def test_starting_fails_without_a_file_made() -> None:
    game = BootGame()
    run_step(game, LeaveTitle(), limit=600)
    with pytest.raises(EmulatorError, match="no file has been made"):
        run_step(game, StartFile(Boot()), limit=600)
    assert game.pressed == []


def test_a_loaded_game_past_zeldas_rescue_starts_where_it_is_told() -> None:
    for start, where in ((SANCTUARY, 1), (HOUSE, 0)):
        game = BootGame(used=[0], spawn=True)
        run_step(game, LeaveTitle(), limit=600)
        run_step(game, StartFile(Boot(slot=0, made=True, start=start)), limit=600)
        assert game.pressed == [("start", 0), ("from", where)]
        assert in_game(GameState.read(game))


def test_the_sanctuary_is_where_a_loaded_game_starts_unless_told() -> None:
    assert Boot().start == SANCTUARY


def revive(game: BootGame, task: Revive, frames: int = 3000) -> list[str]:
    """Run a Revive on the made-up console. Gives each reason once."""
    kit = Kit(cast(TileReader, NoTiles()))
    reasons: list[str] = []
    for _ in range(frames):
        look = Look(cast(Emulator, game), GameState.read(game), None, kit)
        buttons = task.update(look)
        if not reasons or reasons[-1] != task.reason:
            reasons.append(task.reason)
        if task.done:
            break
        game.step(buttons)
    return reasons


def test_after_dying_it_saves_and_quits_and_starts_the_file_again_at_the_sanctuary() -> None:
    game = BootGame(used=[1], spawn=True, dead=True)
    task = Revive(sanctuary=True)
    reasons = revive(game, task)
    assert task.done and task.problem is None, reasons
    assert game.pressed == [("quit",), ("start", 1), ("from", 1)]
    assert "choosing to save and quit" in reasons and "starting at the sanctuary" in reasons


def test_without_the_sanctuary_it_saves_and_continues() -> None:
    game = BootGame(used=[0], spawn=True, dead=True)
    task = Revive()
    revive(game, task)
    assert task.done and task.problem is None
    assert game.pressed == [("continue",)]


def test_with_no_file_in_use_after_quitting_it_stops_and_says_so() -> None:
    game = BootGame(spawn=True, dead=True)
    task = Revive(sanctuary=True)
    revive(game, task)
    assert task.done and task.problem == "no file holds a game to go on with"
    assert game.pressed == [("quit",)]


def test_save_and_quit_goes_back_to_the_house_or_the_sanctuary() -> None:
    """Issue 44: from the game, the save menu saves and quits, and the same file
    is loaded again to start where it is told."""
    for start, where in ((HOUSE, 0), (SANCTUARY, 1)):
        game = BootGame(used=[2], spawn=True, playing=True)
        doing = SaveAndQuit(start)
        run_step(game, doing, limit=3000)
        assert doing.problem is None
        assert game.pressed == [("save",), ("start", 2), ("from", where)]
        assert in_game(GameState.read(game))


def test_save_and_quit_waits_for_the_menu_to_listen_before_choosing() -> None:
    game = BootGame(used=[0], spawn=True, playing=True)
    doing = SaveAndQuit(HOUSE)
    reasons: list[str] = []
    for _ in range(3000):
        buttons = doing.update(cast(Emulator, game), GameState.read(game))
        if not reasons or reasons[-1] != doing.reason:
            reasons.append(doing.reason)
        if doing.done:
            break
        game.step(buttons)
    assert reasons[:3] == [
        "opening the save menu",
        "moving to save and quit",
        "choosing to save and quit",
    ]
    assert ("go on",) not in game.pressed


def test_save_and_quit_where_the_menu_does_not_open_stops_and_says_so() -> None:
    game = BootGame(used=[0], playing=True, menu=False)
    with pytest.raises(EmulatorError, match="did not save and quit within 600 frames"):
        run_step(game, SaveAndQuit(HOUSE), limit=3000)
    assert game.pressed == []


def test_a_step_that_never_ends_is_given_up() -> None:
    class Never(Step):
        def update(self, emulator: object, state: GameState) -> Button:
            return self._wait("waiting for nothing")

    with pytest.raises(EmulatorError, match="not done in 50 frames: waiting for nothing"):
        run_step(BootGame(), Never(), limit=50)


def test_in_game_tells_the_screens_before_the_game_from_it() -> None:
    game = BootGame()
    assert GameState.read(game).screen is Screen.TITLE
    assert not in_game(GameState.read(game))
    boot(game)
    assert in_game(GameState.read(game))


def test_start_new_game_makes_a_file_and_gets_link_up() -> None:
    game = BootGame()
    with pytest.raises(EmulatorError, match="never became controllable"):
        start_new_game(game)  # the made-up console has no walking in it
    assert game.pressed == [("name", 0), ("start", 0)]
    assert not game.asleep


# --- as goals ---


def test_the_steps_are_goals_the_executor_carries_out_from_the_title_screen() -> None:
    game = BootGame(used=[0])
    made = Boot()
    goal = Goal("start", parts=boot_goals(made), budget=3000, anywhere=True)
    executor = Executor(goal, Kit(cast(TileReader, NoTiles())), interrupts=())
    for _ in range(1500):
        buttons = executor.update(game)
        if executor.done:
            break
        game.step(buttons)
    assert executor.done and executor.problem is None
    assert made.slot == 1
    assert kinds(executor, "goal_done") == [
        "leave the title screen: done",
        "make a new file and name it: done",
        "start the new file: done",
        "sit through the opening and get up: done",
        "start: done",
    ]


def test_a_goal_that_is_not_for_anywhere_waits_for_the_game() -> None:
    game = BootGame()
    goal = Goal("start", parts=boot_goals(Boot()), budget=3000)
    executor = Executor(goal, Kit(cast(TileReader, NoTiles())), interrupts=())
    for _ in range(100):
        game.step(executor.update(game))
    assert executor.log == []
    assert executor.reason == "waiting to look round"
    assert game.screen == "title"


def test_the_whole_errand_fails_when_no_file_is_free() -> None:
    game = BootGame(used=[0, 1, 2])
    executor = Executor(first_sword(GRAPH), Kit(cast(TileReader, NoTiles())), interrupts=())
    for _ in range(1500):
        buttons = executor.update(game)
        if executor.done:
            break
        game.step(buttons)
    assert executor.problem is not None and "all three files are in use" in executor.problem
    assert game.pressed == []


# --- choosing what to check ---


def looking(region: str | None, *owned: str, health: int = 24) -> Look:
    state = SimpleNamespace(
        inventory=SimpleNamespace(
            owned=dict.fromkeys(owned, 1),
            keys=0,
            big_key=False,
            magic=0,
            flute=0,
            level=lambda name: 0,
        ),
        portal=None,
        follower=0,
        progress=1,
        link=SimpleNamespace(health=health),
    )
    held = having(cast(GameState, state))
    return cast(
        Look,
        SimpleNamespace(region=region, state=state, have=frozenset(), held=held, keys=0, place="x"),
    )


def names(goal: Goal, look: Look) -> list[str]:
    assert callable(goal.parts)
    return [part.name for part in goal.parts(look)]


def test_the_first_check_is_gone_to_made_and_then_it_looks_again() -> None:
    goal = find(GRAPH, "sword", OPENING_CHECKS, Finds(), every_chest=True)
    look = looking("links_house")
    assert goal.name == "find a sword"
    assert goal.needs is not None and goal.needs(look) is None
    assert names(goal, look) == [
        "go to Link's house",
        "open chest 0 in Link's house",
        "go on looking for a sword",
    ]


def test_chests_come_after_fights_and_talks_unless_every_chest_is_asked_for() -> None:
    checks = (
        Check("castle_cells_1", chest=0),
        Check("castle_cells_1", fight=True),
        Check("secret_passage"),
    )
    goal = find(GRAPH, "zelda_following", checks, Finds(), name="free Zelda")
    look = looking("castle_cells_1")
    assert goal.name == "free Zelda"
    assert names(goal, look) == [
        "go to the castle dungeon, first floor down",
        "fight what is in the castle dungeon, first floor down and pick up what it leaves",
        "free Zelda: go on",
    ]
    every = find(GRAPH, "zelda_following", checks, Finds(), every_chest=True)
    assert names(every, look)[1] == "open chest 0 in the castle dungeon, first floor down"


def test_a_chest_is_opened_when_nothing_else_is_left() -> None:
    checks = (Check("castle_cells_1", chest=0), Check("castle_cells_1", fight=True))
    fought = checks[1].goal(GRAPH).name
    goal = find(GRAPH, "zelda_following", checks, Finds([Find(fought, "room 0072", {})]))
    assert names(goal, looking("castle_cells_1"))[1] == (
        "open chest 0 in the castle dungeon, first floor down"
    )


def test_a_check_already_made_is_not_made_again() -> None:
    finds = Finds([Find("open chest 0 in Link's house", "room 0104", {"lamp": (0, 1)})])
    goal = find(GRAPH, "sword", OPENING_CHECKS, finds)
    assert names(goal, looking("links_house", "lamp")) == [
        "go to the castle's secret passage",
        "talk to whoever is in the castle's secret passage",
        "go on looking for a sword",
    ]
    assert finds.got == {"lamp"}


def test_it_is_met_by_what_link_has_wherever_it_came_from() -> None:
    goal = find(GRAPH, "sword", OPENING_CHECKS, Finds())
    assert goal.met is not None
    assert not goal.met(looking("links_house", "lamp"))
    assert goal.met(looking("links_house", "sword"))


def test_with_no_check_left_it_cannot_be_started() -> None:
    made = [Find(check.goal(GRAPH).name, "x", {}) for check in OPENING_CHECKS]
    goal = find(GRAPH, "sword", OPENING_CHECKS, Finds(made))
    assert goal.needs is not None
    assert goal.needs(looking("links_house")) == (
        "no check is left that can be reached, and Link has no sword"
    )
    assert goal.needs(looking(None)) == "x is in no region of the graph"


def test_a_check_that_cannot_be_reached_is_passed_over() -> None:
    blocked = next(
        key
        for key in GRAPH.regions
        if isinstance(GRAPH.route("links_house", key, frozenset()), Blocked)
    )
    checks = (Check(blocked, chest=0), Check("links_house", chest=0))
    goal = find(GRAPH, "sword", checks, Finds())
    assert names(goal, looking("links_house"))[1] == "open chest 0 in Link's house"


def test_what_a_check_gave_is_read_from_the_game() -> None:
    game = GoalGame(ARENA, START)
    thing = game.put("chest", 30, 3, gives=mm.LAMP)
    finds = Finds()
    opening = Goal("open the chest", task=lambda look: Act(OpenChest(game.chest(thing))))
    executor = Executor(noted(opening, finds), game_kit(game), interrupts=())
    run(game, executor)
    assert executor.problem is None
    assert [str(each) for each in finds.made] == ["open the chest: lamp"]
    assert finds.made[0].got == {"lamp": (0, 1)}
    assert finds.checked == {"open the chest"}


def test_the_item_handed_over_is_read_by_its_id() -> None:
    """Rupees or keys say little by what Link has after: the game's own id says which."""
    game = GoalGame(ARENA, START)
    thing = game.put("chest", 30, 3, gives=mm.LAMP, item=ITEM_IDS["Lamp"])
    finds = Finds()
    opening = Goal("open the chest", task=lambda look: Act(OpenChest(game.chest(thing))))
    run(game, Executor(noted(opening, finds), game_kit(game), interrupts=()))
    assert finds.made[0].items == (ITEM_IDS["Lamp"],)
    assert str(finds.made[0]) == "open the chest: lamp (Lamp)"


def test_an_id_left_from_before_is_not_taken_for_an_item() -> None:
    game = GoalGame(ARENA, START)
    game.received = ITEM_IDS["Lamp"]
    thing = game.put("chest", 30, 3)
    finds = Finds()
    opening = Goal("open the chest", task=lambda look: Act(OpenChest(game.chest(thing))))
    run(game, Executor(noted(opening, finds), game_kit(game), interrupts=()))
    assert finds.made[0].items == ()


def test_a_check_that_failed_is_not_written_down() -> None:
    game = GoalGame(ARENA, START)
    thing = game.put("chest", 30, 3)
    finds = Finds()
    opening = Goal(
        "open the chest",
        task=lambda look: Fault(Act(OpenChest(game.chest(thing))), 2),
        tries=1,
    )
    executor = Executor(noted(opening, finds), game_kit(game), interrupts=())
    run(game, executor)
    assert executor.problem is not None
    assert finds.made == []


def test_a_heart_piece_taken_without_being_held_up_is_named_from_the_count() -> None:
    """Issue 41: on the unrandomized game the one in the cave under the
    lumberjacks' tree comes with a text box, and is never held up."""
    assert unshown({"heart_pieces": (0, 1)}) == (ITEM_IDS["PieceOfHeart"],)
    assert unshown({"heart_pieces": (3, 0), "max_health": (24, 32)}) == (ITEM_IDS["PieceOfHeart"],)
    assert unshown({"rupees": (0, 20)}) == ()


def test_a_small_key_walked_over_is_named_from_the_count() -> None:
    """Issue 68: the one in the cage under the Tower of Hera lies on the floor."""
    assert unshown({"keys": (0, 1)}) == (ITEM_IDS["Key"],)
    assert unshown({"keys": (1, 0)}) == ()


def test_what_a_fight_on_the_way_picked_up_counts_for_the_check() -> None:
    """The task is made afresh after an interrupt, and Link may have the thing by then."""
    look = looking("links_house")
    look.state = state(keys=0)
    finds = Finds()
    goal = noted(Goal("take the key", task=lambda look: Done()), finds)
    assert goal.task is not None
    goal.task(look)  # and then he fights, and walks over the key
    after = looking("links_house")
    after.state = state(keys=1)
    goal.task(after).update(after)
    assert finds.made[0].items == (ITEM_IDS["Key"],)


class Done(Task):
    def update(self, look: Look) -> Button:
        self.done = True
        return Button.NONE
