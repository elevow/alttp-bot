"""The made-up game of things, with an item menu and four items for Y.

The menu works as the real one was watched to: START brings it up over 30
frames, RIGHT and LEFT step the cursor through the items Link owns in
inventory order, START shuts it over 30 frames, and only then is the item
under the cursor the one Y uses.

The items are simpler than the real ones, but cost what the real ones cost:

- The lamp takes 4 magic and lights a torch Link stands against and faces.
- The boomerang flies 120 pixels the way he faces, or to a wall, and comes back.
  An enemy it touches is stunned. A pickup it touches comes back with it.
- The bow takes an arrow. The arrow leaves 16 frames after Y, flies straight,
  and takes 4 health from the first enemy it meets.
- A bomb is put down at his feet and goes off 160 frames later, taking a heart
  from him if he is within 40 pixels. A picks it up and A again throws it 80
  pixels the way he faces.
"""

from collections.abc import Sequence

from alttp_bot import memory_map as mm
from alttp_bot.combat import overlap
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing, Plane, Position
from alttp_bot.items import ARROW, BOMB, BOOMERANG, LAMP_MAGIC
from alttp_bot.movement import VECTOR
from alttp_bot.rooms import Torch
from dumps import ancilla
from fightgame import Enemy
from test_pathfinding import X0, Y0
from thinggame import Loot, Thing, ThingGame
from walkgame import Box, WalkGame

TORCH = 0xC0
_SLIDE = 30  # frames the menu takes to come up or go away
_FUSE, _BLAST = 160, 40
_STUN = 120


class ItemGame(ThingGame):
    def __init__(
        self,
        picture: str,
        start: tuple[int, int],
        enemies: Sequence[Enemy] = (),
        health: int = 24,
        owned: Sequence[str] = ("lamp", "boomerang", "bow", "bombs"),
        arrows: int = 10,
        magic: int = 32,
        bombs: int = 5,
    ) -> None:
        self.owned = {
            name: (bombs if name == "bombs" else 2 if name == "bow" else 1) for name in owned
        }
        self.arrows, self.magic = arrows, magic
        self.cursor = next(iter(self.owned), "")
        self.equipped = ""
        self.menu = 0
        """0 shut; counts up to `_SLIDE` coming up; `_SLIDE` open; above it, going away."""
        self.torches_lit = 0
        self.torch_slots: list[int] = []
        self.dark = True  # only in a dark room does the game count its torches
        self.lit: list[tuple[int, int]] = []
        self.flying: list[dict[str, float]] = []
        """Things in the air: a kind, a place, a speed, and how long they have left."""
        self.bomb: dict[str, float] | None = None
        self.stunned: dict[int, int] = {}
        self.fetched: Loot | None = None
        self.arrow_due = 0
        self.uses: list[str] = []
        self._start = self._y = False
        self._moved = Button.NONE
        super().__init__(picture, start, enemies, health)

    def torch(self, column: int, row: int, lit: bool = False) -> Torch:
        thing = Thing("torch", column, row)
        self.things.append(thing)
        self._fill(thing, TORCH)
        self._rebuild()
        x, y, _, _ = thing.box
        return Torch(len(self.things), Position(Plane.UNDERWORLD, x, y), 0, lit)

    # --- the menu ---

    def _menu_frame(self, buttons: Button) -> None:
        start = Button.START in buttons and not self._start
        if self.menu < _SLIDE:
            self.menu += 1
        elif self.menu == _SLIDE:
            names = [name for name in mm.MENU_ITEMS if self.owned.get(name)]
            move = buttons & (Button.LEFT | Button.RIGHT)
            if move and move != self._moved and self.cursor in names:
                step = 1 if move is Button.RIGHT else -1
                self.cursor = names[(names.index(self.cursor) + step) % len(names)]
            self._moved = move
            if start:
                self.menu += 1
        else:
            self.menu += 1
            if self.menu >= 2 * _SLIDE:
                self.menu = 0
                self.equipped = self.cursor
        self._start = Button.START in buttons
        WalkGame.step(self, Button.NONE)

    # --- Y ---

    def _centre(self) -> tuple[float, float]:
        return self.px + 8, self.py + 16

    def _press_y(self) -> None:
        facing = Facing(self.facing)
        dx, dy = VECTOR[facing]
        cx, cy = self._centre()
        self.uses.append(self.equipped)
        if self.equipped == "lamp" and self.magic >= LAMP_MAGIC:
            self.magic -= LAMP_MAGIC
            for reach in range(4):
                thing = self._thing_at(self._ahead(reach))
                if thing is not None and thing.kind == "torch" and thing.box[:2] not in self.lit:
                    self.lit.append(thing.box[:2])
                    self.torches_lit += self.dark
                    self.torch_slots.append(self.things.index(thing) + 1)
                    break
        elif self.equipped == "boomerang" and not any(f["kind"] == BOOMERANG for f in self.flying):
            self.flying.append(
                {"kind": BOOMERANG, "x": cx, "y": cy, "dx": 3 * dx, "dy": 3 * dy, "left": 40}
            )
        elif self.equipped == "bow" and self.arrows > 0 and not self.arrow_due:
            self.arrows -= 1
            self.arrow_due = 16
        elif self.equipped == "bombs" and self.owned.get("bombs", 0) > 0 and self.bomb is None:
            self.owned["bombs"] -= 1
            self.bomb = {"x": cx, "y": cy, "fuse": _FUSE, "held": 0, "fly": 0, "dx": 0, "dy": 0}

    def _press_a(self) -> None:
        bomb = self.bomb
        if bomb is not None and bomb["fuse"] > 0:
            cx, cy = self._centre()
            if bomb["held"]:
                dx, dy = VECTOR[Facing(self.facing)]
                bomb.update(held=0, fly=20, dx=4 * dx, dy=4 * dy)
                self.carrying = False
                return
            wall = self._thing_at(self._ahead()) is not None
            if not wall and max(abs(bomb["x"] - cx), abs(bomb["y"] - cy)) <= 12:
                bomb["held"] = 1
                self.carrying = True
                return
        super()._press_a()

    def _solid(self, x: float, y: float) -> bool:
        box = (round(x) - 2, round(y) - 2, 4, 4)
        return any(overlap(box, wall) for wall in self.walls)

    def _fly(self) -> None:
        cx, cy = self._centre()
        if self.arrow_due:
            self.arrow_due -= 1
            if not self.arrow_due:
                dx, dy = VECTOR[Facing(self.facing)]
                self.flying.append(
                    {"kind": ARROW, "x": cx, "y": cy, "dx": 4 * dx, "dy": 4 * dy, "left": 60}
                )
        for thing in list(self.flying):
            thing["left"] -= 1
            box: Box = (round(thing["x"]) - 4, round(thing["y"]) - 4, 8, 8)
            if thing["kind"] == ARROW:
                thing["x"] += thing["dx"]
                thing["y"] += thing["dy"]
                struck = next((e for e in self.enemies if overlap(box, e.box)), None)
                if struck is not None and not self.guarded(struck):
                    struck.health -= 4
                    struck.hits += 1
                if struck or thing["left"] <= 0 or self._solid(thing["x"], thing["y"]):
                    self.flying.remove(thing)
                continue
            # The boomerang: out for 40 frames or to a wall, then home.
            if thing["left"] > 0 and not self._solid(
                thing["x"] + thing["dx"], thing["y"] + thing["dy"]
            ):
                thing["x"] += thing["dx"]
                thing["y"] += thing["dy"]
            else:
                thing["left"] = 0
                far = max(abs(cx - thing["x"]), abs(cy - thing["y"]), 1.0)
                thing["x"] += 4 * (cx - thing["x"]) / far
                thing["y"] += 4 * (cy - thing["y"]) / far
                if far <= 6:
                    self.flying.remove(thing)
                    if self.fetched is not None:
                        if self.fetched.kind == "key":
                            self.keys += 1
                        else:
                            self.health = min(self.health + 8, 24)
                        self.fetched = None
                    continue
            for enemy in self.enemies:
                if overlap(box, enemy.box):
                    self.stunned[enemy.slot] = _STUN
            for loot in list(self.loot):
                if (
                    not loot.wait
                    and self.fetched is None
                    and overlap(box, (loot.x, loot.y, 16, 16))
                ):
                    self.loot.remove(loot)
                    self.fetched = loot
        self.enemies = [enemy for enemy in self.enemies if enemy.health > 0]

    def _burn(self) -> None:
        bomb = self.bomb
        if bomb is None:
            return
        cx, cy = self._centre()
        if bomb["held"]:
            bomb["x"], bomb["y"] = cx, cy - 16
        elif bomb["fly"]:
            bomb["fly"] -= 1
            if not self._solid(bomb["x"] + bomb["dx"], bomb["y"] + bomb["dy"]):
                bomb["x"] += bomb["dx"]
                bomb["y"] += bomb["dy"]
        bomb["fuse"] -= 1
        if bomb["fuse"] == 0:
            if max(abs(bomb["x"] - cx), abs(bomb["y"] - cy)) <= _BLAST:
                self.health -= 8
                self.frozen = 16
            self.carrying = False
            for enemy in self.enemies:
                x, y, width, height = enemy.box
                if max(abs(x + width / 2 - bomb["x"]), abs(y + height / 2 - bomb["y"])) <= _BLAST:
                    enemy.health = 0
        if bomb["fuse"] <= -30:  # the smoke has cleared
            self.bomb = None

    def _one(self, buttons: Button) -> None:
        start = Button.START in buttons and not self._start
        if self.menu:
            self._menu_frame(buttons)
            return
        self._start = Button.START in buttons
        idle = not (self.text or self.busy or self.frozen)
        if start and idle:
            self.menu = 1
            WalkGame.step(self, Button.NONE)
            return
        pressed = Button.Y in buttons and not self._y
        self._y = Button.Y in buttons
        if pressed and idle and self.equipped:
            self._press_y()
        held = {
            enemy.slot: (enemy.x, enemy.y) for enemy in self.enemies if enemy.slot in self.stunned
        }
        super()._one(buttons)
        for enemy in self.enemies:
            if enemy.slot in held:
                enemy.x, enemy.y = held[enemy.slot]  # a stunned enemy stands where it is
        self.stunned = {slot: left - 1 for slot, left in self.stunned.items() if left > 1}
        self._fly()
        self._burn()

    def _report(self) -> None:
        super()._report()
        values = self.values
        for name, level in self.owned.items():
            values[mm.ENTRIES[name]] = level
        values[mm.ARROWS], values[mm.MAGIC] = self.arrows, self.magic
        values[mm.EQUIPPED] = mm.EQUIP_NUMBERS.get(self.equipped, 0)
        values[mm.MENU_CURSOR] = (
            mm.MENU_ITEMS.index(self.cursor) + 1 if self.cursor in mm.MENU_ITEMS else 0
        )
        values[mm.TORCHES_LIT] = self.torches_lit
        for slot in self.torch_slots:
            values[mm.TORCH_TIMERS.at(slot)] = 0xC0
        values[mm.A_ACTION] = mm.A_CARRYING if self.carrying else 0
        if self.menu:
            values[mm.MODE], values[mm.SUBMODE] = mm.MODE_TEXT, mm.TEXT_ITEM_MENU
            values[mm.MENU_STEP] = mm.MENU_OPEN if self.menu == _SLIDE else 2
        for slot in self.stunned:
            if any(enemy.slot == slot for enemy in self.enemies):
                values[mm.SPRITE_STATE.at(slot)] = mm.SPRITE_STUNNED
        for slot in range(1, 4):
            values.update(ancilla(slot, 0, 0, 0))
        for slot, thing in enumerate(self.flying[:2], start=1):
            values.update(
                ancilla(slot, int(thing["kind"]), round(thing["x"]) - 8, round(thing["y"]) - 8)
            )
        if self.bomb is not None:
            values.update(ancilla(3, BOMB, round(self.bomb["x"]) - 8, round(self.bomb["y"]) - 8))


def corner(column: int, row: int) -> tuple[int, int]:
    return X0 + 8 * column, Y0 + 8 * row
