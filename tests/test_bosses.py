"""The Armos Knights fight, on its parts and on the made-up game (`armosgame`)."""

from alttp_bot.bosses import (
    ARMOS_KNIGHT,
    ARMOS_ROOM,
    ArmosKnights,
    Knight,
    boss_for,
    clear_of,
    column_shot,
)
from alttp_bot.gamestate import Facing
from alttp_bot.tactics import Weapon
from armosgame import ArmosGame
from test_combat import ARENA
from test_interact import play
from test_pathfinding import at

MIDDLE = at(20, 12)
"""The middle of the ring: the middle of the arena, near enough."""
BELOW = at(19, 22)
"""Where Link comes in, below the ring."""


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


def test_the_boss_room_has_its_fight() -> None:
    assert isinstance(boss_for(ARMOS_ROOM), ArmosKnights)
    assert boss_for(0x12) is None


# --- the fight on the made-up game ---


def test_the_bow_beats_the_six_and_the_last() -> None:
    game = ArmosGame(ARENA, BELOW, MIDDLE, arrows=50)
    fight = ArmosKnights()
    play(game, fight, frames=fight.timeout)
    assert fight.problem is None, fight.reason
    assert not any(enemy.kind == ARMOS_KNIGHT for enemy in game.enemies)
    assert fight.used == {Weapon.BOW}
    assert fight.leaps >= 1
    assert game.health > 0


def test_without_arrows_the_sword_does_it() -> None:
    game = ArmosGame(ARENA, BELOW, MIDDLE, arrows=0, owned=())
    fight = ArmosKnights()
    play(game, fight, frames=fight.timeout)
    assert fight.problem is None, fight.reason
    assert fight.used == {Weapon.SWORD} and fight.arrows == 0


def test_when_the_arrows_run_out_the_sword_takes_over() -> None:
    game = ArmosGame(ARENA, BELOW, MIDDLE, arrows=6)
    fight = ArmosKnights()
    play(game, fight, frames=fight.timeout)
    assert fight.problem is None, fight.reason
    assert fight.used == {Weapon.BOW, Weapon.SWORD}
    assert game.arrows == 0
