"""Check the memory map against the real game.

Starting from the `links_house` savestate, this plays a few known inputs and
checks that each entry it can reach holds what the map says it should. An entry
marked `verified` in the map is one that has a check here.
"""

from collections.abc import Callable
from dataclasses import dataclass

from alttp_bot import memory_map as mm
from alttp_bot.combat import Fighter
from alttp_bot.control import advance_dialog, step, wait_for_control
from alttp_bot.emulator import Button, Emulator
from alttp_bot.fixtures import build_fixtures
from alttp_bot.gamestate import GameState
from alttp_bot.newgame import LINKS_HOUSE
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import TileReader

HOUSE_ROOM = 0x0104
HOUSE_SCREEN = 0x2C  # the overworld screen outside Link's house
START_HEALTH = 24  # three hearts
HOUSE_DOOR_X = 2431  # where Link stands in line with the house's door
SCREEN_WIDTH, SCREEN_HEIGHT = 256, 224


@dataclass(frozen=True)
class Check:
    entry: str
    when: str
    expected: str
    actual: int
    ok: bool


class _Checker:
    def __init__(self, emulator: Emulator) -> None:
        self.emulator = emulator
        self.checks: list[Check] = []
        self.when = ""

    def test(self, entry: mm.Entry, expected: str, ok: Callable[[int], bool]) -> int:
        actual = entry.read(self.emulator)
        self.checks.append(Check(entry.name, self.when, expected, actual, ok(actual)))
        return actual

    def equal(self, entry: mm.Entry, expected: int) -> int:
        return self.test(entry, f"{expected:X}", lambda actual: actual == expected)

    def within(self, entry: mm.Entry, low: int, size: int, what: str) -> int:
        return self.test(
            entry, f"{low:X} to {low + size - 1:X}, {what}", lambda v: low <= v < low + size
        )

    def camera_shows_link(self) -> None:
        x, y = mm.read_values(self.emulator, mm.LINK_X, mm.LINK_Y)
        self.test(mm.CAMERA_X, "Link's X is on screen", lambda v: 0 <= x - v < SCREEN_WIDTH)
        self.test(mm.CAMERA_Y, "Link's Y is on screen", lambda v: 0 <= y - v < SCREEN_HEIGHT)


def _grid_origin(number: int, per_row: int) -> tuple[int, int]:
    """World X and Y of the top left of a room or overworld screen."""
    return (number % per_row) * mm.ROOM_SIZE, (number // per_row) * mm.ROOM_SIZE


def _first_hit(emulator: Emulator) -> int | None:
    """Fight until a swing lands, and give the slot of the sprite it landed on."""
    fighter, tiles = Fighter(spin=False), TileReader()
    state = GameState.read(emulator)
    for _ in range(1500):
        struck = next((enemy.slot for enemy in state.enemies if enemy.damage_timer), None)
        if struck is not None or fighter.done:
            return struck
        state = step(emulator, fighter.update(state, tiles.update(emulator, state)))
    return None


def verify_memory(
    emulator: Emulator, library: StateLibrary, *, vanilla: bool = True
) -> list[Check]:
    """Run every check and return them all, passed or not.

    Not `vanilla`, as on a randomizer seed, only the checks from Link's house
    are run, and of those not the ones that count on what the unrandomized game
    holds: an empty inventory at the start, and the lamp in the chest with its
    text box. The rest start from checkpoints that the recorded routes make, and
    those routes are button presses recorded on the unrandomized game: on a
    seed, whose text runs faster, they go astray.
    """
    check = _Checker(emulator)
    house_flags = mm.ROOM_FLAGS.at(HOUSE_ROOM)
    left, top = _grid_origin(HOUSE_ROOM, mm.ROOMS_PER_ROW)

    library.load(emulator, LINKS_HOUSE)
    check.when = "in Link's house at the start of the game"
    check.equal(mm.MODE, mm.MODE_DUNGEON)
    check.equal(mm.SUBMODE, 0)
    check.equal(mm.INDOORS, 1)
    check.equal(mm.CUTSCENE, 0)
    check.equal(mm.LINK_STATE, mm.LINK_GROUND)
    check.equal(mm.RECOIL, 0)
    check.equal(mm.ROOM, HOUSE_ROOM)
    check.equal(mm.FLOOR, 0)
    check.equal(mm.DUNGEON, mm.NO_DUNGEON)
    check.equal(mm.KEYS, 0xFF)
    check.equal(mm.MAX_HEALTH, START_HEALTH)
    check.equal(mm.HEALTH, START_HEALTH)
    check.equal(mm.LINK_Z, 0xFFFF)
    check.within(mm.LINK_X, left, mm.ROOM_SIZE, "inside the room")
    check.within(mm.LINK_Y, top, mm.ROOM_SIZE, "inside the room")
    check.camera_shows_link()
    check.test(mm.PROGRESS_FLAGS, "bit 10 set: uncle has left", lambda v: v & 0x10 != 0)
    check.test(mm.ROOM_ITEMS_TAKEN, "bit 01 clear: chest shut", lambda v: v & 0x01 == 0)
    check.test(
        house_flags,
        "a quadrant visited, chest 0 not opened",
        lambda v: v & mm.ROOM_FLAG_QUADRANTS != 0 and v & mm.chest_bit(0) == 0,
    )
    check.equal(mm.LAMP, 0)
    # The room's tables: one door in the south wall, one chest, three pots.
    check.equal(mm.DOOR_COUNT, 2)
    check.equal(mm.DOOR_TYPES.at(0), 0x0000)
    check.equal(mm.DOOR_TILEMAPS.at(0), 0x1D5C)
    check.equal(mm.DOOR_SIDES.at(0), 1)
    check.equal(mm.CHEST_COUNT, 2)
    check.equal(mm.CHEST_TILEMAPS.at(0), 0x1B70)
    check.equal(mm.OBJECT_COUNT, 6)
    check.equal(mm.OBJECT_VALUES.at(2), 0x1111)
    check.equal(mm.OBJECT_TILEMAPS.at(2), 0x17CA)
    # The blanket on Link's bed is an ancilla, at (2360,8546).
    check.equal(mm.ANCILLA_KIND.at(0), 0x20)
    check.equal(mm.ANCILLA_X_LOW.at(0), 0x38)
    check.equal(mm.ANCILLA_X_HIGH.at(0), 0x09)
    check.equal(mm.ANCILLA_Y_LOW.at(0), 0x62)
    check.equal(mm.ANCILLA_Y_HIGH.at(0), 0x21)
    if vanilla:
        empty = mm.INVENTORY.read_all(emulator)
        check.checks.append(
            Check(mm.INVENTORY.name, check.when, "every slot 0", sum(empty), not any(empty))
        )

    check.when = "after 6 frames with nothing held"
    before = mm.FRAME_COUNTER.read(emulator)
    emulator.step(frames=6)
    check.equal(mm.FRAME_COUNTER, (before + 6) % 256)
    check.equal(mm.JOYPAD_HELD, 0)
    check.equal(mm.JOYPAD_HELD_2, 0)

    moves = (
        ("Down", Button.DOWN, 0x04, mm.FACING_DOWN, mm.LINK_Y, 1),
        ("Left", Button.LEFT, 0x02, mm.FACING_LEFT, mm.LINK_X, -1),
        ("Up", Button.UP, 0x08, mm.FACING_UP, mm.LINK_Y, -1),
        ("Right", Button.RIGHT, 0x01, mm.FACING_RIGHT, mm.LINK_X, 1),
    )
    for name, button, bit, facing, moving, sign in moves:
        still = mm.LINK_X if moving is mm.LINK_Y else mm.LINK_Y
        was, other = mm.read_values(emulator, moving, still)
        emulator.step(button, 6)
        check.when = f"after holding {name} for 6 frames"
        check.equal(mm.JOYPAD_HELD, bit)
        check.equal(mm.FACING, facing)
        check.test(
            moving,
            f"{'more' if sign > 0 else 'less'} than {was:X}",
            lambda v, was=was, sign=sign: (v - was) * sign > 0,  # type: ignore[misc]
        )
        check.equal(still, other)

    for name, button, entry, bit in (
        ("A", Button.A, mm.JOYPAD_HELD_2, 0x80),
        ("X", Button.X, mm.JOYPAD_HELD_2, 0x40),
        ("B", Button.B, mm.JOYPAD_HELD, 0x80),
        ("Y", Button.Y, mm.JOYPAD_HELD, 0x40),
    ):
        library.load(emulator, LINKS_HOUSE)
        emulator.step(button)
        check.when = f"while holding {name}"
        check.equal(entry, bit)

    library.load(emulator, LINKS_HOUSE)
    for button, frames in ((Button.DOWN, 70), (Button.RIGHT, 50), (Button.UP, 20), (Button.A, 2)):
        emulator.step(button, frames)
    check.when = "just after opening the chest in Link's house"
    check.test(mm.ROOM_ITEMS_TAKEN, "bit 01 set: chest 0 opened", lambda v: v & 0x01 != 0)
    check.test(house_flags, "chest 0 opened", lambda v: v & mm.chest_bit(0) != 0)
    if vanilla:
        _lamp_from_the_chest(check, emulator)

    library.load(emulator, LINKS_HOUSE)
    _line_up(emulator, HOUSE_DOOR_X)
    emulator.step(Button.DOWN, 300)
    _outside(check, emulator)

    if not vanilla:
        return check.checks
    build_fixtures(emulator, library)
    library.load(emulator, "castle_gate")
    check.when = "at the castle gate, where a guard stands at (2048,2192)"
    guard = 0xD
    check.equal(mm.SPRITE_STATE.at(guard), mm.SPRITE_ACTIVE)
    check.equal(mm.SPRITE_KIND.at(guard), 0x3F)
    check.equal(mm.SPRITE_X_LOW.at(guard), 0x00)
    check.equal(mm.SPRITE_X_HIGH.at(guard), 0x08)
    check.equal(mm.SPRITE_Y_LOW.at(guard), 0x90)
    check.equal(mm.SPRITE_Y_HIGH.at(guard), 0x08)
    check.equal(mm.SPRITE_STATE.at(0), mm.SPRITE_EMPTY)
    check.when = "at the castle gate, in the 1024-pixel area whose top left is (1536,1536)"
    check.equal(mm.AREA_TOP, 1536)
    check.equal(mm.AREA_LEFT, 1536 // 8)
    check.equal(mm.AREA_Y_MASK, 0x3F0)
    check.equal(mm.AREA_X_MASK, 0x7E)

    library.load(emulator, "house_door")
    check.when = "outside Link's house, in the 512-pixel area whose top left is (2048,2560)"
    check.equal(mm.AREA_TOP, 2560)
    check.equal(mm.AREA_LEFT, 2048 // 8)
    check.equal(mm.AREA_Y_MASK, 0x1F0)
    check.equal(mm.AREA_X_MASK, 0x3E)

    library.load(emulator, "castle_guard")
    check.when = "in the secret passage, facing a knife guard that has been hit once"
    check.equal(mm.FLOOR, 0xFF)  # the game shows B1 here
    check.equal(mm.SPRITE_KIND.at(2), 0x4B)
    check.equal(mm.SPRITE_HEALTH.at(2), 2)
    check.equal(mm.SPRITE_HEALTH.at(1), 4)
    check.test(mm.SPRITE_COLLISION.at(2), "hitbox shape 12", lambda v: v & 0x1F == 0x12)

    library.load(emulator, "castle_uncle")
    check.when = "in the secret passage with the sword away"
    check.equal(mm.SWORD_STEP, 0)
    check.equal(mm.SWORD_OFFSET_X, 0x80)
    check.equal(mm.SWORD_OFFSET_Y, 0x80)
    emulator.step(Button.B)
    emulator.step(frames=5)
    check.when = "5 frames after pressing B, with the sword right out"
    check.equal(mm.SWORD_STEP, 5)
    check.test(mm.SWORD_OFFSET_X, "not 80: the sword is drawn", lambda v: v != 0x80)
    check.test(mm.SWORD_OFFSET_Y, "not 80: the sword is drawn", lambda v: v != 0x80)
    emulator.step(frames=8)
    check.when = "13 frames after pressing B, with the swing over"
    check.equal(mm.SWORD_STEP, 0)
    check.equal(mm.SWORD_OFFSET_Y, 0x80)
    check.equal(mm.SPIN_CHARGE, 0)
    emulator.step(Button.B, 62)
    check.when = "after holding B for 62 frames"
    check.equal(mm.SWORD_STEP, mm.SWORD_HELD_OUT)
    check.test(mm.SPIN_CHARGE, "30 or more: a spin is ready", lambda v: v >= mm.SPIN_READY)

    library.load(emulator, "castle_uncle")
    struck = _first_hit(emulator)
    check.when = "just after a swing landed on a knife guard"
    slot = struck if struck is not None else 0
    check.test(mm.SPRITE_RECOIL.at(slot), "counting down: thrown back", lambda v: v > 0)
    check.test(mm.SPRITE_DAMAGE_TIMER.at(slot), "counting down: just hit", lambda v: v > 0)
    emulator.step(frames=40)
    check.when = "40 frames after a swing landed on a knife guard"
    check.equal(mm.SPRITE_HEALTH.at(slot), 2)  # the first sword takes 2 of its 4
    check.equal(mm.SPRITE_RECOIL.at(slot), 0)

    library.load(emulator, "castle_west")
    emulator.step(frames=2)
    check.when = "west of the hall, where a blue guard has a probe out"
    check.equal(mm.SPRITE_KIND.at(0), 0x41)
    check.equal(mm.SPRITE_PROBE.at(0), 0)  # the guard itself
    check.equal(mm.SPRITE_FACING.at(0), 2)  # it walks down
    check.test(mm.SPRITE_POSE.at(0), "0 to 3: drawn facing down", lambda v: v <= 3)
    check.equal(mm.SPRITE_KIND.at(10), 0x41)
    check.test(mm.SPRITE_PROBE.at(10), "not 0: a probe", lambda v: v != 0)

    library.load(emulator, "castle_heart")
    check.when = "after the guard died and left a heart"
    check.equal(mm.SPRITE_KIND.at(2), 0xD8)
    check.equal(mm.SPRITE_STATE.at(2), mm.SPRITE_ACTIVE)
    emulator.step(frames=60)
    check.when = "60 frames later, as the other guard walks left"
    check.equal(mm.SPRITE_SPEED_X.at(1), 0xF4)
    check.equal(mm.SPRITE_FACING.at(1), 1)  # left
    check.equal(mm.SPRITE_STEP.at(1), 1)  # walking
    check.equal(mm.SPRITE_TIMER.at(1), 95)
    check.equal(mm.SPRITE_SPEED_Y.at(1), 0)
    low, high = mm.read_values(emulator, mm.SPRITE_X_LOW.at(1), mm.SPRITE_X_HIGH.at(1))
    emulator.step(frames=32)
    check.when = "32 frames after that, at three quarters of a pixel a frame"
    now = sum(
        value << shift
        for value, shift in zip(
            mm.read_values(emulator, mm.SPRITE_X_LOW.at(1), mm.SPRITE_X_HIGH.at(1)),
            (0, 8),
            strict=True,
        )
    )
    moved = (low | high << 8) - now
    check.checks.append(
        Check(mm.SPRITE_SPEED_X.name, check.when, "moved 24 left", moved, moved == 24)
    )
    check.equal(mm.SPRITE_TIMER.at(1), 63)  # it counts down by one a frame
    emulator.step(frames=48)
    check.when = "48 frames later, when the guard has stopped to look about"
    check.equal(mm.SPRITE_STEP.at(1), 0)
    check.equal(mm.SPRITE_FACING.at(1), 2)  # down

    library.load(emulator, "castle_throne")
    emulator.step(frames=2)
    check.when = "in the throne room, as one blue guard walks right and the other left"
    check.equal(mm.SPRITE_FACING.at(1), 0)  # right
    check.equal(mm.SPRITE_FACING.at(2), 1)  # left
    return check.checks


def _lamp_from_the_chest(check: "_Checker", emulator: Emulator) -> None:
    """What the unrandomized game's chest in the house gives: the lamp, and its text."""
    slots = mm.INVENTORY.read_all(emulator)
    check.equal(mm.LAMP, 1)
    check.checks.append(
        Check(
            mm.INVENTORY.name,
            check.when,
            "only the lamp slot is not 0",
            sum(slots),
            [i for i, v in enumerate(slots) if v] == [mm.ITEM_NAMES.index("lamp")],
        )
    )
    check.test(mm.CUTSCENE, "not 0: Link holds the item up", lambda v: v != 0)
    emulator.step(frames=60)
    check.when = "while the chest's text box is showing"
    check.equal(mm.MODE, mm.MODE_TEXT)
    check.test(mm.SUBMODE, "not 0", lambda v: v != 0)
    advance_dialog(emulator)
    wait_for_control(emulator)
    check.when = "with the lamp just taken from the chest"
    check.equal(mm.EQUIPPED, mm.EQUIP_NUMBERS["lamp"])
    check.equal(mm.MENU_STEP, 0)
    emulator.step(Button.START, 2)
    emulator.step(frames=45)
    check.when = "with the item menu open, 47 frames after pressing START"
    check.equal(mm.SUBMODE, mm.TEXT_ITEM_MENU)
    check.equal(mm.MENU_STEP, mm.MENU_OPEN)
    check.equal(mm.MENU_CURSOR, mm.MENU_ITEMS.index("lamp") + 1)


def _line_up(emulator: Emulator, x: int) -> None:
    """Walk Link left or right to x. A new game on a seed leaves him a little to one side."""
    for _ in range(60):
        here = mm.LINK_X.read(emulator)
        if here == x:
            return
        emulator.step(Button.LEFT if here > x else Button.RIGHT)


def _outside(check: "_Checker", emulator: Emulator) -> None:
    check.when = "outside, after walking out of the door"
    left, top = _grid_origin(HOUSE_SCREEN, mm.SCREENS_PER_ROW)
    check.equal(mm.MODE, mm.MODE_OVERWORLD)
    check.equal(mm.SUBMODE, 0)
    check.equal(mm.INDOORS, 0)
    check.equal(mm.OVERWORLD_SCREEN, HOUSE_SCREEN)
    check.within(mm.LINK_X, left, mm.ROOM_SIZE, "inside the screen")
    check.within(mm.LINK_Y, top, mm.ROOM_SIZE, "inside the screen")
    check.camera_shows_link()
    check.equal(mm.FACING, mm.FACING_DOWN)
    check.equal(mm.LINK_STATE, mm.LINK_GROUND)

    emulator.step(Button.DOWN, 20)
    check.when = "while hopping off the ledge below the house"
    check.equal(mm.LINK_STATE, mm.LINK_HOP_SOUTH)
    check.equal(mm.RECOIL, 2)


def checked_entries(checks: list[Check]) -> set[str]:
    """Names of map entries that have a check, counting a table for any of its values."""
    return {check.entry.split("[")[0] for check in checks}


def format_checks(checks: list[Check]) -> str:
    lines = []
    when = None
    for check in checks:
        if check.when != when:
            when = check.when
            lines.append(f"{when}:")
        mark = "ok  " if check.ok else "FAIL"
        lines.append(f"  {mark} {check.entry:<20} is {check.actual:X}; expected {check.expected}")
    failed = sum(not check.ok for check in checks)
    entries = len(checked_entries(checks))
    lines.append(
        f"{len(checks) - failed} of {len(checks)} checks passed, covering {entries} map entries"
    )
    return "\n".join(lines)
