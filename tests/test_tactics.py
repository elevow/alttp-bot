"""The tactics table, and fighting and passing by it, on the made-up game."""

from dataclasses import replace
from pathlib import Path

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.combat import Fighter, outside
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing, GameState, Sprite
from alttp_bot.journey import Spinner
from alttp_bot.tactics import (
    SWORD_KINDS,
    TACTICS,
    Angle,
    Battle,
    Pass,
    Swat,
    Weapon,
    angles,
    behind_shield,
    markdown_table,
    stand_off,
    sword_point,
    swordsman,
    tactic,
    weapon,
)
from alttp_bot.world import Spinning
from dumps import HOUSE_VALUES, sprite, state
from fightgame import ARROW, Enemy
from tacticgame import ANTIFAIRY, ARCHER, BUZZBLOB, RED_EYEGORE, SOLDIER, TROOPER, TacticGame
from test_combat import ARENA
from test_interact import play
from test_pathfinding import at

START = at(19, 14)
X, Y = START
LISTED = {
    "green soldier": (0x42, 0x4B),
    "blue soldier": (0x41,),
    "charging blue soldier": (0x44,),
    "archer": (0x46,),
    "ball-and-chain trooper": (0x6A,),
    "rat": (0x6D,),
    "bat": (0x6F,),
    "snake": (0x6E,),
    "stalfos": (0xA7,),
    "blob": (0x8F,),
    "popo": (0x4E, 0x4F),
    "anti-fairy": (0x15,),
    "green eyegore": (0x83,),
    "red eyegore": (0x84,),
    "deadrock": (0x27,),
    "hardhat beetle": (0x26,),
    "rolling cannonball": (0x50,),
    "octorok": (0x08, 0x0A),
    "crab": (0x58,),
    "mini moldorm": (0x18,),
    "armos statue": (0x51,),
    "leever": (0x71,),
    "buzzblob": (0x0D,),
    # Of the Dark World (issue 72).
    "raven": (0x00,),
    "moblin": (0x12,),
    "stal": (0xD3,),
    "snap dragon": (0x0E,),
    "ropa": (0x22,),
}


def seen(values: dict[mm.Entry, int], **changes: int) -> GameState:
    """The house, with sprites put into it and entries changed by name."""
    return state({**HOUSE_VALUES, **values}, **changes)


def swung(game: TacticGame) -> bool:
    return any(Button.B in buttons for buttons in game.pressed)


# --- the table ---


def test_the_table_has_every_enemy_the_issue_lists() -> None:
    assert {each.name: each.kinds for each in TACTICS} == LISTED
    kinds = [kind for each in TACTICS for kind in each.kinds]
    assert len(kinds) == len(set(kinds))
    for each in TACTICS:
        assert each.note and (each.angle is None) == each.avoid_only


def test_what_the_table_says_about_the_awkward_ones() -> None:
    for kind in (0x15, 0x50):  # the anti-fairy and the cannonball
        found = tactic(kind)
        assert found is not None and found.avoid_only and found.weapons == ()
    for kind in (0x84, 0x0D):  # the red eyegore and the buzzblob: the bow and nothing else
        found = tactic(kind)
        assert found is not None and found.weapons == (Weapon.BOW,)
        assert found.angle is Angle.IN_LINE and kind not in SWORD_KINDS
    archer, green = tactic(0x46), tactic(0x83)
    assert archer is not None and archer.angle is Angle.HEAD_ON
    assert green is not None and green.weapons == (Weapon.BOW, Weapon.SWORD)
    assert tactic(0x09) is None  # a moldorm: not in the table, so kept away from


def test_the_weapon_depends_on_what_link_has() -> None:
    sword = state(sword=1)
    bow = state(sword=1, bow=2, arrows=5)
    no_arrows = state(sword=1, bow=2, arrows=0)
    bare = state()
    assert weapon(sword, 0x42) is Weapon.SWORD and weapon(bare, 0x42) is None
    assert weapon(sword, 0x0D) is None and weapon(bow, 0x0D) is Weapon.BOW
    assert weapon(bow, 0x83) is Weapon.BOW and weapon(no_arrows, 0x83) is Weapon.SWORD
    assert weapon(bow, 0x84) is Weapon.BOW and weapon(no_arrows, 0x84) is None
    assert weapon(bow, 0x42) is Weapon.SWORD  # the sword still, with the bow in hand
    assert weapon(bow, 0x15) is None and weapon(bow, 0x09) is None


def test_the_table_prints_a_row_for_each_enemy() -> None:
    rows = markdown_table().split("\n")
    assert len(rows) == len(TACTICS) + 2
    assert rows[0].startswith("| Enemy | Weapon | Come at it | Avoid only |")
    assert "| buzzblob | bow | in line along a row or column, from a distance | no |" in rows[-1]
    assert any(row.startswith("| anti-fairy | none | keep away | yes |") for row in rows)


# --- what the state says of an enemy ---


def test_a_guard_has_a_facing_and_other_sprites_have_none() -> None:
    values = {**sprite(0, ARCHER, X, Y - 60), **sprite(1, 0x6D, X + 60, Y)}
    for number, facing in enumerate((Facing.RIGHT, Facing.LEFT, Facing.DOWN, Facing.UP)):
        values[mm.SPRITE_FACING.at(0)] = values[mm.SPRITE_FACING.at(1)] = number
        now = seen(values)
        archer, rat = now.sprite(0), now.sprite(1)
        assert archer is not None and archer.facing is facing
        assert rat is not None and rat.facing is None


def test_the_step_and_timer_of_a_sprite_are_read() -> None:
    values = {**sprite(0, ARCHER, X, Y - 60)}
    values[mm.SPRITE_STEP.at(0)], values[mm.SPRITE_TIMER.at(0)] = mm.ARCHER_DRAWING, 17
    archer = seen(values).sprite(0)
    assert archer is not None and (archer.step, archer.timer) == (mm.ARCHER_DRAWING, 17)


# --- the shield, the stand-off and the angle ---


def archer_state(step: int, timer: int, facing: int = 2, dx: int = 0) -> GameState:
    """Link, with an archer 60 pixels above him and `dx` to the side."""
    values = {**sprite(0, ARCHER, X + dx, Y - 60, shape=0x12)}
    values[mm.SPRITE_STEP.at(0)], values[mm.SPRITE_TIMER.at(0)] = step, timer
    values[mm.SPRITE_FACING.at(0)] = facing
    return seen(values, link_x=X, link_y=Y, sword=1, shield=1)


def test_an_archer_drawing_down_the_line_link_is_in_is_faced() -> None:
    drawing = archer_state(mm.ARCHER_DRAWING, 20)
    enemy = drawing.sprite(0)
    assert enemy is not None and behind_shield(drawing, enemy) is Facing.UP
    soon = archer_state(mm.ARCHER_AIMING, 10)
    assert behind_shield(soon, soon.enemies[0]) is Facing.UP  # too late to begin a swing
    early = archer_state(mm.ARCHER_AIMING, 40)
    assert behind_shield(early, early.enemies[0]) is None  # time for a swing yet
    resting = archer_state(2, 100)
    assert behind_shield(resting, resting.enemies[0]) is None


def test_an_archer_drawing_some_other_way_is_not() -> None:
    aside = archer_state(mm.ARCHER_DRAWING, 20, dx=60)
    assert behind_shield(aside, aside.enemies[0]) is None  # its line misses him
    away = archer_state(mm.ARCHER_DRAWING, 20, facing=3)
    assert behind_shield(away, away.enemies[0]) is None  # it faces up, and he is below


@pytest.mark.parametrize(
    ("offset", "speed", "facing"),
    [
        ((0, -60), (0, 48), Facing.UP),
        ((0, 60), (0, -48), Facing.DOWN),
        ((-60, 8), (48, 0), Facing.LEFT),
        ((60, 8), (-48, 0), Facing.RIGHT),
        ((60, -60), (0, 48), None),  # flying down a line that misses him
        ((0, -60), (0, -48), None),  # flying away from him
    ],
)
def test_an_arrow_in_flight_at_link_is_faced(
    offset: tuple[int, int], speed: tuple[int, int], facing: Facing | None
) -> None:
    values = {
        **sprite(0, 0x42, X + 200, Y, shape=0x12),
        **sprite(1, ARROW, X + offset[0], Y + offset[1], speed=speed),
    }
    now = seen(values, link_x=X, link_y=Y, sword=1, shield=1)
    guard = now.sprite(0)
    assert guard is not None and behind_shield(now, guard) is facing


def test_a_trooper_is_stood_off_from_while_it_spins_and_throws() -> None:
    for step, room in ((0, 0), (1, 0), (mm.TROOPER_SPINNING, 64), (mm.TROOPER_THROWING, 64)):
        values = {**sprite(0, TROOPER, X, Y - 60)}
        values[mm.SPRITE_STEP.at(0)] = step
        enemy = seen(values).sprite(0)
        assert enemy is not None and stand_off(enemy) == room
    values = {**sprite(0, 0x42, X, Y - 60)}
    values[mm.SPRITE_STEP.at(0)] = mm.TROOPER_SPINNING
    guard = seen(values).sprite(0)
    assert guard is not None and stand_off(guard) == 0  # a number that means nothing for a guard


def test_an_archer_is_come_at_head_on_and_a_soldier_from_anywhere() -> None:
    facing_down = archer_state(2, 100).enemies[0]
    assert tuple(angles(facing_down)) == (Facing.UP,)
    values = {**sprite(0, 0x42, X, Y - 60)}
    values[mm.SPRITE_FACING.at(0)] = 2  # down
    guard = seen(values).sprite(0)
    assert guard is not None and set(angles(guard)) == set(Facing)


def guard_in_pose(kind: int, pose: int) -> Sprite:
    values = {**sprite(0, kind, X, Y)}
    values[mm.SPRITE_POSE.at(0)] = pose
    guard = seen(values).sprite(0)
    assert guard is not None and guard.pose == pose
    return guard


def test_a_guards_sword_point_is_where_its_pose_draws_the_sword() -> None:
    middles = {}
    for pose in range(14):
        box = sword_point(guard_in_pose(0x41, pose))
        assert box is not None and box[2:] == (5, 5)
        middles[pose] = (box[0] + 2 - X, box[1] + 2 - Y)
    assert all(middles[pose][1] > 8 for pose in range(4))  # facing down, below the body
    assert all(middles[pose][0] < 0 for pose in range(4, 7))  # facing left
    assert all(middles[pose][1] < 0 for pose in range(7, 11))  # facing up, above it
    assert all(middles[pose][0] > 16 for pose in range(11, 14))  # facing right
    assert sword_point(guard_in_pose(0x42, 7)) == sword_point(guard_in_pose(0x41, 7))


def test_only_the_spear_guards_turn_a_swing_aside() -> None:
    assert sword_point(guard_in_pose(0x4B, 0)) is None  # the knife guard has no parry
    assert sword_point(guard_in_pose(0x6D, 0)) is None  # nor has a rat
    assert sword_point(guard_in_pose(0x41, 14)) is None  # a pose that draws no sword


def test_a_soldier_is_killed_with_no_swing_turned_aside() -> None:
    game = TacticGame(ARENA, START, [Enemy(0, X - 70, Y + 4, speed=0.5, kind=SOLDIER)])
    battle = Battle(spin=False)
    play(game, battle, 3000)
    assert battle.problem is None and game.enemies == []
    assert game.clinks == 0


def test_fought_plainly_a_soldier_turns_swings_aside() -> None:
    game = TacticGame(ARENA, START, [Enemy(0, X - 70, Y + 4, speed=0.5, kind=SOLDIER)])
    fighter = Fighter(spin=False)
    play(game, fighter, 3000)
    assert game.clinks >= 1


# --- fighting by the table ---


def test_an_archer_is_killed_from_behind_the_shield() -> None:
    game = TacticGame(ARENA, START, [Enemy(0, X, Y - 90, health=12, kind=ARCHER)])
    battle = Battle()
    reasons = play(game, battle, 3000)
    assert battle.problem is None and game.enemies == []
    assert game.health == 24 and game.arrowed == 0 and battle.lost == 0
    assert game.blocked >= 1
    assert any(reason.startswith("behind the shield") for reason in reasons)
    assert battle.used == {Weapon.SWORD} and battle.report["used"] == ["sword"]


def test_fought_plainly_the_archer_lands_its_arrows() -> None:
    game = TacticGame(ARENA, START, [Enemy(0, X, Y - 90, health=12, kind=ARCHER)])
    fighter = Fighter()
    play(game, fighter, 3000)
    assert game.arrowed >= 1 and game.health < 24


def test_a_trooper_is_fought_between_its_swings() -> None:
    game = TacticGame(ARENA, START, [Enemy(0, X, Y - 100, health=16, kind=TROOPER)])
    battle = Battle()
    reasons = play(game, battle, 3600)
    assert battle.problem is None and game.enemies == []
    assert game.balled == 0 and game.health == 24
    assert any("back from the ball n chain" in reason for reason in reasons)


def test_fought_plainly_the_trooper_lands_its_ball() -> None:
    game = TacticGame(ARENA, START, [Enemy(0, X, Y - 100, health=16, kind=TROOPER)])
    fighter = Fighter()
    play(game, fighter, 3600)
    assert game.balled >= 1


def test_a_buzzblob_is_shot_and_never_swung_at() -> None:
    game = TacticGame(ARENA, START, [Enemy(0, X + 100, Y - 40, kind=BUZZBLOB)], owned=["bow"])
    battle = Battle()
    play(game, battle)
    assert battle.problem is None and game.enemies == []
    assert battle.arrows == 1 and battle.swings == 0 and not swung(game)
    assert game.shocks == 0 and battle.used == {Weapon.BOW}


def test_a_buzzblob_is_left_alone_without_the_bow() -> None:
    game = TacticGame(ARENA, START, [Enemy(0, X + 100, Y - 40, kind=BUZZBLOB)])
    battle = Battle()
    play(game, battle)
    assert battle.problem is None and battle.left == ["buzzblob"]
    assert battle.reason == "left the buzzblob alone"
    assert not game.pressed or not any(game.pressed)  # nothing was pressed at all
    assert game.shocks == 0 and len(game.enemies) == 1


def test_a_red_eyegore_takes_the_bow_and_is_left_without_it() -> None:
    game = TacticGame(
        ARENA, START, [Enemy(0, X + 100, Y - 40, health=8, kind=RED_EYEGORE)], owned=["bow"]
    )
    battle = Battle()
    play(game, battle)
    assert battle.problem is None and game.enemies == [] and battle.arrows == 2

    game = TacticGame(ARENA, START, [Enemy(0, X + 100, Y - 40, health=8, kind=RED_EYEGORE)])
    battle = Battle()
    play(game, battle)
    assert battle.problem is None and len(battle.left) == 1 and not swung(game)


def test_an_eyegore_with_its_eye_shut_is_woken_before_it_is_shot() -> None:
    """Issue 29: an arrow does nothing to a shut eye, so Link goes near enough for
    it to open, and shoots then. Arrows are not loosed at it shut."""
    eyegore = Enemy(0, X + 100, Y - 40, health=8, speed=0, kind=RED_EYEGORE, eye=40)
    game = TacticGame(ARENA, START, [eyegore], owned=["bow"])
    battle = Battle()
    play(game, battle, 3000)
    assert battle.problem is None and game.enemies == []
    assert battle.arrows == 2 and eyegore.hits == 2  # none wasted on the shut eye


def test_the_bow_running_dry_leaves_a_bow_enemy_alive_and_says_so() -> None:
    game = TacticGame(
        ARENA,
        START,
        [Enemy(0, X + 100, Y - 40, health=12, kind=RED_EYEGORE)],
        owned=["bow"],
        arrows=2,
    )
    battle = Battle()
    play(game, battle)
    assert battle.problem is None and battle.arrows == 2
    assert len(battle.left) == 1 and game.enemies[0].health == 4


def test_a_room_of_both_kinds_takes_both_weapons() -> None:
    enemies = [Enemy(0, X - 60, Y, speed=0.5), Enemy(1, X + 110, Y - 60, kind=BUZZBLOB)]
    game = TacticGame(ARENA, START, enemies, owned=["bow"])
    battle = Battle()
    play(game, battle, 3000)
    assert battle.problem is None and game.enemies == []
    assert battle.used == {Weapon.SWORD, Weapon.BOW}
    assert game.shocks == 0 and battle.swings >= 2 and battle.arrows >= 1


def test_an_anti_fairy_in_the_room_does_not_stop_the_rest_being_fought() -> None:
    enemies = [Enemy(0, X - 60, Y, speed=0.5), Enemy(1, X + 110, Y - 60, kind=ANTIFAIRY)]
    game = TacticGame(ARENA, START, enemies)
    battle = Battle()
    play(game, battle, 3000)
    assert battle.problem is None and battle.left == ["antifairy"]
    assert [enemy.kind for enemy in game.enemies] == [ANTIFAIRY]


def test_only_the_wanted_are_fought() -> None:
    enemies = [Enemy(0, X - 60, Y, speed=0), Enemy(1, X + 60, Y, speed=0)]
    game = TacticGame(ARENA, START, enemies)
    battle = Battle(lambda enemy: enemy.slot == 1)
    play(game, battle, 3000)
    assert battle.problem is None and [enemy.slot for enemy in game.enemies] == [0]


def test_a_battle_link_dies_in_is_a_problem() -> None:
    # A trooper too tough to kill before its ball finds him, and one heart to lose.
    game = TacticGame(ARENA, START, [Enemy(0, X, Y - 20, health=200, speed=0, kind=TROOPER)])
    game.health = 8
    game.routine[0] = [mm.TROOPER_THROWING, 31]
    game.step()
    battle = Battle()
    play(game, battle, 3000)
    assert battle.problem == "Link died" and game.balled == 1


def test_the_swordsman_is_a_fighter_with_the_table_behind_it() -> None:
    fighter = swordsman(spin=False)
    assert fighter.angles is angles and fighter.shield is behind_shield
    assert fighter.stand_off is stand_off and fighter.sword_point is sword_point
    assert not fighter.spin and not fighter.one_hit


# --- walking past ---


def test_link_walks_past_what_he_cannot_fight_without_a_swing() -> None:
    game = TacticGame(ARENA, START, [Enemy(0, X - 60, Y, kind=ANTIFAIRY)])
    goal = (X - 120, Y)
    walk = Pass(goal)
    play(game, walk)
    assert walk.problem is None and walk.lost == 0 and game.touched == 0
    assert abs(game.px - goal[0]) <= 3 and abs(game.py - goal[1]) <= 3
    assert not swung(game) and walk.report == {"lost": 0, "dodges": walk.wary.dodges}


def test_a_walk_to_where_there_is_no_way_is_a_problem() -> None:
    game = TacticGame(ARENA, START)
    walk = Pass((X, at(0, 40)[1]))  # beyond the bottom wall
    play(game, walk)
    assert walk.problem is not None and walk.problem.startswith("did not get there")


def test_the_documented_table_is_the_table() -> None:
    page = Path(__file__).parent.parent / "docs" / "tactics.md"
    assert markdown_table() in page.read_text(encoding="utf-8").replace("\r\n", "\n")


def test_a_battle_with_areas_fights_from_each_in_turn() -> None:
    """Issue 45: kept to a box, Link fights what he can reach from it, then goes
    to fight from the next, as in the cave on the lake's south shore."""
    game = TacticGame(ARENA, START, [Enemy(0, X - 120, Y + 4, speed=0, kind=SOLDIER)])
    here = (X - 8, Y - 8, 40, 40)
    there = (X - 160, Y - 24, 80, 64)
    battle = Battle(spin=False, areas=(here, there))
    reasons = play(game, battle, 3000)
    assert battle.problem is None and game.enemies == []
    assert any(reason.startswith("going to fight from elsewhere") for reason in reasons)
    assert X - 160 <= GameState.read(game).link.x < X - 80


def test_outside_an_area_is_four_boxes_round_it() -> None:
    grid = TacticGame(ARENA, START, []).grid
    boxes = outside((X, Y, 32, 16), grid)
    assert len(boxes) == 4
    assert sum(w * h for _, _, w, h in boxes) == grid.width * 8 * grid.height * 8 - 32 * 16


def test_a_spin_attack_is_left_out_with_nothing_here_for_the_sword() -> None:
    """Issue 29: back in a room whose stalfos were dead, Link stood charging the
    sword for a spin while a red eyegore walked up to him."""
    game = TacticGame(
        ARENA, START, [Enemy(0, X + 100, Y - 40, health=8, kind=RED_EYEGORE)], owned=["bow"]
    )
    spinner = Spinner(Spinning((X + 16, Y)))
    reasons = play(game, spinner, 10)  # type: ignore[arg-type]
    assert spinner.done and spinner.released
    assert reasons == ["nothing here for a spin attack"]
    assert (game.px, game.py) == START

    game = TacticGame(ARENA, START, [Enemy(0, X + 100, Y - 40, speed=0.5)])
    spinner = Spinner(Spinning((X + 16, Y)))
    play(game, spinner, 10)  # type: ignore[arg-type]
    assert not spinner.done and not spinner.released


def test_with_no_shield_there_is_no_standing_behind_it() -> None:
    """On seed mykaDkx8MQ Link had none, and stood still for every arrow by the
    river until he died."""
    drawing = archer_state(mm.ARCHER_DRAWING, 20)
    bare = replace(drawing, inventory=state(sword=1, shield=0).inventory)
    assert behind_shield(drawing, drawing.enemies[0]) is Facing.UP
    assert behind_shield(bare, bare.enemies[0]) is None


def test_a_deadrock_turned_to_stone_is_no_enemy_until_it_wakes() -> None:
    """Issue 66: a hit turns it to stone, and its touch does no harm for a while."""
    rock = sprite(3, mm.DEADROCK, X + 40, Y, health=255)
    awake = seen(rock)
    stone = seen({**rock, mm.SPRITE_HARMLESS.at(3): mm.SPRITE_IS_HARMLESS | 1})
    assert [enemy.slot for enemy in awake.enemies] == [3] and stone.enemies == ()
    assert mm.DEADROCK in SWORD_KINDS
    # The same bit on another kind says nothing here.
    guard = sprite(3, 0x42, X + 40, Y, health=4)
    other = seen({**guard, mm.SPRITE_HARMLESS.at(3): mm.SPRITE_IS_HARMLESS})
    assert len(other.enemies) == 1


# --- floor tiles that fly ---


def test_a_flying_tile_is_broken_or_stepped_out_of_the_way_of() -> None:
    """Issue 68: the room under the Tower of Hera whose floor flies at Link."""
    game = TacticGame(ARENA, START, [])
    swat = Swat(START)
    here = {mm.LINK_X: X, mm.LINK_Y: Y, mm.FACING: 0}
    above = seen({**here, **sprite(0, 0x94, X, Y - 20, health=1, speed=(0, 32))})
    assert swat.update(above, game.grid) is Button.B and swat.swings == 1
    lying = seen({**here, **sprite(0, 0x94, X, Y - 80, health=1)})
    swat = Swat(START)
    assert swat.update(lying, game.grid) is Button.NONE  # it is above, where he looks
    beside = seen({**here, **sprite(0, 0x94, X - 80, Y + 4, health=1)})
    assert swat.update(beside, game.grid) is Button.LEFT


def test_a_tile_no_swing_gets_is_stepped_off_the_line_of() -> None:
    # It comes down at him from the upper right, and he goes from under it, not across.
    state = seen(
        {
            mm.LINK_X: X,
            mm.LINK_Y: Y,
            mm.FACING: 0,
            **sprite(0, 0x94, X + 40, Y - 28, health=1, speed=(-24, 32)),
        }
    )
    tile = next(each for each in state.sprites if each.kind == 0x94)
    assert Swat._meets(state.link, tile)
    assert Swat._step_off(state.link, tile) in (Button.LEFT, Button.UP)
    away = replace(tile, speed=(2.0, -2.0))
    assert not Swat._meets(state.link, away)


def test_the_tiles_are_done_once_none_has_flown_for_a_while() -> None:
    game = TacticGame(ARENA, START, [])
    swat = Swat(START)
    play(game, swat, 400)
    assert swat.done and swat.problem is None
