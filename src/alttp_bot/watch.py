"""What happened in the game, as events worked out from its states.

A `Watcher` is given each state in turn and says what happened since the one
before. That is the bot's event stream: the run log writes it down, and
decision code can react to it.
"""

from collections.abc import Iterable
from typing import Any

from alttp_bot import memory_map as mm
from alttp_bot.gamestate import GameState, Screen

type Event = dict[str, Any]
"""One thing that happened: a `kind`, and details that depend on the kind."""


# On these screens the game is between places, or not in the world at all, and
# the place it reports can be one it is only passing through.
_NOWHERE = frozenset(
    {
        Screen.TRANSITION,
        Screen.LOADING,
        Screen.FALLING,
        Screen.TITLE,
        Screen.FILE_SELECT,
        Screen.NAME_ENTRY,
        Screen.UNKNOWN,
    }
)


def events_between(before: GameState, after: GameState, place: str | None = None) -> list[Event]:
    """What happened between two states, in a fixed order.

    `place` is the last place Link was known to stand in, when that is not
    simply where `before` has him. A change of place is reported once he has
    arrived, never in the middle of the transition.

    | Kind | Details | Meaning |
    |---|---|---|
    | `screen` | `from`, `to` | The kind of screen changed, such as play to dialog |
    | `place` | `from`, `to` | Link is in a different room or overworld screen |
    | `damage` | `amount` | Health went down |
    | `heal` | `amount` | Health went up |
    | `died` | | Health ran out and the death animation began |
    | `item` | `item`, `from`, `to` | An inventory slot changed |
    | `key` | `keys` | A small key was picked up |
    | `key_used` | `keys` | A small key was spent |
    | `enemy_killed` | `sprite`, `slot` | A hostile sprite began to die |
    | `drop` | `sprite`, `slot`, `x`, `y` | A pickup appeared |
    """
    events: list[Event] = []
    if after.screen is not before.screen:
        events.append({"kind": "screen", "from": before.screen.value, "to": after.screen.value})
    place = place or before.location.name
    if after.screen not in _NOWHERE and after.location.name != place:
        events.append({"kind": "place", "from": place, "to": after.location.name})
    old_health, new_health = before.link.health, after.link.health
    if new_health < old_health:
        events.append({"kind": "damage", "amount": old_health - new_health})
    elif new_health > old_health:
        events.append({"kind": "heal", "amount": new_health - old_health})
    if after.screen is Screen.DYING and before.screen is not Screen.DYING:
        events.append({"kind": "died"})
    slots = zip(mm.ITEM_NAMES, before.inventory.slots, after.inventory.slots, strict=True)
    for name, old, new in slots:
        if old != new:
            events.append({"kind": "item", "item": name, "from": old, "to": new})
    old_keys, new_keys = before.inventory.keys, after.inventory.keys
    same_dungeon = before.location.dungeon == after.location.dungeon
    if same_dungeon and old_keys is not None and new_keys is not None and old_keys != new_keys:
        kind = "key" if new_keys > old_keys else "key_used"
        events.append({"kind": kind, "keys": new_keys})
    if after.screen not in _NOWHERE and after.location.name == before.location.name:
        events += _sprite_events(before, after)
    return events


def _sprite_events(before: GameState, after: GameState) -> list[Event]:
    events: list[Event] = []
    for sprite in after.sprites:
        was = before.sprite(sprite.slot)
        same = was is not None and was.kind == sprite.kind
        if sprite.hostile and sprite.dying and same and was is not None and not was.dying:
            events.append({"kind": "enemy_killed", "sprite": sprite.name, "slot": sprite.slot})
        if sprite.pickup and sprite.alive and not (same and was is not None and was.alive):
            events.append(
                {
                    "kind": "drop",
                    "sprite": sprite.name,
                    "slot": sprite.slot,
                    "x": sprite.position.x,
                    "y": sprite.position.y,
                }
            )
    return events


class Watcher:
    """Turns a run of states, one per frame or less often, into events."""

    def __init__(self, state: GameState) -> None:
        self.state = state
        self.place = state.location.name
        """The last place Link was known to stand in."""

    def update(self, state: GameState) -> list[Event]:
        """Take the next state and return what happened since the last one."""
        events = events_between(self.state, state, self.place)
        self.state = state
        if state.screen not in _NOWHERE:
            self.place = state.location.name
        return events


def events_in(states: Iterable[GameState]) -> list[Event]:
    """Every event in a run of states, in order."""
    watcher: Watcher | None = None
    events: list[Event] = []
    for state in states:
        if watcher is None:
            watcher = Watcher(state)
        else:
            events += watcher.update(state)
    return events
