"""What happened between two game states, as events for the run log."""

from typing import Any

from alttp_bot import memory_map as mm
from alttp_bot.gamestate import GameState


def events_between(before: GameState, after: GameState) -> list[dict[str, Any]]:
    """What happened between two states, as log events."""
    events: list[dict[str, Any]] = []
    if after.mode != before.mode:
        events.append({"kind": "mode", "from": f"{before.mode:02X}", "to": f"{after.mode:02X}"})
    if after.location.name != before.location.name:
        events.append({"kind": "place", "from": before.location.name, "to": after.location.name})
    old_health, new_health = before.link.health, after.link.health
    if new_health < old_health:
        events.append({"kind": "damage", "amount": old_health - new_health})
    elif new_health > old_health:
        events.append({"kind": "heal", "amount": new_health - old_health})
    slots = zip(mm.ITEM_NAMES, before.inventory.slots, after.inventory.slots, strict=True)
    for name, old, new in slots:
        if old != new:
            events.append({"kind": "item", "item": name, "from": old, "to": new})
    return events
