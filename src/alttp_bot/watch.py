"""A small per-frame summary of the game, and the events between two of them.

This is what the run log records. It reads only a few dozen bytes, so it is cheap
enough for every frame. The full memory map and game-state model come later and
will replace the address table here.
"""

from dataclasses import dataclass
from typing import Any, Self

from alttp_bot.emulator import Emulator, MemoryRange

_INVENTORY = 0x7EF340
_INVENTORY_LENGTH = 0x1C

SNAPSHOT_RANGES: list[MemoryRange] = [
    (0x7E0010, 2),  # main mode, submode
    (0x7E001B, 1),  # 1 when indoors
    (0x7E0020, 4),  # Link's Y, then X
    (0x7E008A, 2),  # overworld screen
    (0x7E00A0, 2),  # indoor room
    (0x7E00E2, 2),  # camera X
    (0x7E00E8, 2),  # camera Y
    (0x7EF36C, 2),  # health: capacity, then current, in eighths of a heart
    (_INVENTORY, _INVENTORY_LENGTH),
]

# Inventory slots, in memory order from $7EF340. A slot holds 0 for "none" and a
# higher number for the item or its upgrade level; for bombs it is a count.
ITEM_SLOTS = (
    "bow",
    "boomerang",
    "hookshot",
    "bombs",
    "powder",
    "fire_rod",
    "ice_rod",
    "bombos",
    "ether",
    "quake",
    "lamp",
    "hammer",
    "flute",
    "net",
    "book",
    "bottles",
    "somaria",
    "byrna",
    "cape",
    "mirror",
    "gloves",
    "boots",
    "flippers",
    "moon_pearl",
    "unused",
    "sword",
    "shield",
    "armor",
)


def _word(data: bytes) -> int:
    return int.from_bytes(data, "little")


@dataclass(frozen=True)
class Snapshot:
    mode: int
    submode: int
    indoors: bool
    x: int
    y: int
    area: int
    room: int
    camera_x: int
    camera_y: int
    max_health: int
    health: int
    items: bytes

    @classmethod
    def parse(cls, data: list[bytes]) -> Self:
        """Build a snapshot from the bytes of `SNAPSHOT_RANGES`, in order."""
        mode, indoors, position, area, room, camera_x, camera_y, health, items = data
        return cls(
            mode=mode[0],
            submode=mode[1],
            indoors=indoors[0] != 0,
            x=_word(position[2:4]),
            y=_word(position[0:2]),
            area=_word(area),
            room=_word(room),
            camera_x=_word(camera_x),
            camera_y=_word(camera_y),
            max_health=health[0],
            health=health[1],
            items=items,
        )

    @classmethod
    def read(cls, emulator: Emulator) -> Self:
        return cls.parse(emulator.read_many(SNAPSHOT_RANGES))

    @property
    def place(self) -> str:
        """Where Link is: an indoor room or an overworld screen, by its number in hex."""
        return f"room {self.room:04X}" if self.indoors else f"overworld {self.area:02X}"

    def summary(self) -> dict[str, Any]:
        """The fields worth a line in the log."""
        return {
            "mode": f"{self.mode:02X}/{self.submode:02X}",
            "place": self.place,
            "x": self.x,
            "y": self.y,
            "health": self.health,
        }


def events_between(before: Snapshot, after: Snapshot) -> list[dict[str, Any]]:
    """What happened between two snapshots, as log events."""
    events: list[dict[str, Any]] = []
    if after.mode != before.mode:
        events.append({"kind": "mode", "from": f"{before.mode:02X}", "to": f"{after.mode:02X}"})
    if after.place != before.place:
        events.append({"kind": "place", "from": before.place, "to": after.place})
    if after.health < before.health:
        events.append({"kind": "damage", "amount": before.health - after.health})
    elif after.health > before.health:
        events.append({"kind": "heal", "amount": after.health - before.health})
    for slot, (old, new) in enumerate(zip(before.items, after.items, strict=True)):
        if old != new:
            events.append({"kind": "item", "item": ITEM_SLOTS[slot], "from": old, "to": new})
    return events
