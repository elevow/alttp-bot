"""One immutable picture of the game per frame, which all decision code reads.

`GameState.read(emulator)` builds it from a single batched memory read. Code
that steps the emulator itself passes `STATE_RANGES` to `step_and_read` and
hands the result to `GameState.from_blocks`, so stepping and reading stay one
round trip.

Entries the memory map has not yet verified are carried as the game stores
them; see docs/memory-map.md for which those are.
"""

import enum
import math
from dataclasses import dataclass
from typing import Any, Self

from alttp_bot import memory_map as mm
from alttp_bot.catalogue import (
    BARRIERS,
    HITBOXES,
    Category,
    ancilla_name,
    sprite_category,
    sprite_name,
)
from alttp_bot.emulator import Emulator, MemoryRange

STATE_ENTRIES: tuple[mm.Entry, ...] = (
    mm.MODE,
    mm.SUBMODE,
    mm.FRAME_COUNTER,
    mm.INDOORS,
    mm.CUTSCENE,
    mm.LINK_Y,
    mm.LINK_X,
    mm.LINK_Z,
    mm.FACING,
    mm.LINK_STATE,
    mm.LINK_LAYER,
    mm.RECOIL,
    mm.PIT_FALL,
    mm.HURT_TIMER,
    mm.INVINCIBLE_TIMER,
    mm.SWORD_STEP,
    mm.SWORD_OFFSET_Y,
    mm.SWORD_OFFSET_X,
    mm.SPIN_CHARGE,
    mm.BUNNY,
    mm.DASHING,
    mm.LINK_SPEED,
    mm.STAIR_DRAG,
    mm.WADING,
    mm.OVERWORLD_SCREEN,
    mm.ROOM,
    mm.FLOOR,
    mm.DUNGEON,
    mm.CAMERA_X,
    mm.CAMERA_Y,
    mm.ROOM_DOORS_OPENED,
    mm.ROOM_ITEMS_TAKEN,
    mm.INVENTORY,
    mm.BOTTLE_CONTENTS,
    mm.RUPEES,
    mm.HEART_PIECES,
    mm.MAX_HEALTH,
    mm.HEALTH,
    mm.MAGIC,
    mm.KEYS,
    mm.ARROWS,
    mm.BOMB_UPGRADES,
    mm.ARROW_UPGRADES,
    mm.PENDANTS,
    mm.CRYSTALS,
    mm.PROGRESS,
    mm.BIG_KEYS,
    mm.FOLLOWER,
    mm.MENU_STEP,
    mm.MENU_CURSOR,
    mm.EQUIPPED,
    mm.A_ACTION,
    mm.TORCHES_LIT,
    mm.TORCH_TIMERS,
    mm.PEGS,
    mm.RECEIVED_ITEM,
    mm.FLUTE_STOP,
    mm.MIRROR_PORTAL_X_LOW,
    mm.MIRROR_PORTAL_X_HIGH,
    mm.MIRROR_PORTAL_Y_LOW,
    mm.MIRROR_PORTAL_Y_HIGH,
    mm.SWAPS,
    mm.SPRITE_Y_LOW,
    mm.SPRITE_X_LOW,
    mm.SPRITE_Y_HIGH,
    mm.SPRITE_X_HIGH,
    mm.SPRITE_SPEED_Y,
    mm.SPRITE_SPEED_X,
    mm.SPRITE_STATE,
    mm.SPRITE_KIND,
    mm.SPRITE_HEALTH,
    mm.SPRITE_RECOIL,
    mm.SPRITE_DAMAGE_TIMER,
    mm.SPRITE_GUARD,
    mm.SPRITE_HARMLESS,
    mm.SPRITE_STEP,
    mm.SPRITE_PROBE,
    mm.SPRITE_FACING,
    mm.SPRITE_ANGLE_LOW,
    mm.SPRITE_ANGLE_HIGH,
    mm.SPRITE_POSE,
    mm.SPRITE_TIMER,
    mm.SPRITE_LAYER,
    mm.SPRITE_COLLISION,
    mm.SPRITE_Z,
    mm.ANCILLA_Y_LOW,
    mm.ANCILLA_X_LOW,
    mm.ANCILLA_Y_HIGH,
    mm.ANCILLA_X_HIGH,
    mm.ANCILLA_KIND,
)
STATE_RANGES: list[MemoryRange] = mm.plan_ranges(STATE_ENTRIES)
"""What a `GameState` is built from: a few small blocks, under 1000 bytes in all."""

HEART = 8  # health units per heart
SCREEN_WIDTH, SCREEN_HEIGHT = 256, 224


class Facing(enum.IntEnum):
    UP = mm.FACING_UP
    DOWN = mm.FACING_DOWN
    LEFT = mm.FACING_LEFT
    RIGHT = mm.FACING_RIGHT


class Screen(enum.Enum):
    """What kind of screen the game is showing, which decides what a button press would do."""

    TITLE = "title"
    FILE_SELECT = "file select"
    NAME_ENTRY = "name entry"
    LOADING = "loading"  # a saved game is being loaded
    PLAY = "play"  # Link is in a room or outside, and the game is running him
    DIALOG = "dialog"  # a text box is up
    ITEM_MENU = "item menu"
    MAP = "map"
    SAVE_MENU = "save menu"  # the save-and-quit menu, or the game saving and quitting
    TRANSITION = "transition"  # the game is busy changing the room or the screen
    FALLING = "falling"  # Link is falling into a pit or landing from one
    DYING = "dying"  # health ran out; the death animation is playing
    GAME_OVER = "game over"  # the menu after dying
    CUTSCENE = "cutscene"  # the game is moving Link or showing something
    UNKNOWN = "unknown"


_MODE_SCREENS = {
    mm.MODE_TITLE: Screen.TITLE,
    mm.MODE_ATTRACT: Screen.TITLE,
    mm.MODE_FILE_SELECT: Screen.FILE_SELECT,
    mm.MODE_COPY_FILE: Screen.FILE_SELECT,
    mm.MODE_ERASE_FILE: Screen.FILE_SELECT,
    mm.MODE_SPAWN_SELECT: Screen.FILE_SELECT,
    mm.MODE_NAME_ENTRY: Screen.NAME_ENTRY,
    mm.MODE_LOAD_FILE: Screen.LOADING,
    mm.MODE_DUNGEON_LOAD: Screen.TRANSITION,
    mm.MODE_OVERWORLD_LOAD: Screen.TRANSITION,
    mm.MODE_SPECIAL_LOAD: Screen.TRANSITION,
    mm.MODE_TRANSITION: Screen.TRANSITION,
    mm.MODE_TRANSITION_OPEN: Screen.TRANSITION,
    mm.MODE_FALL_IN: Screen.FALLING,
    mm.MODE_SAVE_AND_QUIT: Screen.SAVE_MENU,
    mm.MODE_PENDANT_WON: Screen.CUTSCENE,
    mm.MODE_MIRROR_FROM_TOWER: Screen.CUTSCENE,
    mm.MODE_CRYSTAL_WON: Screen.CUTSCENE,
    mm.MODE_GANON_EMERGES: Screen.CUTSCENE,
    mm.MODE_TRIFORCE_ROOM: Screen.CUTSCENE,
    mm.MODE_CREDITS: Screen.CUTSCENE,
}
_TEXT_SCREENS = {
    mm.TEXT_ITEM_MENU: Screen.ITEM_MENU,
    mm.TEXT_DIALOG: Screen.DIALOG,
    mm.TEXT_DUNGEON_MAP: Screen.MAP,
    mm.TEXT_OVERWORLD_MAP: Screen.MAP,
    mm.TEXT_FLUTE_MAP: Screen.MAP,
    mm.TEXT_SAVE_MENU: Screen.SAVE_MENU,
    mm.TEXT_RED_POTION: Screen.CUTSCENE,
    mm.TEXT_GREEN_POTION: Screen.CUTSCENE,
    mm.TEXT_BLUE_POTION: Screen.CUTSCENE,
    mm.TEXT_DESERT_PRAYER: Screen.CUTSCENE,
}
_PLAY_MODES = (mm.MODE_DUNGEON, mm.MODE_OVERWORLD, mm.MODE_SPECIAL)

# What Link is doing when the game, not the player, is moving him for show.
_SHOW_ACTIONS = frozenset(
    {
        mm.LINK_ETHER,
        mm.LINK_BOMBOS,
        mm.LINK_QUAKE,
        mm.LINK_MIRROR,
        mm.LINK_ITEM_HELD_UP,
        mm.LINK_ASLEEP,
        mm.LINK_GETTING_ETHER,
        mm.LINK_GETTING_BOMBOS,
        mm.LINK_READING_TABLET,
        mm.LINK_TREE_PULL,
    }
)
# What Link is doing when the buttons move him.
_FREE_ACTIONS = frozenset(
    {
        mm.LINK_GROUND,
        mm.LINK_SWIMMING,
        mm.LINK_ON_ICE,
        mm.LINK_DASHING,
        mm.LINK_BUNNY,
        mm.LINK_BRIEFLY_BUNNY,
    }
)


class Plane(enum.Enum):
    """A map that positions lie on. Positions on different planes cannot be compared."""

    LIGHT_WORLD = "light world"
    DARK_WORLD = "dark world"
    UNDERWORLD = "underworld"  # every indoor room: houses, caves and dungeons


@dataclass(frozen=True)
class Position:
    """A point in world coordinates: pixels from the top left of its plane.

    The game already keeps positions this way. Rooms sit side by side on one
    big grid, and so do overworld screens, so a position stays comparable when
    Link crosses from one room or screen into the next. The only breaks are
    between planes, which is why a position carries its plane.
    """

    plane: Plane
    x: int
    y: int

    @property
    def cell(self) -> tuple[int, int]:
        """Column and row of the 512-pixel square the point is in."""
        return self.x // mm.ROOM_SIZE, self.y // mm.ROOM_SIZE

    @property
    def local(self) -> tuple[int, int]:
        """The point measured from the top left of its 512-pixel square."""
        return self.x % mm.ROOM_SIZE, self.y % mm.ROOM_SIZE

    @property
    def room(self) -> int:
        """The room number this point lies in, for a point in the underworld."""
        column, row = self.cell
        return row * mm.ROOMS_PER_ROW + column

    @property
    def screen(self) -> int:
        """The 512-pixel overworld square this point lies in, numbered like screens.

        A large overworld area covers four of these and the game names it by
        the top left one, so this can differ from `Location.screen`.
        """
        column, row = self.cell
        return row * mm.SCREENS_PER_ROW + column + (0x40 if self.plane is Plane.DARK_WORLD else 0)

    @property
    def xy(self) -> tuple[int, int]:
        return self.x, self.y

    def moved(self, dx: int, dy: int) -> "Position":
        return Position(self.plane, self.x + dx, self.y + dy)

    def distance_to(self, other: "Position") -> float:
        """Straight-line distance in pixels."""
        if other.plane is not self.plane:
            raise ValueError(f"no distance between the {self.plane.value} and {other.plane.value}")
        return math.hypot(other.x - self.x, other.y - self.y)


@dataclass(frozen=True)
class Link:
    position: Position
    height: int
    """Pixels off the ground; 0 when standing on it."""
    facing: Facing
    layer: int
    health: int
    max_health: int
    action: int
    """Which of the game's handlers is running Link; 0 is standing or walking."""
    recoil: int
    hurt_timer: int
    invincible_timer: int
    bunny: bool
    dashing: bool
    falling: bool
    """Falling into a pit, past the point where walking away would save him."""
    speed_mode: int = 0
    """Which of the game's walking speeds he has; 0 is plain walking. See `movement.pace`."""
    stair_drag: bool = False
    """Stairs inside a room are slowing him down."""
    wading: bool = False
    """His feet are in shallow water or tall grass."""
    sword_step: int = 0
    """0 with the sword away; 1 to 8 through a swing; 9 held out; 0x90 in a spin attack."""
    sword_offset: tuple[int, int] | None = None
    """Where the game has the sword, right and down from Link; None with the sword away."""
    spin_charge: int = 0
    """Counts up while the sword is held out. A spin attack is ready at `mm.SPIN_READY`."""
    near_pit: bool = False
    """At a pit's edge or falling in, as the game's pit counter says."""

    @property
    def swinging(self) -> bool:
        """Part way through a sword swing or a spin, and not free to start another."""
        return 0 < self.sword_step < mm.SWORD_HELD_OUT or self.sword_step >= 0x80

    @property
    def swimming(self) -> bool:
        """In deep water, with the flippers. He cannot use the sword there."""
        return self.action == mm.LINK_SWIMMING

    @property
    def x(self) -> int:
        return self.position.x

    @property
    def y(self) -> int:
        return self.position.y

    @property
    def hearts(self) -> float:
        return self.health / HEART

    @property
    def body(self) -> tuple[int, int, int, int]:
        """The part of Link that touches things: x, y, width, height in world pixels."""
        return self.x, self.y + 8, 16, 16


@dataclass(frozen=True)
class Location:
    indoors: bool
    room: int
    """The indoor room number. Only meaningful indoors."""
    screen: int
    """The overworld screen number. Only meaningful outdoors."""
    dungeon: int | None
    """The dungeon number, or None when not in a dungeon."""
    floor: int
    plane: Plane

    @property
    def name(self) -> str:
        """A room or an overworld screen, by its number in hex."""
        return f"room {self.room:04X}" if self.indoors else f"overworld {self.screen:02X}"


BASE_BOMBS, BASE_ARROWS = 10, 30  # what Link can carry before any upgrade
MAX_MAGIC = 128
MAX_RUPEES = 999


@dataclass(frozen=True)
class Inventory:
    slots: tuple[int, ...]
    """One number per inventory slot, in the order of `memory_map.ITEM_NAMES`."""
    bottles: tuple[int, ...]
    rupees: int
    keys: int | None
    """Small keys for the current dungeon, or None when not in one."""
    arrows: int
    magic: int
    pendants: int
    crystals: int
    big_key: bool = False
    """Whether Link holds the big key of the dungeon he is in."""
    heart_pieces: int = 0
    """Pieces toward the next heart, 0 to 3: the fourth makes a heart and goes."""
    bomb_upgrades: int = 0
    arrow_upgrades: int = 0
    swaps: int = 0
    """On a randomizer seed, what Link has of the items that share a place in the
    menu, as `memory_map.SWAPS`. Only one of them is in `slots`."""

    @property
    def shovel(self) -> bool:
        """Whether Link has the shovel, in the menu or behind the flute there."""
        return self.level("flute") == mm.SHOVEL or bool(self.swaps & mm.SWAP_SHOVEL)

    @property
    def flute(self) -> int:
        """The flute, in the menu or behind the shovel there: 0 for none, else
        `memory_map.FLUTE`, or `memory_map.FLUTE_BIRD` once it calls the bird."""
        level = self.level("flute")
        if level > mm.SHOVEL:
            return level
        if self.swaps & mm.SWAP_BIRD:
            return mm.FLUTE_BIRD
        return mm.FLUTE if self.swaps & mm.SWAP_FLUTE else 0

    @property
    def max_bombs(self) -> int:
        return BASE_BOMBS + self.bomb_upgrades

    @property
    def max_arrows(self) -> int:
        return BASE_ARROWS + self.arrow_upgrades

    def level(self, item: str) -> int:
        """What the game stores for an item: 0 for none, else its level or count."""
        try:
            return self.slots[mm.ITEM_NAMES.index(item)]
        except ValueError:
            raise KeyError(
                f"no item called '{item}'; the names are {', '.join(mm.ITEM_NAMES)}"
            ) from None

    def has(self, item: str) -> bool:
        return self.level(item) > 0

    @property
    def owned(self) -> dict[str, int]:
        """Every item held, by name, with its level or count."""
        return {name: level for name, level in zip(mm.ITEM_NAMES, self.slots, strict=True) if level}


@dataclass(frozen=True)
class Room:
    """What has been done in the room Link is in. Only meaningful indoors."""

    items_taken: int
    doors_opened: int

    def chest_opened(self, chest: int) -> bool:
        if not 0 <= chest <= 4:
            raise ValueError(f"the room's live flags cover chests 0 to 4, not {chest}")
        return self.items_taken & (1 << chest) != 0


_DEATHS = frozenset(
    {
        mm.SPRITE_FALLING,
        mm.SPRITE_POOF,
        mm.SPRITE_DROWNING,
        mm.SPRITE_EXPLODING,
        mm.SPRITE_FALLING_2,
        mm.SPRITE_DYING,
        mm.SPRITE_BURNING,
    }
)


def _words(low: tuple[int, ...], high: tuple[int, ...]) -> list[int]:
    """Join a table of low bytes and a table of high bytes."""
    return [a | b << 8 for a, b in zip(low, high, strict=True)]


def _signed(byte: int) -> int:
    return byte - 0x100 if byte >= 0x80 else byte


_DEBIRANDO_PIT, _DEBIRANDO = 0x63, 0x64


@dataclass(frozen=True)
class Sprite:
    """Something else in the room: an enemy, a person, a pickup, a switch.

    `kind` is the game's number for what it is; `name` and `category` look that
    up in the catalogue.
    """

    slot: int
    """Which of the game's 16 sprite slots it is in. The game reuses slots."""
    kind: int
    state: int
    """What the slot is doing, as a `memory_map.SPRITE_` value."""
    position: Position
    height: int
    """Pixels off the ground."""
    health: int
    layer: int
    speed: tuple[float, float]
    """The speed the game is moving it at, in pixels a frame, right and down."""
    shape: int
    """Which of the game's hitbox shapes it has."""
    recoil: int = 0
    """Counts down while it is knocked back."""
    damage_timer: int = 0
    """Counts down after it is hit."""
    guarded: bool = False
    """Nothing can hurt it now, as an eyegore with its eye shut."""
    probe: bool = False
    """An unseen thing a guard sends out to look for Link. It does no harm."""
    facing: Facing | None = None
    """The way it faces, for a guard or an archer. None for anything else."""
    step: int = 0
    """Which step of its own routine it is on. What a number means differs by kind."""
    timer: int = 0
    """Counts down to the end of that step."""
    pose: int = 0
    """Which of its drawings it shows. For a guard this places its sword."""
    stone: bool = False
    """A deadrock a hit has turned to stone: for some 500 frames it stands where it
    is, in the way, and its touch does no harm."""
    heading: int = 0
    """The number behind `facing`, whatever this kind means by it: for Moldorm, the
    sixteenth of a turn it goes in, clockwise from right."""
    angle: int = 0
    """For a fire bar, how far round it is, in 512ths of a turn: 256 is straight up."""

    @property
    def name(self) -> str:
        return "guard's probe" if self.probe else sprite_name(self.kind)

    @property
    def category(self) -> Category:
        return Category.NEUTRAL if self.probe else sprite_category(self.kind)

    @property
    def hostile(self) -> bool:
        return self.category is Category.HOSTILE and not self.stone and not self.sunk

    @property
    def sunk(self) -> bool:
        """Under the sand, with time to walk over it. A debirando's pit is shut for
        some 150 frames in 400, and only then is there a way past where it lies across
        a passage, as in the Desert Palace's corridor."""
        if self.kind == _DEBIRANDO_PIT:
            return self.step in (0, 3) or (self.step == 1 and self.timer >= 32)
        return self.kind == _DEBIRANDO and self.step == 0 and self.timer >= 32

    @property
    def pickup(self) -> bool:
        return self.category is Category.PICKUP

    @property
    def dying(self) -> bool:
        """On its way out: killed, fallen in a pit, or breaking up."""
        return self.state in _DEATHS

    @property
    def alive(self) -> bool:
        """In the room and able to matter: not dying and not still appearing."""
        return self.state in (mm.SPRITE_ACTIVE, mm.SPRITE_CARRIED, mm.SPRITE_STUNNED)

    @property
    def box(self) -> tuple[int, int, int, int]:
        """The part that touches things: x, y, width, height in world pixels."""
        dx, dy, width, height = HITBOXES[self.shape]
        return self.position.x + dx, self.position.y + dy - self.height, width, height

    @property
    def barrier(self) -> tuple[int, int, int, int] | None:
        """For a person who stands in the way over more than their hitbox, the ground
        Link's body cannot go into, in world pixels. None for anything else."""
        shape = BARRIERS.get(self.kind)
        if shape is None or self.probe:
            return None
        dx, dy, width, height = shape
        return self.position.x + dx, self.position.y + dy, width, height

    @property
    def centre(self) -> Position:
        x, y, width, height = self.box
        return Position(self.position.plane, x + width // 2, y + height // 2)


@dataclass(frozen=True)
class Ancilla:
    """A short-lived effect or a thrown or fired thing: an arrow, a bomb, a sparkle."""

    slot: int
    kind: int
    position: Position

    @property
    def name(self) -> str:
        return ancilla_name(self.kind)


def _sprites(memory: mm.MemoryView, plane: Plane) -> tuple[Sprite, ...]:
    table = memory.values
    states, kinds = table(mm.SPRITE_STATE), table(mm.SPRITE_KIND)
    xs = _words(table(mm.SPRITE_X_LOW), table(mm.SPRITE_X_HIGH))
    ys = _words(table(mm.SPRITE_Y_LOW), table(mm.SPRITE_Y_HIGH))
    speed_x, speed_y = table(mm.SPRITE_SPEED_X), table(mm.SPRITE_SPEED_Y)
    health, layers = table(mm.SPRITE_HEALTH), table(mm.SPRITE_LAYER)
    collision, z = table(mm.SPRITE_COLLISION), table(mm.SPRITE_Z)
    recoil, damage = table(mm.SPRITE_RECOIL), table(mm.SPRITE_DAMAGE_TIMER)
    probes, faces = table(mm.SPRITE_PROBE), table(mm.SPRITE_FACING)
    angles, turns = table(mm.SPRITE_ANGLE_LOW), table(mm.SPRITE_ANGLE_HIGH)
    steps, timers = table(mm.SPRITE_STEP), table(mm.SPRITE_TIMER)
    poses, guards = table(mm.SPRITE_POSE), table(mm.SPRITE_GUARD)
    harmless = table(mm.SPRITE_HARMLESS)
    return tuple(
        Sprite(
            slot=slot,
            kind=kinds[slot],
            state=states[slot],
            position=Position(plane, xs[slot], ys[slot]),
            height=z[slot],
            health=health[slot],
            layer=layers[slot],
            speed=(_signed(speed_x[slot]) / 16, _signed(speed_y[slot]) / 16),
            shape=collision[slot] & 0x1F,
            recoil=recoil[slot],
            damage_timer=damage[slot],
            guarded=guards[slot] & mm.SPRITE_GUARDED != 0,
            probe=kinds[slot] in mm.GUARDS_WITH_PROBES and probes[slot] != 0,
            facing=(
                Facing(mm.SPRITE_FACES[faces[slot]])
                if kinds[slot] in mm.FACING_KINDS and faces[slot] < len(mm.SPRITE_FACES)
                else None
            ),
            step=steps[slot],
            timer=timers[slot],
            pose=poses[slot],
            stone=kinds[slot] == mm.DEADROCK and harmless[slot] & mm.SPRITE_IS_HARMLESS != 0,
            heading=faces[slot],
            angle=angles[slot] + 256 * (turns[slot] & 1),
        )
        for slot in range(mm.SPRITE_SLOTS)
        if states[slot] != mm.SPRITE_EMPTY
    )


def _ancillae(memory: mm.MemoryView, plane: Plane) -> tuple[Ancilla, ...]:
    table = memory.values
    kinds = table(mm.ANCILLA_KIND)
    xs = _words(table(mm.ANCILLA_X_LOW), table(mm.ANCILLA_X_HIGH))
    ys = _words(table(mm.ANCILLA_Y_LOW), table(mm.ANCILLA_Y_HIGH))
    return tuple(
        Ancilla(slot, kinds[slot], Position(plane, xs[slot], ys[slot]))
        for slot in range(mm.ANCILLA_SLOTS)
        if kinds[slot]
    )


_EQUIPPED = {number: name for name, number in mm.EQUIP_NUMBERS.items()}


@dataclass(frozen=True)
class GameState:
    mode: int
    submode: int
    frame_counter: int
    """The game's own count of frames it did not lag on, 0 to 255."""
    cutscene: bool
    link: Link
    location: Location
    inventory: Inventory
    room: Room
    sprites: tuple[Sprite, ...]
    """Every sprite slot in use, on screen or not, in slot order."""
    ancillae: tuple[Ancilla, ...]
    camera: tuple[int, int]
    """World position of the top left of the picture."""
    progress: int
    follower: int = 0
    """Who follows Link: 0 for nobody, `memory_map.FOLLOWER_ZELDA` for Zelda."""
    equipped: str | None = None
    """The item Y uses, by its inventory name; None for nothing."""
    menu_cursor: str | None = None
    """The item the menu's cursor is on. It stays there after the menu is shut."""
    menu_open: bool = False
    """The item menu is up and taking input, which is later than its screen first showing."""
    carrying: bool = False
    """Link holds something over his head: a pot, a bush, a bomb."""
    cloaked: bool = False
    """Link wears the magic cape: nothing sees or hurts him, and his magic drains."""
    torches_lit: int = 0
    """How many torches burn in the room, as the game counts them. It counts them only
    in a dark room: in the Tower of Hera's room of torches this stays 0."""
    burning: frozenset[int] = frozenset()
    """The slots of the torches Link has lit that still burn, in any room."""
    orange_up: bool = False
    """The orange crystal pegs are up and the blue ones down. A crystal switch turns
    it round, and it stays so from room to room."""
    received: int = 0
    """The id of the item Link was last handed (see `itemids`). It stays after, so it
    says what was handed over only while the item is being held up."""
    flute_stop: int = 0
    """The stop picked on the flute's map, while that is up."""
    portal: tuple[int, int] | None = None
    """Where Link stood when he last used the mirror out of the Dark World. In the
    Light World a portal is there that takes him back, until he saves and quits."""

    @classmethod
    def parse(cls, memory: mm.MemoryView) -> Self:
        value = memory.value
        indoors = value(mm.INDOORS) != 0
        screen = value(mm.OVERWORLD_SCREEN)
        if indoors:
            plane = Plane.UNDERWORLD
        else:
            plane = Plane.DARK_WORLD if screen & 0x40 else Plane.LIGHT_WORLD
        z = value(mm.LINK_Z)
        dungeon = value(mm.DUNGEON)
        keys = value(mm.KEYS)
        floor = value(mm.FLOOR)
        portal = (
            value(mm.MIRROR_PORTAL_X_LOW) + 256 * value(mm.MIRROR_PORTAL_X_HIGH),
            value(mm.MIRROR_PORTAL_Y_LOW) + 256 * value(mm.MIRROR_PORTAL_Y_HIGH),
        )
        return cls(
            mode=value(mm.MODE),
            submode=value(mm.SUBMODE),
            frame_counter=value(mm.FRAME_COUNTER),
            cutscene=value(mm.CUTSCENE) != 0,
            link=Link(
                position=Position(plane, value(mm.LINK_X), value(mm.LINK_Y)),
                height=0 if z == 0xFFFF else z,
                facing=Facing(value(mm.FACING) & 0x06),
                layer=value(mm.LINK_LAYER),
                health=value(mm.HEALTH),
                max_health=value(mm.MAX_HEALTH),
                action=value(mm.LINK_STATE),
                recoil=value(mm.RECOIL),
                hurt_timer=value(mm.HURT_TIMER),
                invincible_timer=value(mm.INVINCIBLE_TIMER),
                bunny=value(mm.BUNNY) != 0,
                dashing=value(mm.DASHING) != 0,
                falling=value(mm.PIT_FALL) >= 2,
                near_pit=value(mm.PIT_FALL) != 0,
                speed_mode=value(mm.LINK_SPEED),
                stair_drag=value(mm.STAIR_DRAG) != 0,
                wading=value(mm.WADING) != 0,
                sword_step=value(mm.SWORD_STEP),
                sword_offset=(
                    None
                    if value(mm.SWORD_OFFSET_Y) == 0x80
                    else (_signed(value(mm.SWORD_OFFSET_X)), _signed(value(mm.SWORD_OFFSET_Y)))
                ),
                spin_charge=value(mm.SPIN_CHARGE),
            ),
            location=Location(
                indoors=indoors,
                room=value(mm.ROOM),
                screen=screen,
                dungeon=None if dungeon == mm.NO_DUNGEON else dungeon,
                floor=floor - 0x100 if floor >= 0x80 else floor,
                plane=plane,
            ),
            inventory=Inventory(
                slots=memory.values(mm.INVENTORY),
                bottles=memory.values(mm.BOTTLE_CONTENTS),
                rupees=value(mm.RUPEES),
                keys=None if keys == 0xFF else keys,
                arrows=value(mm.ARROWS),
                magic=value(mm.MAGIC),
                pendants=value(mm.PENDANTS),
                crystals=value(mm.CRYSTALS),
                heart_pieces=value(mm.HEART_PIECES),
                bomb_upgrades=value(mm.BOMB_UPGRADES),
                arrow_upgrades=value(mm.ARROW_UPGRADES),
                swaps=value(mm.SWAPS),
                big_key=dungeon != mm.NO_DUNGEON
                and dungeon % 2 == 0
                and value(mm.BIG_KEYS) & mm.dungeon_bit(dungeon) != 0,
            ),
            room=Room(
                items_taken=value(mm.ROOM_ITEMS_TAKEN),
                doors_opened=value(mm.ROOM_DOORS_OPENED),
            ),
            sprites=_sprites(memory, plane),
            ancillae=_ancillae(memory, plane),
            camera=(value(mm.CAMERA_X), value(mm.CAMERA_Y)),
            progress=value(mm.PROGRESS),
            follower=value(mm.FOLLOWER),
            equipped=_EQUIPPED.get(value(mm.EQUIPPED)),
            carrying=value(mm.A_ACTION) & mm.A_CARRYING != 0,
            cloaked=value(mm.CLOAKED) != 0,
            torches_lit=value(mm.TORCHES_LIT),
            burning=frozenset(
                slot for slot, left in enumerate(memory.values(mm.TORCH_TIMERS)) if left
            ),
            orange_up=value(mm.PEGS) != 0,
            received=value(mm.RECEIVED_ITEM),
            flute_stop=value(mm.FLUTE_STOP),
            portal=portal if any(portal) else None,
            menu_cursor=(
                mm.MENU_ITEMS[cursor - 1]
                if 1 <= (cursor := value(mm.MENU_CURSOR)) <= len(mm.MENU_ITEMS)
                else None
            ),
            menu_open=value(mm.MODE) == mm.MODE_TEXT
            and value(mm.SUBMODE) == mm.TEXT_ITEM_MENU
            and value(mm.MENU_STEP) == mm.MENU_OPEN,
        )

    @classmethod
    def from_blocks(cls, blocks: list[bytes]) -> Self:
        """Build from the bytes of `STATE_RANGES`, as `step_and_read` returns them."""
        return cls.parse(mm.MemoryView(STATE_RANGES, blocks))

    @classmethod
    def read(cls, emulator: Emulator) -> Self:
        """Read the game as it is now, in one round trip."""
        return cls.from_blocks(emulator.read_many(STATE_RANGES))

    @property
    def is_indoors(self) -> bool:
        return self.location.indoors

    @property
    def hearts(self) -> float:
        return self.link.hearts

    def has(self, item: str) -> bool:
        return self.inventory.has(item)

    @property
    def in_play(self) -> bool:
        """Link is in a room or on the overworld, with nothing else on screen."""
        return self.mode in _PLAY_MODES and self.submode == 0

    @property
    def screen(self) -> Screen:
        """What kind of screen this is. See `Screen`."""
        mode, submode = self.mode, self.submode
        if mode in _PLAY_MODES:
            if submode in (mm.DUNGEON_FALLING, mm.DUNGEON_FALL_RECOVER) and mode == mm.MODE_DUNGEON:
                return Screen.FALLING
            if submode != 0:
                return Screen.TRANSITION
            if self.link.falling:
                return Screen.FALLING
            if self.cutscene or self.link.action in _SHOW_ACTIONS:
                return Screen.CUTSCENE
            return Screen.PLAY
        if mode == mm.MODE_TEXT:
            return _TEXT_SCREENS.get(submode, Screen.UNKNOWN)
        if mode == mm.MODE_GAME_OVER:
            if submode == mm.GAME_OVER_MENU:
                return Screen.GAME_OVER
            # Past the menu's number, a fairy from a bottle is bringing Link back.
            return Screen.DYING if submode < mm.GAME_OVER_MENU else Screen.CUTSCENE
        return _MODE_SCREENS.get(mode, Screen.UNKNOWN)

    @property
    def can_act(self) -> bool:
        """The game would act on a button press this frame, as Link.

        False on every screen but play, and false within play while Link is out
        of the player's hands: thrown back, reeling, hopping off a ledge, or
        at a pit's edge. The game can leave him in its pit handler with no pit
        near, as its pit counter says; he walks as ever then.
        """
        link = self.link
        free = link.action in _FREE_ACTIONS or (link.action == mm.LINK_PIT and not link.near_pit)
        return self.screen is Screen.PLAY and free and link.recoil == 0 and link.hurt_timer == 0

    def sprite(self, slot: int) -> Sprite | None:
        """The sprite in a slot, or None if the slot is empty."""
        return next((sprite for sprite in self.sprites if sprite.slot == slot), None)

    @property
    def visible_sprites(self) -> tuple[Sprite, ...]:
        """The sprites whose hitbox is at least partly in the picture."""
        return tuple(sprite for sprite in self.sprites if self.shows(sprite))

    @property
    def enemies(self) -> tuple[Sprite, ...]:
        """Hostile sprites that are alive, on screen or not."""
        return tuple(sprite for sprite in self.sprites if sprite.hostile and sprite.alive)

    @property
    def pickups(self) -> tuple[Sprite, ...]:
        return tuple(sprite for sprite in self.sprites if sprite.pickup and sprite.alive)

    def shows(self, sprite: Sprite) -> bool:
        """Whether any of a sprite's hitbox is in the picture."""
        x, y, width, height = sprite.box
        left, top = x - self.camera[0], y - self.camera[1]
        return (
            sprite.position.plane is self.link.position.plane
            and left < SCREEN_WIDTH
            and left + width > 0
            and top < SCREEN_HEIGHT
            and top + height > 0
        )

    def on_screen(self, position: Position) -> bool:
        x, y = position.x - self.camera[0], position.y - self.camera[1]
        return (
            position.plane is self.link.position.plane
            and 0 <= x < SCREEN_WIDTH
            and 0 <= y < SCREEN_HEIGHT
        )

    def summary(self) -> dict[str, Any]:
        """The fields worth a line in the run log."""
        return {
            "mode": f"{self.mode:02X}/{self.submode:02X}",
            "place": self.location.name,
            "x": self.link.x,
            "y": self.link.y,
            "health": self.link.health,
        }

    def describe(self) -> str:
        """A few readable lines, for the command line."""
        link, place, bag = self.link, self.location, self.inventory
        where = place.name
        if place.dungeon is not None:
            where += f", dungeon {place.dungeon:02X} floor {place.floor}"
        items = ", ".join(f"{name} {level}" for name, level in bag.owned.items()) or "nothing"
        keys = "-" if bag.keys is None else str(bag.keys)
        return "\n".join(
            [
                f"mode     {self.mode:02X}/{self.submode:02X}"
                f"  {self.screen.value}"
                f"  ({'can act' if self.can_act else 'cannot act'})",
                f"place    {where}  ({place.plane.value})",
                f"Link     ({link.x},{link.y}) facing {link.facing.name.lower()}, "
                f"layer {link.layer}, action {link.action:02X}",
                f"health   {link.hearts:g} of {link.max_health / HEART:g} hearts",
                f"items    {items}",
                f"counts   rupees {bag.rupees}, keys {keys}, arrows {bag.arrows}, "
                f"magic {bag.magic}",
                f"progress {self.progress}, pendants {bag.pendants:02X}, "
                f"crystals {bag.crystals:02X}",
                *(self._describe_sprite(sprite) for sprite in self.sprites),
                *(
                    f"ancilla  {a.slot:X}: {a.name} ({a.kind:02X}) "
                    f"at ({a.position.x},{a.position.y})"
                    for a in self.ancillae
                ),
            ]
        )

    def _describe_sprite(self, sprite: Sprite) -> str:
        notes = [sprite.category.value]
        if sprite.state != mm.SPRITE_ACTIVE:
            notes.append(f"state {sprite.state:02X}")
        if sprite.hostile:
            notes.append(f"health {sprite.health}")
        if not self.shows(sprite):
            notes.append("off screen")
        return (
            f"sprite   {sprite.slot:X}: {sprite.name} ({sprite.kind:02X}) "
            f"at ({sprite.position.x},{sprite.position.y})  {', '.join(notes)}"
        )
