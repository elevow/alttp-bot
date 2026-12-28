"""The single actions on the made-up game: open, lift, cut, push, unlock, pull, collect, talk."""

from dataclasses import replace
from typing import cast

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.combat import Fighter
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing, GameState, Screen
from alttp_bot.interact import (
    CRYSTAL_SWITCH,
    Action,
    Buy,
    Collect,
    Drops,
    Gate,
    Lift,
    OpenChest,
    Pull,
    Push,
    Shift,
    StepOn,
    Strike,
    Talk,
    Under,
    Unlock,
    changes,
    do,
    liftables,
    pickups,
    useful,
)
from alttp_bot.items import Hop
from alttp_bot.rooms import Side
from alttp_bot.tiles import Terrain, TileGrid, TileReader, terrain
from dumps import HOUSE_VALUES, sprite, state
from fightgame import Enemy
from test_combat import ARENA
from test_pathfinding import X0, Y0, at
from thinggame import BLOCK, BUSH, DOORWAY, FLOOR, ThingGame

ANTIFAIRY = 0x15

START = at(19, 14)
# Two rooms with a wall between them, and a gap in the wall for a door two tiles wide.
HALVES = "\n".join(
    ["#" * 40]
    + ["#" + "." * 38 + "#"] * 12
    + ["#" * 18 + ".." + "#" * 20] * 4
    + ["#" + "." * 38 + "#"] * 12
    + ["#" * 40]
)


def play(game: ThingGame, action: Action | Fighter, frames: int = 2000) -> list[str]:
    """Carry an action out on the made-up game. Gives each of its reasons once."""
    reasons: list[str] = []
    current = GameState.read(game)
    for _ in range(frames):
        buttons = action.update(current, game.grid)
        if not reasons or reasons[-1] != action.reason:
            reasons.append(action.reason)
        if action.done:
            break
        game.step(buttons)
        current = GameState.read(game)
    return reasons


def play_buttons(game: ThingGame, action: Action, frames: int = 2000) -> list[Button]:
    """Carry an action out on the made-up game. Gives the buttons it held, frame by frame."""
    pressed: list[Button] = []
    for _ in range(frames):
        buttons = action.update(GameState.read(game), game.grid)
        if action.done:
            break
        pressed.append(buttons)
        game.step(buttons)
    return pressed


def tile(game: ThingGame, column: int, row: int) -> int:
    return game.tiles[row * 64 + column]


def corner(column: int, row: int) -> tuple[int, int]:
    return X0 + 8 * column, Y0 + 8 * row


# --- what changed ---


def test_changes_lists_what_link_gained_and_lost() -> None:
    before = state(keys=1, health=16, rupees=5)
    after = state(keys=0, health=24, rupees=5, lamp=1, magic=32)
    assert changes(before, after) == {
        "lamp": (0, 1),
        "keys": (1, 0),
        "magic": (0, 32),
        "health": (16, 24),
    }
    assert changes(before, before) == {}
    assert HOUSE_VALUES[mm.KEYS] == 0xFF  # outside a dungeon there are no keys to count
    assert changes(state(), state(keys=1)) == {"keys": (0, 1)}


# --- chests ---


def test_a_chest_is_opened_from_below_and_what_it_gave_is_read_afterwards() -> None:
    game = ThingGame(ARENA, START)
    chest = game.chest(game.put("chest", 10, 6, gives=mm.LAMP))
    action = OpenChest(chest)
    reasons = play(game, action)
    assert action.problem is None and action.opened
    assert action.got == {"lamp": (0, 1)}  # read from the game, not assumed
    assert game.opened == 1 and game.text == 0 and game.busy == 0
    assert GameState.read(game).can_act
    assert abs(game.px - X0 - 80) <= 1 and abs(game.py - Y0 - 56) <= 1  # just below it
    assert game.facing == mm.FACING_UP
    assert "pressing past what the chest gave" in reasons
    assert "waiting for the chest to finish" in reasons


def test_a_chest_already_open_or_one_that_will_not_open_is_a_problem() -> None:
    game = ThingGame(ARENA, START)
    thing = game.put("chest", 10, 6)
    game.opened = 1
    game.step()
    action = OpenChest(game.chest(thing))
    play(game, action)
    assert action.problem == "the chest is already open" and action.frames == 1

    game = ThingGame(ARENA, START)
    big = game.chest(game.put("chest", 10, 6, big=True, gives=mm.ENTRIES["bow"]))
    action = OpenChest(big, tries=2)
    play(game, action)
    assert action.problem == "the big chest did not open" and not action.opened
    assert game.opened == 0

    game.big_key = True
    action = OpenChest(big)
    play(game, action)
    assert action.problem is None and action.got == {"bow": (0, 1)}
    assert abs(game.px - X0 - 88) <= 1  # under the middle of it


def test_a_chest_that_cannot_be_got_to_is_a_problem() -> None:
    game = ThingGame(HALVES, at(10, 5))
    game.put("door", 18, 13)
    chest = game.chest(game.put("chest", 10, 22))
    action = OpenChest(chest)
    play(game, action)
    assert action.problem == "no way to the chest"


# --- lifting and cutting ---


def test_a_pot_is_lifted_and_thrown_and_what_was_under_it_is_seen() -> None:
    game = ThingGame(ARENA, START, health=8)
    game.put("pot", 10, 10, under="heart")
    action = Lift(corner(10, 10), name="the pot")
    reasons = play(game, action)
    assert action.problem is None and action.lifted
    assert action.under == Under(("heart",), Terrain.FLOOR)
    assert str(action.under) == "heart, on floor"
    assert game.lifted == ["pot"] and not game.carrying
    assert tile(game, 10, 10) == FLOOR
    assert reasons[-3:-1] == ["throwing the pot", "seeing what was underneath"]


def test_what_was_under_is_seen_even_if_link_picks_it_up_at_once() -> None:
    game = ThingGame(ARENA, at(10, 12), health=8)
    game.put("pot", 10, 10, under="heart")
    action = Lift(corner(10, 10), facing=Facing.UP)
    play(game, action)
    # He stood against it, so the heart went straight to him. It is still what was underneath.
    assert action.under is not None and action.under.sprites == ("heart",)


def test_a_pot_with_nothing_under_it_and_one_kept_in_hand() -> None:
    game = ThingGame(ARENA, START)
    game.put("pot", 10, 10)
    action = Lift(corner(10, 10), throw=False)
    play(game, action)
    assert action.under == Under((), Terrain.FLOOR) and str(action.under) == "nothing, on floor"
    assert game.carrying


def test_link_keeps_out_of_the_way_of_what_will_cross_the_spot_before_he_lifts() -> None:
    """Issue 29: anti-fairies hit Link as he stood to lift a pot or push a block in
    the Eastern Palace, and he has no way to step aside once he has begun."""
    spot = (2144, 8264)  # where he stands to lift the pot at (10, 10)
    for start in range(0, 120, 20):
        flier = Enemy(0, spot[0] + 100 + start, spot[1], kind=ANTIFAIRY, fly=(-1.0, 0.0))
        game = ThingGame(ARENA, START, [flier])
        game.put("pot", 10, 10)
        action = Lift(corner(10, 10))
        play(game, action)
        assert action.lifted and game.health == 24, start

    flier = Enemy(0, spot[0] + 100, spot[1], kind=ANTIFAIRY, fly=(-1.0, 0.0))
    game = ThingGame(ARENA, START, [flier])
    game.put("pot", 10, 10)
    action = Lift(corner(10, 10))
    reasons = play(game, action)
    assert action.stepped == 1
    assert "keeping out of the way of the antifairy until it goes by" in reasons
    action = Lift(corner(10, 10))
    action.watch = None  # as it was: he stands there and is hit
    game = ThingGame(
        ARENA, START, [Enemy(0, spot[0] + 100, spot[1], kind=ANTIFAIRY, fly=(-1.0, 0.0))]
    )
    game.put("pot", 10, 10)
    play(game, action)
    assert game.health == 16


def test_only_what_can_be_lifted_comes_up() -> None:
    game = ThingGame(ARENA, START)
    action = Lift(corner(10, 10))
    play(game, action)
    assert action.problem is not None and "nothing to lift" in action.problem
    assert action.frames == 1
    # A pot Link lifted on the way, for health, is done with when that is allowed.
    action = Lift(corner(10, 10), gone=True)
    play(game, action)
    assert action.done and action.problem is None and not action.lifted
    assert action.reason.endswith("is gone already")

    game.put("block", 10, 10)
    action = Lift(corner(10, 10), name="the block")
    play(game, action)
    assert action.problem == "the block did not come up" and not action.lifted
    assert tile(game, 10, 10) == BLOCK


def test_a_sign_is_lifted_from_a_side_and_never_read() -> None:
    game = ThingGame(ARENA, at(10, 16))  # straight below it, where A would read it
    game.put("sign", 10, 10)
    action = Lift(corner(10, 10), name="the sign")
    play(game, action)
    assert action.problem is None and game.lifted == ["sign"]
    assert game.facing != mm.FACING_UP

    game = ThingGame(ARENA, at(10, 16))
    game.put("sign", 10, 10)
    action = Lift(corner(10, 10), facing=Facing.UP, name="the sign")  # made to try from below
    reasons = play(game, action)
    assert action.problem == "the sign did not come up" and game.text == 0
    assert reasons and game.lifted == []


def test_a_bush_is_cut_with_the_sword_and_not_without_one() -> None:
    game = ThingGame(ARENA, START)
    game.put("bush", 10, 10, under="key")
    action = Lift(corner(10, 10), cut=True, name="the bush")
    play(game, action)
    assert action.problem is None and game.cut == ["bush"] and game.lifted == []
    assert action.under == Under(("small key",), Terrain.FLOOR)

    game = ThingGame(ARENA, START, sword=False)
    game.put("bush", 10, 10)
    action = Lift(corner(10, 10), cut=True)
    play(game, action)
    assert action.problem == "Link has no sword to cut with" and tile(game, 10, 10) == BUSH


def test_liftables_finds_bushes_and_signs() -> None:
    game = ThingGame(ARENA, START)
    game.put("bush", 10, 10)
    game.put("bush", 20, 4)
    game.put("sign", 30, 20)
    game.put("pot", 4, 4)
    grid = game.grid
    assert liftables(grid) == [corner(20, 4), corner(10, 10), corner(30, 20)]
    assert liftables(grid, signs=True) == [corner(30, 20)]
    assert liftables(grid, signs=False) == [corner(20, 4), corner(10, 10)]


# --- pushing ---


@pytest.mark.parametrize("way", list(Facing))
def test_a_block_is_pushed_one_step_each_way(way: Facing) -> None:
    game = ThingGame(ARENA, START)
    block = game.put("block", 10, 10)
    action = Push(corner(10, 10), way)
    play(game, action)
    dx, dy = {Facing.UP: (0, -2), Facing.DOWN: (0, 2), Facing.LEFT: (-2, 0), Facing.RIGHT: (2, 0)}[
        way
    ]
    assert action.problem is None and action.pushed and game.pushes == [way]
    assert (block.column, block.row) == (10 + dx, 10 + dy)
    assert tile(game, 10 + dx, 10 + dy) == BLOCK
    assert terrain(tile(game, 10 - dx, 10 - dy)) is Terrain.FLOOR


def test_a_block_that_will_not_go_that_way_is_given_up() -> None:
    game = ThingGame(ARENA, START)
    game.put("block", 10, 10, ways=frozenset({Facing.LEFT}))
    action = Push(corner(10, 10), Facing.RIGHT)
    play(game, action)
    assert action.problem == f"the block at {corner(10, 10)} did not move right".replace(", ", ",")
    assert not action.pushed and game.pushes == []
    assert action.frames < 400


def test_a_block_with_no_way_to_its_far_side_is_a_problem() -> None:
    game = ThingGame(ARENA, START)
    game.put("block", 1, 10)  # against the west wall, so there is nowhere to push it east from
    action = Push(corner(1, 10), Facing.RIGHT)
    play(game, action)
    assert action.problem is not None and action.problem.startswith("no way to the block")


def test_a_shift_walks_from_where_it_is_told_until_link_has_moved_far_enough() -> None:
    game = ThingGame(ARENA, START)
    block = game.put("block", 10, 10)
    x, y = corner(10, 10)
    action = Shift((x - 16, y - 8), Facing.RIGHT, far=8)
    play(game, action)
    assert action.problem is None and game.pushes == [Facing.RIGHT]
    assert (block.column, block.row) == (12, 10)


def test_a_hop_that_never_leaves_the_ground_is_given_up() -> None:
    """Issue 46: a hop walks on from its spot until Link has been in the air; on
    flat floor he never is."""
    game = ThingGame(ARENA, START)
    x, y = corner(10, 10)
    action = Hop((x, y), Facing.RIGHT)
    reasons = play(game, action)
    assert "hopping off the ledge" in reasons
    assert action.problem == "Link did not hop off the ledge"


def test_a_shift_that_moves_nothing_is_given_up() -> None:
    game = ThingGame(ARENA, START)
    game.put("block", 10, 10, ways=frozenset({Facing.LEFT}))
    x, y = corner(10, 10)
    action = Shift((x - 16, y - 8), Facing.RIGHT)
    play(game, action)
    assert action.problem is not None and action.problem.startswith("nothing moved")
    assert game.pushes == []


def test_a_pull_takes_hold_with_a_and_then_walks_back_holding_it() -> None:
    game = ThingGame(ARENA, START)
    x, y = corner(10, 10)
    action = Shift((x, y), Facing.DOWN, pull=True, far=4)
    pressed = play_buttons(game, action)
    holding = pressed[pressed.index(Button.A) :]
    assert action.problem is None
    assert holding[0] == Button.A and Button.A | Button.DOWN in holding


# --- locked doors ---


def test_a_locked_door_is_opened_with_a_key_and_the_key_is_spent() -> None:
    game = ThingGame(HALVES, at(10, 5), keys=1)
    near = game.put("door", 18, 13)
    action = Unlock(game.door(near, Side.SOUTH))
    play(game, action)
    assert action.problem is None and action.opened
    assert action.got == {"keys": (1, 0)} and game.keys == 0 and game.unlocked == 1
    assert tile(game, 18, 13) == DOORWAY
    assert game.py < Y0 + 8 * 13  # he stopped in front of it and did not go through
    assert GameState.read(game).can_act


def test_another_door_across_the_room_is_not_the_locked_one() -> None:
    """In the Eastern Palace's dark room a shutter stands in line with the locked
    door, 160 pixels off. Link was nearer the shutter, walked through that, and
    said that the lock was stuck."""
    game = ThingGame(ARENA, at(24, 10), keys=1)
    locked = game.put("door", 2, 10)
    game.put("door", 28, 10)
    action = Unlock(game.door(locked, Side.WEST))
    play(game, action)
    assert action.problem is None and action.opened
    assert tile(game, 2, 10) == DOORWAY and game.px < X0 + 8 * 8


def test_a_door_is_opened_from_its_other_face() -> None:
    # The room's list has the door from the far room's side. Link is on this side of it.
    game = ThingGame(HALVES, at(10, 5), keys=2)
    game.put("door", 18, 13)
    far = game.put("door", 18, 15)
    action = Unlock(game.door(far, Side.NORTH))
    play(game, action)
    assert action.problem is None and game.keys == 1
    assert tile(game, 18, 13) == DOORWAY and tile(game, 18, 15) == DOORWAY


def test_without_the_key_link_does_not_move() -> None:
    game = ThingGame(HALVES, at(10, 5))
    door = game.door(game.put("door", 18, 13), Side.SOUTH)
    action = Unlock(door)
    play(game, action)
    assert action.problem == "the door needs a small key, and Link has none"
    assert (game.px, game.py) == at(10, 5) and action.frames == 1

    big = game.door(game.things[0], Side.SOUTH, big=True)
    game.things[0].big = True
    action = Unlock(big)
    play(game, action)
    assert action.problem == "the door needs the big key, and Link does not have it"

    game.big_key = True
    action = Unlock(big, big_key=True)
    play(game, action)
    assert action.problem is None and action.opened and action.got == {}


def test_a_key_the_door_does_not_take_is_a_problem() -> None:
    game = ThingGame(HALVES, at(10, 5), keys=1)
    thing = game.put("door", 18, 13)
    thing.big = True  # it wants the big key whatever the room's list says
    action = Unlock(game.door(thing, Side.SOUTH))
    play(game, action)
    assert action.problem == "the small key door did not open" and game.keys == 1


# --- levers and switches ---


def test_a_lever_is_pulled_from_below() -> None:
    game = ThingGame(ARENA, START)
    slot = game.add_lever(10, 6)
    action = Pull(slot)
    reasons = play(game, action)
    assert action.problem is None and action.pulled and game.pulled
    assert "pulling the lever" in reasons and GameState.read(game).can_act

    action = Pull(3)
    play(game, action)
    assert action.problem == "no way to the lever"


def test_a_floor_switch_is_stood_on() -> None:
    game = ThingGame(ARENA, START)
    switch = game.floor_switch(10, 10)
    action = StepOn(switch)
    play(game, action)
    assert action.problem is None and game.pressed_switch
    assert not game.held[-1] & (Button.UP | Button.DOWN | Button.LEFT | Button.RIGHT)


def test_bombs_are_bought_from_below_the_counter() -> None:
    """Issue 62: as in Kakariko's shop, A below the bombs takes 50 rupees and
    gives ten bombs, one a frame, with nothing asked."""
    game = ThingGame(ARENA, START)
    game.rupees = 200
    action = Buy(game.shop(10, 6, 50, "bombs", 10), 50, "bombs")
    reasons = play(game, action)
    assert action.problem is None and action.bought
    assert action.got["bombs"] == (0, 10) and action.got["rupees"] == (200, 150)
    assert "being given the bombs on the counter" in reasons
    assert action.reason == "bought the bombs on the counter for 50 rupees"


def test_bombs_are_not_bought_with_too_few_rupees() -> None:
    game = ThingGame(ARENA, START)
    game.rupees = 49
    action = Buy(game.shop(10, 6, 50, "bombs", 10), 50, "bombs")
    play(game, action)
    assert action.problem == "49 rupees is too few for the bombs on the counter"
    assert not game.text and game.rupees == 49


def test_what_the_shopkeeper_will_not_sell_is_pressed_past() -> None:
    """If the price was not as thought, the shopkeeper says so, and nothing is bought."""
    game = ThingGame(ARENA, START)
    game.rupees = 60
    action = Buy(game.shop(10, 6, 80, "bombs", 10), 50, "bombs")
    play(game, action)
    assert action.problem == "the shopkeeper would not sell the bombs on the counter"
    assert not game.text and game.rupees == 60 and GameState.read(game).can_act


# --- pickups ---


def test_a_heart_is_picked_up_and_what_it_gave_is_read() -> None:
    game = ThingGame(ARENA, START, health=8)
    heart = game.drop("heart", 10, 10)
    action = Collect(heart.slot)
    play(game, action)
    assert action.problem is None and action.taken
    assert action.got == {"health": (8, 16)} and action.reason == "picked up the heart"
    assert game.loot == []


def test_a_heart_piece_is_picked_up_past_the_text_box_it_brings() -> None:
    """Issue 41: the one standing in the cave under the lumberjacks' tree."""
    game = ThingGame(ARENA, START)
    piece = game.drop("heart piece", 10, 10)
    action = Collect(piece.slot)
    play(game, action)
    assert action.problem is None and action.reason == "picked up the heart piece"
    assert game.text == 0 and game.items[mm.HEART_PIECES] == 1


def test_a_key_still_falling_is_waited_for() -> None:
    game = ThingGame(ARENA, START)
    key = game.drop("key", 21, 14, z=40)
    action = Collect(key.slot)
    reasons = play(game, action)
    assert reasons[0] == "waiting for the small key to land"
    assert action.problem is None and action.got == {"keys": (0, 1)}
    assert not any(game.held[:35])  # he did not set off until it was nearly down


def test_what_cannot_be_collected_is_a_problem() -> None:
    game = ThingGame(HALVES, at(10, 5))
    game.put("door", 18, 13)
    far = game.drop("heart", 10, 22)
    action = Collect(far.slot)
    play(game, action)
    assert action.problem == "no way to the heart"

    action = Collect(5)
    play(game, action)
    assert action.problem == "there is nothing to pick up in slot 5"


def test_pickups_are_listed_nearest_first() -> None:
    game = ThingGame(ARENA, START)
    far, near = game.drop("heart", 4, 4), game.drop("key", 22, 14)
    found = pickups(GameState.read(game))
    assert [sprite.slot for sprite in found] == [near.slot, far.slot]
    assert [sprite.name for sprite in found] == ["small key", "heart"]


def test_what_a_killed_enemy_leaves_is_waited_for_and_picked_up() -> None:
    game = ThingGame(ARENA, START, [Enemy(0, START[0] + 60, START[1])])
    game.carried[0] = "key"
    fighter = Fighter()
    play(game, fighter)
    assert fighter.problem is None and game.enemies == [] and game.keys == 0
    assert pickups(GameState.read(game)) == []  # it has not been left yet

    action = Drops()
    reasons = play(game, action)
    assert action.problem is None and action.taken == ["small key"] and action.left == []
    assert action.got.get("keys") == (0, 1) and game.keys == 1
    assert reasons[0] == "waiting to see what is dropped"
    assert action.reason == "picked up small key"


def test_a_pickup_is_worth_going_for_only_if_it_adds_something() -> None:
    arrows, bombs, heart, key = 0xE1, 0xDD, 0xD8, 0xE4
    assert not useful(state(arrows=30), arrows)  # as many as Link can carry
    assert useful(state(arrows=29), arrows)
    assert useful(state(arrows=30, arrow_upgrades=10), arrows)  # room for 40
    assert not useful(state(bombs=10), bombs) and useful(state(bombs=9), bombs)
    assert not useful(state(health=24, max_health=24), heart)
    assert useful(state(health=16, max_health=24), heart)
    assert useful(state(arrows=30, health=24, max_health=24), key)


def test_drops_takes_everything_it_can_and_says_what_it_left() -> None:
    game = ThingGame(HALVES, at(10, 5), health=8)
    game.put("door", 18, 13)
    game.drop("heart", 6, 6)
    game.drop("key", 30, 8)
    game.drop("heart", 10, 22)  # in the other half, behind the wall
    action = Drops()
    play(game, action)
    assert action.problem is None
    assert sorted(action.taken) == ["heart", "small key"] and action.left == ["heart"]
    assert game.keys == 1 and game.health == 16

    strict = ThingGame(HALVES, at(10, 5), health=8)
    strict.put("door", 18, 13)
    strict.drop("heart", 10, 22)
    action = Drops(strict=True)
    play(strict, action)
    assert action.problem == "could not get to the heart"

    # At full health a heart adds nothing, so it is not gone after.
    full = ThingGame(ARENA, START)
    full.drop("heart", 6, 6)
    full.drop("key", 20, 12)
    action = Drops(strict=True)
    play(full, action)
    assert action.problem is None and action.taken == ["small key"]
    assert [loot.kind for loot in full.loot] == ["heart"]

    fairy = ThingGame(ARENA, START)
    fairy.drop("fairy", 6, 6)
    fairy.drop("heart piece", 20, 12)
    action = Drops(strict=True, ignore=frozenset({0xE3}))
    play(fairy, action)
    assert action.problem is None and action.taken == ["heart piece"] and action.left == []
    assert [loot.kind for loot in fairy.loot] == ["fairy"]

    gone = ThingGame(ARENA, START, health=8)
    heart = gone.drop("heart", 6, 6)
    action = Drops(wait=10)
    action.update(GameState.read(gone), gone.grid)  # it goes for the heart...
    gone.loot.remove(heart)  # ...which is gone before the pick-up looks at it
    gone.step(Button.NONE)
    play(gone, action)
    assert action.problem is None and action.left == ["pickup"]

    empty = ThingGame(ARENA, START)
    action = Drops(wait=10)
    play(empty, action)
    assert action.problem is None and action.reason == "picked up nothing" and action.frames < 20

    action = Drops(wait=10, some=True)  # something was to be here
    play(empty, action)
    assert action.problem == "there was nothing to pick up"


# --- talking ---


def test_talking_goes_on_to_the_end_of_what_is_said() -> None:
    game = ThingGame(ARENA, START)
    person = game.person(10, 10, boxes=3)
    action = Talk(person.slot)
    reasons = play(game, action)
    assert action.problem is None and action.spoke and action.times == 1
    assert person.spoken == 1 and game.text == 0  # every box dismissed, and not begun again
    assert GameState.read(game).screen is Screen.PLAY
    assert any(reason.startswith("listening to") for reason in reasons)


def test_someone_who_speaks_only_when_touched_is_walked_into() -> None:
    game = ThingGame(ARENA, START)
    person = game.person(10, 10, boxes=1, touch=True)
    action = Talk(person.slot)
    play(game, action)
    assert action.problem is None and action.spoke and person.spoken == 1


def test_someone_who_hands_something_over_without_a_word_has_answered() -> None:
    # On a randomizer seed the uncle gives his item in a scene, with no text box.
    game = ThingGame(ARENA, START)
    person = game.person(10, 10, boxes=0, scene=90)
    action = Talk(person.slot)
    reasons = play(game, action)
    assert action.problem is None and action.spoke and action.times == 1 and person.spoken == 1
    assert any(reason.startswith("watching") for reason in reasons)


def test_what_is_handed_over_before_a_word_is_asked_counts() -> None:
    """King Zora on a seed sells as Link walks up: he is held in a scene with the
    item over his head, and A is never pressed."""
    game = ThingGame(ARENA, START)
    person = game.person(40, 10, boxes=0)
    action = Talk(person.slot)
    action.update(GameState.read(game), None)
    here = GameState.read(game)
    held = replace(
        state({**HOUSE_VALUES, mm.ANCILLA_KIND.at(0): mm.ITEM_RECEIPT}, cutscene=1),
        sprites=here.sprites,
    )
    assert held.screen is Screen.CUTSCENE
    action.update(held, None)
    assert action.spoke and action.times == 1


def test_someone_with_nothing_to_say_and_nobody_at_all() -> None:
    game = ThingGame(ARENA, START)
    person = game.person(10, 10, boxes=0)
    action = Talk(person.slot, tries=2)
    play(game, action)
    assert action.problem is not None and action.problem.endswith("had nothing to say")
    assert not action.spoke

    action = Talk(6)
    play(game, action)
    assert action.problem == "no way to them"


# --- the rest ---


def test_an_action_gives_up_when_link_dies_or_time_runs_out() -> None:
    game = ThingGame(ARENA, START)
    game.put("pot", 10, 10)
    game.health = 0
    game.step()
    lift = Lift(corner(10, 10))
    play(game, lift)
    assert lift.problem == "Link died"

    game = ThingGame(ARENA, START)
    person = game.person(10, 10, boxes=500)
    action = Talk(person.slot)
    action.timeout = 300
    play(game, action)
    assert action.problem is not None and action.problem.endswith("not done after 300 frames")
    assert action.update(GameState.read(game), game.grid) == Button.NONE  # done is done


class Tiles:
    """What `do` wants of a tile reader, for the made-up game."""

    def __init__(self, game: ThingGame) -> None:
        self.game = game
        self.invalidated = 0

    def update(self, emulator: object, state: GameState) -> TileGrid:
        return self.game.grid

    def invalidate(self) -> None:
        self.invalidated += 1


def test_do_steps_the_game_until_the_action_is_done() -> None:
    game = ThingGame(ARENA, START)
    game.put("pot", 10, 10, under="key")
    tiles = Tiles(game)
    seen: list[str] = []
    action = do(
        game,
        Lift(corner(10, 10)),
        cast(TileReader, tiles),
        lambda state, buttons, action: seen.append(action.reason),
    )
    assert isinstance(action, Lift) and action.problem is None and action.under is not None
    assert action.under.sprites == ("small key",)
    assert tiles.invalidated >= 1  # the room changed, so the tiles are read again
    assert "seeing what was underneath" in seen


def test_a_gate_is_not_walked_into_without_the_big_key() -> None:
    gate = Gate((352, 4208))
    gate.update(state(), None)
    assert gate.done and gate.problem == "the gate needs the big key, and Link does not have it"


def test_what_changed_counts_the_big_key() -> None:
    castle = mm.DUNGEON_HYRULE_CASTLE
    before = state(dungeon=castle)
    after = state(dungeon=castle, big_keys=mm.dungeon_bit(castle))
    assert changes(before, after) == {"big_key": (0, 1)}


def test_someone_who_answers_from_one_side_is_talked_to_from_it() -> None:
    """Issue 45: the man in the cave on the lake's south shore answers only from
    below, Link facing up."""
    game = ThingGame(ARENA, START)
    person = game.person(19, 20, boxes=1)  # below him: without a side, he faces down
    plain = ThingGame(ARENA, START)
    play(plain, Talk(plain.person(19, 20, boxes=1).slot))
    assert GameState.read(plain).link.facing is Facing.DOWN
    action = Talk(person.slot, facing=Facing.UP)
    play(game, action)
    link = GameState.read(game).link
    assert action.problem is None and person.spoken == 1
    assert link.facing is Facing.UP and link.y > person.y


def _by_the_switch(up: int, **more: int) -> GameState:
    x, y = at(19, 14)
    values = {**HOUSE_VALUES, mm.LINK_X: x, mm.LINK_Y: y, mm.FACING: 0, mm.SWORD: 1, mm.PEGS: up}
    return state({**values, **sprite(0, CRYSTAL_SWITCH, x - 1, y - 18, health=1)}, **more)


def test_a_crystal_switch_is_struck_only_if_the_other_pegs_are_up() -> None:
    """Issue 68: the Tower of Hera's pegs. 1 has the orange ones up."""
    grid = ThingGame(ARENA, START).grid
    x, y = at(19, 14)
    there = Strike((x - 1, y - 18), "orange")
    there.update(_by_the_switch(1), grid)
    assert there.done and there.problem is None and there.struck == 0
    strike = Strike((x - 1, y - 18), "orange")
    pressed = [strike.update(_by_the_switch(0), grid) for _ in range(12)]
    assert Button.B in pressed and strike.struck == 1 and not strike.done
    for _ in range(60):
        strike.update(_by_the_switch(1), grid)  # they have turned
    assert strike.done and strike.problem is None


def test_a_crystal_switch_wants_a_sword_and_gives_up_if_it_does_nothing() -> None:
    grid = ThingGame(ARENA, START).grid
    x, y = at(19, 14)
    bare = Strike((x - 1, y - 18), "orange")
    bare.update(_by_the_switch(0, sword=0), grid)
    assert bare.done and "no sword" in str(bare.problem)
    stuck = Strike((x - 1, y - 18), "orange", tries=2)
    for _ in range(600):
        stuck.update(_by_the_switch(0), grid)
    assert stuck.done and "did not turn the pegs" in str(stuck.problem)
