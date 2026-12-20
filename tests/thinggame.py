"""The made-up fighting game with things in the room: to open, lift, push, unlock, pull, talk to.

Each thing works as the real one was seen to, as far as that was seen:

- A chest opens to A from below. The game holds Link for a while, puts a text
  box up that A dismisses, and gives him what was in it. A big chest wants the
  big key.
- A pot, a bush or a sign comes up to A only when Link is right against it. A
  second A throws it. A sign read from below gives a text box instead. A bush
  is cut by the sword. What was underneath then lies there.
- A block moves one step when Link has walked into it for 20 frames, the ways
  it is allowed to go.
- A locked door opens when Link walks into it with a key, and takes the key.
- A lever is taken hold of with A from below and pulled by walking backwards.
- A floor switch is pressed by standing on it.
- A person speaks to A, or when touched if `touch` is set, in so many text boxes.
- An enemy that carries something leaves it half a second after dying, and it
  falls before it can be taken.

Blocks, big chests, levers and switches were never met in the real game, so
those four are guesses at it.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from alttp_bot import memory_map as mm
from alttp_bot.catalogue import HITBOXES
from alttp_bot.combat import overlap, swing_box
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing, Plane, Position
from alttp_bot.movement import VECTOR
from alttp_bot.pathfinding import Costs
from alttp_bot.rooms import Chest, Door, Side
from alttp_bot.tiles import ROOM_TILES, TileGrid, room_grid
from dumps import ancilla, sprite
from fightgame import HEART_SHAPE, SHAPE, Enemy, FightGame
from test_pathfinding import ROOM, X0, Y0, at, tiles_of
from walkgame import Box, WalkGame

FLOOR, POT, BLOCK, BUSH, SIGN, CHEST, LOCKED, DOORWAY, SWITCH = (
    0x00,
    0x70,
    0x72,
    0x50,
    0x54,
    0x58,
    0xF0,
    0x8E,
    0x23,
)
KEY, HEART_KIND, PERSON, LEVER = 0xE4, 0xD8, 0x73, 0x04
LOOT_KINDS = {"key": KEY, "heart": HEART_KIND, "heart piece": 0xEB, "fairy": 0xE3}
PERSON_SHAPE = 0x00
SMALL_KEY_DOOR, BIG_KEY_DOOR = 0x1C, 0x1E
_WALKABLE = Costs().table()
_LEAN = 20  # frames of walking into a block before it moves
_DYING = 30  # frames a dead enemy takes to leave what it carried


@dataclass
class Thing:
    kind: str
    column: int
    row: int
    wide: int = 2
    high: int = 2
    """In tiles."""
    slot: int = 0
    under: str = ""
    """For what can be lifted: "heart" or "key", or nothing."""
    ways: frozenset[Facing] = frozenset(Facing)
    """For a block: the ways it may be pushed."""
    gives: mm.Entry | None = None
    """For a chest: the item slot it fills."""
    item: int | None = None
    """For a chest: the item id the game says it handed over, if any."""
    big: bool = False

    @property
    def box(self) -> Box:
        return X0 + 8 * self.column, Y0 + 8 * self.row, 8 * self.wide, 8 * self.high


@dataclass
class Person:
    slot: int
    x: int
    y: int
    boxes: int = 2
    touch: bool = False
    """Speaks when Link touches them, and not to A."""
    scene: int = 0
    """Frames of a scene with no words that A starts in place of text, as an item handed over."""
    spoken: int = 0

    @property
    def box(self) -> Box:
        dx, dy, width, height = HITBOXES[PERSON_SHAPE]
        return self.x + dx, self.y + dy, width, height


@dataclass
class Loot:
    slot: int
    kind: str
    x: int
    y: int
    z: int = 0
    wait: int = 0
    """Frames until it appears: the enemy that carried it is still dying."""
    dying: tuple[int, int] = field(default=(0, 0))


_TILE = {"pot": POT, "bush": BUSH, "sign": SIGN, "block": BLOCK, "chest": CHEST, "door": LOCKED}


class ThingGame(FightGame):
    def __init__(
        self,
        picture: str,
        start: tuple[int, int],
        enemies: Sequence[Enemy] = (),
        health: int = 24,
        keys: int = 0,
        sword: bool = True,
    ) -> None:
        self.tiles = bytearray(tiles_of(picture, ROOM_TILES, ROOM_TILES))
        self.things: list[Thing] = []
        self.people: list[Person] = []
        self.loot: list[Loot] = []
        self.carried: dict[int, str] = {}
        """What an enemy leaves when it dies, by its slot."""
        self.keys, self.sword, self.big_key = keys, sword, False
        self.items: dict[mm.Entry, int] = {}
        self.opened = 0
        """The room's chest flags."""
        self.unlocked = 0
        """The room's door flags."""
        self.text = 0
        """Text boxes still to dismiss."""
        self.busy = 0
        """Frames for which the game holds Link."""
        self.received = 0
        """The id of the item last handed over."""
        self.showing = 0
        """Frames the item handed over is still held up."""
        self.after: list[int] = []
        """Text boxes, then frames held, still to come once `busy` runs out."""
        self.carrying = False
        self.pressed_switch = False
        self.pulled = False
        self.switch: tuple[int, int] | None = None
        self.lever: tuple[int, int, int] | None = None
        """A lever's slot and position."""
        self.lifted: list[str] = []
        self.cut: list[str] = []
        self.pushes: list[Facing] = []
        self.rupees = 0
        self.counter: tuple[int, int, int, mm.Entry, int] | None = None
        """Something on a shop's counter: where Link stands to buy it, its price,
        the item and how many it gives."""
        self._bought = mm.ENTRIES["bombs"]
        self.giving = 0
        """How many more of what was bought are still to come, one a frame."""
        self._a = False
        self._lean = 0
        self._pull = 0
        self._next = 8
        super().__init__(enemies, (), start, health)
        self._rebuild()
        self._report()

    # --- setting the room up ---

    @property
    def grid(self) -> TileGrid:
        return room_grid(ROOM, bytes(self.tiles), bytes([0x1C]) * len(self.tiles))

    def _fill(self, thing: Thing, tile: int) -> None:
        for row in range(thing.row, thing.row + thing.high):
            for column in range(thing.column, thing.column + thing.wide):
                self.tiles[row * ROOM_TILES + column] = tile

    def _rebuild(self) -> None:
        self.walls = [
            (X0 + 8 * (index % ROOM_TILES), Y0 + 8 * (index // ROOM_TILES), 8, 8)
            for index, tile in enumerate(self.tiles)
            if not _WALKABLE[tile]
        ] + [person.box for person in self.people]

    def put(self, kind: str, column: int, row: int, **more: object) -> Thing:
        """Stand a pot, bush, sign, block, chest or locked door with its top left on a tile."""
        thing = Thing(kind, column, row, **more)  # type: ignore[arg-type]
        if thing.big:
            thing.wide, thing.high = 4, 3
        self.things.append(thing)
        self._fill(thing, _TILE[kind] + (thing.slot if kind == "door" else 0))
        self._rebuild()
        return thing

    def chest(self, thing: Thing) -> Chest:
        x, y, _, _ = thing.box
        return Chest(thing.slot, Position(Plane.UNDERWORLD, x, y), 0, thing.big, False)

    def door(self, thing: Thing, side: Side = Side.NORTH, big: bool = False) -> Door:
        x, y, width, height = thing.box
        middle = Position(Plane.UNDERWORLD, x + width // 2, y + height // 2)
        return Door(thing.slot, BIG_KEY_DOOR if big else SMALL_KEY_DOOR, side, 0, middle, False)

    def floor_switch(self, column: int, row: int) -> tuple[int, int]:
        self.tiles[row * ROOM_TILES + column] = SWITCH
        self.switch = (X0 + 8 * column, Y0 + 8 * row)
        return self.switch

    def person(self, column: int, row: int, **more: object) -> Person:
        x, y = at(column, row)
        person = Person(self._slot(), x, y + 8, **more)  # type: ignore[arg-type]
        self.people.append(person)
        self._rebuild()
        self._report()
        return person

    def add_lever(self, column: int, row: int) -> int:
        slot = self._slot()
        self.lever = (slot, X0 + 8 * column, Y0 + 8 * row)
        self._report()
        return slot

    def shop(self, column: int, row: int, price: int, item: str, count: int) -> tuple[int, int]:
        """Puts something on a counter, bought with A from where Link stands at
        (column, row), give or take 16 pixels across and 8 down: the price is
        taken at once and the item given one a frame, with no question, as in
        Kakariko's shop. With too few rupees the shopkeeper says so instead."""
        x, y = X0 + 8 * column, Y0 + 8 * row
        self.counter = (x, y, price, mm.ENTRIES[item], count)
        self._report()
        return x, y

    def drop(self, kind: str, column: int, row: int, z: int = 0) -> Loot:
        loot = Loot(self._slot(), kind, X0 + 8 * column, Y0 + 8 * row, z)
        self.loot.append(loot)
        self._report()
        return loot

    def _slot(self) -> int:
        self._next += 1
        return self._next - 1

    # --- playing ---

    def _body(self) -> Box:
        return self.px, self.py + 8, 16, 16

    def _ahead(self, reach: int = 0) -> tuple[int, int]:
        """The point `reach` pixels past the middle of the side of his body he faces."""
        dx, dy = VECTOR[Facing(self.facing)]
        x = self.px + 8 + (8 + reach if dx > 0 else -(9 + reach) if dx < 0 else 0)
        y = self.py + 16 + (8 + reach if dy > 0 else -(9 + reach) if dy < 0 else 0)
        return x, y

    def _thing_at(self, point: tuple[int, int]) -> Thing | None:
        for thing in self.things:
            x, y, width, height = thing.box
            if x <= point[0] < x + width and y <= point[1] < y + height:
                return thing
        return None

    def _person_near(self) -> Person | None:
        for person in self.people:
            x, y, width, height = person.box
            for reach in range(6):
                px, py = self._ahead(reach)
                if x <= px < x + width and y <= py < y + height:
                    return person
        return None

    def _hold(self, frames: int, *then: int) -> None:
        self.busy, self.after = frames, list(then)

    def _uncover(self, thing: Thing) -> None:
        self.things.remove(thing)
        self._fill(thing, FLOOR)
        self._rebuild()
        if thing.under:
            x, y, _, _ = thing.box
            self.loot.append(Loot(self._slot(), thing.under, x, y, z=8))

    def _at_counter(self) -> bool:
        if self.counter is None:
            return False
        x, y = self.counter[:2]
        return abs(self.px - x) <= 16 and -8 <= self.py - y <= 8

    def _press_a(self) -> None:
        if self._at_counter():
            assert self.counter is not None
            _, _, price, item, count = self.counter
            if self.rupees < price:
                self.text = 1
            else:
                self.rupees -= price
                self.giving, self._bought = count, item
                self.counter = None  # gone from the counter until Link comes in again
            return
        if self.carrying:
            self.carrying = False
            return
        facing = Facing(self.facing)
        thing = self._thing_at(self._ahead())
        # A chest opens from a few pixels off. What is lifted has to be touched.
        near = [self._thing_at(self._ahead(reach)) for reach in range(4)]
        chest = next((found for found in near if found and found.kind == "chest"), None)
        if thing is None and chest is not None:
            thing = chest
        if thing is not None and thing.kind == "chest":
            if facing is Facing.UP and not (thing.big and not self.big_key):
                self.things.remove(thing)  # it stays where it is, but there is no more to do to it
                self.opened |= 1 << thing.slot
                if thing.gives is not None:
                    self.items[thing.gives] = 1
                if thing.item is not None:
                    self.received, self.showing = thing.item, 30
                self._hold(30, 1, 10)
        elif thing is not None and thing.kind == "sign" and facing is Facing.UP:
            self.text = 1
        elif thing is not None and thing.kind in ("pot", "bush", "sign"):
            self.lifted.append(thing.kind)
            self.carrying = True
            self._uncover(thing)
        else:
            person = self._person_near()
            if person is not None and not person.touch:
                person.spoken += 1
                if person.scene:
                    self.busy = person.scene
                else:
                    self.text = person.boxes

    def _at_lever(self) -> bool:
        if self.lever is None or Facing(self.facing) is not Facing.UP:
            return False
        _, x, y = self.lever
        px, py = self._ahead(2)
        return x <= px < x + 16 and y <= py < y + 16

    def _one(self, buttons: Button) -> None:
        pressed = Button.A in buttons and not self._a
        self._a = Button.A in buttons
        if self.text:
            if pressed:
                self.text -= 1
                if not self.text and self.after:
                    self.busy = self.after.pop(0)
            WalkGame.step(self, Button.NONE)
            return
        self.showing = max(self.showing - 1, 0)
        if self.giving:
            self.giving -= 1
            self.items[self._bought] = self.items.get(self._bought, 0) + 1
        if self.busy:
            self.busy -= 1
            if not self.busy and self.after:
                self.text = self.after.pop(0)
            WalkGame.step(self, Button.NONE)
            return
        if pressed:
            self._press_a()
        if not self.sword:
            buttons &= ~Button.B
        if Button.A in buttons and self._at_lever() and not self.pulled:
            # Holding the lever, he does not walk: pulling back counts up instead.
            self._pull = self._pull + 1 if Button.DOWN in buttons else 0
            buttons = Button.NONE
            if self._pull >= 20:
                self.pulled = True
                self._hold(30)
        else:
            self._pull = 0

        was = (self.px, self.py)
        before = {enemy.slot: (round(enemy.x), round(enemy.y)) for enemy in self.enemies}
        super()._one(buttons & ~Button.A)
        for slot, place in before.items():
            gone = all(enemy.slot != slot for enemy in self.enemies)
            if gone and slot in self.carried:
                kind = self.carried.pop(slot)
                self.loot.append(Loot(slot, kind, *place, z=16, wait=_DYING, dying=place))

        walk = buttons & (Button.UP | Button.DOWN | Button.LEFT | Button.RIGHT)
        leaning = (self.px, self.py) == was and walk in (
            Button.UP,
            Button.DOWN,
            Button.LEFT,
            Button.RIGHT,
        )
        thing = self._thing_at(self._ahead()) if leaning else None
        if thing is not None and thing.kind == "block":
            self._lean += 1
            if self._lean >= _LEAN:
                self._lean = 0
                self._push(thing, Facing(self.facing))
        elif thing is not None and thing.kind == "door":
            needs_big = thing.big
            if self.big_key if needs_big else self.keys > 0:
                if not needs_big:
                    self.keys -= 1
                self.unlocked |= 1 << thing.slot
                for other in [t for t in self.things if t.kind == "door" and t.slot == thing.slot]:
                    self.things.remove(other)
                    self._fill(other, DOORWAY)
                self._rebuild()
                self._hold(20)
        else:
            self._lean = 0

        if self.swing is not None:
            blade = swing_box(Facing(self.facing), self.px, self.py, self.swing)
            for bush in [t for t in self.things if t.kind == "bush"]:
                if blade is not None and overlap(blade, bush.box):
                    self.cut.append(bush.kind)
                    self._uncover(bush)

        body = self._body()
        if self.switch is not None and overlap(body, (*self.switch, 8, 8)):
            middle = (body[0] + 8, body[1] + 8)
            if (
                abs(middle[0] - self.switch[0] - 4) <= 6
                and abs(middle[1] - self.switch[1] - 4) <= 6
            ):
                self.pressed_switch = True
        for person in self.people:
            x, y, width, height = person.box
            near = overlap(body, (x - 3, y - 3, width + 6, height + 6))
            if person.touch and near and not person.spoken:
                person.spoken += 1
                self.text = person.boxes
        for loot in list(self.loot):
            if loot.wait:
                loot.wait -= 1
                continue
            if loot.z:
                loot.z -= 1
                continue
            left, top, wide, high = HITBOXES[HEART_SHAPE]
            if overlap(body, (loot.x + left, loot.y + top, wide, high)):
                self.loot.remove(loot)
                if loot.kind == "key":
                    self.keys += 1
                elif loot.kind == "heart piece":
                    self.items[mm.HEART_PIECES] = self.items.get(mm.HEART_PIECES, 0) + 1
                    self.text = 1  # the game says what it is, in a text box
                else:
                    self.health = min(self.health + 8, 24)

    def _push(self, block: Thing, way: Facing) -> None:
        if way not in block.ways:
            return
        dx, dy = VECTOR[way]
        column, row = block.column + 2 * dx, block.row + 2 * dy
        target = [
            self.tiles[r * ROOM_TILES + c]
            for r in range(row, row + block.high)
            for c in range(column, column + block.wide)
            if not (block.column <= c < block.column + 2 and block.row <= r < block.row + 2)
        ]
        if any(tile != FLOOR for tile in target):
            return
        self._fill(block, FLOOR)
        block.column, block.row = column, row
        self._fill(block, BLOCK)
        self._rebuild()
        self.pushes.append(way)

    def _report(self) -> None:
        super()._report()
        values = self.values
        values[mm.KEYS] = self.keys
        values[mm.RUPEES] = self.rupees
        values[mm.ROOM_ITEMS_TAKEN] = self.opened
        values[mm.ROOM_DOORS_OPENED] = self.unlocked
        values[mm.SWORD] = 1 if self.sword else 0
        values.update(self.items)
        values[mm.RECEIVED_ITEM] = self.received
        if self.showing:
            values.update(ancilla(0, mm.ITEM_RECEIPT, self.px, self.py - 16))
        if self.text:
            values[mm.MODE], values[mm.SUBMODE] = 0x0E, 0x02
        elif self.busy:
            values[mm.CUTSCENE] = 1
        for person in self.people:
            values.update(sprite(person.slot, PERSON, person.x, person.y, shape=PERSON_SHAPE))
        if self.lever is not None:
            values.update(sprite(*self.lever[:1], LEVER, *self.lever[1:], shape=PERSON_SHAPE))
        for loot in self.loot:
            if loot.wait:
                x, y = loot.dying
                values.update(sprite(loot.slot, 0x4B, x, y, state=mm.SPRITE_DYING, shape=SHAPE))
            else:
                kind = LOOT_KINDS[loot.kind]
                values.update(sprite(loot.slot, kind, loot.x, loot.y, shape=HEART_SHAPE, z=loot.z))
                # As in the game, nothing can hurt a pickup.
                values[mm.SPRITE_GUARD.at(loot.slot)] = mm.SPRITE_GUARDED
