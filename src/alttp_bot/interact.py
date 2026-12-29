"""Single things Link does to what is in a room: open, lift, push, unlock, pull, collect, talk.

Each is a small class that is asked for buttons once a frame, as a
`Navigator` is. Call `update(state, grid)` and hold what it gives until `done`
is set. Then `problem` is None if it worked, and says why if it did not. When
`reread` is True the tiles should be read afresh, because something in the
room has changed.

None of them knows what it will find. A chest's `got` and a pot's `under` are
read from the game afterwards, which is how it has to be when a randomizer has
put anything anywhere.

See docs/interact.md.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from alttp_bot import memory_map as mm
from alttp_bot.combat import stances
from alttp_bot.control import step
from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import MAX_MAGIC, MAX_RUPEES, Facing, GameState, Screen, Sprite
from alttp_bot.movement import BUTTON, OPPOSITE, VECTOR, Outcome, Point, Turner
from alttp_bot.pathfinding import Navigator, Reach, Spot, plain_grid, sprite_boxes
from alttp_bot.rooms import Chest, Door, DoorKind, Side, Switch
from alttp_bot.threat import Threat, Wary, body, refuge
from alttp_bot.threat import gap as apart
from alttp_bot.tiles import TILE, Terrain, TileGrid, TileReader, terrain
from alttp_bot.transitions import beside

type Box = tuple[int, int, int, int]

_TAP = (2, 6)  # a text box wants A pressed for 2 frames, then let go for 6
_CLEAR = 4  # pixels a moving thing must keep from Link's body while he acts
_DRIFT = 8  # frames ahead for each further pixel kept from a moving thing's guessed path
_LET_PASS = 240  # frames, at most, of waiting at the spot for things to go by
_AT = 2  # pixels from the spot that count as standing at it
_FAST = 1.0  # pixels a frame that a thing moves to be waited for: an anti-fairy, not an eyegore
_STEADY = 5  # frames of being in control that count as the game having let go
_SIGN = 0x54  # the tile type of a sign; the other liftable types are bushes and rocks


def changes(before: GameState, after: GameState) -> dict[str, tuple[int, int]]:
    """What Link has that he did not, or has more or less of: each as (before, after).

    It covers every item slot by name, and `rupees`, `keys`, `big_key`, `arrows`, `magic`,
    `heart_pieces`, `health` and `max_health`. This is how to find out what a chest or a
    pickup gave: nothing is taken on trust from where it was.
    """
    found: dict[str, tuple[int, int]] = {}
    old, new = before.inventory, after.inventory
    for name, was, now in zip(mm.ITEM_NAMES, old.slots, new.slots, strict=True):
        if was != now:
            found[name] = (was, now)
    pairs = (
        ("rupees", old.rupees, new.rupees),
        ("keys", old.keys or 0, new.keys or 0),
        ("big_key", int(old.big_key), int(new.big_key)),
        ("arrows", old.arrows, new.arrows),
        ("magic", old.magic, new.magic),
        ("heart_pieces", old.heart_pieces, new.heart_pieces),
        ("health", before.link.health, after.link.health),
        ("max_health", before.link.max_health, after.link.max_health),
    )
    for name, was, now in pairs:
        if was != now:
            found[name] = (was, now)
    return found


class Action:
    """One thing done to something in the room. The classes below are the things."""

    timeout = 900
    """Frames it may take in all, the walk there included."""

    def __init__(self) -> None:
        self.done = False
        self.problem: str | None = None
        self.reason = "starting"
        self.reread = False
        """True for the one update on which the tiles should be read afresh."""
        self.frames = 0
        self.got: dict[str, tuple[int, int]] = {}
        """What Link's inventory or health gained or lost by it, as `changes` gives it."""
        self._before: GameState | None = None
        self._spot: Spot | None = None
        self._navigator: Navigator | None = None
        self._turner: Turner | None = None
        self._avoid = True
        """Whether the walk to the spot keeps off sprites. A set way does not."""
        self._talked = 0
        self._steady = 0
        self.watch: Wary | None = Wary()
        """What watches for things moving round the room that would cross the spot
        while Link stands there acting: he keeps out of their way until they have
        gone by. An anti-fairy bouncing round a room hits him as he stands to push
        a block. None does not watch."""
        self.stepped = 0
        """Times Link went out of the way of something before acting."""
        self._aside = False
        self._let_pass = 0

    # --- for the classes below ---

    def _fail(self, problem: str, state: GameState | None = None) -> Button:
        if state is not None and self._before is not None:
            self.got = changes(self._before, state)  # what it cost, though it did not work
        self.done, self.problem, self.reason = True, problem, problem
        return Button.NONE

    def _finish(self, state: GameState, reason: str) -> Button:
        if self._before is not None:
            self.got = changes(self._before, state)
        self.done, self.reason = True, reason
        return Button.NONE

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        """Where to stand, and which way to face. None if nowhere will do."""
        raise NotImplementedError

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        raise NotImplementedError

    def _arrive(self, state: GameState, grid: TileGrid | None) -> Button | None:
        """Walk to the spot and face the right way. None once Link is there and facing it."""
        if self._spot is None:
            if grid is None or not state.can_act:
                self.reason = "waiting to look round"
                return Button.NONE
            link = state.link
            reach = plain_grid(grid).reach((link.x, link.y, link.layer))
            self._spot = self._choose(reach, state)
            if self._spot is None:
                return self._fail(f"no way to {self.what}")
            self._navigator = Navigator(self._spot.point, self._spot.layer)
            self._turner = Turner(self._spot.facing)
        assert self._navigator is not None and self._turner is not None
        if self._aside:
            coming = self._coming(state)
            if coming is not None and grid is not None:
                return self._keep_away(state, grid, coming)
            # It has gone by: back to the spot, and turned to face it again.
            self._aside = False
            self._navigator = Navigator(self._spot.point, self._spot.layer)
            self._turner = Turner(self._spot.facing)
        if not self._navigator.done:
            boxes = sprite_boxes(state) if grid is not None and self._avoid else ()
            field = self.watch.field if self.watch is not None else ()
            buttons = self._navigator.update(state, grid, boxes, field)
            self.reread = self._navigator.reread
            self.reason = f"going to {self.what}: {self._navigator.reason}"
            if not self._navigator.done:
                # On the way, out of the way of what comes at him, as a walk past enemies is.
                return self.watch.steer(state, grid, buttons) if self.watch is not None else buttons
            if self._navigator.outcome is not Outcome.ARRIVED:
                return self._fail(f"did not get to {self.what}: {self._navigator.reason}")
        if not self._turner.done:
            if not state.can_act:
                return Button.NONE
            buttons = self._turner.update(state)
            self.reason = self._turner.reason
            if not self._turner.done:
                return buttons
            if not self._turner.turned:
                return self._fail(f"could not turn to face {self.what}")
        link, spot = state.link, self._spot.point
        if abs(link.x - spot[0]) > _AT or abs(link.y - spot[1]) > _AT:
            # Part way through already, as a push that a shutter stopped for a
            # moment: going back to the spot would undo it, or press a switch twice.
            return None
        coming = self._coming(state)
        if coming is not None and grid is not None:
            self.stepped += 1
            self._aside = True
            return self._keep_away(state, grid, coming)
        return None

    committed = 90
    """Frames Link stands at the spot and cannot step aside, once he acts: the
    lift and the throw of a pot, as long as it takes to push a block."""

    def _coming(self, state: GameState) -> Threat | None:
        """Something moving that will cross the spot while Link is busy there, if
        it goes on straight, or off the walls as an anti-fairy does. That is a
        guess, so after `_LET_PASS` frames of keeping away he acts all the same."""
        if self.watch is None or self._spot is None or self._let_pass >= _LET_PASS:
            return None
        mine = body(*self._spot.point)
        for threat in self.watch.threats:
            if threat.speed < _FAST:
                continue  # what keeps still or plods is the path-finder's to walk round
            for frame in range(0, self.committed, 4):
                # The further ahead, the less sure the guess: more room is left.
                if apart(mine, threat.at(frame)) <= _CLEAR + frame // _DRIFT:
                    return threat
        return None

    def _keep_away(self, state: GameState, grid: TileGrid, coming: Threat) -> Button:
        """A step toward somewhere out of the line of what is coming, or none there."""
        self._let_pass += 1
        self.reason = f"keeping out of the way of the {coming.name} until it goes by"
        link = state.link
        if not state.can_act:
            return Button.NONE
        layer = min(link.layer, 1)
        # Not over a switch: a toggle would flip the shutters it is there for,
        # as the one by the Eastern Palace's dark room doorway.
        spot = refuge(
            link, grid, [coming], layer, (0, 0), lambda a, b: _over_switch(grid, a, b, layer)
        )
        if spot is None:
            return Button.NONE
        dx, dy = spot[0] - link.x, spot[1] - link.y
        buttons = Button.NONE
        if dx:
            buttons |= Button.RIGHT if dx > 0 else Button.LEFT
        if dy:
            buttons |= Button.DOWN if dy > 0 else Button.UP
        return buttons

    def _tap(self) -> Button:
        """A press past a text box: A for 2 frames in every 8."""
        self._talked += 1
        return Button.A if (self._talked - 1) % sum(_TAP) < _TAP[0] else Button.NONE

    def _let_go(self, state: GameState) -> bool:
        """Whether the game has given Link back, for a few frames running."""
        self._steady = self._steady + 1 if state.can_act else 0
        return self._steady >= _STEADY

    what = "it"

    # --- for whoever drives it ---

    @property
    def heading(self) -> Point | None:
        """Where Link is walking to for it, once that has been chosen."""
        return self._spot.point if self._spot is not None else None

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        self.reread = False
        if self.done:
            return Button.NONE
        self.frames += 1
        if self._before is None:
            self._before = state
        if self.watch is not None:
            self.watch.look(state, grid)
        if state.screen in (Screen.DYING, Screen.GAME_OVER):
            return self._fail("Link died")
        if self.frames > self.timeout:
            return self._fail(f"{self.reason}: not done after {self.timeout} frames")
        return self._act(state, grid)


def _over_switch(grid: TileGrid, here: Point, there: Point, layer: int) -> bool:
    """Whether Link's feet go over a floor switch walking straight from one spot
    to another, the one he is on left out: the game presses it as he comes onto it."""
    steps = max(abs(there[0] - here[0]), abs(there[1] - here[1]), 1)
    start = {(here[0] + dx) // TILE for dx in (0, 15)}, {(here[1] + dy) // TILE for dy in (8, 15)}
    for done in range(0, steps + 1, 2):
        x = here[0] + (there[0] - here[0]) * done // steps
        y = here[1] + (there[1] - here[1]) * done // steps
        for fx in (x, x + 15):
            for fy in (y + 8, y + 15):
                if fx // TILE in start[0] and fy // TILE in start[1]:
                    continue
                if terrain(grid.type_at(fx, fy, layer)) is Terrain.SWITCH:
                    return True
    return False


def _sides(box: Box, reach: Reach, layer: int, only: Facing | None = None) -> Spot | None:
    """The quickest place to stand touching a box and facing it. `only` asks for one way to face."""
    found = []
    for facing, button in BUTTON.items():
        if only is not None and facing is not only:
            continue
        for x, y in beside(box, button):
            frames = reach.frames_to(x, y, layer)
            if frames is not None:
                found.append(Spot((x, y), reach.nav._layer(layer), facing, frames))
    return min(found, key=lambda spot: spot.frames) if found else None


# --- chests ---

_OPEN_WAIT = 45  # frames after pressing A for a chest to show it is opening


@dataclass(frozen=True)
class Approach:
    """A set way to a chest, for one where the quickest way runs into someone
    who stands still and will not let Link by. It is walked without keeping off
    anyone: the way is known to be clear of them, closer than the walk would
    otherwise keep."""

    via: tuple[Point, ...]
    """Points walked to in turn before the chest."""
    shift: int = 0
    """Pixels right of the chest's middle to stand at, or left if less than 0.
    A chest opens from a little to either side."""


class OpenChest(Action):
    """Opens a chest from below, and waits until the game has finished giving what was in it.

    `got` is what Link gained, read from his inventory. A chest that will not
    open ends with a problem: a big chest without its dungeon's big key does
    that. Text that comes up with the item is pressed past.
    """

    def __init__(self, chest: Chest, tries: int = 3, approach: Approach | None = None) -> None:
        super().__init__()
        self.chest = chest
        self.what = "the big chest" if chest.big else "the chest"
        self.opened = False
        self.approach = approach
        self._via = approach.via if approach is not None else ()
        self._avoid = approach is None
        self._leg: Navigator | None = None
        self._tries = tries
        self._pressed = 0
        self._busy = False

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        return reach.chest_spot(self.chest, self.approach.shift if self.approach else 0)

    def _walk_via(self, state: GameState, grid: TileGrid | None) -> Button | None:
        """Walk the approach's points in turn. None once they are all behind."""
        while self._via:
            if self._leg is None:
                if grid is None or not state.can_act:
                    self.reason = "waiting to look round"
                    return Button.NONE
                self._leg = Navigator(self._via[0], self.chest.layer)
            buttons = self._leg.update(state, grid, ())
            self.reread = self._leg.reread
            self.reason = f"on the set way to {self.what}: {self._leg.reason}"
            if not self._leg.done:
                return buttons
            if self._leg.outcome is not Outcome.ARRIVED:
                return self._fail(f"did not get along the way to {self.what}: {self._leg.reason}")
            self._via, self._leg = self._via[1:], None
        return None

    def _is_open(self, state: GameState) -> bool:
        return self.chest.slot <= 4 and state.room.chest_opened(self.chest.slot)

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if self._pressed == 0:
            if self.chest.opened or self._is_open(state):
                return self._fail("the chest is already open")
            walking = self._walk_via(state, grid)
            if walking is not None or self.done:
                return walking or Button.NONE
            walking = self._arrive(state, grid)
            if walking is not None or self.done:
                return walking or Button.NONE
        if state.screen is Screen.DIALOG:
            self._busy = True
            self.reason = "pressing past what the chest gave"
            return self._tap()
        if not state.can_act or self._is_open(state):
            self._busy = True
        if self._busy:
            self.reason = "waiting for the chest to finish"
            if self._let_go(state):
                if self.chest.slot <= 4 and not self._is_open(state):
                    # A blow stopped him from acting, not the chest: go back to it.
                    self._busy, self._pressed, self._navigator = False, 0, None
                    return Button.NONE
                self.opened = True
                self.reread = True
                return self._finish(state, f"opened {self.what}")
            return Button.NONE
        self._pressed += 1
        waited = (self._pressed - 1) % _OPEN_WAIT
        if waited < 2:
            if self._pressed > self._tries * _OPEN_WAIT:
                return self._fail(f"{self.what} did not open")
            self.reason = f"opening {self.what}"
            return Button.A
        return Button.NONE


# --- lifting ---

_LEAN_IN = 6  # frames of walking into the thing first: a sign comes up only when he touches it
_LIFT = 40  # frames from pressing A until the thing is over Link's head
_HEAVY = 60  # frames more that a big rock may take: by the witch's hut it took 31 from A
_THROW = 40  # frames from pressing A again until it has landed and Link can go on
_CUT = 30
_SHOW = 20  # frames for what was underneath to show


@dataclass(frozen=True)
class Under:
    """What was under something that was lifted or cut."""

    sprites: tuple[str, ...]
    """The names of the pickups that appeared: a heart, a key, rupees."""
    tile: Terrain
    """What the ground there is now: floor, a hole, a switch, stairs."""

    def __str__(self) -> str:
        things = ", ".join(self.sprites) if self.sprites else "nothing"
        return f"{things}, on {self.tile.value}"


CRYSTAL_SWITCH = 0x1E
"""The sprite of a crystal switch, which turns the pegs round when it is struck."""

_STRIKE = 40  # frames after a swing for the pegs to have turned round
_PEGS_MOVE = 24  # frames for them to go up and down once they have


class Strike(Action):
    """Strikes a crystal switch with the sword, to have the pegs of one colour up
    and the other colour's down. With them so already it is done at once.

    `at` is where the switch is, as its sprite's position.
    """

    def __init__(self, at: Point, up: str, tries: int = 4) -> None:
        super().__init__()
        self.at = at
        self.up = up
        self.what = f"the crystal switch at ({at[0]},{at[1]})"
        self.struck = 0
        self._tries = tries
        self._count = 0
        self._turned = 0

    def _box(self, state: GameState) -> Box | None:
        for sprite in state.sprites:
            place = sprite.position
            near = abs(place.x - self.at[0]) <= 8 and abs(place.y - self.at[1]) <= 8
            if sprite.kind == CRYSTAL_SWITCH and near:
                return sprite.box
        return None

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        box = self._box(state)
        if box is None:
            return None
        layer = state.link.layer
        found = []
        for facing in Facing:
            for spot in stances(facing, box):
                frames = reach.frames_to(*spot, layer)
                if frames is not None:
                    found.append(Spot(spot, reach.nav._layer(layer), facing, frames))
                    break
        return min(found, key=lambda spot: spot.frames) if found else None

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if state.orange_up == (self.up == "orange"):
            self._turned += 1
            if self.struck and self._turned < _PEGS_MOVE:
                self.reason = "waiting for the pegs to move"
                return Button.NONE
            self.reread = bool(self.struck)
            return self._finish(state, f"the {self.up} pegs are up")
        if self._count == 0:
            if "sword" not in state.inventory.owned:
                return self._fail("Link has no sword to strike the crystal switch with")
            walking = self._arrive(state, grid)
            if walking is not None or self.done:
                return walking or Button.NONE
            if self.struck >= self._tries:
                return self._fail(f"{self.what} did not turn the pegs")
            self.struck += 1
        self._count += 1
        self.reason = f"striking {self.what}"
        if self._count <= 2:
            return Button.B
        if self._count >= _STRIKE:
            self._count, self._spot = 0, None  # knocked aside, say: go to it afresh
        return Button.NONE


class Lift(Action):
    """Lifts a pot, a bush, a small rock or a sign, throws it, and reads what was underneath.

    `block` is the top left corner of the 16 pixels it stands on. With `cut`
    it is cut with the sword instead, which only a bush allows. With `throw`
    off Link is left holding it. `under` says what was there: the pickups that
    appeared and what the ground is now. A thing that did not come up ends
    with a problem. With `gone`, a thing lifted already is done with, and
    `lifted` stays False: Link may have lifted it for health on the way.
    """

    committed = 120  # the lift, the throw and the look at what was under it

    def __init__(
        self,
        block: Point,
        layer: int = 0,
        *,
        cut: bool = False,
        throw: bool = True,
        facing: Facing | None = None,
        name: str = "",
        gone: bool = False,
    ) -> None:
        super().__init__()
        self.block = block
        self.layer = layer
        self.cut = cut
        self.gone = gone
        self.throw = throw
        self.facing = facing
        self.what = name or f"the thing at ({block[0]},{block[1]})"
        self.under: Under | None = None
        self.lifted = False
        self._tile: int | None = None
        self._after = 0
        self._seen: set[tuple[int, int]] = set()
        self._shown: dict[tuple[int, int], str] = {}
        self._phase = 0
        self._count = 0

    @property
    def box(self) -> Box:
        return (*self.block, 16, 16)

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        if self.facing is not None:
            return _sides(self.box, reach, self.layer, self.facing)
        # From below, A reads a sign and does not lift it.
        ways = [way for way in Facing if not (self._tile == _SIGN and way is Facing.UP)]
        found = [spot for way in ways if (spot := _sides(self.box, reach, self.layer, way))]
        return min(found, key=lambda spot: spot.frames) if found else None

    def _tile_at(self, grid: TileGrid) -> int:
        column, row = (self.block[0] - grid.x) // TILE, (self.block[1] - grid.y) // TILE
        layer = min(self.layer, len(grid.layers) - 1)
        return grid.layers[layer][row * grid.width + column]

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if self._phase == 0:
            if grid is not None and self._tile is None:
                self._tile = self._tile_at(grid)
                if terrain(self._tile) not in (Terrain.LIFTABLE, Terrain.MOVABLE):
                    kind = terrain(self._tile).value
                    if self.gone:
                        return self._finish(state, f"{self.what} is gone already")
                    return self._fail(f"there is nothing to lift at {self.block}: it is {kind}")
            if self.cut and "sword" not in state.inventory.owned:
                return self._fail("Link has no sword to cut with")
            walking = self._arrive(state, grid)
            if walking is not None or self.done:
                return walking or Button.NONE
            self._seen = {(sprite.slot, sprite.kind) for sprite in state.sprites}
            self._phase, self._count = 1, 0
        if state.screen is Screen.DIALOG:
            return (
                self._tap()
            )  # a sign read from below: press past it, and it will not have come up
        self._count += 1
        # Link stands so close that he may pick up what appears at once, so it is
        # noted on every frame and not only at the end.
        x, y = self.block
        near = (x - 12, y - 16, 40, 44)
        for sprite in state.sprites:
            key = (sprite.slot, sprite.kind)
            close = _inside(sprite.position.x, sprite.position.y, near)
            if sprite.pickup and key not in self._seen and close:
                self._shown.setdefault(key, sprite.name)
        if self._phase == 1:
            verb = "cutting" if self.cut else "lifting"
            self.reason = f"{verb} {self.what}"
            assert self._spot is not None
            lean = 0 if self.cut else _LEAN_IN
            if self._count <= lean:
                return BUTTON[self._spot.facing]
            if self._count <= lean + 2:
                return Button.B if self.cut else Button.A
            if self._count < lean + (_CUT if self.cut else _LIFT):
                return Button.NONE
            self._phase, self._count = 2, 0
            self.reread = True  # the next grid shows whether it came up
            return Button.NONE
        if self._phase == 2:
            if grid is None:
                return Button.NONE
            now = self._tile_at(grid)
            if now == self._tile:
                if state.carrying and self._count <= _HEAVY:
                    self.reread = True  # a big rock is still on its way up
                    return Button.NONE
                return self._fail(f"{self.what} did not come up")
            self.lifted = True
            self._phase, self._count = 3, 0
            self._after = now
        if self._phase == 3:
            if self.cut or not self.throw:
                self._phase, self._count = 4, 0
            else:
                self.reason = f"throwing {self.what}"
                if self._count == 1 and not state.can_act and state.carrying:
                    # A big rock holds him still until it is thrown, and it is a while
                    # before A throws it: press until it does.
                    self._count = 0
                    return self._tap()
                if self._count <= 2:
                    return Button.A
                if self._count < _THROW:
                    return Button.NONE
                self._phase, self._count = 4, 0
        self.reason = "seeing what was underneath"
        if self._count < _SHOW:
            return Button.NONE
        self.under = Under(tuple(self._shown.values()), terrain(self._after))
        return self._finish(state, f"under {self.what}: {self.under}")


def _inside(x: int, y: int, box: Box) -> bool:
    return box[0] <= x < box[0] + box[2] and box[1] <= y < box[1] + box[3]


def liftables(grid: TileGrid, layer: int = 0, signs: bool | None = None) -> list[Point]:
    """The top left corners of the bushes, small rocks and signs in a grid.

    `signs` picks only the signs, or with False everything but them. Pots are
    not here: indoors they are room objects, and `RoomObjects.pots` has them.
    """
    tiles = grid.layers[min(layer, len(grid.layers) - 1)]
    found = []
    # Each stands on four tiles, and they are 16 pixels apart from the grid's corner.
    for row in range(0, grid.height - 1, 2):
        for column in range(0, grid.width - 1, 2):
            tile = tiles[row * grid.width + column]
            if terrain(tile) is not Terrain.LIFTABLE:
                continue
            if signs is not None and (tile == _SIGN) is not signs:
                continue
            found.append((grid.x + column * TILE, grid.y + row * TILE))
    return found


# --- pushing ---

_PUSH = 150  # frames of pushing before a block that has not moved is given up


class Push(Action):
    """Pushes a block one step in a direction.

    `block` is the top left corner of the 16 pixels it stands on. Link goes
    to the far side of it, walks into it, and stops when he has followed it
    half a block along. A block that does not move in 150 frames ends with a
    problem: it may be the wrong way to push it, or not a block at all.
    """

    def __init__(self, block: Point, direction: Facing, layer: int = 0) -> None:
        super().__init__()
        self.block = block
        self.direction = direction
        self.layer = layer
        self.what = f"the block at ({block[0]},{block[1]})"
        self.pushed = False
        self._pushing = 0

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        return _sides((*self.block, 16, 16), reach, self.layer, self.direction)

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        walking = self._arrive(state, grid)
        if walking is not None or self.done:
            return walking or Button.NONE
        assert self._spot is not None
        vx, vy = VECTOR[self.direction]
        link = state.link
        along = (link.x - self._spot.point[0]) * vx + (link.y - self._spot.point[1]) * vy
        if along >= 8:
            self.pushed = True
            self.reread = True
            return self._finish(state, f"pushed {self.what} {self.direction.name.lower()}")
        self._pushing += 1
        if self._pushing > _PUSH:
            return self._fail(f"{self.what} did not move {self.direction.name.lower()}")
        self.reason = f"pushing {self.what} {self.direction.name.lower()}"
        return BUTTON[self.direction]


# --- shoving and pulling ---

_STILL = 150  # frames of pushing or pulling without Link moving before it is given up
_SETTLE = 24  # frames left alone after a push or pull, for what moved to come to rest


class Shift(Action):
    """Pushes or pulls something from where Link stands, until he has moved `far` pixels.

    For a push Link stands at `at` facing `way` and walks that way: into a
    block, or a shelf that slides along in front of him. For a pull he faces
    the other way, holds A to take hold, and then holds A and `way`. He moves
    as the thing does, so his own position says how far it has gone. If he
    has not moved for 150 frames it ends with a problem: the thing will not
    move, or not yet. Once far enough it lets go, and waits a moment for what
    moved to come to rest before it is done.
    """

    timeout = 1800

    def __init__(
        self, at: Point, way: Facing, pull: bool = False, far: int = 8, rest: bool = True
    ) -> None:
        super().__init__()
        self.at = at
        self.way = way
        self.pull = pull
        self.far = far
        self.rest = rest
        self.committed = 30 + 2 * far  # a push starts slow, then a pixel each 2 frames
        verb = "pulling" if pull else "pushing"
        self.what = f"{verb} {way.name.lower()} from ({at[0]},{at[1]})"
        self._best = 0
        self._still = 0
        self._held = 0
        self._resting = 0

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        facing = OPPOSITE[self.way] if self.pull else self.way
        found = [
            spot for layer in (0, 1) if (spot := reach.spot_at(self.at, layer, facing)) is not None
        ]
        return min(found, key=lambda spot: spot.frames) if found else None

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        walking = self._arrive(state, grid)
        if walking is not None or self.done:
            return walking or Button.NONE
        vx, vy = VECTOR[self.way]
        link = state.link
        along = (link.x - self.at[0]) * vx + (link.y - self.at[1]) * vy
        if along >= self.far or self._resting:
            self._resting += 1
            self.reason = "letting what moved come to rest"
            if self.rest and self._resting < _SETTLE:
                return Button.NONE
            self.reread = True
            return self._finish(state, f"done {self.what}")
        if along > self._best:
            self._best, self._still = along, 0
        self._still += 1
        if self._still > _STILL:
            return self._fail(f"nothing moved {self.what}")
        self.reason = self.what
        way = BUTTON[self.way]
        if not self.pull:
            return way
        self._held += 1
        return Button.A if self._held <= _GRAB else Button.A | way


# --- locked doors ---

_LEAN = 90  # frames of walking into a locked door before it is given up
_OTHER_FACE = 128  # pixels from a door to the far face of its wall, at most
_LOOK_AGAIN = 8  # frames between reading the tiles again while walking into a gate


class Unlock(Action):
    """Opens a small-key or big-key door by walking into it, and stops in front of it.

    It does not go through. `got` shows the key spent. Without the key the
    door needs, it ends with a problem at once and Link does not move. Give
    `big_key` when the door needs one: whether Link holds his dungeon's big
    key is the caller's to read.
    """

    def __init__(self, door: Door, big_key: bool = False) -> None:
        super().__init__()
        self.door = door
        self.big_key = big_key
        self.what = f"the {door.kind.value} door"
        self.opened = False
        self._leaning = 0
        self._doors: int | None = None

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        # A locked door between two halves of a room shows on both sides of the wall,
        # and the room's list has it from one side only. So go by the tiles.
        found = [
            spot
            for box in _shut(reach.nav.grid, self.door)
            for facing in Facing
            if (spot := _sides(box, reach, self.door.layer, facing)) is not None
        ]
        if found:
            return min(found, key=lambda spot: spot.frames)
        return reach.door_spot(self.door)

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if self._doors is None:
            if self.door.open:
                return self._fail("the door is already open")
            kind = self.door.kind
            if kind is DoorKind.SMALL_KEY and not state.inventory.keys:
                return self._fail("the door needs a small key, and Link has none")
            if kind is DoorKind.BIG_KEY and not self.big_key:
                return self._fail("the door needs the big key, and Link does not have it")
            if kind not in (DoorKind.SMALL_KEY, DoorKind.BIG_KEY):
                return self._fail(f"a {kind.value} door is not opened with a key")
            self._doors = state.room.doors_opened
        walking = self._arrive(state, grid)
        if walking is not None or self.done:
            return walking or Button.NONE
        assert self._spot is not None
        keys_spent = self._before is not None and (self._before.inventory.keys or 0) > (
            state.inventory.keys or 0
        )
        if state.room.doors_opened != self._doors or keys_spent:
            if self._let_go(state):
                self.opened = True
                self.reread = True
                return self._finish(state, f"opened {self.what}")
            self.reason = f"waiting for {self.what} to open"
            return Button.NONE
        self._leaning += 1
        if self._leaning > _LEAN:
            return self._fail(f"{self.what} did not open")
        self.reason = f"walking into {self.what}"
        return BUTTON[self._spot.facing]


class Gate(Action):
    """Opens a big-key lock that is not a door of the room, such as a cell's gate, by walking in.

    `at` is the top left of the lock's 16-pixel block. The game draws it with
    the tiles of a chest. It is open once those tiles are gone. Whether Link
    holds the big key is the caller's to read and give as `big_key`.
    """

    def __init__(self, at: Point, layer: int = 0, big_key: bool = False) -> None:
        super().__init__()
        self.at = at
        self.layer = layer
        self.big_key = big_key
        self.what = f"the locked gate at ({at[0]},{at[1]})"
        self.opened = False
        self._leaning = 0

    def _shut(self, grid: TileGrid) -> bool:
        x, y = self.at
        return grid.terrain_at(x + 4, y + 4, self.layer) is Terrain.CHEST

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        return _sides((*self.at, 16, 16), reach, self.layer)

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if not self.big_key:
            return self._fail("the gate needs the big key, and Link does not have it")
        if grid is not None and self._spot is None and not self._shut(grid):
            return self._fail("the gate is already open")
        walking = self._arrive(state, grid)
        if walking is not None or self.done:
            return walking or Button.NONE
        assert self._spot is not None
        if grid is not None and not self._shut(grid):
            self.opened = True
            return self._finish(state, f"opened {self.what}")
        self._leaning += 1
        if self._leaning > _LEAN:
            return self._fail(f"{self.what} did not open")
        self.reread = self._leaning % _LOOK_AGAIN == 0  # the tiles change as it opens
        self.reason = f"walking into {self.what}"
        return BUTTON[self._spot.facing]


def _shut(grid: TileGrid, door: Door) -> list[Box]:
    """The runs of shut-door tiles in line with a door: it, and its other face if it has one."""
    tiles = grid.layers[min(door.layer, len(grid.layers) - 1)]
    upright = door.side in (Side.NORTH, Side.SOUTH)
    shut = {
        (column, row)
        for row in range(grid.height)
        for column in range(grid.width)
        if terrain(tiles[row * grid.width + column]) is Terrain.CLOSED_DOOR
    }
    boxes: list[Box] = []
    while shut:
        run, edge = set(), [min(shut)]
        while edge:
            cell = edge.pop()
            if cell in shut:
                shut.discard(cell)
                run.add(cell)
                column, row = cell
                edge += [(column + 1, row), (column - 1, row), (column, row + 1), (column, row - 1)]
        left, top = min(c for c, _ in run), min(r for _, r in run)
        wide = max(c for c, _ in run) - left + 1
        high = max(r for _, r in run) - top + 1
        box = (grid.x + left * TILE, grid.y + top * TILE, wide * TILE, high * TILE)
        middle = box[0] + box[2] // 2 if upright else box[1] + box[3] // 2
        along = box[1] + box[3] // 2 if upright else box[0] + box[2] // 2
        line, deep = door.position.x, door.position.y
        if not upright:
            line, deep = deep, line
        # Another door in line with it, further off, is not its other face.
        if abs(along - deep) > _OTHER_FACE:
            continue
        if abs(middle - line) <= TILE and min(box[2], box[3]) >= 16:
            boxes.append(box)
    return boxes


# --- levers and switches ---

_GRAB = 12  # frames of holding A for Link to take hold
_PULL = 90  # frames of pulling before a lever that has not moved is given up


class Pull(Action):
    """Pulls a lever on a wall: stands below it, takes hold with A, and walks backwards.

    `slot` is the lever's sprite slot. It is done when the game takes Link
    for the pull and gives him back. Tried in the real game on the dam's
    floodgate switch (issue 45).
    """

    def __init__(self, slot: int) -> None:
        super().__init__()
        self.slot = slot
        self.what = "the lever"
        self.pulled = False
        self._held = 0
        self._taken = False

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        lever = state.sprite(self.slot)
        if lever is None:
            return None
        x, y, width, height = lever.box
        return _sides(
            (x, y, max(width, 16), max(height, 16)), reach, min(lever.layer, 1), Facing.UP
        )

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        walking = self._arrive(state, grid)
        if walking is not None or self.done:
            return walking or Button.NONE
        self._held += 1
        if not state.can_act:
            self._taken = True
        if self._taken:
            self.reason = "waiting for the lever"
            if self._let_go(state):
                self.pulled = True
                self.reread = True
                return self._finish(state, "pulled the lever")
            return Button.A | Button.DOWN
        if self._held > _GRAB + _PULL:
            return self._fail("the lever did not move")
        self.reason = "taking hold of the lever" if self._held <= _GRAB else "pulling the lever"
        # The game lets Link take hold only while his body overlaps the lever's,
        # and the walk can end a pixel short: he walks into it as he grabs.
        return Button.A | Button.UP if self._held <= _GRAB else Button.A | Button.DOWN


_PAY = 60  # frames to wait after A for the price to be taken
_STOCKED = 8  # frames with no more of the item coming that count as all of it given


class Buy(Action):
    """Buys what stands on a shop's counter: stands below it and presses A.

    `at` is where Link stands, below the item: the shop takes the price as soon
    as A is pressed there, with no question asked, and gives the item a little a
    frame. Tried in the real game at Kakariko's shop (issue 62). With too few
    rupees the shopkeeper says so in a text box, which is pressed past, and
    nothing is bought. `got` says what was paid and what was had.
    """

    timeout = 900

    def __init__(self, at: Point, price: int, item: str, tries: int = 3) -> None:
        super().__init__()
        self.at = at
        self.price = price
        self.item = item
        self.tries = tries
        self.what = f"the {item} on the counter"
        self.bought = False
        self._pressed = 0
        self._rupees: int | None = None
        self._had = 0
        self._still = 0
        self._refused = False

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        x, y = self.at
        for dx, dy in ((0, 0), (-8, 0), (8, 0), (0, 4), (-8, 4), (8, 4)):
            frames = reach.frames_to(x + dx, y + dy, 0)
            if frames is not None:
                return Spot((x + dx, y + dy), reach.nav._layer(0), Facing.UP, frames)
        return None

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        walking = self._arrive(state, grid)
        if walking is not None or self.done:
            return walking or Button.NONE
        bag = state.inventory
        if self._rupees is None:
            if bag.rupees < self.price:
                return self._fail(f"{bag.rupees} rupees is too few for {self.what}", state)
            self._rupees, self._had = bag.rupees, bag.level(self.item)
        if self._refused or not state.can_act:
            # "Yo! I'm not running a charity here." Press past it; nothing was sold.
            self._refused = True
            self.reason = "pressing past what the shopkeeper says"
            if self._let_go(state):
                return self._fail(f"the shopkeeper would not sell {self.what}", state)
            return self._tap()
        if bag.rupees <= self._rupees - self.price:
            level = bag.level(self.item)
            self._still = self._still + 1 if level == self._had else 0
            self._had = level
            self.reason = f"being given {self.what}"
            if self._still >= _STOCKED:
                self.bought = True
                return self._finish(state, f"bought {self.what} for {self.price} rupees")
            return Button.NONE
        self._pressed += 1
        if self._pressed > self.tries * _PAY:
            return self._fail(f"{self.what} was not sold after {self.tries} presses", state)
        self.reason = f"buying {self.what}"
        return Button.A if self._pressed % _PAY in (1, 2) else Button.NONE


class StepOn(Action):
    """Walks onto a floor switch and stands on it.

    The path-finder keeps off switches as a rule, so this is the way to step
    on one on purpose. `stay` is how many frames to stand there.
    """

    def __init__(self, switch: Switch | Point, layer: int = 0, stay: int = 10) -> None:
        super().__init__()
        if isinstance(switch, Switch):
            self.tile = (switch.position.x, switch.position.y)
            self.layer = switch.layer
        else:
            self.tile, self.layer = switch, layer
        self.what = f"the switch at ({self.tile[0]},{self.tile[1]})"
        self.stay = stay
        self._stood = 0

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        # The middle of his body over the middle of the tile, or as near as he can stand.
        x, y = self.tile[0] + 4 - 8, self.tile[1] + 4 - 16
        shifts = sorted(
            ((dx, dy) for dx in (-4, 0, 4) for dy in (-4, 0, 4)),
            key=lambda shift: (abs(shift[0]) + abs(shift[1]), shift),
        )
        for dx, dy in shifts:
            frames = reach.frames_to(x + dx, y + dy, self.layer)
            if frames is not None:
                layer = reach.nav._layer(self.layer)
                return Spot((x + dx, y + dy), layer, state.link.facing, frames)
        return None

    def _arrive(self, state: GameState, grid: TileGrid | None) -> Button | None:
        walking = super()._arrive(state, grid)
        if self._turner is not None:
            self._turner.done = self._turner.turned = True  # which way he faces does not matter
        return walking

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        walking = self._arrive(state, grid)
        if walking is not None or self.done:
            return walking or Button.NONE
        self._stood += 1
        self.reason = f"standing on {self.what}"
        if self._stood >= self.stay:
            self.reread = True
            return self._finish(state, f"stood on {self.what}")
        return Button.NONE


# --- pickups ---

_LAND = 90  # frames to wait for something that is still falling
_GONE = 3  # frames a pickup has to be gone for before it counts as taken


class Collect(Action):
    """Picks up one thing lying in the room by walking onto it.

    `slot` is its sprite slot. Something still in the air, as a key is just
    after the enemy that carried it dies, is waited for. `got` is what it
    gave. It ends with a problem if there is no way to it. With `known`, the caller
    says that what is there can be had, whatever its kind.
    """

    timeout = 600

    def __init__(self, slot: int, known: bool = False) -> None:
        super().__init__()
        self.slot = slot
        self.known = known
        self.what = "the pickup"
        self.taken = False
        self._kind: int | None = None
        self._waited = 0
        self._missing = 0
        self._goal: Point | None = None

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        sprite = state.sprite(self.slot)
        if self._kind is None:
            if sprite is None or not (sprite.pickup or self.known):
                return self._fail(f"there is nothing to pick up in slot {self.slot}")
            self._kind = sprite.kind
            self.what = f"the {sprite.name}"
        if sprite is None or sprite.kind != self._kind or not sprite.alive:
            self._missing += 1
            if state.screen is Screen.DIALOG:
                # A heart piece, say, comes with a text box. Press past it.
                self.reason = "pressing past a text box"
                return self._tap()
            if self._missing >= _GONE and self._let_go(state):
                self.taken = True
                return self._finish(state, f"picked up {self.what}")
            self.reason = f"taking {self.what}"
            return Button.NONE
        self._missing = 0
        if grid is None or not state.can_act:
            self._navigator = None
            self.reason = "waiting until Link can move"
            return Button.NONE
        if sprite.height > 0 and self._waited < _LAND:
            self._waited += 1
            self.reason = f"waiting for {self.what} to land"
            return Button.NONE
        link = state.link
        goal = self._goal
        if self._navigator is None or goal is None or _far(goal, sprite, 6):
            reach = plain_grid(grid).reach((link.x, link.y, link.layer))
            spot = over(reach, sprite.box, min(link.layer, 1), sprite_boxes(state))
            if spot is None:
                return self._fail(f"no way to {self.what}")
            self._goal = (sprite.position.x, sprite.position.y)
            self._navigator = Navigator(spot, tolerance=2)
        # The way keeps off people standing about, as the race game's man beside
        # its prize: walked into, he stops Link.
        buttons = self._navigator.update(state, grid, sprite_boxes(state))
        self.reread = self._navigator.reread
        self.reason = f"going to {self.what}"
        if self._navigator.done:
            arrived = self._navigator.outcome is Outcome.ARRIVED
            why = self._navigator.reason
            self._navigator = None
            if not arrived:
                return self._fail(f"did not get to {self.what}: {why}")
        return buttons


class Drops(Action):
    """Picks up everything lying on Link's layer, and waits for what a kill has yet to leave.

    An enemy that carried a key leaves it about half a second after it dies,
    and it falls before it can be taken. So this waits while anything in the
    room is still dying, and for `wait` frames more, before it says there is
    nothing. `taken` names what was picked up. What cannot be walked to is
    left, and named in `left`; when `strict`, that ends it with a problem. When
    `some`, so does there being nothing to pick up.
    Sprites of the kinds in `ignore` are not gone after at all.
    """

    timeout = 1500

    def __init__(
        self,
        wait: int = 20,
        *,
        strict: bool = False,
        some: bool = False,
        ignore: frozenset[int] = frozenset(),
    ) -> None:
        super().__init__()
        self.wait = wait
        self.strict = strict
        self.some = some
        self.ignore = ignore
        self.what = "what was dropped"
        self.taken: list[str] = []
        self.left: list[str] = []
        self._skip: set[tuple[int, int]] = set()
        self._one: Collect | None = None
        self._one_kind = 0
        self._quiet = 0

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if state.screen is Screen.DIALOG:
            # Some things come with a text box, such as a big key, and some
            # people speak as Link goes by, as at the race game's finish.
            # Press past it, and go on after.
            self._quiet = 0
            self.reason = "pressing past a text box"
            return self._tap()
        if self._one is not None:
            buttons = self._one.update(state, grid)
            self.reread, self.reason = self._one.reread, self._one.reason
            if not self._one.done:
                return buttons
            if self._one.problem is None:
                self.taken.append(self._one.what.removeprefix("the "))
            else:
                self.left.append(self._one.what.removeprefix("the "))
                # Its kind as it was first seen: a thing gone before the pick-up
                # looked at it has no kind of its own there.
                self._skip.add((self._one.slot, self._one_kind))
            self._one = None
        found = [
            sprite
            for sprite in pickups(state)
            if (sprite.slot, sprite.kind) not in self._skip
            and sprite.kind not in self.ignore
            and useful(state, sprite.kind)
        ]
        if found:
            self._quiet = 0
            self._one = Collect(found[0].slot)
            self._one_kind = found[0].kind
            return Button.NONE
        self._quiet = 0 if any(sprite.dying for sprite in state.sprites) else self._quiet + 1
        if self._quiet >= self.wait and state.can_act:
            if self.strict and self.left:
                return self._fail(f"could not get to the {', '.join(self.left)}")
            if self.some and not self.taken:
                return self._fail("there was nothing to pick up")
            things = ", ".join(self.taken) if self.taken else "nothing"
            return self._finish(state, f"picked up {things}")
        self.reason = "waiting to see what is dropped"
        return Button.NONE


def _far(goal: Point, sprite: Sprite, by: int) -> bool:
    return max(abs(goal[0] - sprite.position.x), abs(goal[1] - sprite.position.y)) > by


def over(reach: Reach, box: Box, layer: int, clear: Sequence[Box] = ()) -> Point | None:
    """Where Link can stand touching a box: as near its middle as he can get.

    His head counts, as it does for the game: a key that fell against a wall
    is taken by standing below it. A spot where his feet would be in one of
    the `clear` boxes, someone standing there, is taken only if there is no
    other: the race game's man stands beside its prize. His feet, the lower
    half of his body, because that is what people stop: Link walked below the
    man there with the top of his body 2 pixels inside the man's box.
    """
    x, y, width, height = box
    ideal = (x + width // 2 - 8, y + height // 2 - 16)
    inset = (min(4, width // 2 - 1), min(4, height // 2 - 1))
    inner = (x + inset[0], y + inset[1], width - 2 * inset[0], height - 2 * inset[1])
    shifts = sorted(
        ((dx, dy) for dx in range(-16, 17, 4) for dy in range(-16, 17, 4)),
        key=lambda shift: (max(abs(shift[0]), abs(shift[1])), shift),
    )
    found = []
    for dx, dy in shifts:
        px, py = ideal[0] + dx, ideal[1] + dy
        touches = (
            px < inner[0] + inner[2]
            and inner[0] < px + 16
            and py < inner[1] + inner[3]
            and inner[1] < py + 24
        )
        if touches and reach.frames_to(px, py, layer) is not None:
            found.append((px, py))
    for px, py in found:
        if not any(
            px < cx + cw and cx < px + 16 and py + 16 < cy + ch and cy < py + 24
            for cx, cy, cw, ch in clear
        ):
            return (px, py)
    return found[0] if found else None


_HEART, _RUPEES, _BOMBS, _MAGIC, _ARROWS = (
    {0xD8},
    {0xD9, 0xDA, 0xDB},
    {0xDC, 0xDD, 0xDE},
    {0xDF, 0xE0},
    {0xE1, 0xE2},
)


def useful(state: GameState, kind: int) -> bool:
    """Whether picking a thing up adds anything: a heart not at full health,
    arrows not at as many as Link can carry, and so on. A key always is."""
    bag, link = state.inventory, state.link
    if kind in _HEART:
        return link.health < link.max_health
    if kind in _RUPEES:
        return bag.rupees < MAX_RUPEES
    if kind in _BOMBS:
        return bag.level("bombs") < bag.max_bombs
    if kind in _MAGIC:
        return bag.magic < MAX_MAGIC
    if kind in _ARROWS:
        return bag.arrows < bag.max_arrows
    return True


def pickups(state: GameState) -> list[Sprite]:
    """Everything lying in the room that can be picked up, on Link's layer, nearest first."""
    link = state.link
    found = [
        sprite
        for sprite in state.sprites
        if sprite.pickup and sprite.alive and min(sprite.layer, 1) == min(link.layer, 1)
    ]
    return sorted(
        found,
        key=lambda sprite: (
            max(abs(sprite.position.x - link.x), abs(sprite.position.y - link.y - 8)),
            sprite.slot,
        ),
    )


# --- talking ---

_ANSWER = 30  # frames after pressing A for a text box to come up
_QUIET = 20  # frames without a text box that mean the talk is over


class Talk(Action):
    """Talks to someone: stands beside them facing them, presses A, and presses past every text box.

    `slot` is their sprite slot. Someone who speaks as soon as Link comes
    near is listened to just the same. `spoke` says whether any text came up
    at all, or a scene played once A was pressed, and `times` how many separate
    times. On a randomizer seed the uncle hands his item over in a scene with
    no words. Someone who does neither after three tries ends it with a problem.
    From the second try on Link walks into them as well, because some speak
    only when touched.
    """

    timeout = 1800  # King Zora takes some 1000 frames to rise, sell and throw what he sells

    def __init__(
        self,
        slot: int,
        tries: int = 3,
        facing: Facing | None = None,
        near: Point | None = None,
    ) -> None:
        super().__init__()
        self.slot = slot
        self.facing = facing
        """The only way to face them from, for someone who speaks only from one side."""
        self.near = near
        """Where to stand, facing `facing`, if Link cannot stand beside them: King
        Zora is out in deep water, and rises once Link is near."""
        self.what = "them"
        self.spoke = False
        self.times = 0
        self._tries = tries
        self._asked = 0
        self._since = 0
        self._quiet = 0

    def _choose(self, reach: Reach, state: GameState) -> Spot | None:
        person = state.sprite(self.slot)
        if person is None:
            return None
        self.what = f"the {person.name}"
        x, y, width, height = person.box
        # A sprite's hitbox is not on the 8-pixel grid, so look a little round each side.
        found = []
        for facing in Facing:
            if self.facing is not None and facing is not self.facing:
                continue
            for gap in (0, 2, 4):
                for px, py in beside((x, y, max(width, 16), max(height, 16)), BUTTON[facing], gap):
                    frames = reach.frames_to(px, py, min(person.layer, 1))
                    if frames is not None:
                        found.append(Spot((px, py), reach.nav._layer(person.layer), facing, frames))
        if not found and self.near is not None and self.facing is not None:
            return reach.spot_at(self.near, state.link.layer, self.facing)
        return min(found, key=lambda spot: spot.frames) if found else None

    def _act(self, state: GameState, grid: TileGrid | None) -> Button:
        if state.screen is Screen.DIALOG:
            if not self.spoke or self._quiet:
                self.times += 1
            self.spoke = True
            self._quiet = 0
            self.reason = f"listening to {self.what}"
            return self._tap()
        # On a seed King Zora sells as Link walks up, before A is pressed.
        handed = any(thing.kind == mm.ITEM_RECEIPT for thing in state.ancillae)
        if state.screen is Screen.CUTSCENE and (self._asked or handed):
            if not self.spoke or self._quiet:
                self.times += 1
            self.spoke = True
            self._quiet = 0
            self.reason = f"watching {self.what}"
            return Button.NONE
        if self.spoke:
            self._quiet += 1
            self.reason = f"waiting to see whether {self.what} has more to say"
            if self._quiet >= _QUIET and self._let_go(state):
                return self._finish(state, f"talked to {self.what}")
            return Button.NONE
        walking = self._arrive(state, grid)
        if walking is not None or self.done:
            return walking or Button.NONE
        self._since += 1
        if self._since % _ANSWER == 1:
            self._asked += 1
            if self._asked > self._tries:
                return self._fail(f"{self.what} had nothing to say")
        self.reason = f"speaking to {self.what}"
        if (self._since - 1) % _ANSWER < 2:
            return Button.A
        # Some speak only when Link touches them, so after the first try he walks into them.
        assert self._spot is not None
        return BUTTON[self._spot.facing] if self._asked > 1 else Button.NONE


# --- doing one ---


def do(
    emulator: Emulator,
    action: Action,
    tiles: TileReader,
    on_frame: Callable[[GameState, Button, Action], None] | None = None,
) -> Action:
    """Carry an action out, stepping the game until it is done. Check `action.problem`."""
    state = GameState.read(emulator)
    while True:
        buttons = action.update(state, tiles.update(emulator, state))
        if action.reread:
            tiles.invalidate()
        if action.done:
            return action
        if on_frame:
            on_frame(state, buttons, action)
        state = step(emulator, buttons)
