"""The items Link uses with Y: choosing one in the menu, and using it.

`Equip` opens the item menu, moves the cursor to an item, shuts the menu, and
checks the game now has that item on Y. The rest are things done with an
item, each of which equips it first: `LightTorch` with the lamp, `Throw` with
the boomerang, `Shoot` with the bow, `Bomb` with a bomb, `Dig` with the shovel,
`Hook` with the hookshot, `Pound` with the hammer, `Read` with the book.

They are actions like those in `interact`: call `update(state, grid)` once a
frame and hold what it gives until `done`, then look at `problem`.

`ITEMS` is the registry. An item is in it once the bot knows what it needs
beyond being owned, and a later item is added with `register`.

See docs/items.md.
"""

from collections.abc import Callable, Collection
from dataclasses import dataclass

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Ancilla, Facing, GameState, Screen, Sprite
from alttp_bot.interact import Action, Box, Collect, _sides
from alttp_bot.movement import BUTTON, VECTOR, Outcome, Point, Turner
from alttp_bot.pathfinding import Navigator, Reach, Spot, plain_grid
from alttp_bot.rooms import Door, DoorKind, Side, Torch
from alttp_bot.tiles import TILE, Terrain, TileGrid, terrain

BOOMERANG, BOMB, ARROW = 0x05, 0x07, 0x09  # the ancillae the items make
DUG_UP = 0x36  # what the shovel brings up in the haunted grove, whatever it is on a seed
LAMP_MAGIC = 4  # what lighting costs, of 128
ROD_MAGIC = 16  # what a shot of the fire rod costs
MEDALLION_MAGIC = 32

# --- the registry ---


@dataclass(frozen=True)
class Item:
    """What the bot knows about one item that Y uses."""

    name: str
    """Its inventory name, as in `memory_map.ITEM_NAMES`."""
    lacks: Callable[[GameState], str | None] = lambda state: None
    """What Link is short of to use it just now, or None: arrows for the bow, magic for the lamp."""


ITEMS: dict[str, Item] = {}


def register(item: Item) -> Item:
    """Add an item to the registry. Its name has to be one the menu holds."""
    if item.name not in mm.MENU_ITEMS:
        raise ValueError(f"'{item.name}' is not an item the menu holds")
    if item.name in ITEMS:
        raise ValueError(f"item '{item.name}' is already registered")
    ITEMS[item.name] = item
    return item


def cannot_use(state: GameState, name: str) -> str | None:
    """Why Link cannot use an item now, or None if he can."""
    item = ITEMS.get(name)
    if item is None:
        return f"the bot does not know how to use the {name}"
    if not state.inventory.has(name):
        return f"Link has no {name}"
    return item.lacks(state)


def _no_arrows(state: GameState) -> str | None:
    return None if state.inventory.arrows > 0 else "Link has no arrows"


def _no_magic(state: GameState) -> str | None:
    if state.inventory.magic >= LAMP_MAGIC:
        return None
    return f"Link has {state.inventory.magic} magic, and the lamp needs {LAMP_MAGIC}"


def _low_magic(cost: int, what: str) -> Callable[[GameState], str | None]:
    def lacks(state: GameState) -> str | None:
        magic = state.inventory.magic
        return None if magic >= cost else f"Link has {magic} magic, and the {what} needs {cost}"

    return lacks


def _no_shovel(state: GameState) -> str | None:
    return None if state.inventory.shovel else "Link has the flute, and no shovel"


register(Item("lamp", _no_magic))
register(Item("fire_rod", _low_magic(ROD_MAGIC, "fire rod")))
register(Item("boomerang"))
register(Item("bow", _no_arrows))
register(Item("flute", _no_shovel))  # one place in the menu: the shovel, or else the flute
register(Item("cape", _low_magic(mm.CAPE_MAGIC, "cape")))
register(Item("bombos", _low_magic(MEDALLION_MAGIC, "Bombos medallion")))
register(Item("quake", _low_magic(MEDALLION_MAGIC, "Quake medallion")))
register(Item("hookshot"))
register(Item("hammer"))
register(Item("book"))
register(Item("bombs"))  # the slot is the count, so owning one is having one


# --- the menu ---

_OPENING = 90  # frames the menu may take to come up or go away
_PRESS = (2, 6)  # a cursor move: the button for 2 frames, then let go for 6
_MOVES = 25  # more cursor moves than the menu has places
_TURN = 20  # frames from one press of Y in the menu to the next
_TURNS = 3


class Equip(Action):
    """Puts an item on Y: opens the menu, moves the cursor to it, shuts the menu, and checks.

    If the item is on Y already nothing is pressed. An item Link does not
    have ends with a problem at once. The cursor is moved with RIGHT or LEFT,
    which step through the items Link owns in inventory order, whichever way
    is shorter. `moves` counts the presses.

    The shovel and the flute share a place in the menu, called "flute". On a
    seed Link can have both, and Y on that place turns it to the other: `levels`
    says which numbers of the place will do.
    """

    timeout = 600

    def __init__(self, item: str, levels: Collection[int] = ()) -> None:
        super().__init__()
        if item not in mm.MENU_ITEMS:
            raise ValueError(f"'{item}' is not an item the menu holds")
        self.item = item
        self.what = f"the {item}"
        self.levels = frozenset(levels)
        self.equipped = False
        self.moves = 0
        self._turns = 0
        self._phase = 0
        self._count = 0
        self._way = Button.RIGHT

    def _steps(self, state: GameState, way: int) -> int:
        """How many presses one way it is from the cursor to the item, over what Link owns."""
        owned = [name for name in mm.MENU_ITEMS if state.inventory.has(name)]
        if state.menu_cursor not in owned or self.item not in owned:
            return 0 if way > 0 else len(owned)
        gap = owned.index(self.item) - owned.index(state.menu_cursor)
        return gap % len(owned) if way > 0 else -gap % len(owned)

    def _right(self, state: GameState) -> bool:
        """Whether the item's place holds what is wanted of it."""
        return not self.levels or state.inventory.level(self.item) in self.levels

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        self._count += 1
        if self._phase == 0:
            if not state.inventory.has(self.item):
                return self._fail(f"Link has no {self.item}")
            on = state.equipped == self.item and self._right(state)
            if on and state.screen is Screen.PLAY:
                self.equipped = True
                return self._finish(state, f"{self.what} is already on Y")
            if not state.can_act:
                self.reason = "waiting to open the menu"
                self._count = 0
                return Button.NONE
            self._phase, self._count = 1, 0
        if self._phase == 1:
            self.reason = "opening the item menu"
            if state.menu_open:
                self._phase, self._count = 2, 0
                self._way = (
                    Button.RIGHT if self._steps(state, 1) <= self._steps(state, -1) else Button.LEFT
                )
            elif self._count > _OPENING:
                return self._fail("the item menu did not open")
            else:
                return Button.START if self._count <= 2 else Button.NONE
        if self._phase == 2:
            if state.menu_cursor == self.item and not self._right(state):
                self.reason = f"turning {self.what}'s place in the menu to the other thing there"
                if self._turns >= _TURNS * _TURN:
                    return self._fail(f"{self.what}'s place in the menu did not turn")
                self._turns += 1
                return Button.Y if self._turns % _TURN in (1, 2) else Button.NONE
            if state.menu_cursor == self.item:
                self._phase, self._count = 3, 0
            else:
                self.reason = f"moving the cursor to {self.what}"
                at = (self._count - 1) % sum(_PRESS)
                if at == 0:
                    self.moves += 1
                    if self.moves > _MOVES:
                        return self._fail(f"the cursor did not get to {self.what}")
                return self._way if at < _PRESS[0] else Button.NONE
        self.reason = "shutting the item menu"
        if self._count <= 2:
            return Button.START
        if self._count > _OPENING:
            return self._fail("the item menu did not shut")
        if not self._let_go(state):
            return Button.NONE
        if state.equipped != self.item:
            return self._fail(f"Y has the {state.equipped}, not {self.what}")
        self.equipped = True
        return self._finish(state, f"put {self.what} on Y")


class Use(Action):
    """Something done with an item. It makes sure Link can use it, and equips it, first."""

    item = ""

    def __init__(self) -> None:
        super().__init__()
        self._equip = Equip(self.item)
        self._checked = False
        self._y = 0

    def _use(self, state: GameState, grid: TileGrid | None) -> Button:
        raise NotImplementedError

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if not self._checked:
            problem = cannot_use(state, self.item)
            if problem:
                return self._fail(problem)
            self._checked = True
        if not self._equip.done:
            buttons = self._equip.update(state, grid)
            self.reason = self._equip.reason
            if self._equip.problem:
                return self._fail(self._equip.problem)
            return buttons
        return self._use(state, grid)

    def _press_y(self) -> Button:
        """Y for two frames, then nothing: call it every frame from the press on."""
        self._y += 1
        return Button.Y if self._y <= 2 else Button.NONE


# --- the lamp ---

_LIGHT = 40  # frames after Y for a torch to count as lit


class LightTorch(Use):
    """Lights a torch with the lamp, or without one the fire rod: stands against it
    facing it and presses Y.

    `lit` says whether it burns, by its own timer or, in a dark room, the room's
    count of burning torches. A torch lit by Link burns for a while and goes out.
    Without magic it ends with a problem before Link moves.
    """

    item = "lamp"

    def __init__(self, torch: Torch, tries: int = 3) -> None:
        super().__init__()
        self.torch = torch
        self.what = "the torch"
        self.lit = False
        self._tries = tries
        self._tried = 0
        self._burning: int | None = None

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if not self._checked and cannot_use(state, "lamp") and not cannot_use(state, "fire_rod"):
            self.item = "fire_rod"
            self._equip = Equip(self.item)
        return super()._act(state, grid)

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        return _sides(self.torch.box, reach, self.torch.layer)

    def _use(self, state: GameState, grid: TileGrid | None) -> Button:
        if self.torch.lit and self._burning is None:
            return self._fail("the torch is already lit")
        walking = self._arrive(state, grid)
        if walking is not None or self.done:
            return walking or Button.NONE
        if self._burning is None:
            self._burning = state.torches_lit
        if self.torch.slot in state.burning or state.torches_lit > self._burning:
            self.lit = True
            return self._finish(state, "lit the torch")
        if self._y == 0 or self._y >= _LIGHT:
            if self._tried >= self._tries:
                return self._fail("the torch did not light")
            self._tried += 1
            self._y = 0
        self.reason = "lighting the torch"
        return self._press_y()


# --- aiming ---

_FLOWN_OVER = frozenset({Terrain.PIT, Terrain.DEEP_WATER, Terrain.SHALLOW_WATER, Terrain.SPIKES})


def clear_line(grid: TileGrid, layer: int, start: Point, end: Point) -> bool:
    """Whether a thing thrown or shot from one point reaches another: no wall on the line."""
    tiles = grid.layers[min(layer, len(grid.layers) - 1)]
    far = max(abs(end[0] - start[0]), abs(end[1] - start[1]))
    for step in range(0, far + 1, 4):
        x = start[0] + (end[0] - start[0]) * step // max(far, 1)
        y = start[1] + (end[1] - start[1]) * step // max(far, 1)
        column, row = (x - grid.x) // TILE, (y - grid.y) // TILE
        if not (0 <= column < grid.width and 0 <= row < grid.height):
            return False
        kind = terrain(tiles[row * grid.width + column])
        if kind.solid and kind not in _FLOWN_OVER:
            return False
    return True


def aim(reach: Reach, target: Box, layer: int, near: int = 24, far: int = 96) -> Spot | None:
    """Where to stand to throw or shoot straight at a box: in line with it, with nothing between.

    The spot is `near` to `far` pixels from the box, on whichever of its four
    sides is quickest to get to.
    """
    x, y, width, height = target
    middle = (x + width // 2, y + height // 2)
    grid = reach.nav.grid
    found: list[Spot] = []
    for facing in Facing:
        dx, dy = VECTOR[facing]
        edge = (width if dx else height) // 2
        for gap in range(near, far + 1, 8):
            away = edge + gap + 8
            # Dead in line is best. A narrow passage may only allow a little to one side.
            for aside in (0, -4, 4, -8, 8):
                px = middle[0] - 8 - dx * away + (aside if dy else 0)
                py = middle[1] - 16 - dy * away + (aside if dx else 0)
                frames = reach.frames_to(px, py, layer)
                if frames is None:
                    continue
                if clear_line(grid, layer, (px + 8, py + 16), middle):
                    cost = frames + gap / 8 + 4 * abs(aside)
                    found.append(Spot((px, py), reach.nav._layer(layer), facing, cost))
                    break
    return min(found, key=lambda spot: spot.frames) if found else None


_PATIENCE = 240  # frames to wait for a target to come where it can be aimed at
_SETTLE = 12  # frames after it has gone before judging what it did
_DUDS = 6  # times Y may bring nothing out before it is given up
_TRAIL = 8  # frames of the target's path kept, to see whether it is crossing the line
_CROSSING = 2  # pixels across the line in that time that count as crossing
_HOLD_FIRE = 90  # frames to wait for it to stop
_IN_LINE = 5  # pixels off the line that still count as in it
_DRIFT = 10  # pixels a target may move off the line before Link lines up again
_FLIGHT = 240  # frames a thrown or shot thing may stay out
_NO_SHOW = 30  # frames after Y without the thing appearing that mean it did not go


class _Aimed(Use):
    """Lines up with a sprite, faces it, presses Y, and watches the thing fly."""

    timeout = 1800
    flies = 0
    """The ancilla the item makes."""
    near, far = 24, 96

    def __init__(self, slot: int, tries: int = 3) -> None:
        super().__init__()
        self.slot = slot
        self.what = "the target"
        self.fired = 0
        self.aiming = False
        """Whether Link is in line with the target, turning to it or waiting to let fly."""
        self._tries = tries
        self._kind: int | None = None
        self._aimed: Point | None = None
        self._blind = 0
        self._held = Button.NONE
        self._trail: list[Point] = []
        self._duds = 0
        self._waited = 0
        self._settle = 0
        self._out = False
        self._flight = 0
        self._health = 0

    def _target(self, state: GameState) -> Sprite | None:
        sprite = state.sprite(self.slot)
        if sprite is None or (self._kind is not None and sprite.kind != self._kind):
            return None
        return sprite

    def _flying(self, state: GameState) -> Ancilla | None:
        return next((thing for thing in state.ancillae if thing.kind == self.flies), None)

    def _watch(self, state: GameState, target: Sprite | None) -> None:
        """Note what the thing in the air has done to the target."""

    def _landed(self, state: GameState, target: Sprite | None) -> Button:
        raise NotImplementedError

    def _use(self, state: GameState, grid: TileGrid | None) -> Button:
        target = self._target(state)
        if self._kind is None:
            if target is None:
                return self._fail(f"there is nothing in slot {self.slot} to aim at")
            self._kind, self.what = target.kind, f"the {target.name}"
            self._health = target.health
        if self._y:  # Y has been pressed: see it out
            self._watch(state, target)
            flying = self._flying(state)
            self._flight += 1
            if flying is not None:
                self._out = True
            elif self._out or self._flight > _NO_SHOW:
                # A hit shows in the target a few frames after the thing has gone.
                self._settle += 1
                if self._out and self._settle < _SETTLE:
                    self.reason = f"seeing what the {self.item} did"
                    return Button.NONE
                went, self._y, self._out, self._flight = self._out, 0, False, 0
                self._settle = 0
                if went:
                    return self._landed(state, target)
                # Nothing came out: Link was hit as he drew, or stood too close. That is
                # not a miss, so it does not use up a try, but it cannot go on for ever.
                self.fired -= 1
                self._duds += 1
                if self._duds >= _DUDS:
                    return self._fail(f"the {self.item} did not go")
                self._navigator = None
                return Button.NONE
            if self._flight > _FLIGHT:
                return self._fail(f"the {self.item} did not come down")
            self.reason = f"watching the {self.item}"
            return self._press_y()
        if target is None:
            return self._fail(f"{self.what} has gone")
        if grid is None or not state.can_act:
            self.reason = "waiting until Link can move"
            return Button.NONE
        link = state.link
        x, y, width, height = target.box
        middle = (x + width // 2, y + height // 2)
        self._trail = [*self._trail[-(_TRAIL - 1) :], middle]
        self.aiming = False
        facing = self._in_line(state, grid, target)
        if facing is None:
            facing = self._line_up(state, grid, target, middle)
            if facing is None:
                return self._held
        self.aiming = True
        # Something walking across the line will have left it by the time the shot gets there.
        axis = 1 if VECTOR[facing][0] else 0
        crossing = abs(self._trail[-1][axis] - self._trail[0][axis]) > _CROSSING
        if crossing and self._waited < _HOLD_FIRE:
            self._waited += 1
            self.reason = f"waiting for {self.what} to stop crossing"
            return Button.NONE
        self._waited = 0
        if link.facing is not facing:
            if self._turner is None or self._turner.done or self._turner.facing is not facing:
                self._turner = Turner(facing)
            self.reason = f"turning to face {self.what}"
            return self._turner.update(state)
        if target.guarded and target.hostile:
            # An eyegore with its eye shut: anything that hits it now is wasted.
            # Facing it, Link lets fly the moment it opens. A pickup has the same
            # flag set, but the boomerang fetches it all the same.
            self.reason = f"waiting for {self.what} to open its eye"
            return Button.NONE
        self.fired += 1
        self._navigator = None
        self.reason = f"using the {self.item} on {self.what}"
        return self._press_y()

    def _in_line(self, state: GameState, grid: TileGrid, target: Sprite) -> Facing | None:
        """The way to face to hit the target from where Link stands, if he is in line now."""
        link = state.link
        x, y, width, height = target.box
        middle = (x + width // 2, y + height // 2)
        across, down = middle[0] - link.x - 8, middle[1] - link.y - 16
        for off, along, edge, ways in (
            (down, across, width // 2, (Facing.LEFT, Facing.RIGHT)),
            (across, down, height // 2, (Facing.UP, Facing.DOWN)),
        ):
            gap = abs(along) - edge - 8
            near = abs(off) <= _IN_LINE and self.near - 8 <= gap <= self.far + 16
            here = (link.x + 8, link.y + 16)
            if near and clear_line(grid, min(link.layer, 1), here, middle):
                return ways[along > 0]
        return None

    def _line_up(
        self, state: GameState, grid: TileGrid, target: Sprite, middle: Point
    ) -> Facing | None:
        """Walk to a place in line with the target. Gives the way to face once Link is there."""
        link = state.link
        self._held = Button.NONE
        if self._navigator is None or self._aimed is None or _off(self._aimed, middle) > _DRIFT:
            reach = plain_grid(grid).reach((link.x, link.y, link.layer))
            spot = aim(reach, target.box, min(link.layer, 1), self.near, self.far)
            if spot is None:
                # A target that walks about may come into line; give it a few seconds.
                self._blind += 1
                self._navigator = None
                if self._blind > _PATIENCE:
                    self._fail(f"nowhere to aim at {self.what} from")
                else:
                    self.reason = f"waiting for a line to {self.what}"
                return None
            self._blind = 0
            self._spot, self._aimed = spot, middle
            self._navigator = Navigator(spot.point, spot.layer, tolerance=2)
        assert self._spot is not None
        if not self._navigator.done:
            self._held = self._navigator.update(state, grid)
            self.reread = self._navigator.reread
            self.reason = f"lining up with {self.what}"
            if not self._navigator.done:
                return None
            self._held = Button.NONE
            if self._navigator.outcome is not Outcome.ARRIVED:
                why = self._navigator.reason
                self._navigator = None
                self._fail(f"did not get in line with {self.what}: {why}")
                return None
        return self._spot.facing


def _off(a: Point, b: Point) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


# --- the boomerang ---


class Throw(_Aimed):
    """Throws the boomerang at a sprite, and waits for it to come back.

    At an enemy, `stunned` says whether it was stunned. At a pickup, `caught`
    says whether the boomerang brought it in, and `got` what it gave.
    """

    item = "boomerang"
    flies = BOOMERANG
    near, far = 24, 88

    def __init__(self, slot: int, tries: int = 3) -> None:
        super().__init__(slot, tries)
        self.stunned = False
        self.caught = False
        self._pickup = False

    def _watch(self, state: GameState, target: Sprite | None) -> None:
        if target is not None:
            self._pickup = self._pickup or target.pickup
            if target.state == mm.SPRITE_STUNNED:
                self.stunned = True

    def _landed(self, state: GameState, target: Sprite | None) -> Button:
        self._watch(state, target)
        if self._pickup:
            self.caught = target is None or not target.alive
            if self.caught:
                return self._finish(state, f"the boomerang brought {self.what} in")
        elif self.stunned:
            return self._finish(state, f"stunned {self.what}")
        if self.fired >= self._tries:
            return self._fail(f"the boomerang missed {self.what}", state)
        self._navigator = None  # line up again and throw again
        return Button.NONE


# --- the bow ---


class Shoot(_Aimed):
    """Shoots an arrow at a sprite along a row or a column.

    `hit` says whether the arrow hurt it, and `killed` whether that was the
    end of it. `got` shows the arrow spent. One arrow is shot for each try,
    up to `tries`, until one hits.
    """

    item = "bow"
    flies = ARROW
    near, far = 24, 96

    def __init__(self, slot: int, tries: int = 3) -> None:
        super().__init__(slot, tries)
        self.hit = False
        self.killed = False

    def _watch(self, state: GameState, target: Sprite | None) -> None:
        if target is None or target.dying:
            self.hit = self.killed = True
        elif target.health < self._health:
            self.hit = True

    def _landed(self, state: GameState, target: Sprite | None) -> Button:
        self._watch(state, target)
        if self.hit:
            end = "killed" if self.killed else "hit"
            return self._finish(state, f"{end} {self.what} with an arrow")
        if self.fired >= self._tries:
            return self._fail(f"{self.fired} arrows missed {self.what}", state)
        problem = cannot_use(state, self.item)
        if problem:
            return self._fail(problem)
        self._navigator = None
        return Button.NONE


# --- bombs ---

_THROW = 20  # frames given to each try at throwing it
_PICK_UP = 24  # frames from A until the bomb is over his head, or has left his hands
_FUSE = 300  # frames a bomb may take to go off before it is given up
_BLAST = 56  # pixels from a bomb that are safe


class Bomb(Use):
    """Puts a bomb down, gets clear, and waits for it to go off.

    With `at`, Link walks there first. With `throw`, he picks the bomb up
    again, faces that way and throws it before getting clear. `placed` is
    where the bomb was put, `hurt` the health the blast cost him, and `got`
    shows the bomb spent.
    """

    item = "bombs"

    def __init__(self, at: Point | None = None, throw: Facing | None = None) -> None:
        super().__init__()
        self.at = at
        self.throw = throw
        self.what = "the bomb"
        self.placed: Point | None = None
        self.thrown = False
        self.hurt = 0
        self._phase = 0
        self._count = 0
        self._health = 0
        self._walk: Navigator | None = None

    def _bomb(self, state: GameState) -> Ancilla | None:
        return next((thing for thing in state.ancillae if thing.kind == BOMB), None)

    def _use(self, state: GameState, grid: TileGrid | None) -> Button:
        link = state.link
        bomb = self._bomb(state)
        self._count += 1
        if self._phase == 0:  # go to where it is wanted
            if self.at is not None:
                if self._walk is None:
                    self._walk = Navigator(self.at, tolerance=2)
                if not self._walk.done:
                    self.reason = "going to where the bomb is wanted"
                    buttons = self._walk.update(state, grid)
                    if not self._walk.done:
                        return buttons
                    if self._walk.outcome is not Outcome.ARRIVED:
                        return self._fail(f"did not get there: {self._walk.reason}")
            if not state.can_act:
                return Button.NONE
            self._phase, self._count, self._health = 1, 1, link.health
        if self._phase == 1:  # put it down
            self.reason = "putting a bomb down"
            if bomb is not None:
                self.placed = (bomb.position.x, bomb.position.y)
                self._phase, self._count, self._walk = (2 if self.throw is not None else 4), 0, None
                return Button.NONE
            if self._count > _NO_SHOW:
                return self._fail("no bomb came out")
            return Button.Y if self._count <= 2 else Button.NONE
        if bomb is None and self._phase < 5:
            self._phase = 5
        if self._phase == 2:  # pick it up again
            self.reason = "picking the bomb up"
            if self._count <= 2:
                return Button.A
            if self._count < _PICK_UP:
                return Button.NONE
            if not state.carrying:
                # Against a wall or a chest A does something else. Leave the bomb where it is.
                self._phase, self._count, self._walk = 4, 0, None
            else:
                self._phase, self._count = 3, 0
        if self._phase == 3:  # face the way and throw
            assert self.throw is not None
            if link.facing is not self.throw and state.carrying:
                self.reason = f"turning to throw {self.throw.name.lower()}"
                self._count = 0
                return BUTTON[self.throw]  # a step that way turns him, bomb and all
            self.reason = f"throwing the bomb {self.throw.name.lower()}"
            # Straight after the turn A is not taken, so there is a pause, and a second try.
            if state.carrying and self._count < 3 * _THROW:
                return Button.A if 6 <= self._count % _THROW < 8 else Button.NONE
            self.thrown = not state.carrying
            self._phase, self._count, self._walk = 4, 0, None
        if self._phase == 4:  # get clear
            assert bomb is not None
            self.reason = "getting clear of the bomb"
            at = (bomb.position.x, bomb.position.y)
            if self._count > _FUSE:
                return self._fail("the bomb did not go off")
            if grid is None or not state.can_act:
                return Button.NONE
            if self._walk is None or self._count % 30 == 0:
                goal = _clear_of(grid, state, at)
                if goal is None:
                    self._walk = None
                    return Button.NONE
                if self._walk is None or self._walk.goal != goal:
                    self._walk = Navigator(goal, tolerance=3)
            if self._walk.done:
                return Button.NONE
            return self._walk.update(state, grid)
        # The bomb has gone: wait for Link to be his own again, and count the cost.
        self.reason = "waiting for the blast to be over"
        if not self._let_go(state):
            return Button.NONE
        self.hurt = max(self._health - link.health, 0)
        return self._finish(state, "the bomb went off" + (" and hurt Link" if self.hurt else ""))


_CAPE_TRY = 60  # frames between presses of Y: it does nothing while the smoke clears
_CAPE_TRIES = 4


class Cloak(Use):
    """Puts the magic cape on, standing at `at`: to go through the lightning across
    the door of Agahnim's tower. It stays on, and drains magic, until Y is pressed
    again, which `journey.Traveller` sees to once Link is through."""

    item = "cape"

    def __init__(self, at: Point, facing: Facing = Facing.UP) -> None:
        super().__init__()
        self.at = at
        self.facing = facing
        self.what = "the place to put the cape on"
        self._pressed = 0

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        return reach.spot_at(self.at, state.link.layer, self.facing)

    def _use(self, state: GameState, grid: TileGrid | None) -> Button:
        if state.cloaked:
            return self._finish(state, "put the cape on")
        if not self._pressed:
            walking = self._arrive(state, grid)
            if walking is not None or self.done:
                return walking or Button.NONE
        self._pressed += 1
        if self._pressed > _CAPE_TRY * _CAPE_TRIES:
            return self._fail("the cape did not go on")
        self.reason = "putting the cape on"
        return Button.Y if (self._pressed - 1) % _CAPE_TRY < 2 else Button.NONE


_CAST = 60  # frames after Y for a medallion to show it is being used


class Cast(Use):
    """Uses a medallion where Link stands, and waits for it to be over. Bombos
    kills what is in the picture: both ball-and-chain troopers at once in the
    first room of Agahnim's tower, where the sword took five hearts to do it.
    Quake makes blobs of them, which are still to be killed."""

    timeout = 1500

    def __init__(self, medallion: str = "bombos") -> None:
        self.item = medallion
        super().__init__()
        self.what = f"the {medallion}"
        self._cast = False
        self._over = 0

    def _use(self, state: GameState, grid: TileGrid | None) -> Button:
        if state.screen is Screen.CUTSCENE:
            self._cast = True
            self.reason = f"using {self.what}"
            return Button.NONE
        if self._cast:
            # What it killed is still falling for a while after.
            self.reason = f"waiting for what {self.what} hit"
            self._over = 0 if any(sprite.dying for sprite in state.sprites) else self._over + 1
            if self._over >= _CAST and self._let_go(state):
                return self._finish(state, f"used {self.what}")
            return Button.NONE
        if self._y > _CAST:
            return self._fail(f"{self.what} did nothing")
        if self._y == 0 and not state.can_act:
            return Button.NONE
        return self._press_y()


_COMES_UP = 90  # frames after Y for what was buried to show
_LIES = 8  # frames it has kept still once it has landed


class Dig(Use):
    """Digs something up with the shovel, and walks onto it.

    Link stands at `at` facing `facing`, which has to be worked out in the game:
    the shovel turns over one 16-pixel block a little ahead of him. What comes
    up flies out and lands beside him. `up` says whether anything did.
    """

    item = "flute"  # the shovel shares the flute's place in the menu
    timeout = 1500

    def __init__(self, at: Point, facing: Facing) -> None:
        super().__init__()
        self._equip = Equip(self.item, (mm.SHOVEL,))
        self.at = at
        self.facing = facing
        self.what = "the place to dig"
        self.up = False
        self._waited = 0
        self._still = 0
        self._seen: Point | None = None
        self._walk: Navigator | None = None
        self._there: set[int] = set()
        self._pick: Collect | None = None

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        return reach.spot_at(self.at, state.link.layer, self.facing)

    def _use(self, state: GameState, grid: TileGrid | None) -> Button:
        if self._y == 0:
            self._there = {one.slot for one in state.pickups}
        # On a seed what comes up is a pickup, which flies into Link's hands or lands.
        loose = next((one for one in state.pickups if one.slot not in self._there), None)
        if loose is not None and self._pick is None:
            self.up = True
            self._pick = Collect(loose.slot)
        if self._pick is not None:
            buttons = self._pick.update(state, grid)
            self.reread, self.reason = self._pick.reread, self._pick.reason
            if self._pick.problem:
                return self._fail(self._pick.problem, state)
            return self._finish(state, "dug it up") if self._pick.done else buttons
        thing = next((one for one in state.ancillae if one.kind == DUG_UP), None)
        if thing is None and self.up:
            if state.screen is Screen.DIALOG:
                self.reason = "pressing past a text box"
                return self._tap()
            self.reason = "taking what was dug up"
            return self._finish(state, "dug it up") if self._let_go(state) else Button.NONE
        if thing is None:
            if self._y == 0:
                walking = self._arrive(state, grid)
                if walking is not None or self.done:
                    return walking or Button.NONE
            self.reason = "digging"
            if self._y > _COMES_UP:
                return self._fail("dug, and nothing came up", state)
            return self._press_y()
        self.up = True
        at = (thing.position.x, thing.position.y)
        self._still = self._still + 1 if at == self._seen else 0
        self._seen = at
        if self._walk is None and (self._still < _LIES or not state.can_act or grid is None):
            self.reason = "waiting for what was dug up to land"
            return Button.NONE
        if self._walk is None:
            if grid is None:
                return Button.NONE
            # It can land against a wall, where Link cannot stand right on it. He
            # takes it from 7 pixels to either side, 11 above and 3 below: measured.
            link = state.link
            reach = plain_grid(grid).reach((link.x, link.y, link.layer))
            near = sorted(
                ((dx, dy) for dx in range(-5, 6) for dy in range(-9, 2)),
                key=lambda by: abs(by[0]) + abs(by[1] + 4),
            )
            spots = ((at[0] + dx, at[1] + dy) for dx, dy in near)
            layer = min(link.layer, 1)
            spot = next((one for one in spots if reach.frames_to(*one, layer) is not None), None)
            if spot is None:
                return self._fail("no way to what was dug up", state)
            self._walk = Navigator(spot, tolerance=2)
        self.reason = "going to what was dug up"
        buttons = self._walk.update(state, grid)
        if self._walk.done and self._waited > _COMES_UP:
            return self._fail("could not pick up what was dug up", state)
        self._waited += self._walk.done
        return buttons


# --- the flute ---

WEATHERVANE = (480, 1960)
"""Where Link stands in Kakariko to wake the bird. The game asks that he be within
some 40 pixels of the weathervane."""
STOPS = 8  # on the flute's map
_CALLS = 420  # frames from Y to the map, or to the bird starting out of the weathervane
_WAKES = 1800  # frames that then takes: 1291 when measured
_LANDS = 900  # frames from picking a stop to being put down: about 125 when measured
_ON_MAP = 60  # frames the map is up before it is asked for a stop


class _Play(Action):
    """Plays the flute, which has a place in the menu with the shovel."""

    def __init__(self) -> None:
        super().__init__()
        self._equip = Equip("flute", (mm.FLUTE, mm.FLUTE_BIRD))
        self._y = 0
        self._called = False

    def _ready(self, state: GameState, grid: TileGrid | None, level: int) -> Button | None:
        """Get the flute on Y. None once it is."""
        if state.inventory.flute < level:
            return self._fail("Link has no flute" + " that calls the bird" * (level > mm.FLUTE))
        if self._equip.done:
            return None
        buttons = self._equip.update(state, grid)
        self.reason = self._equip.reason
        return self._fail(self._equip.problem) if self._equip.problem else buttons

    def _blow(self) -> Button:
        self._y += 1
        return Button.Y if self._y <= 2 else Button.NONE


class WakeBird(_Play):
    """Plays the flute by Kakariko's weathervane, which frees the bird in it. From
    then on the flute calls it, wherever Link is outdoors in the Light World."""

    timeout = 4800

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        return reach.spot_at(WEATHERVANE, state.link.layer, Facing.UP)

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if state.inventory.flute == mm.FLUTE_BIRD:
            self.reason = "watching the bird go"
            done = self._let_go(state)
            return self._finish(state, "woke the bird") if done else Button.NONE
        if self._y == 0:
            buttons = self._ready(state, grid, mm.FLUTE)
            if buttons is None:
                buttons = self._arrive(state, grid)
            if buttons is not None or self.done:
                return buttons or Button.NONE
        self.reason = "playing the flute to the weathervane"
        self._called = self._called or not state.can_act
        if self._y > (_WAKES if self._called else _CALLS):
            return self._fail("the flute did not wake the bird", state)
        return self._blow()


class Fly(_Play):
    """Calls the bird with the flute, and picks one of its eight stops on the map
    it shows. It is done when Link has been put down there."""

    timeout = 2400

    def __init__(self, stop: int) -> None:
        super().__init__()
        if stop not in range(STOPS):
            raise ValueError(f"the bird has no stop {stop}")
        self.stop = stop
        self.flying = False
        """Whether a stop has been picked."""
        self._map = 0
        self._landing = 0

    @property
    def called(self) -> bool:
        """Whether the flute has been played, and the map is up or on its way."""
        return self._y > 0 and not self.done

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if self.flying:
            self.reason = f"flying to stop {self.stop + 1}"
            self._landing += 1
            if self._landing > _LANDS:
                return self._fail("the bird did not put Link down")
            if self._landing <= _PRESS[0]:
                return Button.A
            # The map goes away before the bird comes for him.
            if state.screen is Screen.MAP:
                return Button.NONE
            done = self._let_go(state)
            return self._finish(state, "put down by the bird") if done else Button.NONE
        if state.screen is Screen.MAP:
            self._map += 1
            self.reason = f"picking stop {self.stop + 1} on the map"
            if self._map < _ON_MAP:
                return Button.NONE
            at = (self._map - _ON_MAP) % _TURN
            # With the wrong stop picked he still has to be let off the map somewhere.
            late = self._map > _ON_MAP + 2 * STOPS * _TURN
            if (state.flute_stop == self.stop or late) and at == 0:
                self.flying = True
                return Button.NONE
            if state.flute_stop == self.stop:
                return Button.NONE  # it moves on the press's first frame
            way = Button.RIGHT if self.stop > state.flute_stop else Button.LEFT
            return way if at < _PRESS[0] else Button.NONE
        if self._y == 0:
            if state.is_indoors or state.location.screen >= 0x40:
                return self._fail("the bird comes only outdoors in the Light World")
            if state.link.swimming:
                return self._fail("Link cannot play the flute in the water")
            buttons = self._ready(state, grid, mm.FLUTE_BIRD)
            if buttons is not None or self.done:
                return buttons or Button.NONE
            if not state.can_act:
                self.reason = "waiting to play"
                return Button.NONE
        self.reason = "calling the bird"
        if self._y > _CALLS:
            return self._fail("the bird did not come")
        return self._blow()


def _clear_of(grid: TileGrid, state: GameState, bomb: Point) -> Point | None:
    """The quickest place to walk to that is out of a bomb's blast."""
    link = state.link
    reach = plain_grid(grid).reach((link.x, link.y, link.layer))
    layer = min(link.layer, 1)
    best: tuple[float, Point] | None = None
    for dx in range(-112, 113, 16):
        for dy in range(-112, 113, 16):
            x, y = (link.x + dx) // 8 * 8, (link.y + dy) // 8 * 8
            apart = max(abs(x + 8 - bomb[0] - 8), abs(y + 16 - bomb[1] - 8))
            if apart < _BLAST:
                continue
            frames = reach.frames_to(x, y, layer)
            if frames is not None and (best is None or frames < best[0]):
                best = (frames, (x, y))
    return best[1] if best else None


__all__ = [
    "ITEMS",
    "Bomb",
    "Cast",
    "Cloak",
    "Dig",
    "Equip",
    "Item",
    "LightTorch",
    "Shoot",
    "Throw",
    "Use",
    "aim",
    "cannot_use",
    "clear_line",
    "register",
]


# --- walls that open ---

_RUNWAY = 56  # pixels from a wall Link stands to dash into it
_REV = 90  # frames A may be held before he must be running
_OPENS = 60  # frames given a wall to open after the blast or the bonk
_FAR_SIDE = 128  # pixels beyond a door to look for its wall's far face
_INTO = {
    Side.NORTH: Facing.UP,
    Side.SOUTH: Facing.DOWN,
    Side.WEST: Facing.LEFT,
    Side.EAST: Facing.RIGHT,
}


def can_dash(state: GameState) -> bool:
    """Whether Link can run: he has the boots. The game gives him the run with them
    (bit 04 of `abilities`), so a test that writes the boots in writes that too."""
    return state.inventory.has("boots")


class BreakWall(Action):
    """Opens a wall that gives way to a bomb or a dash: a door of the room that
    is a bombable or a dash wall. A dash wall he runs into with the boots;
    without them, with bombs, he bombs it from the room's side. A bombable wall
    only a bomb opens. `opened` says whether
    the game shows the door open at the end.

    A dash is lined up so that his body meets the doorway: he stands `_RUNWAY`
    pixels out, and 8 above the middle of a wall on the left or right (his
    position is the top of his sprite). Only the room's left wall has been
    tried in the game (docs/items.md). A bomb is put down by the middle of the
    wall, or as near it as Link fits.
    """

    timeout = 2400

    def __init__(self, door: Door) -> None:
        super().__init__()
        self.door = door
        self.what = f"the {door.kind.value} on the {door.side.name.lower()} side"
        self.opened = False
        self.dash: bool | None = None
        """Whether it was run into (True) or bombed (False), once that is chosen."""
        self._bomb: Bomb | None = None
        self._doors = 0
        self._ran = False
        self._waited = 0

    def _out(self, far: int) -> Point:
        """A point `far` pixels out from the middle of the wall, into the room."""
        x, y = self.door.position.x, self.door.position.y
        dx, dy = VECTOR[_INTO[self.door.side]]
        return x - dx * far, y - dy * far

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        x, y = self._out(_RUNWAY)
        if self.door.side in (Side.WEST, Side.EAST):
            y -= 8
        else:
            x -= 8
        frames = reach.frames_to(x, y, self.door.layer)
        if frames is None:
            return None
        return Spot((x, y), self.door.layer, _INTO[self.door.side], frames)

    def _no_runway(self, state: GameState, grid: TileGrid | None) -> bool:
        """Whether there is nowhere Link can reach to run into the wall from: the floor
        below the wall in Kakariko's well is too short. Then a bomb does it."""
        if grid is None:
            return False
        link = state.link
        reach = plain_grid(grid).reach((link.x, link.y, link.layer))
        return self._choose(reach, state) is None

    def _bomb_spot(self, state: GameState, grid: TileGrid) -> Point:
        """Where Link stands to put the bomb down: by the middle of the wall, or a
        little nearer it or further out, or else a little to one side, where he
        fits. In Kakariko's well the floor below the wall is too short for him.
        In the chicken house the wall is bombed from the far side of the door,
        from the room Link comes in by."""
        link = state.link
        reach = plain_grid(grid).reach((link.x, link.y, link.layer))
        across = self.door.side in (Side.NORTH, Side.SOUTH)
        # The room's side of the wall first, then the far side: a door between two
        # rooms is the second room's, and its wall is thick.
        for fars in ((8, 16, 24), range(-16, -_FAR_SIDE, -8)):
            for shift in (0, -8, 8):  # in line with the wall first: a bomb to one side misses
                for far in fars:
                    x, y = self._out(far)
                    x, y = (x + shift, y) if across else (x, y + shift)
                    if reach.frames_to(x, y, self.door.layer) is not None:
                        return x, y
        return self._out(16)

    def _opened(self, state: GameState) -> Button | None:
        """Finish once the door shows open and the game has let go of Link."""
        if state.room.doors_opened == self._doors:
            return None
        if self._let_go(state):
            self.opened = True
            self.reread = True
            return self._finish(state, f"opened {self.what}")
        self.reason = f"waiting for {self.what} to open"
        return Button.NONE

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if self.dash is None:
            if self.door.open:
                return self._fail(f"{self.what} is already open")
            if self.door.kind not in (DoorKind.BOMBABLE, DoorKind.DASH):
                return self._fail(f"a {self.door.kind.value} door does not give way")
            self._doors = state.room.doors_opened
            bombs = state.inventory.level("bombs") > 0
            # A bombable wall gives way only to a bomb: in Blind's hideout Link ran
            # into one with the boots again and again, and it held (issue 88).
            runs = can_dash(state) and self.door.kind is DoorKind.DASH
            if runs and bombs and grid is None:
                self.reason = "waiting to look round"
                return Button.NONE
            if runs and not (bombs and self._no_runway(state, grid)):
                self.dash = True
            elif bombs:
                if grid is None:
                    self.reason = "waiting to look round"
                    return Button.NONE
                self.dash = False
                self._bomb = Bomb(at=self._bomb_spot(state, grid))
            elif self.door.kind is DoorKind.BOMBABLE:
                return self._fail(f"{self.what} needs bombs, and Link has none")
            else:
                return self._fail(f"{self.what} needs bombs or the boots, and Link has neither")
        done = self._opened(state)
        if done is not None:
            return done
        if self._bomb is not None:
            return self._blast(state, grid)
        walking = self._arrive(state, grid)
        if walking is not None or self.done:
            return walking or Button.NONE
        if state.link.dashing:
            self._ran = True
            self.reason = f"running into {self.what}"
            return Button.A
        if self._ran:
            # He has hit something and stopped. Give the wall a moment to show it gave way.
            self._waited += 1
            if self._waited > _OPENS:
                return self._fail(f"ran into {self.what}, and it did not open")
            self.reason = f"waiting for {self.what} to open"
            return Button.NONE
        self._waited += 1
        if self._waited > _REV:
            return self._fail("Link did not start to run")
        self.reason = "holding A to run"
        return Button.A

    def _blast(self, state: GameState, grid: TileGrid | None) -> Button:
        assert self._bomb is not None
        if not self._bomb.done:
            buttons = self._bomb.update(state, grid)
            self.reason = self._bomb.reason
            if self._bomb.done and self._bomb.problem:
                return self._fail(self._bomb.problem, state)
            return buttons
        self._waited += 1
        if self._waited > _OPENS:
            return self._fail(f"the bomb went off, and {self.what} did not open", state)
        self.reason = f"waiting for {self.what} to open"
        return Button.NONE


_AHEAD = 32  # pixels past the runway that rocks to dash into are looked for
_FALLS = 240  # frames given a treetop to come down after the bonk: its leaves blow about first
DASH_ITEM = (
    mm.DASH_ITEM
)  # the sprite a run knocks down: the treetop over the lumberjacks' hole, a key


_HOP_START = 90  # frames of walking on before a hop that has not left the ground fails
_HOP_LAND = 120  # frames in the air before one that has not come down fails


class Hop(Action):
    """Hops off a ledge: Link stands at `at` facing `facing`, and walks on until he
    has been in the air and has come down. For a ledge the pathfinding does not
    take for one (`world.Hopping`)."""

    timeout = 900

    def __init__(self, at: Point, facing: Facing) -> None:
        super().__init__()
        self.at = at
        self.facing = facing
        self.what = "the ledge"
        self._flying = False
        self._walked = 0

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        return reach.spot_at(self.at, state.link.layer, self.facing)

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        walking = self._arrive(state, grid)
        if walking is not None or self.done:
            return walking or Button.NONE
        self._walked += 1
        if state.link.height > 0:
            self._flying = True
        elif self._flying and state.can_act:
            self.reread = True
            return self._finish(state, "hopped off the ledge")
        if not self._flying and self._walked > _HOP_START:
            return self._fail("Link did not hop off the ledge")
        if self._walked > _HOP_START + _HOP_LAND:
            return self._fail("Link did not come down off the ledge")
        self.reason = "hopping off the ledge"
        return BUTTON[self.facing]


_STOPPED = 3  # frames Link has not moved in that mean he is up against something
_UP_TO = 60  # frames to walk up to it at most
_HOOKED = 150  # frames a hookshot takes to fly, bite and pull Link over
_PULLED = 24  # pixels Link has moved by when it did pull him
_POUNDED = 40  # frames a blow of the hammer takes
_BLOWS = 3


class _Against(Use):
    """An item used at what Link stands up against: he goes to `at`, walks on
    `facing` until he moves no further, and presses Y. So `at` can be a spot the
    pathfinding knows, short of an edge it keeps him clear of."""

    timeout = 1200

    def __init__(self, at: Point, facing: Facing) -> None:
        super().__init__()
        self.at = at
        self.facing = facing
        self._last: Point | None = None
        self._still = 0
        self._walked = 0

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        return reach.spot_at(self.at, state.link.layer, self.facing)

    def _up_to(self, state: GameState, grid: TileGrid | None) -> Button | None:
        """Get Link up against it. None once he is and Y can be pressed."""
        if self._walked == 0:
            walking = self._arrive(state, grid)
            if walking is not None or self.done:
                return walking or Button.NONE
        if self._still < _STOPPED and self._walked < _UP_TO:
            here = (state.link.x, state.link.y)
            self._still = self._still + 1 if here == self._last else 0
            self._last = here
            self._walked += 1
            self.reason = f"walking up to {self.what}"
            return BUTTON[self.facing]
        return None

    def _again(self) -> None:
        """Walk to it and press Y once more."""
        self._y = self._walked = self._still = 0
        self._last = self._spot = None


class Hook(_Against):
    """Shoots the hookshot across a gap and is pulled over it. Whether it bit is
    told by where Link is after: a shot at nothing leaves him where he was."""

    item = "hookshot"

    def __init__(self, at: Point, facing: Facing, tries: int = 3) -> None:
        super().__init__(at, facing)
        self.what = "the edge to shoot the hookshot from"
        self._tries = tries
        self._shots = 0
        self._from: Point | None = None

    def _use(self, state: GameState, grid: TileGrid | None) -> Button:
        if self._y == 0:
            walking = self._up_to(state, grid)
            if walking is not None:
                return walking
            if not state.can_act:
                return Button.NONE
            self._from = (state.link.x, state.link.y)
        assert self._from is not None
        far = abs(state.link.x - self._from[0]) + abs(state.link.y - self._from[1])
        if far >= _PULLED and state.can_act:
            self.reread = True
            return self._finish(state, "crossed with the hookshot")
        self.reason = "crossing with the hookshot"
        if self._y >= _HOOKED:
            self._shots += 1
            if self._shots >= self._tries:
                return self._fail("the hookshot did not pull Link over")
            self._again()
            return Button.NONE
        return self._press_y()


class Pound(_Against):
    """Pounds a hammer peg down, so Link can walk over it. The pegs are up again
    whenever the screen is come back to."""

    item = "hammer"

    def __init__(self, at: Point, facing: Facing) -> None:
        super().__init__(at, facing)
        self.what = "the peg"
        self._blows = 0

    def _up(self, grid: TileGrid, layer: int) -> bool:
        """Whether anything stands on the block Link walks into from `at`."""
        dx, dy = VECTOR[self.facing]
        x, y = self.at[0] + 8, self.at[1] + 16
        return any(
            grid.covers(x + dx * far, y + dy * far)
            and grid.terrain_at(x + dx * far, y + dy * far, layer).solid
            for far in (12, 20)
        )

    def _ahead(self, state: GameState, grid: TileGrid) -> bool:
        """Whether a peg is still up right in front of Link."""
        dx, dy = VECTOR[self.facing]
        x, y = state.link.x + 8 + dx * 12, state.link.y + 16 + dy * 12
        # A room's pegs have a type of their own. The overworld's have a wall's.
        return grid.terrain_at(x, y, state.link.layer) in (Terrain.MOVABLE, Terrain.WALL)

    def _use(self, state: GameState, grid: TileGrid | None) -> Button:
        if self._y == 0 and self._walked == 0 and grid is not None:
            off = max(abs(state.link.x - self.at[0]), abs(state.link.y - self.at[1]))
            if off <= 2 and state.can_act and not self._up(grid, state.link.layer):
                return self._finish(state, "the peg is down already")
        if self._y == 0:
            walking = self._up_to(state, grid)
            if walking is not None:
                return walking
        self.reason = "pounding the peg down"
        if self._y < _POUNDED:
            self.reread = self._y == _POUNDED - 1
            return self._press_y()
        if grid is None or not state.can_act:
            return Button.NONE
        if not self._ahead(state, grid):
            self.reread = True
            return self._finish(state, "pounded the peg down")
        self._blows += 1
        if self._blows >= _BLOWS:
            return self._fail("the peg did not go down")
        self._again()
        return Button.NONE


_ANSWERS = 60  # frames after Y for the tablet to say something
_ASIDE = 20  # frames Link can move for after a prayer before it is taken to be over
_GIVES = 600  # frames after that for it to give what it has


class Read(_Against):
    """Reads a stone tablet with the book. With a raised sword it gives what it
    has; without one it only shows it, and this ends with a problem."""

    item = "book"
    timeout = 2400

    def __init__(self, at: Point, facing: Facing = Facing.UP) -> None:
        super().__init__(at, facing)
        self.what = "the tablet"
        self.given = False
        self._answered = False

    def _use(self, state: GameState, grid: TileGrid | None) -> Button:
        if self._y == 0:
            walking = self._up_to(state, grid)
            if walking is not None:
                return walking
        self.reason = "reading the tablet"
        if any(thing.kind == mm.ITEM_RECEIPT for thing in state.ancillae):
            self.given = True
        if state.screen in (Screen.DIALOG, Screen.CUTSCENE):
            self._answered = True  # a seed's tablet says nothing, and plays its scene at once
        if state.screen is Screen.DIALOG:
            self._y += 1
            return self._tap()
        if self.given:
            self.reason = "taking what the tablet gives"
            done = self._let_go(state)
            return self._finish(state, "read the tablet") if done else Button.NONE
        if self._answered and state.can_act:
            return self._fail("the tablet gave nothing: it takes a raised sword", state)
        if self._y > (_GIVES if self._answered else _ANSWERS):
            return self._fail("the tablet did not answer", state)
        return self._press_y()


class Pray(_Against):
    """Prays with the book before the Desert Palace's stone, which has the statues
    before its door walk aside. They are back whenever the screen is come back to."""

    item = "book"
    timeout = 3000

    def __init__(self, at: Point, facing: Facing = Facing.UP) -> None:
        super().__init__(at, facing)
        self.what = "the stone to pray at"
        self._answered = False
        self._free = 0

    def _use(self, state: GameState, grid: TileGrid | None) -> Button:
        if self._y == 0:
            walking = self._up_to(state, grid)
            if walking is not None:
                return walking
        self.reason = "praying"
        if state.screen in (Screen.DIALOG, Screen.CUTSCENE):
            self._answered = True
            self._y += 1
            return self._tap()
        if self._answered:
            self.reason = "waiting for the statues to walk aside"
            self._free = self._free + 1 if state.can_act else 0
            if self._free >= _ASIDE:
                self.reread = True
                return self._finish(state, "prayed, and the statues walked aside")
            return Button.NONE
        if self._y > _ANSWERS:
            return self._fail("nothing answered the prayer", state)
        return self._press_y()


class KnockDown(Action):
    """Runs into the pillar or shelf an item stands on, and takes what comes down.

    Link stands at `at` and runs `facing`, as for `Bonk`. One that is down already
    is only walked to. It needs the boots."""

    timeout = 2400

    def __init__(self, at: Point, facing: Facing) -> None:
        super().__init__()
        self.what = "the item up there"
        self._bonk = Bonk(at, facing)
        self._take: Collect | None = None

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if self._take is None:
            if not self._bonk.done:
                buttons = self._bonk.update(state, grid)
                self.reread, self.reason = self._bonk.reread, self._bonk.reason
                return buttons
            if self._bonk.problem:
                return self._fail(self._bonk.problem, state)
            item = next((s for s in state.sprites if s.kind == DASH_ITEM and s.alive), None)
            if item is None:
                return self._fail("nothing stands or lies here to be knocked down", state)
            self._take = Collect(item.slot, known=True)
        buttons = self._take.update(state, grid)
        self.reread, self.reason = self._take.reread, self._take.reason
        if self._take.done:
            if self._take.problem:
                return self._fail(self._take.problem, state)
            return self._finish(state, "took what the run knocked down")
        return buttons


class Bonk(Action):
    """Runs into something that gives way to a dash: a pile of the breakable
    tiles, such as the one over a cave by the sanctuary, or the top of the
    lumberjacks' tree, a sprite (`DASH_ITEM`) that stands over the hole beneath
    it once Agahnim is beaten. Link stands at `at`, faces `facing`, and holds A
    until he runs; it has given way when no breakable tile and no such sprite is
    left in the way ahead of him. With none there to begin with, there is
    nothing to do and it is done at once.

    It needs the boots: without them it ends with a problem.
    """

    timeout = 1200

    def __init__(self, at: Point, facing: Facing, layer: int = 0) -> None:
        super().__init__()
        self.at = at
        self.facing = facing
        self.layer = layer
        self.what = "the rocks"
        self.broke = False
        self._looked = False
        self._running = False
        self._ran = False
        self._waited = 0

    def _ahead(self) -> Box:
        """The strip in front of the spot, as wide as Link, that the run goes through."""
        x, y = self.at
        reach = _RUNWAY + _AHEAD
        boxes = {
            Facing.UP: (x, y + 8 - reach, 16, reach),
            Facing.DOWN: (x, y + 24, 16, reach),
            Facing.LEFT: (x - reach, y + 8, reach, 16),
            Facing.RIGHT: (x + 16, y + 8, reach, 16),
        }
        return boxes[self.facing]

    def rocks(self, grid: TileGrid) -> bool:
        """Whether any breakable tile is left in the way ahead."""
        x, y, width, height = self._ahead()
        right, bottom = grid.x + grid.width * TILE, grid.y + grid.height * TILE
        for ty in range(max(y, grid.y), min(y + height, bottom), TILE):
            for tx in range(max(x, grid.x), min(x + width, right), TILE):
                if grid.terrain_at(tx, ty, self.layer) is Terrain.BREAKABLE:
                    return True
        return False

    def treetop(self, state: GameState) -> bool:
        """Whether a sprite that a run knocks down is left in the way ahead."""
        x, y, width, height = self._ahead()
        return any(
            sprite.kind == DASH_ITEM
            and sprite.state != 0
            and sprite.box[0] < x + width
            and x < sprite.box[0] + sprite.box[2]
            and sprite.box[1] < y + height
            and y < sprite.box[1] + sprite.box[3]
            for sprite in state.sprites
        )

    def blocked(self, state: GameState, grid: TileGrid) -> bool:
        return self.rocks(grid) or self.treetop(state)

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        return reach.spot_at(self.at, self.layer, self.facing)

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if not self._looked:
            if grid is None:
                self.reason = "waiting to look round"
                return Button.NONE
            self._looked = True
            if not self.rocks(grid) and self.treetop(state):
                self.what = "the treetop"
            if not self.blocked(state, grid):
                self.broke = True
                return self._finish(state, f"the way through {self.what} is open already")
            if not can_dash(state):
                return self._fail(f"running into {self.what} needs the boots, and Link has none")
        if self._ran:
            # Over: look afresh until the way is clear, or give up.
            self._waited += 1
            if grid is not None and not self.blocked(state, grid) and self._let_go(state):
                self.broke = True
                self.reread = True
                return self._finish(state, f"ran through {self.what}")
            if self._waited > (_FALLS if self.what == "the treetop" else _OPENS):
                return self._fail(f"ran into {self.what}, and the way did not open")
            self.reread = self._waited % 15 == 1
            self.reason = f"waiting for {self.what} to give way"
            return Button.NONE
        walking = self._arrive(state, grid)
        if walking is not None or self.done:
            return walking or Button.NONE
        if state.link.dashing:
            self._running = True
            self.reason = f"running into {self.what}"
            return Button.A
        if self._running:
            self._ran, self._waited = True, 0
            self.reread = True
            self.reason = f"waiting for {self.what} to give way"
            return Button.NONE
        self._waited += 1
        if self._waited > _REV:
            return self._fail("Link did not start to run")
        self.reason = "holding A to run"
        return Button.A
