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
    mm.BUNNY,
    mm.DASHING,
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
    mm.MAX_HEALTH,
    mm.HEALTH,
    mm.MAGIC,
    mm.KEYS,
    mm.ARROWS,
    mm.PENDANTS,
    mm.CRYSTALS,
    mm.PROGRESS,
)
STATE_RANGES: list[MemoryRange] = mm.plan_ranges(STATE_ENTRIES)
"""What a `GameState` is built from: a few small blocks, about 200 bytes in all."""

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


@dataclass(frozen=True)
class Sprite:
    """Something else in the room. The sprite reader fills these in; until then there are none."""

    slot: int
    kind: int
    position: Position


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
    camera: tuple[int, int]
    """World position of the top left of the picture."""
    progress: int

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
            ),
            room=Room(
                items_taken=value(mm.ROOM_ITEMS_TAKEN),
                doors_opened=value(mm.ROOM_DOORS_OPENED),
            ),
            sprites=(),
            camera=(value(mm.CAMERA_X), value(mm.CAMERA_Y)),
            progress=value(mm.PROGRESS),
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
        of the player's hands: thrown back, reeling, or hopping off a ledge.
        """
        link = self.link
        return (
            self.screen is Screen.PLAY
            and link.action in _FREE_ACTIONS
            and link.recoil == 0
            and link.hurt_timer == 0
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
            ]
        )
