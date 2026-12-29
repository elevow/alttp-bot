"""The item menu and the four items, on the made-up game."""

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing, GameState, Plane, Position, Screen
from alttp_bot.interact import Action
from alttp_bot.items import (
    DASH_ITEM,
    ITEMS,
    Bomb,
    Bonk,
    BreakWall,
    Cast,
    Cloak,
    Dig,
    Equip,
    Fly,
    Hook,
    Item,
    LightTorch,
    Pound,
    Read,
    Shoot,
    Throw,
    aim,
    cannot_use,
    clear_line,
    register,
)
from alttp_bot.pathfinding import NavGrid
from alttp_bot.rooms import Door, Side
from dumps import HOUSE_VALUES, ancilla, memory, sprite, state
from fightgame import Enemy
from itemgame import ItemGame, corner
from test_combat import ARENA
from test_interact import HALVES, play
from test_pathfinding import X0, Y0, at, room

START = at(19, 14)
X, Y = START


def presses(game: ItemGame, button: Button) -> int:
    """How many separate times a button was pressed."""
    held = [bool(button & buttons) for buttons in game.pressed]
    return sum(now and not before for before, now in zip([False, *held], held, strict=False))


# --- reading the game ---


def test_the_state_says_what_is_on_y_and_where_the_cursor_is() -> None:
    plain = state()
    assert plain.equipped is None and plain.menu_cursor is None and not plain.menu_open
    assert not plain.carrying and plain.torches_lit == 0

    lamp = state(equipped=mm.EQUIP_NUMBERS["lamp"], menu_cursor=11, torches_lit=2, a_action=0x80)
    assert lamp.equipped == "lamp" and lamp.menu_cursor == "lamp"
    assert lamp.carrying and lamp.torches_lit == 2
    assert state(equipped=3).equipped == "bow" and state(menu_cursor=4).menu_cursor == "bombs"

    coming = state(mode=mm.MODE_TEXT, submode=mm.TEXT_ITEM_MENU, menu_step=2)
    up = state(mode=mm.MODE_TEXT, submode=mm.TEXT_ITEM_MENU, menu_step=mm.MENU_OPEN)
    assert not coming.menu_open and up.menu_open
    assert not state(menu_step=mm.MENU_OPEN).menu_open  # another menu's step, not this one's


def test_the_menu_holds_twenty_items_each_with_its_own_number() -> None:
    assert len(mm.MENU_ITEMS) == 20 and mm.MENU_ITEMS[0] == "bow" and mm.MENU_ITEMS[-1] == "mirror"
    assert sorted(mm.EQUIP_NUMBERS.values()) == list(range(1, 21))
    assert mm.EQUIP_NUMBERS["bombs"] == 1 and mm.EQUIP_NUMBERS["lamp"] == 9


# --- the registry ---


def test_the_registry_has_the_four_items_and_takes_more() -> None:
    assert set(ITEMS) >= {"lamp", "boomerang", "bow", "bombs"}
    with pytest.raises(ValueError, match="already registered"):
        register(Item("lamp"))
    with pytest.raises(ValueError, match="not an item the menu holds"):
        register(Item("sword"))
    try:
        added = register(Item("powder"))
        assert ITEMS["powder"] is added
        assert cannot_use(state(powder=1), "powder") is None
    finally:
        ITEMS.pop("powder", None)


def test_cannot_use_says_what_is_missing() -> None:
    assert cannot_use(state(), "bow") == "Link has no bow"
    assert cannot_use(state(bow=2, arrows=0), "bow") == "Link has no arrows"
    assert cannot_use(state(bow=2, arrows=1), "bow") is None
    assert cannot_use(state(lamp=1, magic=3), "lamp") == "Link has 3 magic, and the lamp needs 4"
    assert cannot_use(state(lamp=1, magic=4), "lamp") is None
    assert cannot_use(state(bombs=0), "bombs") == "Link has no bombs"
    assert cannot_use(state(bombs=1), "bombs") is None
    assert cannot_use(state(boomerang=1), "boomerang") is None
    assert cannot_use(state(hammer=1), "hammer") is None
    assert cannot_use(state(net=1), "net") == "the bot does not know how to use the net"


# --- the menu ---


def test_an_item_is_equipped_through_the_menu_and_checked() -> None:
    game = ItemGame(ARENA, START)
    assert game.cursor == "lamp" and game.equipped == ""
    action = Equip("bombs")
    reasons = play(game, action)
    assert action.problem is None and action.equipped and game.equipped == "bombs"
    assert reasons == [
        "opening the item menu",
        "moving the cursor to the bombs",
        "shutting the item menu",
        "put the bombs on Y",
    ]
    assert presses(game, Button.START) == 2 and game.menu == 0
    assert GameState.read(game).can_act and (game.px, game.py) == START


def test_the_cursor_goes_the_shorter_way_round() -> None:
    # Owned, in the menu's order: bow, boomerang, bombs, lamp.
    for start, wanted, button, moves in (
        ("lamp", "bow", Button.RIGHT, 1),
        ("lamp", "bombs", Button.LEFT, 1),
        ("bow", "bombs", Button.RIGHT, 2),
        ("bow", "lamp", Button.LEFT, 1),
    ):
        game = ItemGame(ARENA, START)
        game.cursor = start
        game.step()
        action = Equip(wanted)
        play(game, action)
        assert action.problem is None and game.equipped == wanted, (start, wanted)
        assert action.moves == moves and presses(game, button) == moves


def test_what_is_on_y_already_needs_no_menu_and_what_is_not_owned_is_a_problem() -> None:
    game = ItemGame(ARENA, START)
    play(game, Equip("bow"))
    again = Equip("bow")
    play(game, again)
    assert again.problem is None and again.reason == "the bow is already on Y"
    assert again.frames == 1 and presses(game, Button.START) == 2  # only the first time

    game = ItemGame(ARENA, START, owned=("lamp",))
    action = Equip("bow")
    play(game, action)
    assert action.problem == "Link has no bow" and not game.held
    with pytest.raises(ValueError, match="not an item the menu holds"):
        Equip("sword")


def test_the_only_item_owned_is_equipped_without_moving_the_cursor() -> None:
    game = ItemGame(ARENA, START, owned=("boomerang",))
    action = Equip("boomerang")
    play(game, action)
    assert action.problem is None and action.moves == 0 and game.equipped == "boomerang"


# --- the lamp ---


def test_the_lamp_lights_a_torch_and_spends_magic() -> None:
    game = ItemGame(ARENA, START)
    torch = game.torch(10, 10)
    action = LightTorch(torch)
    reasons = play(game, action)
    assert action.problem is None and action.lit
    assert game.equipped == "lamp" and game.torches_lit == 1 and game.uses == ["lamp"]
    assert action.got == {"magic": (32, 28)}
    assert reasons[-2:] == ["lighting the torch", "lit the torch"]


def test_a_torch_in_a_light_room_is_lit_with_one_press() -> None:
    """In the Tower of Hera's room of torches the game's count stays 0. Link pressed Y
    three times at each of the four, the first went out meanwhile, and his magic ran out."""
    game = ItemGame(ARENA, START)
    game.dark = False
    action = LightTorch(game.torch(10, 10))
    play(game, action)
    assert action.problem is None and action.lit
    assert game.torches_lit == 0 and game.uses == ["lamp"]


def test_the_lamp_without_magic_or_at_a_lit_torch_is_a_problem() -> None:
    game = ItemGame(ARENA, START, magic=3)
    torch = game.torch(10, 10)
    action = LightTorch(torch)
    play(game, action)
    assert action.problem == "Link has 3 magic, and the lamp needs 4" and not game.held

    game = ItemGame(ARENA, START)
    action = LightTorch(game.torch(10, 10, lit=True))
    play(game, action)
    assert action.problem == "the torch is already lit" and game.uses == []

    game = ItemGame(ARENA, START, owned=("bow",))
    action = LightTorch(game.torch(10, 10))
    play(game, action)
    assert action.problem == "Link has no lamp"


def test_a_torch_that_will_not_light_is_given_up() -> None:
    game = ItemGame(ARENA, START)
    torch = game.torch(10, 10)
    game.lit.append(corner(10, 10))  # the game will not count it again
    action = LightTorch(torch, tries=2)
    play(game, action)
    assert action.problem == "the torch did not light" and game.uses == ["lamp", "lamp"]


# --- aiming ---


def test_a_line_is_clear_unless_a_wall_is_on_it() -> None:
    game = ItemGame(HALVES, at(10, 5))
    grid = game.grid
    assert clear_line(grid, 0, corner(5, 5), corner(30, 5))
    assert clear_line(grid, 0, corner(19, 5), corner(19, 25))  # through the gap in the wall
    assert not clear_line(grid, 0, corner(10, 5), corner(10, 25))  # through the wall
    assert not clear_line(grid, 0, corner(5, 5), corner(70, 5))  # off the edge of the room


def test_aim_finds_a_place_in_line_with_nothing_between() -> None:
    game = ItemGame(HALVES, at(10, 5))
    grid = game.grid
    reach = NavGrid(grid).reach((*at(10, 5), 0))
    box = (*corner(30, 6), 16, 16)
    spot = aim(reach, box, 0)
    assert spot is not None
    middle = (box[0] + 8, box[1] + 8)
    here = (spot.point[0] + 8, spot.point[1] + 16)
    assert here[0] == middle[0] or here[1] == middle[1]  # dead in line with it
    assert 24 <= max(abs(here[0] - middle[0]), abs(here[1] - middle[1])) - 16 <= 96
    assert clear_line(grid, 0, here, middle)
    # With the gap shut, there is nowhere to aim at something in the other half from.
    game.put("door", 18, 13)
    shut = NavGrid(game.grid).reach((*at(10, 5), 0))
    assert aim(shut, (*corner(8, 24), 16, 16), 0) is None


# --- the boomerang ---


def test_the_boomerang_stuns_an_enemy() -> None:
    game = ItemGame(ARENA, START, [Enemy(0, X + 100, Y - 40, speed=0)])
    action = Throw(0)
    reasons = play(game, action)
    assert action.problem is None and action.stunned and not action.caught
    assert action.fired == 1 and game.equipped == "boomerang"
    assert game.enemies[0].health == 4  # stunned, not hurt
    assert action.reason == "stunned the green knife guard"
    assert "lining up with the green knife guard" in reasons


def test_the_boomerang_fetches_a_pickup() -> None:
    game = ItemGame(ARENA, START, health=8)
    heart = game.drop("heart", 30, 8)
    action = Throw(heart.slot)
    play(game, action)
    assert action.problem is None and action.caught and not action.stunned
    assert action.got == {"health": (8, 16)} and game.loot == []
    # He did not walk to it: the boomerang went the last of the way.
    assert max(abs(game.px - heart.x), abs(game.py + 8 - heart.y)) >= 24


def test_a_throw_at_nothing_is_a_problem() -> None:
    game = ItemGame(ARENA, START)
    action = Throw(5)
    play(game, action)
    assert action.problem == "there is nothing in slot 5 to aim at"

    game = ItemGame(HALVES, at(10, 5), [Enemy(0, *at(8, 24), speed=0)])
    game.put("door", 18, 13)  # shut off, so there is no line to it at all
    action = Throw(0)
    play(game, action)
    assert action.problem == "nowhere to aim at the green knife guard from"
    assert game.uses == []


# --- the bow ---


def test_an_arrow_kills_a_guard_and_is_counted() -> None:
    game = ItemGame(ARENA, START, [Enemy(0, X + 100, Y - 40, speed=0)])
    action = Shoot(0)
    play(game, action)
    assert action.problem is None and action.hit and action.killed and action.fired == 1
    assert action.got == {"arrows": (10, 9)} and game.arrows == 9
    assert game.enemies == [] and game.touched == 0
    assert action.reason == "killed the green knife guard with an arrow"


def test_an_arrow_that_does_not_kill_still_counts_as_a_hit() -> None:
    game = ItemGame(ARENA, START, [Enemy(0, X + 100, Y - 40, speed=0, health=8)])
    action = Shoot(0)
    play(game, action)
    assert action.problem is None and action.hit and not action.killed
    assert game.enemies[0].health == 4 and game.arrows == 9


def test_the_bow_shoots_from_where_there_is_a_clear_line() -> None:
    # The guard is in the far half. The only line to it is down through the gap in the wall.
    game = ItemGame(HALVES, at(4, 5), [Enemy(0, *at(18, 22), speed=0)])
    action = Shoot(0)
    play(game, action)
    assert action.problem is None and action.killed
    assert game.facing == mm.FACING_DOWN and abs(game.px + 8 - (at(18, 22)[0] + 8)) <= 8


def test_the_bow_without_arrows_is_a_problem_before_anything_is_pressed() -> None:
    game = ItemGame(ARENA, START, [Enemy(0, X + 100, Y - 40, speed=0)], arrows=0)
    action = Shoot(0)
    play(game, action)
    assert action.problem == "Link has no arrows" and not game.held


def test_shooting_stops_when_the_arrows_run_out() -> None:
    game = ItemGame(ARENA, START, [Enemy(0, X + 100, Y - 40, speed=0, health=40)], arrows=1)
    action = Shoot(0, tries=1)
    play(game, action)
    assert action.problem is None and action.hit  # one arrow, one hit, and it stops there
    again = Shoot(0)
    play(game, again)
    assert again.problem == "Link has no arrows"


# --- bombs ---


def test_a_bomb_is_put_down_and_link_gets_clear() -> None:
    game = ItemGame(ARENA, START)
    action = Bomb()
    reasons = play(game, action)
    assert action.problem is None and action.hurt == 0 and game.health == 24
    assert action.got == {"bombs": (5, 4)} and game.bomb is None
    assert action.placed is not None and not action.thrown
    assert max(abs(game.px - X), abs(game.py - Y)) >= 40  # he went somewhere
    assert reasons[-4:] == [
        "putting a bomb down",
        "getting clear of the bomb",
        "waiting for the blast to be over",
        "the bomb went off",
    ]


def test_a_bomb_is_put_where_it_is_wanted() -> None:
    game = ItemGame(ARENA, START)
    spot = at(8, 8)
    action = Bomb(spot)
    play(game, action)
    assert action.problem is None and action.placed is not None
    assert max(abs(action.placed[0] - spot[0]), abs(action.placed[1] - spot[1] - 8)) <= 4


def test_a_bomb_is_picked_up_and_thrown() -> None:
    game = ItemGame(ARENA, START, [Enemy(0, X - 96, Y, speed=0)])
    action = Bomb(throw=Facing.LEFT)
    reasons = play(game, action)
    assert action.problem is None and action.thrown and action.hurt == 0
    assert "throwing the bomb left" in reasons
    assert game.enemies == []  # it landed by the guard and took it with it
    assert not GameState.read(game).carrying


def test_a_bomb_can_be_thrown_up() -> None:
    """Issue 66: up is the game's facing 0, and was once taken for no throw at all."""
    game = ItemGame(ARENA, START)
    action = Bomb(throw=Facing.UP)
    assert "throwing the bomb up" in play(game, action)
    assert action.problem is None and action.thrown


def test_a_bomb_that_cannot_be_picked_up_is_left_and_link_still_gets_clear() -> None:
    game = ItemGame(ARENA, at(10, 12))
    game.put("block", 10, 10)
    game.step(Button.UP, 4)  # against the block, facing it: there A does not take the bomb
    action = Bomb(throw=Facing.LEFT)
    play(game, action)
    assert action.problem is None and not action.thrown and action.hurt == 0


def test_no_bombs_is_a_problem() -> None:
    game = ItemGame(ARENA, START, bombs=0)
    action = Bomb()
    play(game, action)
    assert action.problem == "Link has no bombs" and not game.held


# --- running into things ---


def test_a_treetop_ahead_is_in_the_way_until_it_is_gone() -> None:
    """Issue 41: the lumberjacks' tree, whose top stands over the hole beneath."""
    bonk = Bonk((1224, 344), Facing.UP)
    top = sprite(0, DASH_ITEM, 1232, 288, shape=7)  # the box is 32 by 40, from (1224,272)
    assert bonk.treetop(GameState.parse(memory({**HOUSE_VALUES, **top})))
    assert not bonk.treetop(state())
    off = sprite(0, DASH_ITEM, 1332, 288, shape=7)  # a tree to the right is not ahead
    assert not bonk.treetop(GameState.parse(memory({**HOUSE_VALUES, **off})))
    down = Bonk((1224, 344), Facing.DOWN)  # nor is one behind
    assert not down.treetop(GameState.parse(memory({**HOUSE_VALUES, **top})))


SHORT_FLOOR = """
################
################
################
################
################
#.............##
#.............##
#.............##
#.......##....##
#.............##
################
"""

THICK_WALL = """
################
#......#####...#
#......#####...#
#......#####...#
#......#####...#
################
"""


def cracked(side: Side, x: int, y: int) -> Door:
    return Door(0, 0x2E, side, 0, Position(Plane.UNDERWORLD, X0 + x, Y0 + y), False)


def dash_wall(side: Side, x: int, y: int) -> Door:
    return Door(0, 0x28, side, 0, Position(Plane.UNDERWORLD, X0 + x, Y0 + y), False)


def test_a_bomb_is_put_down_as_near_the_middle_of_the_wall_as_link_fits() -> None:
    # Kakariko's well: below the wall there is room for Link only close up to it.
    wall = BreakWall(cracked(Side.NORTH, 64, 32))
    link = state(link_x=X0 + 16, link_y=Y0 + 48)
    assert wall._bomb_spot(link, room(SHORT_FLOOR)) == (X0 + 64, Y0 + 40)


def test_with_the_boots_a_dash_wall_is_bombed_where_there_is_no_room_to_run_up() -> None:
    # A short floor below the wall, as below the cracked wall in Kakariko's well.
    link = state(link_x=X0 + 16, link_y=Y0 + 48, boots=1, bombs=5)
    short = BreakWall(dash_wall(Side.NORTH, 64, 32))
    short._act(link, room(SHORT_FLOOR))
    assert short.dash is False
    tall = BreakWall(dash_wall(Side.NORTH, 64, 32))
    tall._act(link, room(SHORT_FLOOR.replace("#.............##\n", "#.............##\n" * 3)))
    assert tall.dash is True
    without = BreakWall(dash_wall(Side.NORTH, 64, 32))
    without._act(state(link_x=X0 + 16, link_y=Y0 + 48, boots=1, bombs=0), room(SHORT_FLOOR))
    assert without.dash is True  # with nothing else, he tries


def test_a_bombable_wall_is_bombed_even_with_the_boots() -> None:
    """Issue 88: in Blind's hideout Link ran into the cracked wall with the boots,
    over and over, and it held. Only a bomb opens a bombable wall."""
    tall = room(SHORT_FLOOR.replace("#.............##\n", "#.............##\n" * 3))
    wall = BreakWall(cracked(Side.NORTH, 64, 32))
    wall._act(state(link_x=X0 + 16, link_y=Y0 + 48, boots=1, bombs=5), tall)
    assert wall.dash is False
    none = BreakWall(cracked(Side.NORTH, 64, 32))
    none._act(state(link_x=X0 + 16, link_y=Y0 + 48, boots=1, bombs=0), tall)
    assert none.done and "needs bombs" in str(none.problem)


def test_a_wall_between_two_rooms_is_bombed_from_the_side_link_is_on() -> None:
    # The chicken house: the door is the back room's, on its west wall, and Link
    # comes from the front room, on the far side of a thick wall.
    wall = BreakWall(cracked(Side.WEST, 96, 16))
    link = state(link_x=X0 + 16, link_y=Y0 + 16)
    assert wall._bomb_spot(link, room(THICK_WALL)) == (X0 + 40, Y0 + 16)


# --- the cape, the medallions and the shovel ---


def told(action: Action, *steps: GameState) -> list[Button]:
    """What an action presses, shown one state after another."""
    grid = room(ARENA)
    return [action.update(each, grid) for each in steps]


def ready_number(item: str) -> int:
    return mm.EQUIP_NUMBERS[item]


def standing(item: str, **changes: int) -> GameState:
    """Link at START in the room, with the item on Y and magic to spare."""
    owned = {item: 1, "magic": 128, "sword": 1, "equipped": mm.EQUIP_NUMBERS[item]}
    values: dict[str, int] = {"link_x": X, "link_y": Y, **owned, **changes}
    return state(HOUSE_VALUES, **values)


def test_the_cape_is_put_on_and_y_pressed_again_until_it_is() -> None:
    action = Cloak(START)
    off, on = standing("cape", facing=0), standing("cape", cloaked=1)
    pressed = told(action, *[off] * 100)
    presses_ = [i for i, each in enumerate(pressed) if Button.Y in each]
    assert presses_ and presses_[-1] - presses_[0] >= 60  # a second try, once the smoke clears
    told(action, on)
    assert action.done and action.problem is None


def test_the_cape_needs_magic() -> None:
    action = Cloak(START)
    told(action, standing("cape", magic=mm.CAPE_MAGIC - 1))
    assert action.problem is not None and "magic" in action.problem


def test_a_medallion_is_waited_for_until_what_it_hit_is_gone() -> None:
    action = Cast("bombos")
    ready = standing("bombos")
    assert any(Button.Y in each for each in told(action, *[ready] * 5))
    scene = standing("bombos", cutscene=1)
    assert scene.screen is Screen.CUTSCENE
    told(action, *[scene] * 200)
    assert not action.done
    dying = {**HOUSE_VALUES, **sprite(0, 0x6A, X, Y - 96, state=mm.SPRITE_DYING)}
    after = state(dying, link_x=X, link_y=Y, bombos=1, magic=96, equipped=ready_number("bombos"))
    told(action, *[after] * 200)
    assert not action.done
    told(action, *[ready] * 100)
    assert action.done and action.problem is None


def test_a_medallion_that_does_nothing_is_a_problem() -> None:
    action = Cast("bombos")
    told(action, *[standing("bombos")] * 120)
    assert action.problem == "the bombos did nothing"


def test_the_shovel_is_the_first_of_two_things_in_the_flutes_place() -> None:
    assert cannot_use(standing("flute", flute=1), "flute") is None
    assert cannot_use(standing("flute", flute=2), "flute") is not None
    both = standing("flute", flute=2, swaps=mm.SWAP_SHOVEL | mm.SWAP_FLUTE)
    assert cannot_use(both, "flute") is None


def open_menu(**changes: int) -> GameState:
    """The item menu up, with the cursor on the flute's place."""
    up = {"mode": mm.MODE_TEXT, "submode": mm.TEXT_ITEM_MENU, "menu_step": mm.MENU_OPEN}
    place = mm.MENU_ITEMS.index("flute") + 1
    return standing("flute", **{**up, "menu_cursor": place, **changes})


def test_the_flutes_place_is_turned_to_the_shovel_and_back_in_the_menu() -> None:
    """On a seed Link can have both, and Y in the menu turns their one place."""
    both = mm.SWAP_SHOVEL | mm.SWAP_FLUTE
    action = Equip("flute", (mm.SHOVEL,))
    flute, shovel = (dict(flute=level, swaps=both) for level in (mm.FLUTE, mm.SHOVEL))
    assert Button.START in told(action, *[standing("flute", **flute)] * 3)
    turned = told(action, *[open_menu(**flute)] * 5)
    assert Button.Y in turned and not action.done
    assert Button.Y not in told(action, *[open_menu(**shovel)] * 3)
    # Once it is right, being on Y is enough.
    ready = Equip("flute", (mm.SHOVEL,))
    told(ready, standing("flute", **shovel))
    assert ready.done and ready.problem is None
    never = Equip("flute", (mm.SHOVEL,))
    told(never, standing("flute", **flute), *[open_menu(**flute)] * 100)
    assert never.problem is not None and "did not turn" in never.problem


OUTDOORS = {"mode": mm.MODE_OVERWORLD, "indoors": 0, "overworld_screen": 0x18}
ON_MAP = {**OUTDOORS, "mode": mm.MODE_TEXT, "submode": 10}


def test_the_bird_is_called_and_the_stop_picked_whichever_way_round() -> None:
    awake = dict(flute=mm.FLUTE_BIRD)
    for stop, first, way in ((5, 2, Button.RIGHT), (1, 6, Button.LEFT)):
        action = Fly(stop)
        assert not action.called  # until then a guard who comes close may be fought
        assert Button.Y in told(action, *[standing("flute", **OUTDOORS, **awake)] * 5)
        shown = standing("flute", **ON_MAP, **awake, flute_stop=first)
        assert shown.screen is Screen.MAP and action.called
        pressed = told(action, *[shown] * 90)
        assert way in pressed and not action.flying
        there = standing("flute", **ON_MAP, **awake, flute_stop=stop)
        # Picked, the cursor is let be, and then A is pressed.
        after = told(action, *[there] * 25)
        assert way not in after and Button.A in after and action.flying
        told(action, *[standing("flute", **OUTDOORS, **awake)] * 10)
        assert action.done and action.problem is None and not action.called


def test_the_bird_does_not_come_indoors_or_in_the_dark_or_to_a_flute_asleep() -> None:
    for changes, problem in (
        ({"flute": mm.FLUTE_BIRD}, "only outdoors in the Light World"),
        ({**OUTDOORS, "overworld_screen": 0x58, "flute": mm.FLUTE_BIRD}, "only outdoors"),
        ({**OUTDOORS, "flute": mm.FLUTE}, "no flute that calls the bird"),
        ({**OUTDOORS, "flute": mm.SHOVEL}, "no flute that calls the bird"),
    ):
        action = Fly(0)
        told(action, standing("flute", **changes))
        assert action.problem is not None and problem in action.problem, changes
    with pytest.raises(ValueError, match="no stop 8"):
        Fly(8)
    deaf = Fly(0)
    told(deaf, *[standing("flute", **OUTDOORS, flute=mm.FLUTE_BIRD)] * 600)
    assert deaf.problem == "the bird did not come"


def test_digging_that_brings_nothing_up_is_a_problem() -> None:
    action = Dig(START, Facing.LEFT)
    told(action, *[standing("flute", facing=4)] * 200)
    assert action.problem == "dug, and nothing came up"


def test_on_a_seed_what_is_dug_up_is_a_pickup_that_comes_to_link() -> None:
    """Seen on seed mykaDkx8MQ: it flew off and back into his hands, and the dig
    was called a failure with the item had."""
    action = Dig(START, Facing.LEFT)
    here = standing("flute", facing=4)
    told(action, *[here] * 10)
    up = {**HOUSE_VALUES, **sprite(3, 0xEB, X - 10, Y + 14)}
    lying = state(up, link_x=X, link_y=Y, flute=1, equipped=ready_number("flute"), facing=4)
    told(action, lying, lying)
    assert action.up and not action.done
    told(action, *[here] * 60)
    assert action.done and action.problem is None


# --- the hookshot, the hammer and the book (issue 66) ---


def test_the_hookshot_is_shot_once_link_stands_still_at_the_edge() -> None:
    action = Hook(START, Facing.RIGHT)
    told(action, *[standing("hookshot", facing=6)] * 2)
    steps = [standing("hookshot", facing=6, link_x=X + step) for step in (0, 2, 4, 5)]
    assert all(Button.Y not in each for each in told(action, *steps))
    pressed = told(action, *[steps[-1]] * 10)
    assert Button.RIGHT in pressed and sum(Button.Y in each for each in pressed) == 2
    told(action, standing("hookshot", facing=6, link_x=X + 100))
    assert action.done and action.problem is None and action.reread


def test_a_hookshot_that_bites_nothing_is_a_problem() -> None:
    action = Hook(START, Facing.RIGHT)
    pressed = told(action, *[standing("hookshot", facing=6)] * 700)
    assert action.problem == "the hookshot did not pull Link over"
    assert sum(Button.Y in each for each in pressed) == 6  # three shots, two frames each


def test_a_peg_that_is_down_is_done_with_and_one_that_stays_up_is_a_problem() -> None:
    action = Pound(START, Facing.RIGHT)
    pressed = told(action, *[standing("hammer", facing=6)] * 100)
    assert action.done and action.problem is None
    assert not any(Button.Y in each for each in pressed)  # nothing to pound
    down = Pound(START, Facing.RIGHT)
    down._up = lambda grid, layer: True  # type: ignore[method-assign]
    pressed = told(down, *[standing("hammer", facing=6)] * 100)
    assert down.done and down.problem is None
    assert sum(Button.Y in each for each in pressed) == 2
    stuck = Pound(START, Facing.RIGHT)
    stuck._up = lambda grid, layer: True  # type: ignore[method-assign]
    stuck._ahead = lambda state, grid: True  # type: ignore[method-assign]
    told(stuck, *[standing("hammer", facing=6)] * 300)
    assert stuck.problem == "the peg did not go down"


def test_a_tablet_is_read_until_it_has_given_what_it_has() -> None:
    """On a seed it says nothing: its scene plays at once, and it hands the item over."""
    action = Read(START)
    ready = standing("book", facing=0)
    told(action, *[ready] * 10)
    scene = standing("book", facing=0, cutscene=1)
    told(action, *[scene] * 200)
    assert not action.done
    owned = {"link_x": X, "link_y": Y, "book": 1, "equipped": ready_number("book")}
    held = {**HOUSE_VALUES, **ancilla(0, mm.ITEM_RECEIPT, X, Y)}
    told(action, state(held, cutscene=1, **owned))
    told(action, *[ready] * 60)
    assert action.done and action.problem is None and action.given


def test_a_tablet_that_only_shows_what_it_has_is_a_problem() -> None:
    action = Read(START)
    ready = standing("book", facing=0)
    told(
        action,
        *[ready] * 10,
        *[standing("book", mode=mm.MODE_TEXT, submode=mm.TEXT_DIALOG)] * 20,
        ready,
    )
    assert action.problem == "the tablet gave nothing: it takes a raised sword"
    silent = Read(START)
    told(silent, *[ready] * 100)
    assert silent.problem == "the tablet did not answer"
