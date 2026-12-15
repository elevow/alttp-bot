"""Sword combat: the sword's reach, where to stand, whom to fight, and fights on a made-up game."""

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.combat import (
    BODY,
    FULL,
    SWING,
    SWING_FRAMES,
    Fighter,
    SwordTables,
    choose_target,
    fight,
    gap,
    overlap,
    stance,
    stances,
    swing_box,
)
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing, GameState
from alttp_bot.pathfinding import NavGrid
from alttp_bot.tiles import TileGrid
from dumps import DYING_VALUES, GUARD_VALUES, KNIFE_GUARD, memory, sprite
from fightgame import SHAPE, Enemy, FightGame
from test_pathfinding import WALLED, FixedTiles, at, room, walls_of

type Box = tuple[int, int, int, int]

ARENA = """
########################################
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
#......................................#
########################################
"""
MIDDLE = at(19, 14)


def arena() -> tuple[TileGrid, list[Box]]:
    grid = room(ARENA)
    return grid, walls_of(grid, NavGrid(grid))


def body(x: int, y: int) -> Box:
    return x + BODY[0], y + BODY[1], BODY[2], BODY[3]


# --- the sword's reach ---


def test_a_swing_can_hit_on_seven_of_its_thirteen_frames() -> None:
    for facing in Facing:
        boxes = SWING[facing]
        assert len(boxes) == SWING_FRAMES
        assert [box is not None for box in boxes] == [False] * 3 + [True] * 7 + [False] * 3
        assert boxes[FULL] == boxes[FULL + 3]  # right out for four frames


def test_the_sword_reaches_the_way_link_faces() -> None:
    link = body(0, 0)
    for facing, (dx, dy) in (
        (Facing.UP, (0, -1)),
        (Facing.DOWN, (0, 1)),
        (Facing.LEFT, (-1, 0)),
        (Facing.RIGHT, (1, 0)),
    ):
        blade = swing_box(facing, 0, 0)
        assert blade is not None
        # Right out, the blade goes 8 to 19 pixels past his body on that side and no other.
        beyond = {
            (0, -1): link[1] - blade[1],
            (0, 1): blade[1] + blade[3] - (link[1] + link[3]),
            (-1, 0): link[0] - blade[0],
            (1, 0): blade[0] + blade[2] - (link[0] + link[2]),
        }
        assert 8 <= beyond[dx, dy] <= 19, (facing, beyond)
        assert beyond[-dx, -dy] < 0
    assert swing_box(Facing.UP, 100, 200) == (101, 189, 12, 12)
    assert swing_box(Facing.UP, 100, 200, 0) is None and swing_box(Facing.UP, 0, 0, 13) is None


def test_boxes_overlap_and_have_gaps() -> None:
    assert overlap((0, 0, 10, 10), (9, 9, 5, 5))
    assert not overlap((0, 0, 10, 10), (10, 0, 5, 5))  # touching edges do not overlap
    assert gap((0, 0, 10, 10), (10, 0, 5, 5)) == 0
    assert gap((0, 0, 10, 10), (14, 0, 5, 5)) == 4
    assert gap((0, 0, 10, 10), (14, 30, 5, 5)) == 20  # the further apart of the two axes
    assert gap((20, 20, 4, 4), (0, 0, 10, 10)) == 10


ENEMY: Box = (500, 300, 16, 24)


def test_from_a_stance_the_sword_reaches_and_the_body_does_not() -> None:
    for facing in Facing:
        x, y = stance(facing, ENEMY)
        blade = swing_box(facing, x, y)
        assert blade is not None and overlap(blade, ENEMY)
        assert 4 <= gap(body(x, y), ENEMY) <= 12, facing
        spots = stances(facing, ENEMY)
        assert spots[0] == (x, y) and len(spots) > 10 and len(set(spots)) == len(spots)
        for spot in spots:
            blade = swing_box(facing, *spot)
            assert blade is not None and overlap(blade, ENEMY)
            assert gap(body(*spot), ENEMY) >= 2


def test_the_live_hitbox_is_worked_out_from_the_roms_table() -> None:
    data = bytearray(0x111)
    index = Facing.LEFT.value * 8 + 5 + 1
    data[index], data[65 + index], data[130 + index], data[195 + index] = 0xF8, 15, 4, 12
    data[260 + 1] = 1  # no hitbox on the first step
    tables = SwordTables(bytes(data))
    state = GameState.parse(
        memory(
            {
                **GUARD_VALUES,
                mm.FACING: mm.FACING_LEFT,
                mm.SWORD_STEP: 5,
                mm.SWORD_OFFSET_X: 0xFC,
                mm.SWORD_OFFSET_Y: 6,
            }
        )
    )
    link = state.link
    assert tables.box(link) == (link.x - 4 - 8, link.y + 6 + 4, 15, 12)

    def with_sword(**changes: int) -> GameState:
        values = {**GUARD_VALUES, mm.SWORD_OFFSET_X: 0, mm.SWORD_OFFSET_Y: 0}
        values.update({mm.ENTRIES[name]: value for name, value in changes.items()})
        return GameState.parse(memory(values))

    assert tables.box(with_sword(sword_step=1).link) is None
    assert tables.box(GameState.parse(memory(GUARD_VALUES)).link) is None  # the sword is away
    spinning = with_sword(sword_step=0x90).link
    assert tables.box(spinning) == (spinning.x - 14, spinning.y - 10, 44, 45)


# --- whom to fight ---


def guards(*places: tuple[int, int]) -> GameState:
    values = {**GUARD_VALUES, mm.LINK_X: MIDDLE[0], mm.LINK_Y: MIDDLE[1]}
    for slot in range(3):
        values.update(sprite(slot, 0, 0, 0, state=0))
    for slot, (dx, dy) in enumerate(places):
        values.update(
            sprite(slot, KNIFE_GUARD, MIDDLE[0] + dx, MIDDLE[1] + dy, health=4, shape=SHAPE)
        )
    return GameState.parse(memory(values))


def test_the_target_is_the_nearest_or_whatever_stands_on_the_path() -> None:
    state = guards((60, 0), (0, -120))
    near, far = state.enemies
    assert choose_target(state, state.enemies) is near
    link = state.link
    north = [(link.x, link.y - 160)]
    assert choose_target(state, state.enemies, north) is far  # it blocks the way north
    west = [(link.x - 160, link.y)]
    assert choose_target(state, state.enemies, west) is near  # nothing on the way: the nearest
    assert choose_target(state, ()) is None


# --- one frame's decision ---


def decide(state: GameState) -> tuple[Button, Fighter]:
    fighter = Fighter()
    return fighter.update(state, room(ARENA)), fighter


def faced(state: GameState, facing: int, **more: int) -> GameState:
    values = {**GUARD_VALUES, mm.LINK_X: MIDDLE[0], mm.LINK_Y: MIDDLE[1], mm.FACING: facing}
    for slot in range(3):
        values.update(sprite(slot, 0, 0, 0, state=0))
    for sprite_ in state.enemies:
        values.update(
            sprite(
                sprite_.slot,
                sprite_.kind,
                sprite_.position.x,
                sprite_.position.y,
                health=4,
                shape=SHAPE,
            )
        )
    values.update({mm.ENTRIES[name].at(0): value for name, value in more.items()})
    return GameState.parse(memory(values))


def beside(facing: Facing) -> GameState:
    """A guard standing just where a swing that way reaches it."""
    blank = guards((1000, 1000))
    dx, dy, width, height = blank.enemies[0].box
    px, py = blank.enemies[0].position.x, blank.enemies[0].position.y
    # Put the guard so that the stance for it is where Link stands.
    sx, sy = stance(facing, (0, 0, width, height))
    return faced(guards((-sx - (dx - px), -sy - (dy - py))), facing.value)


def test_an_enemy_in_reach_is_swung_at() -> None:
    for facing in Facing:
        buttons, fighter = decide(beside(facing))
        assert buttons == Button.B, (facing, fighter.reason)
        assert fighter.swings == 1 and fighter.reason == "swinging at the green knife guard"


def test_an_enemy_in_reach_another_way_is_turned_to() -> None:
    state = faced(beside(Facing.LEFT), mm.FACING_UP)
    buttons, fighter = decide(state)
    assert buttons == Button.LEFT and fighter.reason == "turning left to the green knife guard"


def test_an_enemy_just_hit_is_not_swung_at_again() -> None:
    for timer in ("sprite_recoil", "sprite_damage_timer"):
        state = faced(beside(Facing.RIGHT), mm.FACING_RIGHT, **{timer: 10})
        buttons, fighter = decide(state)
        assert Button.B not in buttons, fighter.reason


def test_link_steps_back_from_an_enemy_about_to_touch_him() -> None:
    # Two pixels off his right side, and safe from the sword for a moment.
    state = guards((1000, 1000))
    dx = state.enemies[0].box[0] - state.enemies[0].position.x
    dy = state.enemies[0].box[1] - state.enemies[0].position.y
    close = faced(guards((16 + 2 - dx, 8 - dy)), mm.FACING_RIGHT, sprite_damage_timer=10)
    buttons, fighter = decide(close)
    assert buttons == Button.LEFT and fighter.reason == "stepping back from the green knife guard"


def test_a_fight_is_over_when_link_dies_or_time_runs_out() -> None:
    dead = GameState.parse(memory({**DYING_VALUES, **sprite(0, KNIFE_GUARD, 2500, 8600, health=4)}))
    buttons, fighter = decide(dead)
    assert fighter.done and fighter.problem == "Link died" and buttons == Button.NONE
    fighter = Fighter(timeout=3)
    state = guards((100, 0))
    for _ in range(4):
        fighter.update(state, room(ARENA))
    assert fighter.done and fighter.problem == "still fighting after 3 frames"
    with_nobody = Fighter()
    for _ in range(25):
        with_nobody.update(guards(), room(ARENA))
    assert with_nobody.done and with_nobody.problem is None
    assert with_nobody.reason == "no enemy is left"


# --- whole fights on the made-up game ---


def battle(game: FightGame, grid: TileGrid, **options: object) -> Fighter:
    return fight(game, FixedTiles(grid), **options)  # type: ignore[arg-type]


def test_one_enemy_is_killed_without_being_touched() -> None:
    grid, walls = arena()
    for dx, dy in ((70, 0), (-70, 0), (0, 70), (0, -70), (50, 40), (-40, -55)):
        enemy = Enemy(0, MIDDLE[0] + dx, MIDDLE[1] + dy)
        game = FightGame([enemy], walls, MIDDLE)
        fighter = battle(game, grid)
        assert fighter.problem is None, (dx, dy, fighter.problem)
        assert not game.enemies and enemy.hits == 2  # four health, two a hit
        assert game.health == 24 and fighter.lost == 0
        assert fighter.swings == 2 and fighter.frames < 400


def test_two_enemies_from_two_sides_are_both_killed() -> None:
    grid, walls = arena()
    for first, second in (((60, 0), (-60, 0)), ((0, 64), (60, 0)), ((40, 40), (-50, 30))):
        game = FightGame(
            [
                Enemy(0, MIDDLE[0] + first[0], MIDDLE[1] + first[1]),
                Enemy(1, MIDDLE[0] + second[0], MIDDLE[1] + second[1]),
            ],
            walls,
            MIDDLE,
        )
        fighter = battle(game, grid, spin=False)
        assert fighter.problem is None, (first, second, fighter.problem)
        assert not game.enemies and fighter.lost <= 8 and fighter.frames < 900
        assert fighter.spins == 0


def test_a_spin_attack_is_charged_when_there_is_time_and_let_go_among_them() -> None:
    grid, walls = arena()
    game = FightGame(
        [
            Enemy(0, MIDDLE[0] + 104, MIDDLE[1] - 8, speed=0.75),
            Enemy(1, MIDDLE[0] - 100, MIDDLE[1] + 8, speed=0.75),
        ],
        walls,
        MIDDLE,
    )
    reasons: list[str] = []
    fighter = battle(game, grid, on_frame=lambda state, held, f: reasons.append(f.reason))
    assert fighter.problem is None, fighter.problem
    assert fighter.spins == 1 and game.spins == 1
    assert "charging a spin attack" in reasons and "holding a spin attack ready" in reasons
    assert not game.enemies and game.health == 24
    # Told not to, he fights them one at a time.
    again = FightGame(
        [Enemy(0, MIDDLE[0] + 80, MIDDLE[1] - 8), Enemy(1, MIDDLE[0] - 80, MIDDLE[1] + 8)],
        walls,
        MIDDLE,
    )
    plain = battle(again, grid, spin=False)
    assert plain.problem is None and again.spins == 0 and plain.spins == 0


def test_a_charge_the_game_did_not_take_is_let_go_and_pressed_again() -> None:
    """Issue 53: on the frame a spin attack ended in the flooded sewer the game did
    not take the press that began the next charge. B stayed held, so the sword never
    came out, and Link stood there until the fight ran out of time."""
    grid, walls = arena()
    game = FightGame(
        [
            Enemy(0, MIDDLE[0] + 104, MIDDLE[1] - 8, speed=0.75),
            Enemy(1, MIDDLE[0] - 100, MIDDLE[1] + 8, speed=0.75),
        ],
        walls,
        MIDDLE,
    )
    one = game._one
    eaten: list[Button] = []

    def miss_the_first_press(buttons: Button) -> None:
        if Button.B in buttons and not eaten:
            eaten.append(buttons)
            game._b = True  # the game takes it for B held from before: nothing is drawn
        one(buttons)

    game._one = miss_the_first_press  # type: ignore[method-assign]
    reasons: list[str] = []
    fighter = battle(game, grid, on_frame=lambda state, held, f: reasons.append(f.reason))
    assert fighter.problem is None, fighter.problem
    assert "letting go of B: the sword did not come out" in reasons
    assert not game.enemies and fighter.frames < 900


def test_fighting_for_one_hit_stops_at_the_first_that_lands() -> None:
    grid, walls = arena()
    enemy = Enemy(0, MIDDLE[0] + 70, MIDDLE[1], health=8)
    game = FightGame([enemy], walls, MIDDLE)
    fighter = battle(game, grid, one_hit=True)
    assert fighter.problem is None and fighter.reason == "hit the green knife guard: going on"
    assert enemy.hits == 1 and game.enemies == [enemy] and fighter.swings == 1


def test_an_enemy_round_a_wall_is_walked_to() -> None:
    grid = room(WALLED)
    walls = walls_of(grid, NavGrid(grid))
    start = at(1, 1)
    far = at(8, 3)
    enemy = Enemy(0, far[0], far[1], speed=0)
    game = FightGame([enemy], walls, start)
    fighter = battle(game, grid)
    assert fighter.problem is None, fighter.problem
    assert not game.enemies and game.health == 24
    assert max(y for _, y in game.path) > start[1] + 16  # he went down and round the wall


def test_going_round_to_an_enemy_without_moving_soon_counts_it_out_of_reach() -> None:
    """Issue 50: pressed against the fortune teller's house, where the tiles showed a
    way, Link went round to a guard for a minute without moving."""
    grid = room(WALLED)
    start = at(1, 1)
    # In the game, though not in the tiles, he is boxed in where he stands.
    box = [(start[0] - 2, start[1] + 6, 20, 2), (start[0] - 2, start[1] + 24, 20, 2)]
    box += [(start[0] - 2, start[1] + 6, 2, 20), (start[0] + 16, start[1] + 6, 2, 20)]
    far = at(8, 3)
    game = FightGame(
        [Enemy(0, far[0], far[1], speed=0)], [*walls_of(grid, NavGrid(grid)), *box], start
    )
    reasons: list[str] = []
    fighter = battle(game, grid, on_frame=lambda state, held, f: reasons.append(f.reason))
    assert fighter.problem == "1 out of reach", fighter.problem
    assert any(reason.startswith("not getting round to the") for reason in reasons)
    assert fighter.frames < 400


SEALED = """
############
#....#.....#
#....#.....#
#....#.....#
#....#.....#
#....#.....#
#....#.....#
############
"""


def test_an_enemy_there_is_no_way_to_ends_the_fight_with_a_reason() -> None:
    grid = room(SEALED)
    walls = walls_of(grid, NavGrid(grid))
    far = at(8, 3)
    game = FightGame([Enemy(0, far[0], far[1], speed=0)], walls, at(1, 3))
    fighter = battle(game, grid)
    assert fighter.problem == "1 out of reach"
    assert fighter.frames < 200 and fighter.swings == 0 and game.health == 24


def test_only_the_wanted_enemies_are_fought() -> None:
    grid, walls = arena()
    game = FightGame(
        [
            Enemy(0, MIDDLE[0] + 60, MIDDLE[1], speed=0),
            Enemy(1, MIDDLE[0] - 60, MIDDLE[1], speed=0),
        ],
        walls,
        MIDDLE,
    )
    fighter = battle(game, grid, wanted=lambda enemy: enemy.slot == 1)
    assert fighter.problem is None
    assert [enemy.slot for enemy in game.enemies] == [0]


def test_what_stands_on_the_path_is_fought_first() -> None:
    grid, walls = arena()
    near, far = (
        Enemy(0, MIDDLE[0] + 40, MIDDLE[1], speed=0),
        Enemy(1, MIDDLE[0], MIDDLE[1] - 64, speed=0),
    )
    game = FightGame([near, far], walls, MIDDLE)
    first: list[int] = []

    def watch(state: GameState, held: Button, fighter: Fighter) -> None:
        if fighter.target is not None and not first:
            first.append(fighter.target.slot)

    fighter = battle(game, grid, path=[(MIDDLE[0], MIDDLE[1] - 72)], on_frame=watch, spin=False)
    assert fighter.problem is None and first == [1]


def test_link_never_presses_anything_while_thrown_back() -> None:
    grid, walls = arena()
    game = FightGame([Enemy(0, MIDDLE[0] + 60, MIDDLE[1], speed=0)], walls, MIDDLE)
    game.frozen = 30
    held: list[Button] = []
    reasons: list[str] = []

    def watch(state: GameState, buttons: Button, fighter: Fighter) -> None:
        held.append(buttons)
        reasons.append(fighter.reason)

    fighter = battle(game, grid, on_frame=watch)
    assert fighter.problem is None
    assert set(held[:30]) == {Button.NONE} and set(reasons[:30]) == {"thrown back"}


@pytest.mark.parametrize("seed", range(6))
def test_fights_from_many_starts_are_won(seed: int) -> None:
    grid, walls = arena()
    spots = [(60, -30), (-64, 20), (30, 64), (-30, -60), (70, 50), (-70, -40), (10, 72)]
    one, two = spots[seed], spots[(seed + 3) % len(spots)]
    game = FightGame(
        [
            Enemy(0, MIDDLE[0] + one[0], MIDDLE[1] + one[1], speed=0.5 + seed * 0.05),
            Enemy(1, MIDDLE[0] + two[0], MIDDLE[1] + two[1], speed=0.4),
        ],
        walls,
        MIDDLE,
    )
    fighter = battle(game, grid)
    assert fighter.problem is None, fighter.problem
    assert not game.enemies and fighter.lost <= 8
