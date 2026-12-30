"""Follow a route across the world graph in the game, and check the graph against the game.

`Traveller` takes the edges of a `Plan` one after another: it clears what an
edge says to clear, goes through its exit or walks to the next region, and
checks that Link is in the region the edge said. `travel` is the same thing,
stepping the game until it is over.

`validate` walks every edge of a graph that a savestate can get to and says
which hold, which are broken, and which could not be tried.
"""

import enum
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from alttp_bot import memory_map as mm
from alttp_bot.combat import SPIN_BOX, Box, overlap
from alttp_bot.control import step
from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import GameState, Screen, Sprite
from alttp_bot.interact import Action, Gate, Shift, StepOn, Strike, Unlock
from alttp_bot.items import (
    Bomb,
    Bonk,
    BreakWall,
    Cast,
    Cloak,
    Equip,
    Fly,
    Hook,
    Hop,
    LightTorch,
    Pound,
    Pray,
    cannot_use,
)
from alttp_bot.movement import BUTTON, VECTOR, Outcome, Point, Turner
from alttp_bot.pathfinding import (
    SWIMMING,
    Costs,
    NavGrid,
    Navigator,
    Reach,
    plain_grid,
    sprite_boxes,
)
from alttp_bot.recovery import Recovery, Watchdog
from alttp_bot.rooms import Door, DoorKind, RoomObjects, Side, read_room
from alttp_bot.runlog import Trace
from alttp_bot.screens import SaveAndQuit
from alttp_bot.states import StateLibrary
from alttp_bot.tactics import SWORD_KINDS, Battle, Swat, Weapon, weapon
from alttp_bot.threat import Shelter, Wary, gap
from alttp_bot.tiles import BUSHES, TILE, Terrain, TileGrid, TileReader
from alttp_bot.transitions import (
    Crosser,
    Crossing,
    Entrances,
    Exit,
    ExitKind,
    beside,
    find_exits,
    whirlpool,
)
from alttp_bot.world import (
    Blocked,
    Bombing,
    Bonking,
    Breaking,
    Casting,
    Charging,
    Clear,
    Cloaking,
    Edge,
    Equipping,
    Fighting,
    Hooking,
    Hopping,
    Lighting,
    Need,
    Passing,
    Plan,
    Pounding,
    Praying,
    Sheltering,
    Shifting,
    Spinning,
    Step,
    Striking,
    Swatting,
    Treading,
    Unlocking,
    Waiting,
    WorldGraph,
    having,
    need_text,
    step_text,
    unlocking_text,
)

_UNCLOAK = 300  # frames given to take the cape off, before going on in it
_LIFT = ((Button.A, 2), (Button.NONE, 40), (Button.A, 2), (Button.NONE, 40))  # lift, then throw
_CUT = ((Button.B, 2), (Button.NONE, 40))
_LEAN = 6  # frames of walking into a bush before clearing it: Link may stop a pixel short
_LOOK = 300  # frames to wait for a place to be readable before giving up
_TALK = 900  # frames of text boxes on one edge before giving up
_TAP = (2, 6)  # a text box wants A pressed for 2 frames, then let go for 6
_BUDGET = (3, 1200)  # an edge gets this many times its estimate, and this many frames more
_APPROACHES = 2  # times a shut shutter is walked up to before the edge is given up
_SHUTTER_WAIT = 60  # frames given a shutter to open once Link is in front of it
_FIGHT = 7200  # frames a fight before an edge may take
_CUTS = 8  # bushes cut on one edge to make a way where there was none
_CUTTING = Costs(bushes=4.0)  # a bush is worth cutting through rather than going far round
_PUSH = {
    Side.NORTH: Button.UP,
    Side.SOUTH: Button.DOWN,
    Side.WEST: Button.LEFT,
    Side.EAST: Button.RIGHT,
}


def first_bush(grid: TileGrid, start: Point, waypoints: Sequence[Point]) -> Point | None:
    """The 16-pixel block of the first bush Link's body would walk into, going from
    a position through waypoints."""
    here = start
    for there in waypoints:
        steps = max(abs(there[0] - here[0]), abs(there[1] - here[1]), 1)
        for step_ in range(steps + 1):
            x = here[0] + (there[0] - here[0]) * step_ // steps
            y = here[1] + (there[1] - here[1]) * step_ // steps
            for px, py in ((x, y + 8), (x + 15, y + 8), (x, y + 23), (x + 15, y + 23)):
                column, row = (px - grid.x) // TILE, (py - grid.y) // TILE
                if not (0 <= column < grid.width and 0 <= row < grid.height):
                    continue
                if grid.layers[0][row * grid.width + column] in BUSHES:
                    return px // 16 * 16, py // 16 * 16
        here = there
    return None


class Clearing:
    """Walks to the nearest side of a block, faces it, and lifts or cuts the bush on it.

    First Link walks into the bush for a moment: the walk may end a pixel short
    of it, and then A lifts nothing and the sword cuts nothing.

    Call `update` once a frame and hold the buttons it gives, until `done`.
    Not being able to get beside the block sets `problem`.
    """

    def __init__(self, clear: Clear, reach: Reach) -> None:
        x, y = clear.block
        sides = [
            (frames, spot, button)
            for button in BUTTON.values()
            for spot in beside((x, y, 16, 16), button)
            if (frames := reach.frames_to(*spot, 0)) is not None
        ]
        self.clear = clear
        self.problem: str | None = None
        self.reason = f"going to the bush at ({x},{y})"
        self.reread = False
        """True for the one update on which the tiles should be read afresh."""
        self._navigator: Navigator | None = None
        self._turner: Turner | None = None
        self._presses: list[tuple[Button, int]] = []
        if not sides:
            self.problem = f"no way to the bush at ({x},{y})"
            return
        _, spot, button = min(sides)
        facing = next(facing for facing, pressed in BUTTON.items() if pressed is button)
        self._navigator = Navigator(spot, 0)
        self._turner = Turner(facing)
        self._presses = [(button, _LEAN), *(_CUT if clear.cut else _LIFT)]

    @property
    def done(self) -> bool:
        return self.problem is not None or not self._presses

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        self.reread = False
        if self.done or self._navigator is None or self._turner is None:
            return Button.NONE
        if not self._navigator.done:
            buttons = self._navigator.update(state, grid, sprite_boxes(state) if grid else ())
            self.reread = self._navigator.reread
            self.reason = self._navigator.reason
            if not self._navigator.done:
                return buttons
            if self._navigator.outcome is not Outcome.ARRIVED:
                self.problem = f"did not get to the bush: {self._navigator.reason}"
                return Button.NONE
        if not self._turner.done:
            self.reason = self._turner.reason
            return self._turner.update(state)
        buttons, frames = self._presses[0]
        self._presses[0] = (buttons, frames - 1)
        if frames <= 1:
            self._presses.pop(0)
        self.reason = "cutting the bush" if self.clear.cut else "lifting the bush and throwing it"
        return buttons


class Opening:
    """Opens a locked door or gate that an edge names, as `Clearing` clears a bush.

    It is done at once, with nothing pressed, if the door is open already.
    `opened` says whether the door is open at the end.
    """

    def __init__(self, unlocking: Unlocking, state: GameState, room: RoomObjects | None) -> None:
        self.unlocking = unlocking
        self.problem: str | None = None
        self.reason = unlocking_text(unlocking)
        self.reread = False
        self.opened = False
        self.action: Action | None = None
        if unlocking.gate is not None:
            self.action = Gate(unlocking.gate, big_key=state.inventory.big_key)
            return
        if room is None:
            self.problem = "there is no room to unlock a door of"
            return
        door = next((door for door in room.doors if door.slot == unlocking.slot), None)
        if door is None:
            self.problem = f"the room has no door {unlocking.slot}"
        elif door.open:
            self.opened = True
        else:
            self.action = Unlock(door, big_key=state.inventory.big_key)

    @property
    def done(self) -> bool:
        return self.problem is not None or self.opened

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        self.reread = False
        if self.done or self.action is None:
            return Button.NONE
        buttons = self.action.update(state, grid)
        self.reread, self.reason = self.action.reread, self.action.reason
        if self.action.done:
            if self.action.problem == "the gate is already open":
                self.opened = True
            elif self.action.problem:
                self.problem = self.action.problem
            else:
                self.opened = True
                self.reread = True
        return buttons


class Breaker:
    """Opens a wall that gives way to a bomb or a dash, as `Opening` opens a door.

    It is done at once, with nothing pressed, if the wall is open already.
    """

    def __init__(self, breaking: Breaking, room: RoomObjects | None) -> None:
        self.problem: str | None = None
        self.reason = step_text(breaking)
        self.reread = False
        self.opened = False
        self.action: BreakWall | None = None
        if room is None:
            self.problem = "there is no room to open a wall of"
            return
        door = next((door for door in room.doors if door.slot == breaking.slot), None)
        if door is None:
            self.problem = f"the room has no door {breaking.slot}"
        elif door.open:
            self.opened = True
        else:
            self.action = BreakWall(door)

    @property
    def done(self) -> bool:
        return self.problem is not None or self.opened

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        self.reread = False
        if self.done or self.action is None:
            return Button.NONE
        buttons = self.action.update(state, grid)
        self.reread, self.reason = self.action.reread, self.action.reason
        if self.action.done:
            if self.action.problem:
                self.problem = self.action.problem
            else:
                self.opened = True
                self.reread = True
        return buttons


class Basher:
    """Runs into the rocks or the treetop an edge names, as `Breaker` opens a
    wall. What has given way already needs nothing done."""

    def __init__(self, bonking: Bonking) -> None:
        way = next(facing for facing, button in BUTTON.items() if button is bonking.way)
        self.action = Bonk(bonking.at, way)
        self.problem: str | None = None
        self.reason = step_text(bonking)
        self.reread = False

    @property
    def done(self) -> bool:
        return self.action.done

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        buttons = self.action.update(state, grid)
        self.reread, self.reason = self.action.reread, self.action.reason
        if self.action.done:
            self.problem = self.action.problem
        return buttons


class Hopper:
    """Hops off the ledge an edge names, crosses its gap with the hookshot, pounds
    its peg down or prays at its stone, as `Shifter` pushes a block."""

    def __init__(self, step: Hopping | Hooking | Pounding | Praying) -> None:
        way = next(facing for facing, button in BUTTON.items() if button is step.way)
        self.action: Action
        if isinstance(step, Hooking):
            self.action = Hook(step.at, way)
        elif isinstance(step, Pounding):
            self.action = Pound(step.at, way)
        elif isinstance(step, Praying):
            self.action = Pray(step.at, way)
        else:
            self.action = Hop(step.at, way)
        self.problem: str | None = None
        self.reason = step_text(step)
        self.reread = False

    @property
    def done(self) -> bool:
        return self.action.done

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        buttons = self.action.update(state, grid)
        self.reread, self.reason = self.action.reread, self.action.reason
        if self.action.done:
            self.problem = self.action.problem
        return buttons


class Bomber:
    """Bombs the cracked wall outdoors an edge names, as `Breaker` opens one in a
    room. It is done at once if the game says the screen's wall is open already."""

    def __init__(self, bombing: Bombing, open_already: bool) -> None:
        throw = next((face for face, button in BUTTON.items() if button is bombing.throw), None)
        self.action = None if open_already else Bomb(at=bombing.at, throw=throw)
        self.problem: str | None = None
        self.reason = step_text(bombing)
        self.reread = False

    @property
    def done(self) -> bool:
        return self.action is None or self.action.done

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        if self.action is None:
            return Button.NONE
        buttons = self.action.update(state, grid)
        self.reread, self.reason = self.action.reread, self.action.reason
        if self.action.done:
            self.problem = self.action.problem
            self.reread = True
        return buttons


class Conjurer:
    """Puts the cape on, uses a medallion, or puts an item on Y, before an edge."""

    def __init__(self, step: Cloaking | Casting | Equipping, state: GameState) -> None:
        self.problem: str | None = None
        self.reason = step_text(step)
        self.reread = False
        self.action: Action | None
        if isinstance(step, Cloaking):
            self.action = Cloak(step.at)
        elif isinstance(step, Equipping):
            self.action = Equip(step.item)
        else:
            usable = [each for each in step.medallions if cannot_use(state, each) is None]
            if usable and state.inventory.has("sword"):
                self.action = Cast(usable[0])
            else:
                self.action = None  # the fight that comes after does without

    @property
    def done(self) -> bool:
        return self.action is None or self.action.done

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        if self.action is None:
            return Button.NONE
        buttons = self.action.update(state, grid)
        self.reread, self.reason = self.action.reread, self.action.reason
        if self.action.done:
            self.problem = self.action.problem
        return buttons


class Brawler:
    """Fights what is in the room before an edge, as a shutter asks. What is
    dead already needs nothing more: the fight is over at once."""

    def __init__(self, fighting: Fighting) -> None:
        within = fighting.within
        wanted = None
        if within is not None:

            def wanted(sprite: Sprite) -> bool:
                return gap(sprite.box, within) == 0

        self.every = fighting.every
        self.action = Battle(wanted, areas=fighting.areas, timeout=_FIGHT)
        self.problem: str | None = None
        self.reason = step_text(fighting)
        self.reread = False

    @property
    def done(self) -> bool:
        return self.action.done

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        buttons = self.action.update(state, grid)
        self.reread, self.reason = self.action.reread, self.action.reason
        if self.action.done and self.every:
            self.problem = self.action.problem
        return buttons


class Treader:
    """Steps on the floor switch an edge names."""

    def __init__(self, treading: Treading) -> None:
        self.action = StepOn(treading.tile)
        self.problem: str | None = None
        self.reason = step_text(treading)
        self.reread = False

    @property
    def done(self) -> bool:
        return self.action.done

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        buttons = self.action.update(state, grid)
        self.reread, self.reason = self.action.reread, self.action.reason
        if self.action.done:
            self.problem = self.action.problem
        return buttons


class Lighter:
    """Lights the torches an edge names until all of them burn at once, lighting
    again one that has gone out meanwhile. `look` reads the room."""

    def __init__(
        self, lighting: Lighting, look: Callable[[GameState, TileGrid], RoomObjects]
    ) -> None:
        self.torches = lighting.torches
        self.look = look
        self.problem: str | None = None
        self.reason = step_text(lighting)
        self.reread = False
        self.lit = False
        self._left = 3 * len(self.torches)
        self._one: LightTorch | None = None

    @property
    def done(self) -> bool:
        return self.lit or self.problem is not None

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        self.reread = False
        if self._one is None:
            if grid is None or not state.can_act:
                self.reason = "waiting to see the torches"
                return Button.NONE
            dark = [
                torch
                for torch in self.look(state, grid).torches
                if torch.slot in self.torches and not torch.lit
            ]
            if not dark:
                self.lit = self.reread = True
                self.reason = "all the torches burn"
                return Button.NONE
            if not self._left:
                self.problem = "the torches went out before the last was lit"
                return Button.NONE
            self._left -= 1
            self._one = LightTorch(min(dark, key=lambda torch: self.torches.index(torch.slot)))
        buttons = self._one.update(state, grid)
        self.reread, self.reason = self._one.reread, self._one.reason
        if self._one.done:
            self.reread = True
            if self._one.problem is not None and not self._one.lit and not self._left:
                self.problem = self._one.problem
            self._one = None
        return buttons


class Striker:
    """Has the pegs of one colour up, by a crystal switch, as an edge asks."""

    def __init__(self, striking: Striking) -> None:
        self.action = Strike(striking.at, striking.up)
        self.problem: str | None = None
        self.reason = step_text(striking)
        self.reread = False

    @property
    def done(self) -> bool:
        return self.action.done

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        buttons = self.action.update(state, grid)
        self.reread, self.reason = self.action.reread, self.action.reason
        if self.action.done:
            self.problem = self.action.problem
        return buttons


class Swatter:
    """Breaks the floor tiles that fly at Link, as an edge asks."""

    def __init__(self, swatting: Swatting) -> None:
        self.action = Swat(swatting.stands)
        self.problem: str | None = None
        self.reason = step_text(swatting)
        self.reread = False

    @property
    def done(self) -> bool:
        return self.action.done

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        buttons = self.action.update(state, grid)
        self.reread, self.reason = self.action.reread, self.action.reason
        if self.action.done:
            self.problem = self.action.problem
        return buttons


class Shelterer:
    """Crosses a hall of thrown things from refuge to refuge, as an edge asks."""

    def __init__(self, sheltering: Sheltering) -> None:
        self.action = Shelter(sheltering.refuges, sheltering.lanes)
        self.problem: str | None = None
        self.reason = step_text(sheltering)
        self.reread = False

    @property
    def done(self) -> bool:
        return self.action.done

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        buttons = self.action.update(state, grid)
        self.reason = self.action.reason
        if self.action.done:
            self.problem = self.action.problem
        return buttons


class Waiter:
    """Stands still for as long as an edge says. Link takes what comes."""

    def __init__(self, waiting: Waiting) -> None:
        self.left = waiting.frames
        self.problem: str | None = None
        self.reason = step_text(waiting)
        self.reread = False

    @property
    def done(self) -> bool:
        return self.left <= 0

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        self.left -= 1
        self.reason = f"waiting, {self.left} frames more"
        return Button.NONE


_SPIN_WAIT = 90  # frames, at most, of standing at the spot for the charge to be ready
_RECHARGE = 3  # frames of B held, Link free and his sword away, before it is pressed afresh
_SPIN_HOLD = 180  # frames, at most, of holding a spin ready for the enemies to come
_SPIN_AFTER = 45  # frames after letting go of B for the spin to be over


_DOORWAY = 24  # pixels Link walks on from a door's spot to go through it


def _in_doorway(way: Exit, boxes: Sequence[Box]) -> bool:
    """Whether any of the boxes stands where Link walks from the spot through the door."""
    facing = next(facing for facing, button in BUTTON.items() if button is way.button)
    dx, dy = VECTOR[facing]
    x, y = way.spot
    return any(
        overlap((x + dx * step, y + 8 + dy * step, 16, 16), box)
        for step in range(0, _DOORWAY + 1, 4)
        for box in boxes
    )


class Spinner:
    """Walks to a spot with B held, which the traveller does while charging, and
    lets go there: a spin attack. Done once the spin is over."""

    def __init__(self, spinning: Spinning) -> None:
        self.spinning = spinning
        self.navigator = Navigator(spinning.at, 0, tolerance=4)
        self.released = False
        self.problem: str | None = None
        self.reason = step_text(spinning)
        self.reread = False
        self._waited = 0
        self._after = 0
        self._hazards = Wary()

    @property
    def done(self) -> bool:
        return self._after >= _SPIN_AFTER

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        if self.released:
            self._after += 1
            self.reason = "spinning"
            return Button.NONE
        if not state.can_act:
            self.reason = "waiting until Link can move"
            return Button.NONE
        if not any(
            weapon(state, enemy.kind) is Weapon.SWORD and state.shows(enemy)
            for enemy in state.enemies
        ):
            # Come back to a room whose stalfos are dead already: no spin is wanted.
            self.released = True
            self._after = _SPIN_AFTER
            self.reason = "nothing here for a spin attack"
            return Button.NONE
        if not self.navigator.done:
            # Clear of what the spin is not for, as a red eyegore.
            self._hazards.ignore = {
                enemy.slot for enemy in state.enemies if enemy.kind in SWORD_KINDS
            }
            self._hazards.look(state, grid)
            buttons = self.navigator.update(state, grid, (), self._hazards.field)
            self.reread = self.navigator.reread
            self.reason = f"going to spin: {self.navigator.reason}"
            if not self.navigator.done:
                return self._hazards.steer(state, grid, buttons)
        self._waited += 1
        if state.link.spin_charge < mm.SPIN_READY:
            if self._waited < _SPIN_WAIT:
                self.reason = "waiting for the sword to be charged"
                return Button.NONE
        elif self._waited < _SPIN_HOLD and not self._in_reach(state):
            # The stalfos come at Link: the spin waits for them to be in its reach.
            self.reason = "holding the spin attack until they come"
            return Button.NONE
        self.released = True
        self.reason = "letting go of B: a spin attack"
        return Button.NONE

    @staticmethod
    def _in_reach(state: GameState) -> bool:
        link = state.link
        spin = (link.x + SPIN_BOX[0], link.y + SPIN_BOX[1], SPIN_BOX[2], SPIN_BOX[3])
        return any(
            overlap(spin, enemy.box) and weapon(state, enemy.kind) is Weapon.SWORD
            for enemy in state.enemies
        )


class Shifter:
    """Pushes or pulls what an edge names, as `Clearing` clears a bush."""

    def __init__(self, shifting: Shifting) -> None:
        way = next(facing for facing, button in BUTTON.items() if button is shifting.way)
        self.action = Shift(
            shifting.at, way, pull=shifting.pull, far=shifting.far, rest=shifting.rest
        )
        self.problem: str | None = None
        self.reason = step_text(shifting)
        self.reread = False

    @property
    def done(self) -> bool:
        return self.action.done

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        buttons = self.action.update(state, grid)
        self.reread, self.reason = self.action.reread, self.action.reason
        if self.action.done:
            self.problem = self.action.problem
        return buttons


class Traveller:
    """Follows a plan, one frame at a time.

    Call `update` once a frame with the emulator and hold the buttons it gives.
    When `done` is set, `problem` is None if Link is in the plan's last region.
    `taken` counts the edges finished, and `reason` says what it is doing.

    Each edge has a budget of frames. An edge that fails or runs out of budget
    is tried once more if Link is still where it starts. After that it is given
    up, and a new route to the plan's goal is asked of the graph, from wherever
    Link is and without that edge. When there is none, the journey ends with
    the problem. `recoveries` lists what was done, and so does the `trace`.
    """

    def __init__(
        self,
        graph: WorldGraph,
        plan: Plan | Sequence[Edge],
        tiles: TileReader,
        entrances: Entrances | None = None,
        have: Iterable[str] = (),
        trace: Trace | None = None,
        cross: Callable[[Exit, RoomObjects | None, Costs | None], Crosser] | None = None,
    ) -> None:
        self.graph = graph
        self.cross = cross
        """What makes the thing that takes each exit. Left out, it is a plain `Crossing`."""
        self.have = frozenset(have)
        """What Link has that cannot be read from the game: events. Regions add to it."""
        self.lacking: tuple[Need, ...] = ()
        """What the edge it stopped at needs and Link does not have."""
        self.edges = tuple(plan.edges if isinstance(plan, Plan) else plan)
        self.goal = plan.goal if isinstance(plan, Plan) else None
        """The region to end in, if a plan was given. Without one no other way is looked for."""
        self.vanilla = isinstance(plan, Plan) and plan.vanilla
        self.tiles = tiles
        self.entrances = entrances
        self.trace = trace
        self.taken = 0
        self.done = not self.edges
        self.problem: str | None = None
        self.reason = "setting out"
        self.frames = 0
        self.target: tuple[int, int] | None = None
        """Where on the map it is heading, for drawing."""
        self.recoveries: list[str] = []
        """What was done about being stuck, in order."""
        self.watchdog: Watchdog | None = None
        """The budget of the edge being taken."""
        self._clears: list[Step] | None = None
        self.passing = False
        """True while an edge says to go on past the enemies: whoever drives this
        should not stop it to fight, or to lift pots for health."""
        self.charging = False
        """True from a `Charging` step until a `Spinning` one lets go: B is held
        through everything between, across edges, and nothing should stop it."""
        self._held_b = 0
        self._clearing: (
            Clearing
            | Opening
            | Shifter
            | Breaker
            | Basher
            | Hopper
            | Bomber
            | Conjurer
            | Brawler
            | Striker
            | Treader
            | Lighter
            | Swatter
            | Shelterer
            | Waiter
            | Spinner
            | None
        ) = None
        self._crossing: Crosser | None = None
        self._navigator: Navigator | None = None
        self._waited = 0
        self._uncloak = 0
        self._carried = False
        """Link was carried through a door while going up to it."""
        self._onward = Button.NONE
        """The way the crossing last walked him, to keep to in the cape."""
        self._talked = 0
        self._told = 0
        self._stuck: tuple[str, bool] | None = None
        self._retried: set[Edge] = set()
        self._shut: set[Edge] = set()
        self._approach: Navigator | None = None
        self._approached = 0
        self._standing = 0
        self._heading: Point | None = None
        """Where the edge in hand was last walked to: its exit, or its region."""
        self._cuts = 0
        self._costs: Costs | None = None
        """What the edge in hand may go over: deep water too, if it needs the
        flippers or Link starts it with water all round him."""
        self._quitting: SaveAndQuit | None = None
        self._flying: Fly | None = None
        self._landed = False

    @property
    def calling(self) -> bool:
        """Whether the flute has been played for the bird. Its map comes up a moment
        later, whatever Link does, and has to be answered."""
        return self._flying is not None and self._flying.called

    @property
    def edge(self) -> Edge | None:
        """The edge being taken."""
        return self.edges[self.taken] if self.taken < len(self.edges) else None

    def _note(self, kind: str, text: str, **details: object) -> None:
        self.recoveries.append(text)
        if self.trace is not None:
            self.trace.event(kind, **details)

    def _tell(self, recoveries: Sequence[Recovery]) -> None:
        """Pass on what the walk in hand has newly done about being stuck."""
        for recovery in recoveries[self._told :]:
            self._note(
                "stuck", str(recovery), what=recovery.what, at=list(recovery.at), why=recovery.why
            )
        self._told = len(recoveries)

    def _fail(self, problem: str) -> Button:
        edge = self.edge
        self.done, self.problem = True, f"{edge}: {problem}" if edge else problem
        self.reason = self.problem
        return Button.NONE

    def _drop(self) -> None:
        """Forget everything about the try at the edge in hand."""
        self._clears = self._clearing = self._crossing = self._navigator = self._approach = None
        self.passing = self._carried = False
        self._quitting = self._flying = None
        self._landed = False
        self._talked = self._told = self._approached = self._standing = 0
        self.watchdog = None

    def _approaching(self, state: GameState, grid: TileGrid) -> Button:
        """Walk up to a shut shutter, then wait a moment for it to open."""
        assert self._approach is not None
        if not self._approach.done:
            buttons = self._approach.update(state, grid, sprite_boxes(state))
            if self._approach.reread:
                self.tiles.invalidate()
            self.reason = self._approach.reason
            if not self._approach.done:
                return buttons
        self._standing += 1
        self.reason = "waiting for the shutter to open"
        if self._standing < _SHUTTER_WAIT:
            return Button.NONE
        self._approach, self._standing = None, 0
        self.tiles.invalidate()
        return Button.NONE

    def _give_up(self, problem: str, retry: bool = True) -> Button:
        """The edge in hand did not work. Decide what next once Link can look round."""
        self._drop()
        self._stuck = (problem, retry)
        self.tiles.invalidate()
        self.reason = problem
        return Button.NONE

    def _recover(self, state: GameState, grid: TileGrid) -> Button:
        edge = self.edge
        assert edge is not None and self._stuck is not None
        problem, retry = self._stuck
        self._stuck = None
        region = self.graph.locate(state, grid)
        if region is not None and region.key == edge.source and retry and edge not in self._retried:
            self._retried.add(edge)
            self._note(
                "retry", f"{edge}: {problem}; trying it again", edge=str(edge), problem=problem
            )
            self.reason = f"trying again: {edge}"
            return Button.NONE
        self._shut.add(edge)
        if self.goal is None or region is None:
            return self._fail(problem)
        plan = self.graph.route(
            region.key,
            self.goal,
            having(state) | self.have,
            vanilla=self.vanilla,
            avoid=self._shut,
            keys=state.inventory.keys or 0,
        )
        if isinstance(plan, Blocked):
            return self._fail(f"{problem}; and there is no other way: {plan}")
        self._note(
            "reroute",
            f"{edge}: {problem}; going another way from {region.key}, {len(plan.edges)} edges",
            edge=str(edge),
            problem=problem,
            start=region.key,
            edges=len(plan.edges),
        )
        self.edges = (*self.edges[: self.taken], *plan.edges)
        self.done = not plan.edges
        self.reason = f"going another way to {self.goal}"
        return Button.NONE

    def _arrived(self, state: GameState, grid: TileGrid) -> Button:
        edge = self.edge
        assert edge is not None
        region = self.graph.locate(state, grid)
        if region is None or region.key != edge.target:
            where = region.key if region else f"{state.location.name}, in no region of the graph"
            return self._give_up(f"came out in {where}")
        self.taken += 1
        self._drop()
        self._heading, self._cuts = None, 0
        self.have = self.graph.arrive(region.key, self.have)
        self.done = self.taken == len(self.edges)
        self.reason = f"in {region.name}"
        return Button.NONE

    def _over(self, state: GameState, grid: TileGrid, edge: Edge) -> Costs | None:
        """The costs to plan an edge with. Only with the flippers can it be a swim:
        an edge that needs them, or one begun in the water or cut off by it."""
        if state.is_indoors or not state.inventory.has("flippers"):
            return None
        if edge.swims or state.link.swimming:
            return SWIMMING
        source = self.graph.region(edge.source)
        if source.anchor is None:
            return None
        link = state.link
        reach = plain_grid(grid).reach((link.x, link.y, link.layer))
        return None if reach.can_reach(*source.anchor, source.layer) else SWIMMING

    def _reach(self, state: GameState, grid: TileGrid) -> Reach:
        """Where Link can get to on the edge in hand."""
        link = state.link
        nav = plain_grid(grid) if self._costs is None else NavGrid(grid, self._costs)
        return nav.reach((link.x, link.y, link.layer))

    def _exit_open(self, emulator: Emulator, state: GameState, grid: TileGrid, edge: Edge) -> bool:
        """Whether the edge's exit can be reached from where Link stands now."""
        if edge.kind is None:
            return False
        self.tiles.invalidate()
        grid = self.tiles.update(emulator, state) or grid
        reach = self._reach(state, grid)
        room = read_room(emulator, state, grid) if state.is_indoors else None
        return edge.choose(find_exits(reach, state, room, self.entrances)) is not None

    def _already_open(
        self, emulator: Emulator, state: GameState, grid: TileGrid, edge: Edge
    ) -> bool:
        """Whether every door the edge unlocks is open now, as the game shows it."""
        room = read_room(emulator, state, grid) if state.is_indoors else None
        for each in edge.first:
            if not isinstance(each, Unlocking):
                continue
            if each.gate is not None:
                gate = Gate(each.gate)
                if gate._shut(grid):
                    return False
            elif room is None or not any(
                door.slot == each.slot and door.open for door in room.doors
            ):
                return False
        return True

    def _cut_way(self, state: GameState, grid: TileGrid | None) -> bool:
        """Outdoors, where the way to the edge's exit or region is shut, cut the first
        bush on a way through bushes, and try the edge again after. A drop off a
        ledge can leave Link boxed in by them, as beside the fortune teller's house."""
        heading = self._heading
        if grid is None or state.is_indoors or heading is None or self._cuts >= _CUTS:
            return False
        link = state.link
        start = (link.x, link.y, link.layer)
        route = NavGrid(grid, _CUTTING).plan(start, heading, 0)
        if route is None:
            return False
        bush = first_bush(grid, (link.x, link.y), route.waypoints)
        if bush is None:
            return False
        clearing = Clearing(Clear(bush, cut=True), plain_grid(grid).reach(start))
        if clearing.problem:
            return False
        self._cuts += 1
        self._crossing = self._navigator = None
        self._clearing, self.target = clearing, bush
        self._note("cut", f"{self.edge}: cutting the bush at {bush} to make a way", at=list(bush))
        return True

    def _restart(self, emulator: Emulator, state: GameState, grid: TileGrid | None) -> Button:
        """Save and quit, and load the file again to start where the restart goes.

        Nothing is read of the place until Link is back in control. If he
        starts somewhere else, as when the game does not ask where to start,
        another way is looked for from there."""
        edge = self.edge
        assert edge is not None
        if self._quitting is None:
            if grid is None or not state.can_act:
                self.reason = "waiting to be able to open the save menu"
                return Button.NONE
            if self._stuck is not None:
                return self._recover(state, grid)
            self.lacking = edge.missing(having(state) | self.have)
            if self.lacking:
                needs = ", ".join(need_text(need) for need in self.lacking)
                return self._fail(f"needs {needs}, which Link does not have")
            self.watchdog = Watchdog(str(edge), _BUDGET[0] * edge.frames + _BUDGET[1])
            self._quitting = SaveAndQuit(edge.slot or 0)
            self.target = None
        if not self._quitting.done:
            buttons = self._quitting.update(emulator, state)
            self.reason = self._quitting.reason
            return buttons
        if self._quitting.problem:
            return self._fail(self._quitting.problem)
        self.tiles.invalidate()
        grid = self.tiles.update(emulator, state)
        if grid is None or not state.can_act:
            self.reason = "waiting to look round"
            return Button.NONE
        return self._arrived(state, grid)

    def _fly(self, state: GameState, grid: TileGrid | None) -> Button:
        """Call the bird, and pick the stop the flight goes to."""
        edge = self.edge
        assert edge is not None
        if self._flying is None:
            if grid is None or not state.can_act:
                self.reason = "waiting to call the bird"
                return Button.NONE
            if self._stuck is not None:
                return self._recover(state, grid)
            self.lacking = edge.missing(having(state) | self.have)
            if self.lacking:
                needs = ", ".join(need_text(need) for need in self.lacking)
                return self._fail(f"needs {needs}, which Link does not have")
            self.watchdog = Watchdog(str(edge), _BUDGET[0] * edge.frames + _BUDGET[1])
            self._flying = Fly(edge.slot or 0)
            self.target = None
        if not self._flying.done:
            buttons = self._flying.update(state, grid)
            self.reason = self._flying.reason
            return buttons
        if self._flying.problem:
            return self._give_up(self._flying.problem)
        if not self._landed:
            self._landed = True
            self.tiles.invalidate()  # two stops can be in one area
            return Button.NONE
        if grid is None or not state.can_act:
            self.reason = "waiting to look round"
            return Button.NONE
        return self._arrived(state, grid)

    def update(self, emulator: Emulator, state: GameState | None = None) -> Button:
        """The buttons for this frame. `state` is the game as the last step left
        it, if the caller has it; otherwise it is read. While charging, B is held
        with whatever else is pressed."""
        if state is None:
            state = GameState.read(emulator)
        buttons = self._update(emulator, state)
        if isinstance(self._clearing, Spinner) and self._clearing.released:
            self.charging = False
        if self.done:
            self.charging = False
        if not self.charging:
            self._held_b = 0
            return buttons
        # A charge starts only with B pressed while Link can swing: held down from
        # a moment he could not, as when thrown back, it does nothing. So when
        # Link is free with his sword away, B is doing nothing: let go for a frame.
        link = state.link
        idle = state.can_act and link.sword_step == 0 and link.spin_charge == 0
        self._held_b = self._held_b + 1 if idle else 0
        if self._held_b >= _RECHARGE:
            self._held_b = 0
            return buttons & ~Button.B
        return buttons | Button.B

    def _update(self, emulator: Emulator, state: GameState | None) -> Button:
        if self.done:
            return Button.NONE
        self.frames += 1
        edge = self.edge
        assert edge is not None
        if state is None:
            state = GameState.read(emulator)
        grid = self.tiles.update(emulator, state)
        if state.screen in (Screen.DYING, Screen.GAME_OVER):
            return self._fail("Link died")
        if state.screen is Screen.TRANSITION and isinstance(self._clearing, Shelterer):
            self._carried = True
        if self.watchdog is not None and self.watchdog.tick():
            late = str(self.watchdog)
            self._note("watchdog", late, goal=self.watchdog.goal, budget=self.watchdog.budget)
            return self._give_up(f"not done within {self.watchdog.budget} frames", retry=False)
        if edge.restarts:
            return self._restart(emulator, state, grid)
        if edge.flies:
            return self._fly(state, grid)

        if self._crossing is not None:
            if state.cloaked and state.screen is Screen.PLAY and not state.can_act:
                # The lightning marks him as struck and does nothing to him in the
                # cape: he walks on through it. Let go, he stands in it till it is out.
                self.reason = "walking on through the lightning"
                return self._onward
            buttons = self._crossing.update(state, grid, sprite_boxes(state) if grid else ())
            self._onward = buttons or self._onward
            if self._crossing.reread:
                self.tiles.invalidate()
            self._tell(self._crossing.recoveries)
            self.reason = self._crossing.reason
            if not self._crossing.done:
                return buttons
            if self._crossing.problem:
                if self._cut_way(state, grid):
                    return Button.NONE
                return self._give_up(self._crossing.problem)
            if state.cloaked and self._uncloak < _UNCLOAK:
                # Through, so the cape comes off: it drains his magic.
                self._uncloak += 1
                self.reason = "taking the cape off"
                press = state.can_act and self._uncloak % 45 in (1, 2)
                return Button.Y if press else Button.NONE
            self._uncloak = 0
            assert grid is not None
            return self._arrived(state, grid)

        if (
            isinstance(
                self._clearing,
                Breaker | Basher | Hopper | Bomber | Conjurer | Brawler | Swatter | Lighter,
            )
            and not self._clearing.done
        ):
            # A bomb is equipped through the item menu, and a run with the boots or a hop
            # is not walking: the action waits for the game itself, so it is not held up here.
            buttons = self._clearing.update(state, grid)
            if self._clearing.reread:
                self.tiles.invalidate()
            self.reason = self._clearing.reason
            return buttons
        if state.screen is Screen.DIALOG:
            # Someone on the way has something to say. Press past it.
            self._talked += 1
            if self._talked > _TALK:
                return self._fail("a text box kept coming back: someone will not let Link by")
            self.reason = "pressing past a text box"
            return Button.A if (self._talked - 1) % sum(_TAP) < _TAP[0] else Button.NONE
        if state.link.action == mm.LINK_BIG_ROCK and state.carrying and self._waited < _LOOK:
            # A big rock holds him still over his head until he throws it, and the
            # press that throws a bush came too soon for it: press again until it goes.
            self._waited += 1
            self.reason = "throwing the big rock"
            return Button.A if (self._waited - 1) % sum(_TAP) < _TAP[0] else Button.NONE
        if grid is None or not state.can_act:
            # Nothing can be decided until the place can be read and Link moved.
            self._waited += 1
            if self._waited > _LOOK:
                return self._fail(f"could not look round after {_LOOK} frames")
            self.reason = "waiting to look round"
            return Button.NONE
        self._waited = 0
        if self._stuck is not None:
            return self._recover(state, grid)
        link = state.link
        target = self.graph.region(edge.target)

        if self._clears is None:
            if (
                edge.unlocks
                and edge.unlocked not in self.have
                and self._already_open(emulator, state, grid, edge)
            ):
                self.have = self.have | {edge.unlocked}
            # What the edge needs is checked against the game, not against the plan.
            self.lacking = edge.missing(having(state) | self.have)
            if self.lacking:
                needs = ", ".join(need_text(need) for need in self.lacking)
                return self._fail(f"needs {needs}, which Link does not have")
            self.watchdog = Watchdog(str(edge), _BUDGET[0] * edge.frames + _BUDGET[1])
            self._clears = list(edge.first)
            if edge.kind is ExitKind.MIRROR:
                self._clears.append(Equipping("mirror"))
            self._costs = self._over(state, grid, edge)
            if edge.kind is None and target.anchor is not None:
                # A walk whose way is already open needs nothing cleared. But what
                # says how to walk it, `pass`, still holds.
                reach = plain_grid(grid).reach((link.x, link.y, link.layer))
                if reach.can_reach(*target.anchor, target.layer):
                    self._clears = [each for each in edge.first if isinstance(each, Passing)]
            if self._clears and edge.by == "door" and edge.slot is not None and state.is_indoors:
                # What opens a door need not be done again once it is open: a switch
                # that toggles its shutters would shut them (the Eastern Palace's lobby).
                # Unless it cannot be walked to: what stood in the way, as a pot and a
                # block before the Eastern Palace's dark upper room, is back each time
                # the room is come into, though the door stays open.
                # What stands still and is no enemy counts as a wall here: the castle's
                # mantle is in front of an open door until it is pushed aside.
                here = read_room(emulator, state, grid)
                if any(door.slot == edge.slot and door.open for door in here.doors):
                    standing = [
                        sprite.box
                        for sprite in state.sprites
                        if sprite.alive and not sprite.hostile and not sprite.pickup
                    ]
                    reach = NavGrid(grid, obstacles=standing).reach((link.x, link.y, link.layer))
                    way = edge.choose(find_exits(reach, state, here, self.entrances))
                    if way is not None and not _in_doorway(way, standing):
                        self._clears = []
        if (
            isinstance(self._clearing, Shelterer)
            and edge.kind is None
            and self._carried
            and state.can_act
        ):
            # Going up to a shutter can carry Link through it, as in Agahnim's tower.
            # Then the way is open, and the spot behind him is not to be gone back to.
            self._carried = False
            self.tiles.invalidate()
            grid = self.tiles.update(emulator, state) or grid
            assert target.anchor is not None
            reach = plain_grid(grid).reach((link.x, link.y, link.layer))
            if reach.can_reach(*target.anchor, target.layer):
                self._clearing, self._clears = None, []
                return Button.NONE
        if isinstance(self._clearing, Treader) and edge.kind is None:
            # Lifting the pot over a switch, or a blow, can put him on it. Once the way
            # is open, the next step on it would shut the way again.
            assert target.anchor is not None
            reach = plain_grid(grid).reach((link.x, link.y, link.layer))
            if reach.can_reach(*target.anchor, target.layer):
                self._clearing, self._clears = None, []
                return Button.NONE
        if self._clearing is not None:
            buttons = self._clearing.update(state, grid)
            if self._clearing.reread:
                self.tiles.invalidate()
            self.reason = self._clearing.reason
            if not self._clearing.done:
                return buttons
            if self._clearing.problem and not (
                isinstance(self._clearing, Shifter) and self._exit_open(emulator, state, grid, edge)
            ):
                # A push or pull that seemed to move nothing may have done its work
                # before: a lever stays pulled. If the way is open, it did.
                return self._give_up(self._clearing.problem)
            if isinstance(self._clearing, Opening) and not any(
                isinstance(each, Unlocking) for each in self._clears or ()
            ):
                self.have = self.have | {edge.unlocked}
            self._clearing = None
            self.tiles.invalidate()  # the tiles under the bush have changed
            return Button.NONE
        if self._clears:
            first = self._clears.pop(0)
            if isinstance(first, Shifting):
                self._clearing = Shifter(first)
                self.target = first.at
                return Button.NONE
            if isinstance(first, Unlocking):
                room = read_room(emulator, state, grid) if state.is_indoors else None
                self._clearing = Opening(first, state, room)
                self.target = first.gate
                return Button.NONE
            if isinstance(first, Breaking):
                room = read_room(emulator, state, grid) if state.is_indoors else None
                self._clearing = Breaker(first, room)
                return Button.NONE
            if isinstance(first, Bonking):
                self._clearing = Basher(first)
                self.target = first.at
                return Button.NONE
            if isinstance(first, Hopping | Hooking | Pounding | Praying):
                self._clearing = Hopper(first)
                self.target = first.at
                return Button.NONE
            if isinstance(first, Bombing):
                flags = mm.OVERWORLD_FLAGS.address + state.location.screen
                opened = not state.is_indoors and bool(
                    emulator.read(flags, 1)[0] & mm.OVERWORLD_BOMB_WALL
                )
                self._clearing = Bomber(first, opened)
                self.target = first.at
                return Button.NONE
            if isinstance(first, Cloaking | Casting | Equipping):
                self._clearing = Conjurer(first, state)
                return Button.NONE
            if isinstance(first, Fighting):
                self._clearing = Brawler(first)
                return Button.NONE
            if isinstance(first, Striking):
                self._clearing = Striker(first)
                self.target = first.at
                return Button.NONE
            if isinstance(first, Swatting):
                self._clearing = Swatter(first)
                return Button.NONE
            if isinstance(first, Lighting):
                self._clearing = Lighter(
                    first, lambda state, grid: read_room(emulator, state, grid)
                )
                return Button.NONE
            if isinstance(first, Treading):
                self._clearing = Treader(first)
                self.target = first.tile
                return Button.NONE
            if isinstance(first, Sheltering):
                self._clearing = Shelterer(first)
                return Button.NONE
            if isinstance(first, Waiting):
                self._clearing = Waiter(first)
                return Button.NONE
            if isinstance(first, Passing):
                self.passing = True
                return Button.NONE
            if isinstance(first, Charging):
                self.charging = True
                return Button.NONE
            if isinstance(first, Spinning):
                self._clearing = Spinner(first)
                self.target = first.at
                return Button.NONE
            x, y = first.block
            if not state.is_indoors and grid.terrain_at(x + 4, y + 4) is Terrain.WARP:
                return Button.NONE  # its rock is off already: walking into it would be going
            reach = plain_grid(grid).reach((link.x, link.y, link.layer))
            self._clearing = Clearing(first, reach)
            self.target = self._clearing.clear.block
            return Button.NONE

        if edge.kind is None:
            assert target.anchor is not None
            if self._navigator is None:
                self._navigator = Navigator(target.anchor, target.layer, costs=self._costs)
                self.target = self._heading = target.anchor
            buttons = self._navigator.update(state, grid, sprite_boxes(state))
            if self._navigator.reread:
                self.tiles.invalidate()
            self._tell(self._navigator.recoveries)
            self.reason = self._navigator.reason
            if not self._navigator.done:
                return buttons
            if self._navigator.outcome is not Outcome.ARRIVED:
                if self._cut_way(state, grid):
                    return Button.NONE
                return self._give_up(f"did not get there: {self._navigator.reason}")
            return self._arrived(state, grid)

        if self._approach is not None:
            return self._approaching(state, grid)
        reach = self._reach(state, grid)
        room = read_room(emulator, state, grid) if state.is_indoors else None
        if edge.kind in (ExitKind.PASSAGE, ExitKind.MIRROR, ExitKind.PORTAL):
            exit_ = passage(edge, reach)
        elif edge.kind is ExitKind.WHIRLPOOL:
            assert edge.at is not None
            exit_ = whirlpool(edge.at, reach)
        else:
            exit_ = edge.choose(find_exits(reach, state, room, self.entrances))
        if exit_ is None:
            door = shut_shutter(room, edge)
            spot = reach.door_spot(door) if door is not None else None
            if door is not None and spot is not None and self._approached < _APPROACHES:
                # A shutter that opens once Link is in its part of the room: go up to it.
                self._approached += 1
                self._approach = Navigator(spot.point, spot.layer, tolerance=4)
                self.target = spot.point
                self.reason = f"going up to the shut door {door.slot}"
                return Button.NONE
            if self._cut_way(state, grid):
                return Button.NONE
            return self._give_up(f"no such {edge.by} can be reached from here", retry=False)
        self._crossing = (
            self.cross(exit_, room, self._costs)
            if self.cross
            else Crossing(exit_, costs=self._costs)
        )
        self.target = self._heading = exit_.spot
        self.reason = self._crossing.reason
        return Button.NONE


def passage(edge: Edge, reach: Reach) -> Exit | None:
    """The exit of an edge by a passage, the mirror or its portal: nothing in the tiles
    shows it, so the edge says where Link goes and which way he goes on from there. With
    the mirror he goes nowhere, and presses Y, and the portal has him once he is on it."""
    here = {ExitKind.MIRROR: Button.Y, ExitKind.PORTAL: Button.NONE}
    button = here.get(edge.kind, edge.side) if edge.kind is not None else None
    assert edge.at is not None and edge.kind is not None and button is not None
    frames = reach.frames_to(*edge.at)
    if frames is None:
        return None
    return Exit(edge.kind, edge.at, 0, button, frames, edge.at)


def shut_shutter(room: RoomObjects | None, edge: Edge) -> Door | None:
    """The shut shutter the edge goes through, if that is what is in the way."""
    if room is None or edge.by != "door":
        return None
    for door in room.doors:
        if door.open or door.kind is not DoorKind.SHUTTER:
            continue
        if edge.slot not in (None, door.slot) or edge.side not in (None, _PUSH[door.side]):
            continue
        return door
    return None


@dataclass(frozen=True)
class Travelled:
    """How following a plan ended."""

    taken: int
    """Edges finished."""
    frames: int
    state: GameState
    problem: str | None = None
    lacking: tuple[Need, ...] = ()
    """What the edge it stopped at needs and Link does not have."""
    recoveries: tuple[str, ...] = ()
    """What was done about being stuck on the way."""

    @property
    def arrived(self) -> bool:
        return self.problem is None


def travel(
    emulator: Emulator,
    graph: WorldGraph,
    plan: Plan | Sequence[Edge],
    tiles: TileReader,
    entrances: Entrances | None = None,
    have: Iterable[str] = (),
    on_frame: Callable[[Button, Traveller], None] | None = None,
    trace: Trace | None = None,
) -> Travelled:
    """Follow a plan, stepping the game until Link is at its end or it has failed."""
    traveller = Traveller(graph, plan, tiles, entrances, have, trace)
    state: GameState | None = None
    while True:
        buttons = traveller.update(emulator, state)
        if traveller.done:
            state = GameState.read(emulator)
            return Travelled(
                traveller.taken,
                traveller.frames,
                state,
                traveller.problem,
                traveller.lacking,
                tuple(traveller.recoveries),
            )
        if on_frame:
            on_frame(buttons, traveller)
        state = step(emulator, buttons)


class Verdict(enum.Enum):
    OK = "ok"
    BROKEN = "BROKEN"
    NOT_TRIED = "not tried"


@dataclass(frozen=True)
class EdgeCheck:
    edge: Edge
    verdict: Verdict
    note: str = ""
    state: str = ""
    """The savestate it was tried from."""

    def __str__(self) -> str:
        source = f"  from {self.state}" if self.state else ""
        note = f"  {self.note}" if self.note else ""
        return f"{self.verdict.value:<9}  {self.edge}{source}{note}"


def _starts(
    emulator: Emulator, library: StateLibrary, graph: WorldGraph, tiles: TileReader
) -> tuple[dict[str, tuple[str, frozenset[str]]], list[str]]:
    """Each savestate the graph names: the region it really starts in, and what Link has."""
    starts: dict[str, tuple[str, frozenset[str]]] = {}
    wrong: list[str] = []
    for region in graph.regions.values():
        for name in region.states:
            if name not in library:
                wrong.append(f"savestate {name}, named by {region.key}, does not exist")
                continue
            library.load(emulator, name)
            tiles.invalidate()
            state = GameState.read(emulator)
            found = graph.locate(state, tiles.update(emulator, state))
            if found is None or found.key != region.key:
                where = found.key if found else "no region"
                wrong.append(f"savestate {name} starts in {where}, not {region.key}")
                continue
            starts[name] = (region.key, having(state))
    return starts, wrong


def validate(
    emulator: Emulator,
    library: StateLibrary,
    graph: WorldGraph,
    tiles: TileReader,
    entrances: Entrances | None = None,
    *,
    attempts: int = 3,
    only: Callable[[Edge], bool] | None = None,
    report: Callable[[EdgeCheck], None] | None = None,
) -> tuple[list[EdgeCheck], list[str]]:
    """Walk every edge of the graph that a savestate can reach, and say how each went.

    For each edge it picks the savestate with the shortest route to the edge's
    start, loads it, follows the route and then takes the edge. An edge is
    `OK` if Link ends in the region it names. It is `NOT_TRIED` if no
    savestate has a route to it with what Link has in that state. Anything
    else is `BROKEN`, after `attempts` tries from different start frames, since
    a guard can spoil one try.

    Routes to an edge count on what the unrandomized game gives on the way,
    because the savestates are of that game. The second thing returned is a
    list of what is wrong with the savestates the graph names.

    This loads savestates, so it is for testing the graph and never part of play.
    """
    starts, wrong = _starts(emulator, library, graph, tiles)
    checks: list[EdgeCheck] = []
    shut: set[Edge] = set()  # edges found not to work, which no later route should count on
    for edge in graph.edges:
        if only is not None and not only(edge):
            continue
        ways: list[tuple[int, str, Plan]] = []
        lacking: set[str] = set()
        for name, (region, have) in starts.items():
            plan = graph.route(region, edge.source, have, vanilla=True, avoid=shut)
            if isinstance(plan, Blocked):
                continue
            missing = edge.missing(plan.have)
            if missing:
                lacking.update(need_text(need) for need in missing)
                continue
            ways.append((plan.frames, name, plan))
        if not ways:
            why = f"needs {', '.join(sorted(lacking))}" if lacking else "no savestate reaches it"
            check = EdgeCheck(edge, Verdict.NOT_TRIED, why)
            shut.add(edge)
        else:
            _, name, plan = min(ways, key=lambda way: way[:2])
            problem = ""
            verdict = Verdict.OK
            for attempt in range(attempts):
                library.load(emulator, name)
                step(emulator, Button.NONE, 1 + attempt * 7)
                tiles.invalidate()
                result = travel(emulator, graph, [*plan.edges, edge], tiles, entrances)
                problem = result.problem or ""
                if result.arrived:
                    break
                verdict = Verdict.BROKEN
                if result.taken < len(plan.edges):
                    # It failed on the way, which says nothing about this edge.
                    verdict, problem = Verdict.NOT_TRIED, f"did not get to it: {problem}"
                    continue
                if result.lacking:
                    # The plan counted on something Link turned out not to have.
                    verdict = Verdict.NOT_TRIED
                    break
            check = EdgeCheck(edge, verdict, problem, name)
            if verdict is not Verdict.OK:
                shut.add(edge)
        checks.append(check)
        if report:
            report(check)
    return checks, wrong
