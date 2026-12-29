"""Every memory address the bot reads, by name.

Nothing else in the bot may hold a game address: code imports the entry it needs
from here. Each entry cites its name in the public disassembly of this ROM
revision (Japan 1.0), whose symbol files document work RAM and the save data:

    https://github.com/spannerisms/jpdasm  (symbols_wram.asm, symbols_sram.asm)

An entry is `verified` once `alttp_bot.verify_memory` has seen it hold the
documented value on the real game. The rest are transcribed from the disassembly
and not yet confirmed here, usually because no savestate reaches a moment where
they change. Numbers are little-endian, as the console stores them.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Self

from alttp_bot.emulator import WRAM_START, Emulator, MemoryRange

DISASSEMBLY = "https://github.com/spannerisms/jpdasm"
WRAM_SYMBOLS = "symbols_wram.asm"
SAVE_SYMBOLS = "symbols_sram.asm"


@dataclass(frozen=True)
class Entry:
    """One named value in memory, or a table of `count` equal-sized values."""

    name: str
    address: int
    size: int  # bytes per value
    meaning: str
    symbol: str  # its name in the disassembly
    file: str  # the disassembly file that documents it
    verified: bool = False
    count: int = 1

    @property
    def range(self) -> MemoryRange:
        return (self.address, self.size * self.count)

    @property
    def source(self) -> str:
        return f"{self.file}: {self.symbol}"

    def decode(self, data: bytes) -> int:
        """The value held in `data`, the bytes of this entry's range."""
        if self.count != 1 or len(data) != self.size:
            raise ValueError(f"{self.name} is not a single {self.size}-byte value of these bytes")
        return int.from_bytes(data, "little")

    def decode_all(self, data: bytes) -> tuple[int, ...]:
        """Every value of a table, in order."""
        if len(data) != self.size * self.count:
            raise ValueError(f"{self.name} needs {self.size * self.count} bytes, got {len(data)}")
        step = self.size
        return tuple(
            int.from_bytes(data[i : i + step], "little") for i in range(0, len(data), step)
        )

    def at(self, index: int) -> "Entry":
        """One value of a table, as an entry of its own."""
        if not 0 <= index < self.count:
            raise IndexError(f"{self.name} has entries 0 to {self.count - 1}, not {index}")
        return replace(
            self,
            name=f"{self.name}[{index:#x}]",
            address=self.address + index * self.size,
            count=1,
        )

    def read(self, emulator: Emulator) -> int:
        return self.decode(emulator.read(*self.range))

    def read_all(self, emulator: Emulator) -> tuple[int, ...]:
        return self.decode_all(emulator.read(*self.range))


ENTRIES: dict[str, Entry] = {}


def _add(
    name: str,
    address: int,
    size: int,
    symbol: str,
    meaning: str,
    *,
    verified: bool = False,
    count: int = 1,
) -> Entry:
    if name in ENTRIES:
        raise ValueError(f"two memory map entries are named {name}")
    file = SAVE_SYMBOLS if address >= SAVE_DATA[0] else WRAM_SYMBOLS
    entry = Entry(name, address, size, meaning, symbol, file, verified, count)
    ENTRIES[name] = entry
    return entry


def read_values(emulator: Emulator, *entries: Entry) -> list[int]:
    """Read several single-value entries in one round trip."""
    data = emulator.read_many([entry.range for entry in entries])
    return [entry.decode(block) for entry, block in zip(entries, data, strict=True)]


# Regions, for code that reads memory in bulk.
LOW_MEMORY: MemoryRange = (WRAM_START, 0x1000)  # the state of the game being played
SAVE_DATA: MemoryRange = (0x7EF000, 0x500)  # the copy of the save file the game works on
# What each 8-pixel tile of an indoor room is, one byte a tile, 64 tiles a row.
UPPER_TILES: MemoryRange = (0x7F2000, 0x1000)  # COLMAPA, the layer Link is usually on
LOWER_TILES: MemoryRange = (0x7F3000, 0x1000)  # COLMAPB
COLLISION_MAPS: MemoryRange = (UPPER_TILES[0], UPPER_TILES[1] + LOWER_TILES[1])
# Every room's torches: a room number, the tilemap position of each of its torches, then
# FFFF, and so on (TORCHES). The top bit of a position marks a torch that starts lit.
ROOM_TORCHES: MemoryRange = (0x7EFB40, 0x180)
# The overworld area Link is in, a 16-bit block number for each 16 pixels.
OVERWORLD_MAP: MemoryRange = (0x7E2000, 0x2000)
OVERWORLD_MAP_STRIDE = 0x80  # bytes from one row of blocks to the next

# Tables in the game's ROM, as (offset into the file without a copier header, length).
ROM_BLOCK_TILES = (0x078000, 0x7D94)  # Map16Definitions: four tiles for each block
ROM_TILE_TYPES = (0x07FD94, 0x200)  # OverworldTileTypes: the type of each tile
ROM_ENTRANCE_AREAS = (0x0DB96F, 0x102)  # OverworldEntranceScreens: the area of each doorway
ROM_ENTRANCE_BLOCKS = (0x0DBA71, 0x102)  # OverworldEntranceTileIndex: where it is in the area
ROM_SWORD_BOXES = (0x037473, 0x111)  # ActionHitbox: the sword's hitbox at each step of a swing

# --- What the game is doing ---

MODE = _add("mode", 0x7E0010, 1, "MODE", "Main game mode. See the MODE_ values", verified=True)
SUBMODE = _add(
    "submode", 0x7E0011, 1, "SUBMODE", "Step within the main mode; 0 is normal play", verified=True
)
FILES_IN_USE = _add(
    "files_in_use",
    0x7E00BF,
    2,
    "TMPTRAL",
    "On the file select screen: not zero for each of the three files that holds a game",
    count=3,
)
GAME_OVER_CURSOR = _add(
    "game_over_cursor",
    0x7E00B0,
    1,
    "SUBSUB",
    "On the game over menu: the line the cursor is on. 0 is save and continue, "
    "1 is save and quit, which goes back to the title screen",
)
MESSAGE_CHOICE = _add(
    "message_choice",
    0x7E1CE8,
    1,
    "MSGCHOICE",
    "In a text box with choices, such as where to start a file loaded after Zelda is "
    "in the sanctuary: the choice the cursor is on, from 0. There, 0 is Link's house "
    "and 1 the sanctuary",
)
FILE_CURSOR = _add(
    "file_cursor",
    0x7E00C8,
    1,
    "TMPTRDL",
    "On the file select screen: the line the cursor is on. 0 to 2 are the files, "
    "3 is copy and 4 is erase",
)
FRAME_COUNTER = _add(
    "frame_counter",
    0x7E001A,
    1,
    "FRAME",
    "Goes up by one every frame the game does not lag",
    verified=True,
)
INDOORS = _add("indoors", 0x7E001B, 1, "INDOORS", "1 indoors, 0 on the overworld", verified=True)
CUTSCENE = _add(
    "cutscene", 0x7E02E4, 1, "CUTSCENE", "Not 0 while a cutscene holds Link still", verified=True
)
MENU_STEP = _add(
    "menu_step",
    0x7E0200,
    1,
    "INTSUB",
    "How far a menu has got; 4 while the item menu is open and takes input",
    verified=True,
)
MENU_CURSOR = _add(
    "menu_cursor",
    0x7E0202,
    1,
    "YSEL",
    "The item the menu's cursor is on: 1 to 20 in inventory order, 0 for none",
    verified=True,
)
EQUIPPED = _add(
    "equipped", 0x7E0303, 1, "CURY", "The item Y uses, by the game's own number", verified=True
)
A_ACTION = _add(
    "a_action", 0x7E0308, 1, "ACTA", "What A has Link doing; bit 80 while he carries something"
)
A_CARRYING = 0x80
CLOAKED = _add("cloaked", 0x7E0055, 1, "CAPEFLAG", "Not 0 while Link wears the magic cape")
CAPE_MAGIC = 24  # the cape takes 1 every 4 frames; through the tower's lightning took 13
MENU_OPEN = 4  # `MENU_STEP` while the item menu is up and listening

MODE_TITLE = 0x00
MODE_FILE_SELECT = 0x01
MODE_COPY_FILE = 0x02
MODE_ERASE_FILE = 0x03
MODE_NAME_ENTRY = 0x04
MODE_LOAD_FILE = 0x05
MODE_DUNGEON_LOAD = 0x06
MODE_DUNGEON = 0x07  # every indoor area, including Link's house
MODE_OVERWORLD_LOAD = 0x08
MODE_OVERWORLD = 0x09
MODE_SPECIAL_LOAD = 0x0A
MODE_SPECIAL = 0x0B  # the few overworld areas off the main map
MODE_TEXT = 0x0E  # text boxes and menus over the game
MODE_TRANSITION = 0x0F  # the closing circle when going through a door
MODE_TRANSITION_OPEN = 0x10  # the opening circle on the other side
MODE_FALL_IN = 0x11  # falling into a room from a hole outside
MODE_GAME_OVER = 0x12
MODE_PENDANT_WON = 0x13
MODE_ATTRACT = 0x14  # the story shown when the title screen is left alone
MODE_MIRROR_FROM_TOWER = 0x15
MODE_CRYSTAL_WON = 0x16
MODE_SAVE_AND_QUIT = 0x17
MODE_GANON_EMERGES = 0x18
MODE_TRIFORCE_ROOM = 0x19
MODE_CREDITS = 0x1A
MODE_SPAWN_SELECT = 0x1B  # choosing where to start after loading a file

FILE_SELECT_CHOOSING = 0x04  # submode of MODE_FILE_SELECT: the cursor can be moved
NAME_ENTRY_TYPING = 0x02  # submode of MODE_NAME_ENTRY: letters can be entered

# Submodes of MODE_TEXT: what is drawn over the game.
TEXT_ITEM_MENU = 0x01
TEXT_DIALOG = 0x02
TEXT_DUNGEON_MAP = 0x03
TEXT_RED_POTION = 0x04
TEXT_DESERT_PRAYER = 0x05
TEXT_OVERWORLD_MAP = 0x07
TEXT_GREEN_POTION = 0x08
TEXT_BLUE_POTION = 0x09
TEXT_FLUTE_MAP = 0x0A
TEXT_SAVE_MENU = 0x0B

# Submodes of MODE_DUNGEON and MODE_GAME_OVER that matter on their own.
DUNGEON_FALLING = 0x07  # falling through a pit into the room below
DUNGEON_FALL_RECOVER = 0x14  # put back at the door after falling where there is no room below
GAME_OVER_MENU = 0x09  # the menu asking whether to save and continue; before it Link is dying

# --- Link ---

LINK_Y = _add("link_y", 0x7E0020, 2, "POSY", "Link's Y in the world, in pixels", verified=True)
LINK_X = _add("link_x", 0x7E0022, 2, "POSX", "Link's X in the world, in pixels", verified=True)
LINK_Z = _add(
    "link_z", 0x7E0024, 2, "POSZ", "Link's height off the ground; FFFF when on it", verified=True
)
FACING = _add(
    "facing", 0x7E002F, 1, "LDIR", "The way Link faces. See the FACING_ values", verified=True
)
LINK_STATE = _add(
    "link_state",
    0x7E005D,
    1,
    "LINKDO",
    "Which of Link's state handlers is running; 0 is standing or walking. See LINK_ values",
    verified=True,
)
LINK_LAYER = _add(
    "link_layer",
    0x7E00EE,
    1,
    "LAYER",
    "The layer Link is on: 0 upper, 1 lower, 2 jumping, 3 lower spiral stairs",
)
RECOIL = _add(
    "recoil",
    0x7E004D,
    1,
    "JUMPING",
    "0 none; 1 knocked back, hurt, or entering or leaving water; 2 hopping a ledge",
    verified=True,
)
PIT_FALL = _add(
    "pit_fall", 0x7E005B, 1, "SLIP", "0 none; 1 at the edge of a pit; 2 or 3 falling into it"
)
DAMAGE_QUEUED = _add(
    "damage_queued", 0x7E0373, 1, "HURTME", "Damage the game will take from Link on its next frame"
)
HURT_TIMER = _add("hurt_timer", 0x7E0046, 1, "INPAIN", "Counts down while Link reels from damage")
INVINCIBLE_TIMER = _add(
    "invincible_timer", 0x7E031F, 1, "IFRAMES", "Counts down while Link blinks and cannot be hurt"
)
SWORD_STEP = _add(
    "sword_step",
    0x7E003C,
    1,
    "BFLAG",
    "0 no swing; 1 to 8 the steps of a swing; 9 sword held out; 90 during a spin attack",
    verified=True,
)
SWORD_OFFSET_Y = _add(
    "sword_offset_y",
    0x7E0044,
    1,
    "OAMOFFAY",
    "Where the sword is, down from Link; 80 for none",
    verified=True,
)
SWORD_OFFSET_X = _add(
    "sword_offset_x",
    0x7E0045,
    1,
    "OAMOFFAX",
    "Where the sword is, right of Link; 80 for none",
    verified=True,
)
SPIN_CHARGE = _add(
    "spin_charge",
    0x7E0079,
    1,
    "SPINTIME",
    "Counts up while the sword is held out; a spin attack is ready at 30 hex",
    verified=True,
)
BUNNY = _add("bunny", 0x7E02E0, 1, "BUNNY", "1 while Link is a bunny")
DASHING = _add("dashing", 0x7E0372, 1, "DASHING", "Not 0 while Link is dashing")
LINK_SPEED = _add(
    "link_speed",
    0x7E005E,
    1,
    "SPEED",
    "Which of the game's walking speeds Link has. See the SPEED_ values",
)
STAIR_DRAG = _add(
    "stair_drag", 0x7E0057, 1, "STAIRDRAG", "Not 0 while stairs inside a room slow Link down"
)
WADING = _add("wading", 0x7E0351, 1, "FEETS", "Not 0 while Link's feet are in water or grass")

# Values of LINK_SPEED.
SPEED_WALK = 0x00
SPEED_STAIRS = 0x02
SPEED_CARRYING = 0x0C  # carrying something, or holding the sword out
SPEED_DASH = 0x10

# Values of LINK_STATE.
LINK_GROUND = 0x00  # standing or walking
LINK_PIT = 0x01  # at the edge of a pit, or falling into it
LINK_RECOIL = 0x02  # thrown back
LINK_SPIN_ATTACK = 0x03
LINK_SWIMMING = 0x04
LINK_ON_ICE = 0x05
LINK_RECOIL_2 = 0x06
LINK_ZAPPED = 0x07
LINK_ETHER = 0x08
LINK_BOMBOS = 0x09
LINK_QUAKE = 0x0A
LINK_HOP_SOUTH = 0x0B  # hopping off a ledge; 0C to 10 are the other directions
LINK_DASHING = 0x11
LINK_DASH_END = 0x12
LINK_HOOKSHOT = 0x13
LINK_MIRROR = 0x14  # crossing between the worlds
LINK_ITEM_HELD_UP = 0x15
LINK_ASLEEP = 0x16
LINK_BUNNY = 0x17
LINK_BIG_ROCK = 0x18  # held still by a big rock over his head, until he throws it
LINK_GETTING_ETHER = 0x19
LINK_GETTING_BOMBOS = 0x1A
LINK_READING_TABLET = 0x1B
LINK_BRIEFLY_BUNNY = 0x1C
LINK_TREE_PULL = 0x1D
LINK_SPIN_ATTACK_2 = 0x1E

SPIN_READY = 0x30  # SPIN_CHARGE at which letting go of B spins
SWORD_HELD_OUT = 0x09  # SWORD_STEP while B is held after a swing

FACING_UP = 0x00
FACING_DOWN = 0x02
FACING_LEFT = 0x04
FACING_RIGHT = 0x06

# --- Where Link is ---

OVERWORLD_SCREEN = _add(
    "overworld_screen",
    0x7E008A,
    2,
    "OWSCR",
    "Overworld screen number. Bit 6 means Dark World. Only current while outdoors",
    verified=True,
)
ROOM = _add(
    "room", 0x7E00A0, 2, "ROOM", "Indoor room number. Only current while indoors", verified=True
)
PREVIOUS_ROOM = _add("previous_room", 0x7E00A2, 2, "PREVROOM", "The room Link was in before")
FLOOR = _add(
    "floor",
    0x7E00A4,
    1,
    "FLOOR",
    "Dungeon floor: 0 is the first floor, negative is a basement",
    verified=True,
)
DUNGEON = _add(
    "dungeon",
    0x7E040C,
    1,
    "DUNGEON",
    "Dungeon number, always even, or FF when not in a dungeon. See the DUNGEON_ values",
    verified=True,
)
WORLD = _add("world", 0x7E0FFF, 1, "WORLDFLAG", "0 in the Light World, 1 in the Dark World")
CAMERA_X = _add(
    "camera_x", 0x7E00E2, 2, "BG2H", "World X of the left edge of the picture", verified=True
)
CAMERA_Y = _add(
    "camera_y", 0x7E00E8, 2, "BG2V", "World Y of the top edge of the picture", verified=True
)
AREA_TOP = _add(
    "area_top",
    0x7E0708,
    2,
    "OWBGSY",
    "World Y of the top of the overworld area Link is in",
    verified=True,
)
AREA_Y_MASK = _add(
    "area_y_mask",
    0x7E070A,
    2,
    "OWBGSYO",
    "Mask for a Y within the area: 1F0 for a 512-pixel area, 3F0 for a 1024-pixel one",
    verified=True,
)
AREA_LEFT = _add(
    "area_left",
    0x7E070C,
    2,
    "OWBGSX",
    "World X of the left of the area, in 8-pixel tiles",
    verified=True,
)
AREA_X_MASK = _add(
    "area_x_mask",
    0x7E070E,
    2,
    "OWBGSXO",
    "Mask for an X within the area, in tiles: 3E for a 512-pixel area, 7E for a 1024-pixel one",
    verified=True,
)

VIEW_LIMITS: MemoryRange = (0x7E0600, 8)
"""How far the picture scrolls in the overworld area: its top edge at the least and
at the most, then its left edge, two bytes each. In the special areas that share
one map, as the hobo's camp and the Master Sword's grove do (screen 80), they
say which part of it Link is in."""
SHARED_SCREEN = 0x80

NO_DUNGEON = 0xFF
DUNGEON_SEWERS = 0x00
DUNGEON_HYRULE_CASTLE = 0x02
DUNGEON_EASTERN_PALACE = 0x04

# Rooms sit on a 16-wide grid of 512-pixel squares; so do overworld screens, 8 wide.
ROOM_SIZE = 512
ROOMS_PER_ROW = 16
SCREENS_PER_ROW = 8

# --- Sprites and ancillae ---
# The game has 16 sprite slots. Each table below holds one value per slot.

SPRITE_SLOTS = 16
ANCILLA_SLOTS = 10


# The angles are a fire bar's, and no savestate has one. The layer and the height have only
# ever been seen holding 0; no savestate reaches a guarded sprite.
_UNVERIFIED_TABLES = {
    "sprite_angle_low",
    "sprite_angle_high",
    "sprite_layer",
    "sprite_z",
    "sprite_guard",
    "sprite_harmless",
}


def _sprite(name: str, address: int, symbol: str, meaning: str) -> Entry:
    verified = name not in _UNVERIFIED_TABLES
    return _add(name, address, 1, symbol, meaning, count=SPRITE_SLOTS, verified=verified)


def _ancilla(name: str, address: int, symbol: str, meaning: str) -> Entry:
    return _add(name, address, 1, symbol, meaning, count=ANCILLA_SLOTS, verified=True)


ANCILLA_Y_LOW = _ancilla("ancilla_y_low", 0x7E0BFA, "ANC0YL", "Low byte of each ancilla's Y")
ANCILLA_X_LOW = _ancilla("ancilla_x_low", 0x7E0C04, "ANC0XL", "Low byte of each ancilla's X")
ANCILLA_Y_HIGH = _ancilla("ancilla_y_high", 0x7E0C0E, "ANC0YH", "High byte of each ancilla's Y")
ANCILLA_X_HIGH = _ancilla("ancilla_x_high", 0x7E0C18, "ANC0XH", "High byte of each ancilla's X")
ANCILLA_KIND = _ancilla(
    "ancilla_kind", 0x7E0C4A, "ANC0ID", "What each ancilla is; 0 for an empty slot"
)
SPRITE_Y_LOW = _sprite("sprite_y_low", 0x7E0D00, "SPR0YL", "Low byte of each sprite's Y")
SPRITE_X_LOW = _sprite("sprite_x_low", 0x7E0D10, "SPR0XL", "Low byte of each sprite's X")
SPRITE_Y_HIGH = _sprite("sprite_y_high", 0x7E0D20, "SPR0YH", "High byte of each sprite's Y")
SPRITE_X_HIGH = _sprite("sprite_x_high", 0x7E0D30, "SPR0XH", "High byte of each sprite's X")
SPRITE_SPEED_Y = _sprite(
    "sprite_speed_y", 0x7E0D40, "SPR0VY", "Each sprite's speed down, signed, in 16ths of a pixel"
)
SPRITE_SPEED_X = _sprite(
    "sprite_speed_x", 0x7E0D50, "SPR0VX", "Each sprite's speed right, signed, in 16ths of a pixel"
)
SPRITE_STEP = _sprite(
    "sprite_step",
    0x7E0D80,
    "SPR0AI",
    "Which step of its own routine each sprite is on; what a number means differs by kind",
)
SPRITE_PROBE = _sprite(
    "sprite_probe",
    0x7E0DB0,
    "SPR0MISCC",
    "For a guard's sprite, not 0 if it is a probe the guard sent out to look for Link",
)
SPRITE_POSE = _sprite(
    "sprite_pose",
    0x7E0DC0,
    "SPR0ANIM",
    "Which of its drawings each sprite shows; for a guard, 0 to 3 face down, 4 to 6 left, "
    "7 to 10 up and 11 to 13 right",
)
SPRITE_FACING = _sprite(
    "sprite_facing",
    0x7E0DE0,
    "SPR0MISCD",
    "For a guard, an archer or a trooper, the way it faces: 0 right, 1 left, 2 down, 3 up",
)
SPRITE_ANGLE_LOW = _sprite(
    "sprite_angle_low", 0x7E0D90, "SPR0MISCA", "For a fire bar, the low byte of how far round it is"
)
SPRITE_ANGLE_HIGH = _sprite(
    "sprite_angle_high",
    0x7E0DA0,
    "SPR0MISCB",
    "For a fire bar, the high bit of how far round it is: 512 to a turn, 256 straight up",
)
SPRITE_STATE = _sprite(
    "sprite_state", 0x7E0DD0, "SPR0STATE", "What each slot is doing. See the SPRITE_ values"
)
SPRITE_TIMER = _sprite(
    "sprite_timer", 0x7E0DF0, "SPR0TIMERA", "Counts down to the end of the step each sprite is on"
)
SPRITE_KIND = _sprite("sprite_kind", 0x7E0E20, "SPR0ID", "What each sprite is")
SPRITE_HEALTH = _sprite("sprite_health", 0x7E0E50, "SPR0HP", "Each sprite's health")
SPRITE_RECOIL = _sprite(
    "sprite_recoil", 0x7E0EA0, "SPR0KNBTM", "Counts down while each sprite is knocked back"
)
SPRITE_DAMAGE_TIMER = _sprite(
    "sprite_damage_timer", 0x7E0EF0, "SPR0DMGTM", "Counts down after each sprite is hit"
)
SPRITE_GUARD = _sprite(
    "sprite_guard",
    0x7E0E60,
    "SPR0PROPA",
    "Properties of each sprite; while the 0x40 bit is set nothing hurts it, as a shut-eyed eyegore",
)
SPRITE_HARMLESS = _sprite(
    "sprite_harmless",
    0x7E0E40,
    "-",
    "Properties of each sprite; while the 0x80 bit is set its touch does no harm, as a "
    "deadrock's that a hit has turned to stone",
)
SPRITE_IS_HARMLESS = 0x80
"""The bit of `SPRITE_HARMLESS` set while a sprite's touch does no harm."""
SPRITE_GUARDED = 0x40
"""The bit of `SPRITE_GUARD` set while a sprite cannot be hurt."""
SPRITE_LAYER = _sprite("sprite_layer", 0x7E0F20, "SPR0LAYER", "The layer each sprite is on")
SPRITE_COLLISION = _sprite(
    "sprite_collision",
    0x7E0F60,
    "SPR0COLPROP",
    "Collision settings; the low five bits pick the sprite's hitbox shape",
)
SPRITE_Z = _sprite(
    "sprite_z", 0x7E0F70, "SPR0Z", "Each sprite's height off the ground; 80 or more is out of reach"
)

# Values of SPRITE_STATE.
SPRITE_EMPTY = 0x00
SPRITE_FALLING = 0x01  # into a pit
SPRITE_POOF = 0x02  # vanishing in a puff, as a broken pot does
SPRITE_DROWNING = 0x03
SPRITE_EXPLODING = 0x04
SPRITE_FALLING_2 = 0x05
SPRITE_DYING = 0x06
SPRITE_BURNING = 0x07
SPRITE_SPAWNING = 0x08
FACING_KINDS = frozenset(range(0x41, 0x4C)) | {0x6A}
"""The guards, archers and troopers, whose SPRITE_FACING is the way they face."""
SPRITE_FACES = (FACING_RIGHT, FACING_LEFT, FACING_DOWN, FACING_UP)
"""Link's facing value for each value of SPRITE_FACING."""
ARCHER_AIMING = 4
"""SPRITE_STEP of an archer standing to aim, for 60 frames."""
ARCHER_DRAWING = 5
"""SPRITE_STEP of an archer drawing its bow, for 24 frames. The arrow leaves half way."""
TROOPER_SPINNING = 2
"""SPRITE_STEP of a ball-and-chain trooper spinning its ball, for 48 frames or more."""
TROOPER_THROWING = 3
"""SPRITE_STEP of a ball-and-chain trooper throwing its ball at Link, for 31 frames."""
GUARDS_WITH_PROBES = frozenset({0x41, 0x42, 0x43})  # blue, green and red guards
DEADROCK = 0x27  # roams Death Mountain
SPRITE_ACTIVE = 0x09
SPRITE_CARRIED = 0x0A  # held over Link's head
SPRITE_STUNNED = 0x0B

# --- The controller, as the game read it ---

JOYPAD_HELD = _add(
    "joypad_held",
    0x7E00F0,
    1,
    "JOY1AALL",
    "Buttons held: B 80, Y 40, Select 20, Start 10, Up 08, Down 04, Left 02, Right 01",
    verified=True,
)
JOYPAD_HELD_2 = _add(
    "joypad_held_2", 0x7E00F2, 1, "JOY1BALL", "Buttons held: A 80, X 40, L 20, R 10", verified=True
)

# --- The room Link is in ---

ROOM_DOORS_OPENED = _add(
    "room_doors_opened", 0x7E0401, 1, "UNLOCKED", "Doors opened in this room, door 0 in bit 7"
)
ROOM_ITEMS_TAKEN = _add(
    "room_items_taken",
    0x7E0403,
    1,
    "TAKEN",
    "Things taken in this room: chests 0 to 4 in bits 0 to 4, keys and boss in bits 5 to 7",
    verified=True,
)

# --- Save data: what Link owns ---

INVENTORY = _add(
    "inventory",
    0x7EF340,
    1,
    "BOW to ARMOR",
    "Every inventory slot in memory order. See ITEMS for each one",
    verified=True,
    count=0x1C,
)

_NO = "0 for none, "
_SLOTS = (
    ("bow", "BOW", _NO + "1 bow, 2 with arrows, 3 silver, 4 silver with arrows"),
    ("boomerang", "BOOMER", _NO + "1 blue, 2 red"),
    ("hookshot", "HOOKSHOT", _NO + "1 owned"),
    ("bombs", "BOMBS", "Number of bombs"),
    ("powder", "SHROOM", _NO + "1 mushroom, 2 magic powder"),
    ("fire_rod", "FIREROD", _NO + "1 owned"),
    ("ice_rod", "ICEROD", _NO + "1 owned"),
    ("bombos", "BOMBOS", _NO + "1 owned"),
    ("ether", "ETHER", _NO + "1 owned"),
    ("quake", "QUAKE", _NO + "1 owned"),
    ("lamp", "LAMP", _NO + "1 owned"),
    ("hammer", "HAMMER", _NO + "1 owned"),
    ("flute", "FLUTE", _NO + "1 shovel, 2 flute, 3 flute with the bird freed"),
    ("net", "BUGNET", _NO + "1 owned"),
    ("book", "BOOK", _NO + "1 owned"),
    ("bottles", "BOTSEL", _NO + "otherwise which bottle is selected"),
    ("somaria", "SOMARIA", _NO + "1 owned"),
    ("byrna", "BYRNA", _NO + "1 owned"),
    ("cape", "CAPE", _NO + "1 owned"),
    ("mirror", "MIRROR", _NO + "1 letter, 2 mirror"),
    ("gloves", "GLOVES", _NO + "1 power glove, 2 titan's mitt"),
    ("boots", "BOOTS", _NO + "1 owned; dashing also needs bit 2 of abilities"),
    ("flippers", "FLIPPERS", _NO + "1 owned"),
    ("moon_pearl", "PEARL", _NO + "1 owned"),
    ("unused", "UNUSED_7EF358", "Not used by the game"),
    ("sword", "SWORD", _NO + "1 fighter, 2 master, 3 tempered, 4 golden; FF while at the smithy"),
    ("shield", "SHIELD", _NO + "1 fighter, 2 fire, 3 mirror"),
    ("armor", "ARMOR", "0 green, 1 blue, 2 red"),
)
_VERIFIED_SLOTS = {"lamp"}

# One entry per inventory slot, in memory order.
ITEMS: tuple[Entry, ...] = tuple(
    _add(name, INVENTORY.address + slot, 1, symbol, meaning, verified=name in _VERIFIED_SLOTS)
    for slot, (name, symbol, meaning) in enumerate(_SLOTS)
)
ITEM_NAMES: tuple[str, ...] = tuple(entry.name for entry in ITEMS)
LAMP = ENTRIES["lamp"]
# The items the menu holds are the first 20 slots, and its cursor counts them from 1.
MENU_ITEMS: tuple[str, ...] = ITEM_NAMES[:20]
# The number `EQUIPPED` holds for each of them (MenuToEquipID in the ROM).
EQUIP_NUMBERS: dict[str, int] = dict(
    zip(
        MENU_ITEMS,
        (3, 2, 14, 1, 10, 5, 6, 15, 16, 17, 9, 4, 8, 7, 12, 11, 18, 13, 19, 20),
        strict=True,
    )
)
SWORD = ENTRIES["sword"]
SHIELD = ENTRIES["shield"]

BOTTLE_CONTENTS = _add(
    "bottle_contents",
    0x7EF35C,
    1,
    "BOTTLE1 to BOTTLE4",
    "Each bottle: 0 none, 2 empty, 3 red potion, 4 green, 5 blue, 6 fairy, 7 bee, 8 good bee",
    count=4,
)
RUPEES = _add("rupees", 0x7EF360, 2, "RUPEES", "Rupees owned")
RUPEES_SHOWN = _add(
    "rupees_shown", 0x7EF362, 2, "RUPEEDISP", "Rupees on screen, counting toward the real number"
)
HEART_PIECES = _add("heart_pieces", 0x7EF36B, 1, "HEARTPC", "Heart pieces toward the next heart")
MAX_HEALTH = _add(
    "max_health", 0x7EF36C, 1, "MAXHP", "Health capacity; one heart is 8", verified=True
)
HEALTH = _add("health", 0x7EF36D, 1, "CURHP", "Health now; one heart is 8", verified=True)
MAGIC = _add("magic", 0x7EF36E, 1, "MAGPOW", "Magic power, up to 128")
KEYS = _add(
    "keys",
    0x7EF36F,
    1,
    "KEYS",
    "Small keys for the dungeon Link is in; FF when not in one",
    verified=True,
)
BOMB_UPGRADES = _add("bomb_upgrades", 0x7EF370, 1, "BOMBUP", "Bombs Link can carry beyond 10")
ARROW_UPGRADES = _add("arrow_upgrades", 0x7EF371, 1, "ARROWUP", "Arrows Link can carry beyond 30")
HEALTH_REFILL = _add("health_refill", 0x7EF372, 1, "HEALME", "Health still being added")
MAGIC_REFILL = _add("magic_refill", 0x7EF373, 1, "ZAPME", "Magic still being added")
ARROWS = _add("arrows", 0x7EF377, 1, "ARROWS", "Number of arrows")
ABILITIES = _add(
    "abilities",
    0x7EF379,
    1,
    "ABILITY",
    "Bits: lift 80, read 40, talk 20, pull 08, run 04, swim 02",
)
MAGIC_COST = _add("magic_cost", 0x7EF37B, 1, "MAGCON", "0 normal, 1 half magic, 2 quarter magic")

# --- Save data: dungeons ---

COMPASSES = _add(
    "compasses", 0x7EF364, 2, "COMPASS1", "Compass owned, one bit per dungeon. See dungeon_bit"
)
BIG_KEYS = _add(
    "big_keys", 0x7EF366, 2, "BIGKEY1", "Big key owned, one bit per dungeon. See dungeon_bit"
)
DUNGEON_MAPS = _add(
    "dungeon_maps", 0x7EF368, 2, "DNGMAP1", "Map owned, one bit per dungeon. See dungeon_bit"
)
DUNGEON_KEYS = _add(
    "dungeon_keys",
    0x7EF37C,
    1,
    "KEYSSEWER to KEYSGANON",
    "Small keys held per dungeon, indexed by half the dungeon number",
    count=14,
)
PENDANTS = _add("pendants", 0x7EF374, 1, "PENDANTS", "Bits: green 04, blue 02, red 01")
CRYSTALS = _add("crystals", 0x7EF37A, 1, "CRYSTALS", "One bit per crystal owned")

PENDANT_GREEN = 0x04  # Eastern Palace
PENDANT_BLUE = 0x02
PENDANT_RED = 0x01


def dungeon_bit(dungeon: int) -> int:
    """The bit for a dungeon number in `COMPASSES`, `BIG_KEYS` and `DUNGEON_MAPS`."""
    return 0x8000 >> (dungeon // 2)


# --- Save data: story ---

PROGRESS = _add(
    "progress",
    0x7EF3C5,
    1,
    "GAMESTATE",
    "0 at the very start, 1 uncle reached, 2 Zelda rescued, 3 Agahnim defeated",
)
PROGRESS_FLAGS = _add(
    "progress_flags",
    0x7EF3C6,
    1,
    "PROGLITE",
    "Bits: uncle met in the passage 01, Zelda in the sanctuary 04, uncle left the house 10",
    verified=True,
)
SPAWN_POINT = _add(
    "spawn_point", 0x7EF3C8, 1, "SPAWNPT", "Where a loaded game starts: 0 house, 1 sanctuary"
)
FLUTE_STOP = _add(
    "flute_stop",
    0x7E1AF0,
    1,
    "-",
    "The stop the flute's map has picked, 0 to 7, in the order of their numbers there",
)
MIRROR_PORTAL_X_LOW = _add(
    "mirror_portal_x_low", 0x7E1ABF, 1, "-", "Where Link last used the mirror in the Dark World"
)
MIRROR_PORTAL_X_HIGH = _add("mirror_portal_x_high", 0x7E1ACF, 1, "-", "High byte of the above")
MIRROR_PORTAL_Y_LOW = _add(
    "mirror_portal_y_low", 0x7E1ADF, 1, "-", "And its Y. The portal back is there till he quits"
)
MIRROR_PORTAL_Y_HIGH = _add("mirror_portal_y_high", 0x7E1AEF, 1, "-", "High byte of the above")
SWAPS = _add(
    "swaps",
    0x7EF38C,
    1,
    "-",
    "On a randomizer seed, which of two items that share a place in the menu Link has: "
    "4 the shovel, 2 the flute, 1 the flute with the bird freed",
)
SHOVEL, FLUTE, FLUTE_BIRD = 1, 2, 3  # what the menu's one place for them holds
SWAP_SHOVEL, SWAP_FLUTE, SWAP_BIRD = 0x04, 0x02, 0x01
SAVED_WORLD = _add("saved_world", 0x7EF3CA, 1, "SAVEWORLD", "40 in the Dark World, else 0")
DOOR_COUNT = _add(
    "door_count",
    0x7E0460,
    2,
    "DOORX",
    "Twice the number of doors in this room, as the room is loaded. Used for other things after",
    verified=True,
)
DOOR_TYPES = _add(
    "door_types",
    0x7E1980,
    2,
    "DOOR0ATYPE",
    "Each door's type in the low byte. See DOORTYPE in the disassembly's values.asm",
    verified=True,
    count=16,
)
DOOR_TILEMAPS = _add(
    "door_tilemaps",
    0x7E19A0,
    2,
    "DOOR0ATMAPL",
    "Where each door is: twice its tile number in the room, plus 2000 on the lower layer",
    verified=True,
    count=16,
)
DOOR_SIDES = _add(
    "door_sides",
    0x7E19C0,
    2,
    "DOOR0ADIR",
    "The wall each door is in: north 0, south 1, west 2, east 3",
    verified=True,
    count=16,
)
DOORS_OPEN = _add(
    "doors_open",
    0x7E068C,
    2,
    "OPENED",
    "Doors that are open now, door 0 in the top bit. Plain doorways need no bit here",
)
CHEST_COUNT = _add(
    "chest_count", 0x7E0496, 2, "CHESTX", "Twice the number of chests in this room", verified=True
)
CHEST_TILEMAPS = _add(
    "chest_tilemaps",
    0x7E06E0,
    2,
    "CHAT0",
    "Where each chest is, as for doors; the top bit marks a big chest",
    verified=True,
    count=6,
)
OBJECT_COUNT = _add(
    "object_count",
    0x7E042C,
    2,
    "MANIPINDEX",
    "Twice the number of pots, blocks and torches in this room",
    verified=True,
)
OBJECT_VALUES = _add(
    "object_values",
    0x7E0500,
    2,
    "MANIPTYPE",
    "What each pot or block is: 1111 a pot, 0 to 5 a push block and what it is doing",
    verified=True,
    count=16,
)
OBJECT_TILEMAPS = _add(
    "object_tilemaps",
    0x7E0540,
    2,
    "MANIPTMAPX",
    "Where each pot, block or torch is, as for doors",
    verified=True,
    count=16,
)
TORCH_TIMERS = _add(
    "torch_timers", 0x7E04F0, 1, "TORCHTM0", "Not 0 while a torch Link lit is burning", count=16
)
PEGS = _add(
    "pegs",
    0x7EC172,
    1,
    "-",
    "Which crystal pegs are up, in every room: 0 the blue, 1 the orange",
)
TORCHES_LIT = _add("torches_lit", 0x7E045A, 1, "LIGHT", "How many torches are lit in the room")
FOLLOWER = _add("follower", 0x7EF3CC, 1, "FOLLOWER", "Who follows Link; 0 for nobody")
RECEIVED_ITEM = _add(
    "received_item",
    0x7E02D8,
    1,
    "-",
    "The item Link was last handed, from a chest, a person or the ground, by its item id "
    "(itemids.py). Set as it is handed over and left there after",
)
SPRITE_SHOWS = _add(
    "sprite_shows",
    0x7E0230,
    1,
    "-",
    "On a randomizer seed only: the item each sprite that stands for one (a heart piece's, "
    "mostly) is drawn as, by its item id (itemids.py). The randomizer's own SpriteID table, "
    "set the first time the sprite is on screen. Seen on the real game to hold what the "
    "seed placed there",
    count=SPRITE_SLOTS,
)
STANDING_ITEMS = frozenset({0xEA, 0xEB})  # the heart container and heart piece sprites
DASH_ITEM = 0x3B  # the sprite a run knocks down: the library's book, the lumberjacks' treetop
ITEMS_IN_SIGHT = STANDING_ITEMS | {DASH_ITEM}
"""Sprites that stand for an item Link can see before he has it. The randomizer
keeps the item beside each (`SPRITE_SHOWS`); seen on the real game for the heart
piece at the race game's finish and the item on the library's shelf."""
ITEM_RECEIPT = 0x22  # the ancilla that holds an item up over Link as he is handed it
FOLLOWER_ZELDA = 0x01  # seen on the real game once she was spoken to in her cell
FOLLOWER_OLD_MAN = 0x04  # seen on the real game once he was met in the cave below his home
FOLLOWS_AS = {0xAD: FOLLOWER_OLD_MAN}
"""For the sprite kind of someone Link sees home, their number in `FOLLOWER`."""
PROGRESS_ZELDA_RESCUED = 2  # seen on the real game once the priest had spoken in the sanctuary
PROGRESS_AGAHNIM_DEFEATED = 3  # what the game sets as Link leaves Agahnim's tower

# --- Save data: what has been done where ---

ROOM_FLAGS = _add(
    "room_flags",
    0x7EF000,
    2,
    "RMFLG000 to RMFLG127",
    "One word per room, indexed by room number. See the ROOM_FLAG_ values",
    verified=True,
    count=0x128,
)
OVERWORLD_FLAGS = _add(
    "overworld_flags",
    0x7EF280,
    1,
    "OWFLG00 to OWFLG7F",
    "One byte per overworld screen. Bits: item taken 40, overlay 20, bomb wall 02",
    count=0x80,
)
NPC_FLAGS = _add(
    "npc_flags",
    0x7EF410,
    2,
    "-",
    "The people and places that have handed their item over, a bit each. See locations.toml",
)
NPC_OLD_MAN = 0x01
"""The bit of `NPC_FLAGS` set once the old man of Death Mountain has been brought home."""
ROOM_TAKEN_SHIFT = 4  # ROOM_ITEMS_TAKEN, so shifted, is those bits of the room's word
OVERWORLD_ITEM_TAKEN = 0x40  # the bit of a screen's OVERWORLD_FLAGS for its item
OVERWORLD_OVERLAY = (
    0x20  # the bit of a screen's OVERWORLD_FLAGS for its change: the dam's drained water
)
OVERWORLD_BOMB_WALL = 0x02  # the bit of a screen's OVERWORLD_FLAGS for its wall a bomb has opened

ROOM_FLAG_QUADRANTS = 0x000F  # quadrants visited: north-west 8, north-east 4, south-west 2
ROOM_FLAG_CHEST_0 = 0x0010  # chests 0 to 5 are bits 4 to 9
ROOM_FLAG_KEY = 0x0400  # a key or heart piece was taken
ROOM_FLAG_BOSS = 0x0800  # the boss is dead or the heart container was taken
ROOM_FLAG_DOORS = 0xF000  # doors opened, door 0 in the top bit


def chest_bit(chest: int) -> int:
    """The bit for a chest (0 to 5) in a room's word of `ROOM_FLAGS`."""
    if not 0 <= chest <= 5:
        raise ValueError(f"a room has chests 0 to 5, not {chest}")
    return ROOM_FLAG_CHEST_0 << chest


def markdown_table() -> str:
    """Every entry as a markdown table, for the documentation."""
    rows = [
        "| Name | Address | Bytes | Meaning | Disassembly name | Verified |",
        "|---|---|---|---|---|---|",
    ]
    for entry in sorted(ENTRIES.values(), key=lambda e: (e.address, -e.count)):
        size = str(entry.size) if entry.count == 1 else f"{entry.count} x {entry.size}"
        rows.append(
            f"| `{entry.name}` | `${entry.address:06X}` | {size} | {entry.meaning} "
            f"| `{entry.symbol}` | {'yes' if entry.verified else 'no'} |"
        )
    return "\n".join(rows)


def plan_ranges(entries: Iterable[Entry], gap: int = 32) -> list[MemoryRange]:
    """The fewest ranges that cover `entries`, joining ones within `gap` bytes of each other.

    Reading a few slightly larger blocks is cheaper than many tiny ones.
    """
    merged: list[list[int]] = []
    for start, length in sorted(entry.range for entry in entries):
        if merged and start - merged[-1][1] <= gap:
            merged[-1][1] = max(merged[-1][1], start + length)
        else:
            merged.append([start, start + length])
    return [(start, end - start) for start, end in merged]


class MemoryView:
    """Bytes read from the game in one go, looked up by map entry."""

    def __init__(self, ranges: Sequence[MemoryRange], blocks: Sequence[bytes]) -> None:
        if len(ranges) != len(blocks) or any(
            length != len(block) for (_, length), block in zip(ranges, blocks, strict=False)
        ):
            raise ValueError("the blocks do not match the ranges they were read from")
        self.ranges = tuple(ranges)
        self.blocks = tuple(bytes(block) for block in blocks)

    @classmethod
    def read(cls, emulator: Emulator, ranges: Sequence[MemoryRange]) -> Self:
        return cls(ranges, emulator.read_many(ranges))

    @classmethod
    def blank(cls, ranges: Sequence[MemoryRange]) -> Self:
        """All zeroes. A starting point for building memory by hand in tests."""
        return cls(ranges, [bytes(length) for _, length in ranges])

    def _find(self, entry: Entry) -> tuple[int, int]:
        address, length = entry.range
        for index, (start, size) in enumerate(self.ranges):
            if start <= address and address + length <= start + size:
                return index, address - start
        raise KeyError(f"{entry.name} is not in the memory that was read")

    def raw(self, entry: Entry) -> bytes:
        index, offset = self._find(entry)
        return self.blocks[index][offset : offset + entry.size * entry.count]

    def value(self, entry: Entry) -> int:
        return entry.decode(self.raw(entry))

    def values(self, entry: Entry) -> tuple[int, ...]:
        return entry.decode_all(self.raw(entry))

    def with_values(self, values: Mapping[Entry, int]) -> Self:
        """A copy with some single values changed."""
        blocks = [bytearray(block) for block in self.blocks]
        for entry, value in values.items():
            index, offset = self._find(entry)
            if entry.count != 1:
                raise ValueError(f"{entry.name} is a table; set one of its values with at()")
            blocks[index][offset : offset + entry.size] = value.to_bytes(entry.size, "little")
        return type(self)(self.ranges, [bytes(block) for block in blocks])

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, MemoryView):
            return NotImplemented
        return self.ranges == other.ranges and self.blocks == other.blocks

    def __hash__(self) -> int:
        return hash((self.ranges, self.blocks))
