"""Staying alive: the policy, hearts, getting clear, the game over menu, and careful crossings."""

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button
from alttp_bot.gamestate import GameState, Screen
from alttp_bot.pathfinding import NavGrid
from alttp_bot.survival import (
    FIGHTABLE,
    HOARDERS,
    Careful,
    Choice,
    Continue,
    Forager,
    Outlook,
    Retreat,
    blocker,
    choose,
    hearts,
    low,
    safest,
)
from alttp_bot.tactics import SWORD_KINDS
from alttp_bot.threat import Threat, Wary, body, gap
from alttp_bot.tiles import TileGrid
from alttp_bot.transitions import Exit, ExitKind
from dumps import (
    DYING_VALUES,
    GUARD_VALUES,
    HEART,
    HOUSE_VALUES,
    KNIFE_GUARD,
    memory,
    sprite,
    state,
)
from fightgame import HEART_SHAPE, SHAPE, Enemy, FightGame
from test_combat import ARENA, MIDDLE
from test_pathfinding import LEDGE, at, place, room, walls_of
from test_threat import CORRIDOR

type Box = tuple[int, int, int, int]
X, Y = MIDDLE
OCTOROK = 0x08
BUZZBLOB = 0x0D  # the table says never the sword


def arena() -> tuple[TileGrid, list[Box]]:
    grid = room(ARENA)
    return grid, walls_of(grid, NavGrid(grid))


def play(
    game: FightGame,
    step: "Forager | Retreat | Careful",
    grid: TileGrid,
    frames: int,
    wary: Wary | None = None,
) -> list[str]:
    """Drive one of the frame-at-a-time things on the made-up game. Gives each reason once."""
    reasons: list[str] = []
    current = GameState.read(game)
    for _ in range(frames):
        if wary is not None:
            wary.look(current)
        if isinstance(step, Forager):
            buttons = step.update(current, grid, None)
        else:
            buttons = step.update(current, grid)
        if not reasons or reasons[-1] != step.reason:
            reasons.append(step.reason)
        if getattr(step, "done", False):
            break
        game.step(buttons)
        current = GameState.read(game)
    return reasons


# --- health ---


def test_low_health_is_a_heart_and_a_half_or_a_third() -> None:
    assert low(state(health=12).link) and low(state(health=4).link)
    assert not low(state(health=13).link) and not low(state(health=24).link)
    # With many hearts, a third of them is low.
    assert low(state(max_health=80, health=26).link) and not low(
        state(max_health=80, health=27).link
    )


def test_hearts_are_the_ones_lying_on_links_layer_nearest_first() -> None:
    values = {
        **GUARD_VALUES,
        mm.LINK_X: X,
        mm.LINK_Y: Y,
        **sprite(0, HEART, X + 80, Y, shape=HEART_SHAPE),
        **sprite(1, HEART, X - 30, Y, shape=HEART_SHAPE),
        **sprite(2, KNIFE_GUARD, X, Y - 60, health=4, shape=SHAPE),
        **sprite(3, 0xE3, X, Y + 100, shape=HEART_SHAPE),  # a fairy
        **sprite(4, HEART, X + 10, Y, shape=HEART_SHAPE),
        mm.SPRITE_LAYER.at(4): 1,  # on the other layer
    }
    found = hearts(GameState.parse(memory(values)))
    assert [(sprite_.slot, sprite_.name) for sprite_ in found] == [
        (1, "heart"),
        (0, "heart"),
        (3, "fairy"),
    ]


# --- the policy ---


@pytest.mark.parametrize(
    ("is_low", "has_hearts", "blocked", "fightable", "choice"),
    [
        (False, False, False, False, Choice.AVOID),
        (False, True, False, False, Choice.AVOID),  # hearts are left alone while health is fine
        (True, True, False, False, Choice.HEAL),
        (True, True, True, True, Choice.HEAL),  # health first, then the fight
        (True, False, False, False, Choice.AVOID),
        (False, False, True, True, Choice.FIGHT),
        (True, False, True, True, Choice.FIGHT),  # no other way on
        (False, False, True, False, Choice.RETREAT),
        (True, False, True, False, Choice.RETREAT),
    ],
)
def test_the_policy(
    is_low: bool, has_hearts: bool, blocked: bool, fightable: bool, choice: Choice
) -> None:
    assert choose(Outlook(is_low, has_hearts, blocked, fightable)) is choice


def test_only_enemies_the_table_gives_the_sword_for_are_fightable() -> None:
    assert {0x41, 0x42, KNIFE_GUARD, OCTOROK} <= FIGHTABLE
    assert FIGHTABLE == SWORD_KINDS
    for kind in (0x0D, 0x15, 0x50, 0x84):  # buzzblob, anti-fairy, cannonball, red eyegore
        assert kind not in FIGHTABLE


def threat_at(x: int, y: int, slot: int = 0, **more: object) -> Threat:
    return Threat(slot, "guard", (x, y + 8, 16, 16), 0.0, 0.0, **more)  # type: ignore[arg-type]


def test_an_enemy_in_an_open_room_blocks_nothing() -> None:
    grid = room(ARENA)
    link = state(GUARD_VALUES, link_x=X - 96, link_y=Y).link
    in_line = threat_at(X, Y)
    assert blocker(grid, link, (X + 96, Y), None, [in_line]) is None  # he can go round it
    assert blocker(grid, link, (X + 96, Y), None, []) is None


def test_an_enemy_in_a_corridor_is_in_the_way() -> None:
    grid = room(CORRIDOR)
    left, right, middle = at(1, 1), at(22, 1), at(12, 1)
    link = state(GUARD_VALUES, link_x=left[0], link_y=left[1]).link
    near, far = threat_at(*at(8, 1), slot=0), threat_at(*middle, slot=1)
    assert blocker(grid, link, right, None, [far]) is far
    assert blocker(grid, link, right, None, [far, near]) is near  # the first one met
    # Behind Link, it is in the way of nothing.
    behind = threat_at(*left)
    start = state(GUARD_VALUES, link_x=middle[0], link_y=middle[1]).link
    assert blocker(grid, start, right, None, [behind]) is None
    # A thrown thing is never a blocker, and neither is a wall.
    arrow = threat_at(*middle, projectile=True)
    assert blocker(grid, link, right, None, [arrow]) is None
    assert blocker(grid, link, (right[0], right[1] + 400), None, [far]) is None  # no way anyhow


# --- hearts ---


def test_hearts_on_the_floor_are_picked_up() -> None:
    grid, walls = arena()
    game = FightGame([], walls, MIDDLE, health=4)
    game.hearts = [(4, X + 60, Y), (5, X - 50, Y + 40)]
    game._report()
    forager = Forager()
    reasons = play(game, forager, grid, 900)
    assert forager.done and forager.reason == "no heart left to pick up and no pot left to lift"
    assert game.hearts == [] and game.health == 20
    assert forager.gained == 16 and forager.picked == 2
    assert "going to the heart" in reasons


def test_the_forager_stops_when_health_is_full() -> None:
    grid, walls = arena()
    game = FightGame([], walls, MIDDLE, health=16)
    game.hearts = [(4, X + 40, Y), (5, X - 60, Y)]
    game._report()
    forager = Forager()
    play(game, forager, grid, 600)
    assert forager.reason == "health is full" and game.health == 24
    assert len(game.hearts) == 1  # the other is left lying


def test_with_nothing_to_be_had_the_forager_says_so_at_once() -> None:
    grid, walls = arena()
    game = FightGame([], walls, MIDDLE, health=8)
    forager = Forager()
    assert not forager.available(GameState.read(game), None)
    play(game, forager, grid, 10)
    assert forager.done and forager.gained == 0


WALLED_HEART = """
############
#....#.....#
#....#.....#
#....#.....#
#....#.....#
#....#.....#
#....#.....#
############
"""


def test_a_heart_there_is_no_way_to_is_left() -> None:
    grid = room(WALLED_HEART)
    walls = walls_of(grid, NavGrid(grid))
    game = FightGame([], walls, at(1, 3), health=8)
    far = at(8, 3)
    game.hearts = [(4, far[0], far[1] + 12)]
    game._report()
    forager = Forager()
    play(game, forager, grid, 300)
    assert forager.done and forager.gained == 0 and len(game.hearts) == 1


def test_a_heart_down_a_ledge_link_could_not_climb_back_is_left() -> None:
    # In Kakariko's well, the pots past a ledge took Link from the chests he
    # came for, with no way back to them.
    grid = room(LEDGE.replace("#..#", "####"))
    assert NavGrid(grid).plan(place(2, 1), at(2, 6)) is not None  # he could hop down
    game = FightGame([], walls_of(grid, NavGrid(grid)), at(2, 1), health=8)
    below = at(2, 6)
    game.hearts = [(4, below[0], below[1] + 12)]
    game._report()
    forager = Forager()
    reasons = play(game, forager, grid, 30)
    assert forager.done and forager.gained == 0 and len(game.hearts) == 1
    assert "going to the heart" not in reasons
    assert (game.px, game.py) == at(2, 1)


# --- getting clear ---


def test_the_safest_place_is_far_from_every_enemy() -> None:
    grid = room(ARENA)
    link = state(GUARD_VALUES, link_x=X, link_y=Y).link
    reach = NavGrid(grid).reach((X, Y, 0))
    east = threat_at(X + 60, Y)
    spot = safest(reach, link, [east])
    assert spot is not None and spot[0] < X - 60  # well off to the west
    assert safest(reach, link, []) is None
    both = safest(reach, link, [east, threat_at(X - 60, Y, slot=1)])
    assert both is not None and abs(both[1] - Y) > 60  # between two, he goes up or down


def test_the_safest_place_keeps_off_the_edge_of_the_room() -> None:
    corner = "\n".join(["." * 14] * 14)  # floor right up to the room's top left corner
    grid = room(corner)
    x, y = at(8, 8)
    link = state(GUARD_VALUES, link_x=x, link_y=y).link
    reach = NavGrid(grid).reach((x, y, 0))
    spot = safest(reach, link, [threat_at(x + 24, y + 24)])
    assert spot is not None
    assert spot[0] >= grid.x + 24 and spot[1] + 8 >= grid.y + 24  # not into the next room
    assert spot[0] <= x and spot[1] < y  # still away from the enemy


def test_a_retreat_keeps_link_from_an_enemy_that_walks_at_him() -> None:
    grid, walls = arena()
    results = {}
    for name, use in (("standing", False), ("retreating", True)):
        game = FightGame([Enemy(0, X + 70, Y, speed=0.9)], walls, MIDDLE)
        wary = Wary()
        retreat = Retreat(wary)
        current = GameState.read(game)
        for _ in range(500):
            wary.look(current)
            buttons = retreat.update(current, grid) if use else Button.NONE
            game.step(buttons)
            current = GameState.read(game)
        results[name] = game.touched
    assert results["standing"] >= 2
    assert results["retreating"] == 0


# --- after dying ---


def test_the_game_over_menu_is_answered_and_link_waited_for() -> None:
    dying = GameState.parse(memory(DYING_VALUES))
    menu = GameState.parse(memory({**DYING_VALUES, mm.SUBMODE: mm.GAME_OVER_MENU}))
    back = GameState.parse(memory(HOUSE_VALUES))
    step = Continue()
    assert [step.update(dying) for _ in range(50)] == [Button.NONE] * 50
    assert step.reason == "dying"
    pressed = [step.update(menu) for _ in range(80)]
    assert pressed[:40] == [Button.NONE] * 40  # the menu is given time to come up
    assert pressed[40:42] == [Button.A, Button.A] and pressed[42] == Button.NONE
    assert pressed.count(Button.A) == 4  # and pressed again if it is still there
    assert not step.done
    for _ in range(3):
        assert step.update(back) == Button.NONE
    assert step.done and step.problem is None and step.reason == "back in room 0104"


def test_a_text_box_that_comes_up_after_continuing_is_pressed_past() -> None:
    menu = GameState.parse(memory({**DYING_VALUES, mm.SUBMODE: mm.GAME_OVER_MENU}))
    talk = GameState.parse(memory({**HOUSE_VALUES, mm.MODE: 0x0E, mm.SUBMODE: 0x02}))
    assert talk.screen is Screen.DIALOG
    step = Continue()
    assert step.update(talk) == Button.NONE  # not before the menu: that text is not for it
    for _ in range(45):
        step.update(menu)
    pressed = [step.update(talk) for _ in range(16)]
    assert pressed == ([Button.A] * 2 + [Button.NONE] * 6) * 2
    assert step.reason == "pressing past a text box" and not step.done
    for _ in range(3):
        step.update(GameState.parse(memory(HOUSE_VALUES)))
    assert step.done and step.problem is None


def test_link_is_got_out_of_bed_when_he_is_put_back_in_it() -> None:
    menu = GameState.parse(memory({**DYING_VALUES, mm.SUBMODE: mm.GAME_OVER_MENU}))
    in_bed = GameState.parse(memory({**HOUSE_VALUES, mm.CUTSCENE: 1}))
    assert not in_bed.can_act
    step = Continue()
    for _ in range(45):
        step.update(menu)
    assert [step.update(in_bed) for _ in range(240)] == [Button.NONE] * 240
    pressed = [step.update(in_bed) for _ in range(60)]
    assert step.reason == "getting Link up"
    assert pressed.count(Button.A) == 4 and pressed.count(Button.RIGHT) == 4
    for _ in range(3):
        step.update(GameState.parse(memory(HOUSE_VALUES)))
    assert step.done and step.problem is None


def test_to_quit_the_cursor_is_moved_down_to_save_and_quit_and_the_title_screen_ends_it() -> None:
    menu = GameState.parse(memory({**DYING_VALUES, mm.SUBMODE: mm.GAME_OVER_MENU}))
    title = GameState.parse(memory({**HOUSE_VALUES, mm.MODE: 0x00, mm.SUBMODE: 0x00}))
    assert title.screen is Screen.TITLE
    step = Continue(quit=True)
    assert step.update(title) == Button.NONE and not step.done  # not before the menu
    moved = [step.update(menu, cursor=0) for _ in range(60)]
    assert Button.A not in moved and Button.DOWN in moved
    assert step.reason == "moving to save and quit"
    chosen = [step.update(menu, cursor=1) for _ in range(20)]
    assert Button.DOWN not in chosen and Button.A in chosen
    assert step.reason == "choosing to save and quit"
    step.update(title)
    assert step.done and step.problem is None and step.reason == "saved and quit"


def test_a_fairy_in_a_bottle_brings_link_back_with_no_menu() -> None:
    """On a seed he stood where the fairy left him, waiting for a menu, until an
    enemy killed him again."""
    dying = GameState.parse(memory(DYING_VALUES))
    fairy = GameState.parse(memory({**DYING_VALUES, mm.SUBMODE: 0x0F}))
    back = GameState.parse(memory(HOUSE_VALUES))
    for quitting in (False, True):
        step = Continue(quit=quitting)
        for each in [dying] * 50 + [fairy] * 200 + [back] * 2:
            assert step.update(each) == Button.NONE and not step.done
        step.update(back)
        assert step.done and step.problem is None and step.revived
        assert step.reason == "back in room 0104, by a fairy"


def test_being_in_control_before_any_menu_is_not_being_back() -> None:
    step = Continue()
    back = GameState.parse(memory(HOUSE_VALUES))
    for _ in range(10):
        step.update(back)
    assert not step.done
    stuck = Continue()
    dying = GameState.parse(memory(DYING_VALUES))
    for _ in range(3601):
        stuck.update(dying)
    assert stuck.done and stuck.problem == "not back in the game 3600 frames after dying"


# --- through an exit, carefully ---


def way_out(spot: tuple[int, int]) -> Exit:
    """A made-up door to the right of a spot."""
    return Exit(ExitKind.DOOR, spot, 0, Button.RIGHT, 0, (spot[0] + 24, spot[1] + 8), None, 0)


def test_an_enemy_off_the_way_is_gone_round_without_a_swing() -> None:
    grid, walls = arena()
    enemy = Enemy(0, X, Y + 4, speed=0)
    game = FightGame([enemy], walls, (X - 96, Y))
    careful = Careful(way_out((X + 96, Y)))
    pressed: list[Button] = []
    current = GameState.read(game)
    for _ in range(600):
        buttons = careful.update(current, grid)
        pressed.append(buttons)
        if careful.reason.startswith("going through"):
            break
        game.step(buttons)
        current = GameState.read(game)
    assert careful.reason.startswith("going through"), careful.reason
    assert careful.fights == 0 and not any(Button.B in buttons for buttons in pressed)
    assert game.touched == 0 and game.enemies == [enemy] and careful.log == []


def test_an_enemy_in_the_only_way_is_fought() -> None:
    grid = room(CORRIDOR)
    walls = walls_of(grid, NavGrid(grid))
    middle = at(12, 1)
    game = FightGame([Enemy(0, middle[0], middle[1] + 8, speed=0)], walls, at(1, 1))
    careful = Careful(way_out(at(22, 1)))
    reasons = play(game, careful, grid, 900)
    assert careful.fights == 1 and careful.swings == 2 and game.enemies == []
    assert [(choice, why) for _, choice, why in careful.log] == [
        (Choice.FIGHT, "the green knife guard is standing in the only way")
    ]
    assert any(reason.startswith("fighting:") for reason in reasons)
    assert any(reason.startswith("going through") for reason in reasons) and game.health == 24


def test_an_enemy_the_fighter_does_not_know_is_waited_out_from_safe_ground() -> None:
    grid = room(CORRIDOR)
    walls = walls_of(grid, NavGrid(grid))
    middle = at(12, 1)
    enemy = Enemy(0, middle[0], middle[1] + 8, speed=0, kind=BUZZBLOB)
    game = FightGame([enemy], walls, at(1, 1))
    careful = Careful(way_out(at(22, 1)))
    reasons = play(game, careful, grid, 900)
    assert (
        careful.done and careful.problem == "an enemy that cannot be fought stayed in the only way"
    )
    assert careful.fights == 0 and game.enemies == [enemy] and game.touched == 0
    assert careful.log[0][1] is Choice.RETREAT
    assert any(reason.startswith("getting clear") for reason in reasons)
    # Told not to fight, a guard is waited out the same way.
    guard = FightGame([Enemy(0, middle[0], middle[1] + 8, speed=0)], walls, at(1, 1))
    peaceful = Careful(way_out(at(22, 1)), fight=False)
    play(guard, peaceful, grid, 900)
    assert peaceful.fights == 0 and len(guard.enemies) == 1 and peaceful.problem is not None


def test_with_health_low_hearts_come_first() -> None:
    grid, walls = arena()
    game = FightGame([], walls, (X - 96, Y), health=8)
    game.hearts = [(4, X - 96, Y - 60), (5, X - 40, Y + 60)]
    game._report()
    careful = Careful(way_out((X + 96, Y)))
    reasons = play(game, careful, grid, 1200)
    assert careful.log[0][1] is Choice.HEAL and careful.log[0][2] == "health is down to 1 hearts"
    assert careful.gained == 16 and game.health == 24 and game.hearts == []
    assert any(reason.startswith("going through") for reason in reasons)
    # With hearts not wanted, they are walked past.
    again = FightGame([], walls, (X - 96, Y), health=8)
    again.hearts = [(4, X - 96, Y - 60)]
    again._report()
    hurried = Careful(way_out((X + 96, Y)), forage=False)
    play(again, hurried, grid, 600)
    assert hurried.log == [] and again.health == 8


def test_a_careful_crossing_ends_when_link_dies() -> None:
    careful = Careful(way_out((X + 96, Y)))
    careful.update(GameState.parse(memory(DYING_VALUES)), room(ARENA))
    assert careful.done and careful.problem == "Link died"
    arrival = careful.arrival(GameState.parse(memory(DYING_VALUES)))
    assert not arrival.arrived


def test_bodies_and_gaps_are_the_threat_modules() -> None:
    assert gap(body(0, 0), (16, 8, 4, 4)) == 0 and gap(body(0, 0), (20, 8, 4, 4)) == 4


def test_a_hoarder_under_a_bush_is_in_nobodys_way() -> None:
    """West of the dam Link stood still for one hidden under a bush, which never
    comes out until the bush is lifted."""
    grid = room(CORRIDOR)
    walls = walls_of(grid, NavGrid(grid))
    middle = at(12, 1)
    for kind in HOARDERS:
        game = FightGame([Enemy(0, middle[0], middle[1] + 8, speed=0, kind=kind)], walls, at(1, 1))
        careful = Careful(way_out(at(22, 1)))
        play(game, careful, grid, 60)
        assert careful.log == [], kind


def test_an_enemy_that_cannot_be_fought_is_waited_for_only_once_it_is_near() -> None:
    """Issue 66: deadrocks roam Death Mountain, and one far down the way has
    mostly gone by when Link gets there."""
    grid = room(CORRIDOR)
    walls = walls_of(grid, NavGrid(grid))
    middle = at(12, 1)
    enemy = Enemy(0, middle[0], middle[1] + 8, speed=0, kind=BUZZBLOB)
    game = FightGame([enemy], walls, at(1, 1))
    careful = Careful(way_out(at(22, 1)))
    play(game, careful, grid, 20)
    assert careful.log == []  # some 90 pixels off: walked toward
    play(game, careful, grid, 200)
    assert careful.log[0][1] is Choice.RETREAT
