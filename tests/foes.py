"""Test kits that put one enemy into an emptied room, for the tactics scenarios.

No savestate reaches an archer, the sewers or the Eastern Palace, so the
enemies that live there are made here. An enemy's number is written into an
empty sprite slot with the slot marked as appearing, and the game does the
rest itself: its own routine gives the enemy its health and its hitbox, and
from then on runs it as it would anywhere. Only the picture is wrong, because
the room has not loaded the enemy's drawings.

This writes to memory, which is for tests only. Nothing in the bot does it.
"""

from dataclasses import dataclass

from alttp_bot import memory_map as mm
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import GameState
from alttp_bot.movement import Outcome
from alttp_bot.pathfinding import Navigator
from alttp_bot.states import StateLibrary
from alttp_bot.tiles import OverworldTables, TileReader

type Point = tuple[int, int]

HALL, DOOR = "castle_hall", "castle_door"
"""The savestates the rooms are made from: the castle's hall, and the ground before its door."""
HALL_SPOT, DOOR_SPOT = (744, 3456), (2054, 1896)
"""Open floor near where Link starts in each, with room all round, to put an enemy on."""
LANE_START, LANE_END = (760, 3368), (600, 3360)
"""The two ends of the walk along the top of the hall, past whatever is put in the way."""
IN_LANE, LANE_MOUTH = (680, 3360), (592, 3368)
LANE_FAR = (904, 3368)
"""The east end of the same walk: far enough for a cannonball to be 20 runs' wait away."""
PLAZA_END, IN_PLAZA = (2006, 2024), (2038, 1928)
"""The far corner of the ground before the door, and a place between it and Link."""


@dataclass(frozen=True)
class Foe:
    """One kit: a room, the enemy to put in it, and what Link is given."""

    base: str
    kind: int
    at: Point
    bow: bool = False
    walk: Point | None = None
    """Where Link walks to before the enemy is made, if not where the savestate has him."""
    speed: tuple[int, int] | None = None
    """The speed to set it rolling at, in 16ths of a pixel, for a cannonball."""


FOES: dict[str, Foe] = {
    "foe_archer": Foe(HALL, 0x46, HALL_SPOT),
    "foe_trooper": Foe(HALL, 0x6A, HALL_SPOT),
    "foe_rat": Foe(HALL, 0x6D, HALL_SPOT),
    "foe_bat": Foe(HALL, 0x6F, HALL_SPOT),
    "foe_snake": Foe(HALL, 0x6E, HALL_SPOT),
    "foe_stalfos": Foe(HALL, 0xA7, HALL_SPOT),
    "foe_popo": Foe(HALL, 0x4E, HALL_SPOT),
    "foe_green_eyegore": Foe(HALL, 0x83, HALL_SPOT),
    "foe_green_eyegore_bow": Foe(HALL, 0x83, HALL_SPOT, bow=True),
    "foe_red_eyegore_bow": Foe(HALL, 0x84, HALL_SPOT, bow=True),
    "foe_octorok": Foe(DOOR, 0x08, DOOR_SPOT),
    "foe_buzzblob_bow": Foe(DOOR, 0x0D, DOOR_SPOT, bow=True),
    "past_antifairy": Foe(HALL, 0x15, IN_LANE, walk=LANE_START),
    "past_cannonball": Foe(HALL, 0x50, LANE_MOUTH, walk=LANE_FAR, speed=(0x18, 0)),
    "past_red_eyegore": Foe(HALL, 0x84, IN_LANE, walk=LANE_START),
    "past_buzzblob": Foe(DOOR, 0x0D, IN_PLAZA),
}


def spawn(emulator: BizHawkEmulator, kind: int, at: Point) -> int:
    """Put a sprite into the highest empty slot, for the game to set up. Gives the slot."""
    state = GameState.read(emulator)
    states = emulator.read(mm.SPRITE_STATE.address, mm.SPRITE_SLOTS)
    slot = max(slot for slot in range(mm.SPRITE_SLOTS) if states[slot] == mm.SPRITE_EMPTY)
    x, y = at
    values = (
        (mm.SPRITE_KIND, kind),
        (mm.SPRITE_X_LOW, x & 0xFF),
        (mm.SPRITE_X_HIGH, x >> 8),
        (mm.SPRITE_Y_LOW, y & 0xFF),
        (mm.SPRITE_Y_HIGH, y >> 8),
        (mm.SPRITE_LAYER, state.link.layer),
        (mm.SPRITE_STATE, mm.SPRITE_SPAWNING),
    )
    for entry, value in values:
        emulator.poke(entry.at(slot).address, bytes([value]))
    return slot


def empty_room(emulator: BizHawkEmulator) -> None:
    """Take every enemy out of the room and fill Link's hearts."""
    state = GameState.read(emulator)
    for sprite in state.sprites:
        if sprite.hostile or sprite.probe:
            emulator.poke(mm.SPRITE_STATE.at(sprite.slot).address, bytes([mm.SPRITE_EMPTY]))
    emulator.poke(mm.HEALTH.address, bytes([state.link.max_health]))


def build_foe(emulator: BizHawkEmulator, library: StateLibrary, name: str) -> None:
    foe = FOES[name]
    library.load(emulator, foe.base)
    emulator.step(Button.NONE, 2)
    empty_room(emulator)
    if foe.bow:
        emulator.poke(mm.ENTRIES["bow"].address, bytes([2]))
        emulator.poke(mm.ARROWS.address, bytes([10]))
    emulator.step(Button.NONE, 30)
    if foe.walk is not None:
        tiles = TileReader(OverworldTables.load(load_config().rom_path))
        walk = Navigator(foe.walk, 0, tolerance=2)
        state = GameState.read(emulator)
        while not walk.done:
            emulator.step(walk.update(state, tiles.update(emulator, state)))
            state = GameState.read(emulator)
        assert walk.outcome is Outcome.ARRIVED, walk.reason
    slot = spawn(emulator, foe.kind, foe.at)
    emulator.step(Button.NONE, 1)
    if foe.speed is not None:
        for entry, value in zip((mm.SPRITE_SPEED_X, mm.SPRITE_SPEED_Y), foe.speed, strict=True):
            emulator.poke(entry.at(slot).address, bytes([value & 0xFF]))
    emulator.step(Button.NONE, 2)
    made = GameState.read(emulator).sprite(slot)
    assert made is not None and made.kind == foe.kind and made.alive, (name, made)
    extra = ", the bow and 10 arrows" if foe.bow else ""
    library.save(
        emulator,
        name,
        f"A test kit: '{foe.base}' emptied, with a {made.name}{extra} written into memory",
    )


def build_foes(emulator: BizHawkEmulator, library: StateLibrary, force: bool = False) -> None:
    for name in FOES:
        if force or name not in library:
            build_foe(emulator, library, name)
