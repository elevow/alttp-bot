"""A small per-frame summary of the game, and the events between two of them.

This is what the run log records. It reads only a few dozen bytes, so it is cheap
enough for every frame. Every address comes from the memory map; the full
game-state model comes later.
"""

from dataclasses import dataclass
from typing import Any, Self

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Emulator, MemoryRange

# What a snapshot reads, in the order `Snapshot.parse` expects.
SNAPSHOT_ENTRIES = (
    mm.MODE,
    mm.SUBMODE,
    mm.INDOORS,
    mm.LINK_Y,
    mm.LINK_X,
    mm.OVERWORLD_SCREEN,
    mm.ROOM,
    mm.CAMERA_X,
    mm.CAMERA_Y,
    mm.MAX_HEALTH,
    mm.HEALTH,
    mm.INVENTORY,
)
SNAPSHOT_RANGES: list[MemoryRange] = [entry.range for entry in SNAPSHOT_ENTRIES]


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
        *values, items = data
        mode, submode, indoors, y, x, area, room, camera_x, camera_y, max_health, health = (
            entry.decode(block) for entry, block in zip(SNAPSHOT_ENTRIES, values, strict=False)
        )
        return cls(
            mode=mode,
            submode=submode,
            indoors=indoors != 0,
            x=x,
            y=y,
            area=area,
            room=room,
            camera_x=camera_x,
            camera_y=camera_y,
            max_health=max_health,
            health=health,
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
            events.append({"kind": "item", "item": mm.ITEM_NAMES[slot], "from": old, "to": new})
    return events
