"""The Armos Knights fight, on its parts and on the made-up game (`armosgame`)."""

from alttp_bot.bosses import (
    ARMOS_KNIGHT,
    ARMOS_ROOM,
    ArmosKnights,
    Knight,
    boss_for,
    clear_of,
    column_shot,
    coming_down,
    in_row,
    landings,
    marching,
)
from alttp_bot.combat import overlap
from alttp_bot.gamestate import Facing
from alttp_bot.tactics import Weapon
from armosgame import ArmosGame
from test_interact import play


def knight(x: int, y: int, *, moving: tuple[int, int] = (0, 0), slot: int = 0) -> Knight:
    """A knight whose ground box's top left is at a point, moving so many pixels a frame."""
    dx, dy = moving
    trail = [(x - dx * (5 - frame), y - dy * (5 - frame)) for frame in range(6)]
    return Knight(slot, (x, y, 16, 16), trail, health=48)


# --- the parts ---


def test_a_knight_is_known_by_how_it_has_moved() -> None:
    still, going = knight(100, 100), knight(100, 100, moving=(1, -1))
    assert still.velocity == (0.0, 0.0) and going.velocity == (1.0, -1.0)
    assert going.ahead(10)[:2] == (110, 90)
    assert going.swept(10) == (100, 90, 26, 26)


def test_a_shot_up_a_column_leads_a_knight_crossing_it() -> None:
    # Link at (100, 200): his arrow goes up from x = 108.
    facing, off = column_shot((100, 200), knight(100, 100)) or (None, 0.0)
    assert facing is Facing.UP and off == 0.0  # straight above, standing still: dead on
    # Walking right at a pixel a frame, it will have gone on by the time the arrow
    # gets there: it is shot at while still to the left of the column.
    _, off = column_shot((100, 200), knight(100, 100, moving=(1, 0))) or (None, 0.0)
    assert off < -30
    _, off = column_shot((100, 200), knight(100 + round(off), 100, moving=(1, 0))) or (None, 0.0)
    assert abs(off) <= 2


def test_a_shot_down_a_column_and_none_along_a_row() -> None:
    assert (column_shot((100, 100), knight(100, 200)) or (None,))[0] is Facing.DOWN
    assert column_shot((100, 100), knight(140, 108)) is None  # level with him
    assert column_shot((100, 100), knight(100, 140)) is None  # too near


def test_link_keeps_clear_of_where_the_knights_are_going() -> None:
    coming = knight(100, 150, moving=(0, 2))
    assert clear_of([knight(100, 150)], (100, 200))
    assert not clear_of([coming], (100, 200))  # in 20 frames it is on him
    assert clear_of([coming], (140, 200))


def test_a_shot_at_a_knight_by_the_back_wall_waits_for_it_to_come_down() -> None:
    # The arrow takes about 43 frames to get there, and a hop is 32.
    standing = knight(100, 100)
    landing = Knight(0, (100, 100, 16, 16), standing.trail, health=48, hop=21)
    assert column_shot((100, 200), landing, top=100) is not None  # low again by then
    high = Knight(0, (100, 100, 16, 16), standing.trail, health=48, hop=5)
    assert column_shot((100, 200), high, top=100) is None  # high in its hop by then
    assert column_shot((100, 200), high) is not None  # with no wall, it is met as drawn


def test_a_row_coming_down_the_room_is_kept_clear_of_far_ahead() -> None:
    row = [knight(100 + 28 * slot, 50, moving=(0, 1), slot=slot) for slot in range(3)]
    assert in_row(row) and marching(row)
    assert not marching([knight(100, 50, moving=(1, 0)), knight(128, 50, moving=(1, 0))])
    assert not in_row([knight(100, 50), knight(128, 90)])
    below = (128, 180)  # under the middle one, well below
    assert clear_of(row, below)  # for the usual 20 frames
    assert not clear_of(row, below, 160)
    gap = row[:1] + row[2:]  # the middle one shot dead
    assert clear_of(gap, below, 160, 0)
    standing = coming_down(knight(128, 50))
    assert standing.velocity == (0.0, 1.0)


def test_the_last_knight_may_come_down_short_of_where_it_flies_at() -> None:
    flying = knight(100, 40)  # its position is (104, 44)
    down = landings(flying, (104, 100))
    assert down[0] == (100, 80, 16, 16) and down[-1] == (100, 96, 16, 16)
    assert not any(overlap(box, (100, 120, 16, 16)) for box in down)  # past it is clear


def test_the_boss_room_has_its_fight() -> None:
    assert isinstance(boss_for(ARMOS_ROOM), ArmosKnights)
    assert boss_for(0x12) is None


# --- the fight on the made-up game ---


def test_the_bow_beats_the_six_and_the_last() -> None:
    game = ArmosGame(arrows=25)
    fight = ArmosKnights()
    play(game, fight, frames=fight.timeout)
    assert fight.problem is None, fight.reason
    assert not any(enemy.kind == ARMOS_KNIGHT for enemy in game.enemies)
    assert Weapon.BOW in fight.used and fight.leaps >= 1
    assert fight.lost <= 8  # a heart at most


def test_when_the_arrows_run_out_the_sword_takes_over() -> None:
    game = ArmosGame(arrows=6)
    fight = ArmosKnights()
    play(game, fight, frames=fight.timeout)
    assert fight.problem is None, fight.reason
    assert fight.used == {Weapon.BOW, Weapon.SWORD}
    assert game.arrows == 0


def test_without_a_bow_the_sword_beats_the_last_two() -> None:
    game = ArmosGame(knights=2, arrows=0, owned=())
    fight = ArmosKnights()
    play(game, fight, frames=fight.timeout)
    assert fight.problem is None, fight.reason
    assert fight.used == {Weapon.SWORD} and fight.arrows == 0
    assert fight.leaps >= 1
