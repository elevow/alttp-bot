"""Staying alive: fight or go round, get health back, and carry on after dying.

- `blocker` finds the enemy that stands in the only way to somewhere.
- `choose` is the policy: go round, fight, look for hearts, or get clear.
- `Forager` gets health back from hearts on the floor and from pots.
- `Retreat` walks Link to the ground furthest from every enemy.
- `Continue` answers the game over menu.
- `Careful` takes Link through an exit with all of that switched on.
- `Persistent` follows a plan across the world, and after a death plans again
  from wherever the game puts him.

See docs/survival.md.
"""

import enum
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from alttp_bot.combat import Fighter
from alttp_bot.control import step
from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import GameState, Link, Screen, Sprite
from alttp_bot.journey import Clearing, Traveller
from alttp_bot.movement import Outcome, Point
from alttp_bot.pathfinding import Costs, NavGrid, Navigator, Reach, plain_grid, sprite_boxes
from alttp_bot.recovery import Recovery
from alttp_bot.rooms import RoomObject, RoomObjects, read_room
from alttp_bot.runlog import Trace
from alttp_bot.tactics import SWORD_KINDS, swordsman
from alttp_bot.threat import Threat, Wary, body, gap
from alttp_bot.tiles import TILE, TileGrid, TileReader
from alttp_bot.transitions import Arrival, Crossing, Entrances, Exit
from alttp_bot.world import Blocked, Clear, WorldGraph, having

type Box = tuple[int, int, int, int]

HEART = 8  # health in one heart
FIGHTABLE = SWORD_KINDS
"""The enemies the tactics table gives the sword for. Anything else is gone round."""
HEALS = frozenset({0xD8, 0xE3})  # a heart, a fairy


def low(link: Link) -> bool:
    """Link's health is low: a heart and a half or less, or a third of all he can have."""
    return link.health <= max(HEART * 3 // 2, link.max_health // 3)


def hearts(state: GameState) -> list[Sprite]:
    """The hearts and fairies lying in the room, on Link's layer, nearest first."""
    link = state.link
    mine = body(link.x, link.y)
    found = [
        sprite
        for sprite in state.sprites
        if sprite.kind in HEALS and sprite.alive and min(sprite.layer, 1) == min(link.layer, 1)
    ]
    return sorted(found, key=lambda sprite: (gap(mine, sprite.box), sprite.slot))


# --- fight, or go round ---

_ROUND = (1.5, 150)  # a way round may take this many times the straight way, and this many frames
_BLOCK_MARGIN = 6  # pixels round an enemy that Link's body is kept out of when looking for a way


def _grown(box: Box, by: int) -> Box:
    return box[0] - by, box[1] - by, box[2] + 2 * by, box[3] + 2 * by


def _on_way(start: Point, points: Sequence[Point], box: Box) -> bool:
    """Whether Link's body touches a box anywhere along a way."""
    last = start
    for point in points:
        steps = max(1, max(abs(point[0] - last[0]), abs(point[1] - last[1])) // 4)
        for index in range(steps + 1):
            x = last[0] + (point[0] - last[0]) * index // steps
            y = last[1] + (point[1] - last[1]) * index // steps
            if gap(body(x, y), box) == 0:
                return True
        last = point
    return False


HOARDERS = frozenset({0x17, 0x3E})
"""Enemies hidden under a bush or a rock. They run off as Link comes near, so one
sitting in the only way does not shut it: west of the dam one sits between two
rows of rocks, and Link kept back from it until the way was given up."""


def blocker(
    grid: TileGrid,
    link: Link,
    goal: Point,
    goal_layer: int | None,
    threats: Sequence[Threat],
) -> Threat | None:
    """The enemy standing in the only way to a goal, or None if Link can go round them all.

    The way is planned twice: as if no enemy were there, and with each one
    solid and 6 pixels bigger all round. If the second way does not exist, or
    takes over half as long again and 150 frames more, the first enemy on the
    first way is in the way. Thrown things are never blockers.
    """
    walkers = [threat for threat in threats if not threat.projectile]
    if not walkers:
        return None
    start = (link.x, link.y, link.layer)
    free = plain_grid(grid).plan(start, goal, goal_layer)
    if free is None:
        return None  # there is no way at all, and that is not an enemy's doing
    solid = [_grown(threat.box, _BLOCK_MARGIN) for threat in walkers]
    # Standing inside one of those boxes already, there is no plan to be had. Leave it out.
    mine = body(link.x, link.y)
    apart = [box for box in solid if gap(mine, box) > 0]
    longest = free.frames * _ROUND[0] + _ROUND[1]
    if NavGrid(grid, obstacles=apart).plan(start, goal, goal_layer, limit=longest) is not None:
        return None
    here = (link.x, link.y)
    on_way = [
        threat
        for threat in walkers
        if _on_way(here, free.waypoints, _grown(threat.box, _BLOCK_MARGIN))
    ]
    if not on_way:
        return None
    return min(on_way, key=lambda threat: (gap(mine, threat.box), threat.slot))


class Choice(enum.Enum):
    """What to do about the enemies in a room, on the way to somewhere."""

    AVOID = "go round"
    FIGHT = "fight what is in the way"
    HEAL = "get health back first"
    RETREAT = "get clear"


@dataclass(frozen=True)
class Outlook:
    """What a choice is made from."""

    low: bool
    """Link's health is low."""
    hearts: bool
    """There is health to be had in the room: a heart on the floor, or a pot not yet lifted."""
    blocked: bool
    """An enemy stands in the only way."""
    fightable: bool
    """That enemy is one the fighter knows how to fight."""


def choose(outlook: Outlook) -> Choice:
    """The policy.

    | Health | The way        | Choice |
    |---|---|---|
    | low    | any            | get health back, if there is any to be had |
    | any    | open           | go round |
    | fine   | blocked        | fight, if it is an enemy the fighter knows |
    | low    | blocked        | fight all the same: there is no other way on |
    | any    | blocked by an enemy the fighter does not know | get clear, and wait for it to move |
    """
    if outlook.low and outlook.hearts:
        return Choice.HEAL
    if not outlook.blocked:
        return Choice.AVOID
    if outlook.fightable:
        return Choice.FIGHT
    return Choice.RETREAT


# --- getting health back ---

_REACH = 3  # pixels: near enough to a heart's middle to have picked it up
_APPEAR = 30  # frames after a pot is thrown for what was under it to show
_HEART_WAIT = 240  # frames to spend walking to one heart


def _over(reach: Reach, heart: Sprite, layer: int) -> Point | None:
    """Where Link can stand with his body over a heart: as near its middle as he can get."""
    centre = heart.centre
    ideal = (centre.x - 8, centre.y - 16)
    shifts = sorted(
        ((dx, dy) for dx in range(-16, 17, 4) for dy in range(-16, 17, 4)),
        key=lambda shift: (max(abs(shift[0]), abs(shift[1])), shift),
    )
    for dx, dy in shifts:
        spot = (ideal[0] + dx, ideal[1] + dy)
        # Four pixels of his body over it, each way, is a sure touch.
        x, y, width, height = heart.box
        inner = (x + 4, y + 4, width - 8, height - 8)
        if gap(body(*spot), inner) == 0 and reach.frames_to(*spot, layer) is not None:
            return spot
    return None


class Forager:
    """Gets health back: picks up hearts lying in the room, and lifts pots to look for more.

    Call `update` once a frame with the state, the tile grid and the room's
    objects, and hold the buttons it gives. It is `done` when Link's health is
    full, or when there is no heart left to pick up and no pot left to lift.
    `gained` is the health it got, in eighths of a heart, and `picked` how
    many times it went up. When `reread` is
    True the tiles should be read afresh: a pot has gone.

    What a pot holds is found by lifting it. Nothing here knows beforehand.
    """

    def __init__(self, wary: Wary | None = None, pots: int = 6) -> None:
        self.wary = wary
        self.done = False
        self.reason = "looking for hearts"
        self.reread = False
        self.gained = 0
        self.lifted = 0
        self.picked = 0
        self._pots_left = pots
        self._tried: set[int] = set()
        self._skip: set[int] = set()
        self._navigator: Navigator | None = None
        self._heart: tuple[int, int] | None = None
        self._clearing: Clearing | None = None
        self._pot: int | None = None
        self._settle = 0
        self._health: int | None = None
        self._home: tuple[int, int, int] | None = None

    def _strands(
        self, grid: TileGrid, field: Sequence[tuple[Box, int]], spot: Point, layer: int
    ) -> bool:
        """Whether Link, once at a spot, could not walk back to where he began: off a
        ledge, say, from the chests he came for."""
        if self._home is None:
            return False
        x, y, home_layer = self._home
        back = NavGrid(grid, danger=field).reach((*spot, layer))
        return back.frames_to(x, y, home_layer) is None

    def available(self, state: GameState, room: RoomObjects | None) -> bool:
        """Whether there is anything left to try: a heart to walk to, or a pot to lift."""
        if any(sprite.slot not in self._skip for sprite in hearts(state)):
            return True
        return bool(self._pots(state, room))

    def _pots(self, state: GameState, room: RoomObjects | None) -> list[RoomObject]:
        """The pots not yet tried, on the layer Link is on."""
        if room is None or self._pots_left <= 0:
            return []
        layer = min(state.link.layer, 1)
        return [
            pot for pot in room.pots if pot.slot not in self._tried and min(pot.layer, 1) == layer
        ]

    def _finish(self, reason: str) -> Button:
        self.done, self.reason = True, reason
        return Button.NONE

    def update(self, state: GameState, grid: TileGrid | None, room: RoomObjects | None) -> Button:
        self.reread = False
        if self.done:
            return Button.NONE
        link = state.link
        if self._health is not None and link.health > self._health:
            self.gained += link.health - self._health
            self.picked += 1
        self._health = link.health
        if state.screen in (Screen.DYING, Screen.GAME_OVER):
            return self._finish("Link died")
        if link.health >= link.max_health:
            return self._finish("health is full")
        if grid is None or not state.can_act:
            self.reason = "waiting until Link can move"
            if self._clearing is None:
                self._navigator = None
            return Button.NONE
        field = self.wary.field if self.wary is not None else ()
        if self._home is None:
            self._home = (link.x, link.y, link.layer)

        if self._clearing is not None:
            buttons = self._clearing.update(state, grid)
            self.reread = self._clearing.reread
            self.reason = self._clearing.reason
            if not self._clearing.done:
                return buttons
            if self._clearing.problem is None:
                self.lifted += 1
                self._settle = _APPEAR
            self._clearing = None
            self.reread = True  # where the pot stood is floor now
            return Button.NONE
        if self._settle:
            self._settle -= 1
            if not hearts(state):
                self.reason = "seeing what was under the pot"
                return Button.NONE
            self._settle = 0

        # A heart on the floor is worth more than a pot that may be empty.
        lying = [sprite for sprite in hearts(state) if sprite.slot not in self._skip]
        if lying:
            heart = lying[0]
            if self._navigator is None or self._heart != (heart.slot, heart.kind):
                reach = NavGrid(grid, danger=field).reach((link.x, link.y, link.layer))
                spot = _over(reach, heart, min(link.layer, 1))
                if spot is None or self._strands(grid, field, spot, min(link.layer, 1)):
                    self._skip.add(heart.slot)  # nowhere to stand that touches it, or no way back
                    return Button.NONE
                self._navigator = Navigator(spot, tolerance=_REACH, timeout=_HEART_WAIT)
                self._heart = (heart.slot, heart.kind)
            buttons = self._navigator.update(state, grid, (), field)
            self.reread = self._navigator.reread
            self.reason = f"going to the {heart.name}"
            if self._navigator.done:
                arrived = self._navigator.outcome is Outcome.ARRIVED
                self._navigator = None
                if not arrived:
                    self._skip.add(heart.slot)  # no way to it, or it took too long
            return buttons
        self._navigator = None

        pots = self._pots(state, room)
        if pots:
            reach = NavGrid(grid, danger=field).reach((link.x, link.y, link.layer))
            spots = [(reach.object_spot(pot), pot) for pot in pots]
            spots = [
                (spot, pot)
                for spot, pot in spots
                if spot is None or not self._strands(grid, field, spot.point, spot.layer)
            ]
            near = [(spot.frames, pot.slot, pot) for spot, pot in spots if spot is not None]
            for _, pot in spots:
                self._tried.add(pot.slot)  # those with no way to them are not tried again
            if near:
                _, _, pot = min(near)
                for _, other in spots:
                    if other.slot != pot.slot and reach.object_spot(other) is not None:
                        self._tried.discard(other.slot)
                self._pots_left -= 1
                self._clearing = Clearing(Clear((pot.position.x, pot.position.y)), reach)
                self.reason = f"going to the pot at ({pot.position.x},{pot.position.y})"
                return Button.NONE
        return self._finish("no heart left to pick up and no pot left to lift")


_EDGE = 24  # pixels from the edge of the room that getting clear keeps away from
_SAFEST = 240  # frames of walking within which getting clear looks for the safest place


def safest(
    reach: Reach, link: Link, threats: Sequence[Threat], within: float = _SAFEST
) -> Point | None:
    """The place Link can walk to, in a few seconds, that is furthest from every enemy.

    Each place's worth is how far it is from the nearest enemy, less a little
    for how long it takes to get to. Places near the edge of the room are left
    out: walking to one can carry Link over it, into the next room. None if
    there is no enemy, or nowhere to go.
    """
    if not threats:
        return None
    layer = min(link.layer, 1)
    grid = reach.nav.grid
    left, top = grid.x + _EDGE, grid.y + _EDGE
    right, bottom = grid.x + grid.width * TILE - _EDGE, grid.y + grid.height * TILE - _EDGE
    best: tuple[float, Point] | None = None
    for (x, y), frames in reach.within(within, layer):
        if not (left <= x and x + 16 <= right and top <= y + 8 and y + 24 <= bottom):
            continue
        mine = body(x, y)
        apart = min(gap(mine, threat.at(frames / 2)) for threat in threats)
        worth = apart - frames / 8
        if best is None or worth > best[0]:
            best = (worth, (x, y))
    return best[1] if best else None


class Retreat:
    """Walks Link to the safest ground in the room, and keeps him there.

    Call `update` once a frame. It never finishes by itself: the owner stops
    asking when the danger is over. `clear` is how many pixels off the nearest
    enemy is.
    """

    def __init__(self, wary: Wary, again: int = 45) -> None:
        self.wary = wary
        self.again = again
        self.reason = "getting clear"
        self.clear = 0
        self.frames = 0
        self._navigator: Navigator | None = None
        self._chosen = 0

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        self.frames += 1
        link = state.link
        threats = self.wary.threats
        mine = body(link.x, link.y)
        self.clear = min((gap(mine, threat.box) for threat in threats), default=10_000)
        if grid is None or not state.can_act:
            self._navigator = None
            self.reason = "waiting until Link can move"
            return Button.NONE
        if not threats:
            self.reason = "nothing to get clear of"
            return Button.NONE
        stale = self._navigator is None or self._navigator.done
        if stale or self.frames - self._chosen >= self.again:
            # Only a few seconds' walk is looked at: outdoors the whole area is huge.
            start = (link.x, link.y, link.layer)
            reach = NavGrid(grid, danger=self.wary.field).reach(start, limit=_SAFEST)
            spot = safest(reach, link, threats, _SAFEST)
            self._chosen = self.frames
            if spot is None:
                self._navigator = None
            elif self._navigator is None or self._navigator.done or self._navigator.goal != spot:
                self._navigator = Navigator(spot, tolerance=4)
        wanted = Button.NONE
        if self._navigator is not None and not self._navigator.done:
            wanted = self._navigator.update(state, grid, (), self.wary.field)
        self.reason = f"getting clear: the nearest enemy is {self.clear} pixels off"
        return self.wary.steer(state, grid, wanted)


# --- after dying ---

_MENU_WAIT = 40  # frames the game over menu is left alone before A is pressed
_TAP = (2, 28)
_IN_BED = 240  # frames of being held, after the menu, before Link is taken to be in his bed
_REVIVE = 3600  # frames from death to being back in control before giving up
_SAVE_AND_QUIT = 1  # the game over menu's line that saves and goes back to the title screen


class Continue:
    """Answers the game over menu, and waits until Link is back in the game.

    The menu's first line is to save and continue, and the cursor starts on
    it, so A is all it takes. The game then puts Link at the last doorway he
    came in by, or at his house, with his health given back. Early in the game
    that is his bed, with the opening played again: its text boxes are pressed
    past, and when he has been held for four seconds A and Right are tapped to
    get him up. Call `update` once
    a frame from the moment he dies. `problem` is set if he is not back in
    control in a minute.

    With `quit`, it saves and quits instead, the menu's second line, and is
    done once the title screen is up: a file loaded from there can start at
    the sanctuary. `update` is then given the menu's cursor.

    With a fairy in a bottle no menu comes: she brings Link back where he fell,
    and it is done, with `revived` set, once he is in control again.
    """

    def __init__(self, quit: bool = False) -> None:
        self.quit = quit
        self.done = False
        self.problem: str | None = None
        self.reason = "dying"
        self.frames = 0
        self.revived = False
        self._died = False
        self._menu = 0
        self._steady = 0
        self._talked = 0
        self._held = 0

    def update(self, state: GameState, cursor: int = 0) -> Button:
        if self.done:
            return Button.NONE
        self.frames += 1
        if self.frames > _REVIVE:
            self.done, self.problem = True, f"not back in the game {_REVIVE} frames after dying"
            return Button.NONE
        if state.screen is Screen.DYING:
            self._died = True
            self.reason = "dying"
            return Button.NONE
        if state.screen is Screen.GAME_OVER:
            self._menu += 1
            wait = self._menu - _MENU_WAIT
            press = wait > 0 and (wait - 1) % sum(_TAP) < _TAP[0]
            if self.quit and cursor != _SAVE_AND_QUIT:
                self.reason = "moving to save and quit"
                return Button.DOWN if press else Button.NONE
            self.reason = (
                "choosing to save and quit" if self.quit else "choosing to save and continue"
            )
            return Button.A if press else Button.NONE
        if self.quit and self._menu and state.screen is Screen.TITLE:
            self.done = True
            self.reason = "saved and quit"
            return Button.NONE
        if self._menu and state.screen is Screen.DIALOG:
            # Put back at the start of the game, Link is spoken to again. Press past it.
            self._talked += 1
            self.reason = "pressing past a text box"
            return Button.A if (self._talked - 1) % 8 < 2 else Button.NONE
        self._steady = self._steady + 1 if state.can_act else 0
        self._held = 0 if state.can_act or not self._menu else self._held + 1
        if self._held > _IN_BED:
            # Put back in his bed, Link lies there until the controller is touched.
            self.reason = "getting Link up"
            beat = (self._held - _IN_BED) % 30
            return Button.A if beat < 2 else Button.RIGHT if 15 <= beat < 17 else Button.NONE
        if self._died and not self._menu and self._steady >= 3:
            self.done = self.revived = True
            self.reason = "brought back by a fairy"
        elif self._menu and self._steady >= 3:
            self.done = True
            self.reason = f"back in {state.location.name}"
        else:
            self.reason = "waiting to be put back in the game"
        return Button.NONE


# --- through an exit, carefully ---

_THINK = 15  # frames between looks at whether an enemy is in the way
_WAIT_CLEAR = 600  # frames to wait for an enemy that cannot be fought to move out of the way
_WAIT_NEAR = 48
"""Pixels off an enemy that cannot be fought is waited for from. Those that roam, as
the deadrocks of Death Mountain do, have mostly gone by when Link gets there."""
_GOT_ON = 64  # pixels from where Link last waited that make the next wait a new one


class Careful:
    """Takes Link through an exit and keeps him alive on the way.

    It is a `Crossing` with the rest of this module round it. The way keeps
    clear of enemies, and Link steps out of the way of one about to touch him.
    An enemy standing in the only way is fought, if the fighter knows its
    kind, and waited out from safe ground if not. With his health low, hearts
    lying in the room are picked up and pots are lifted for more before he
    goes on.

    Call `update` once a frame with the state and the tile grid. Give it the
    room's objects when it is made, if Link is indoors: without them it knows
    of no pots. `log` lists what was chosen, with the frame,
    and a `trace` is given each as a `choice` event, and a `recovered` event
    when health has been got back.
    """

    def __init__(
        self,
        exit_: Exit,
        *,
        talk: bool = True,
        fight: bool = True,
        forage: bool = True,
        fightable: frozenset[int] = FIGHTABLE,
        room: RoomObjects | None = None,
        trace: Trace | None = None,
        costs: Costs | None = None,
    ) -> None:
        self.exit = exit_
        self.costs = costs
        self.room = room
        self.trace = trace
        self.talk = talk
        self.fight = fight
        self.forage = forage
        self.fightable = fightable
        self.wary = Wary()
        self.done = False
        self.problem: str | None = None
        self.reason = f"going to the {exit_}"
        self.frames = 0
        self.reread = False
        self.fights = 0
        self.swings = 0
        self.gained = 0
        self.log: list[tuple[int, Choice, str]] = []
        self._crossing = Crossing(exit_, talk=talk, costs=costs)
        self._fighter: Fighter | None = None
        self._forager: Forager | None = None
        self._retreat: Retreat | None = None
        self._waited = 0
        self._waited_at: Point | None = None
        self._spent = False
        self._kinds: dict[int, int] = {}

    @property
    def left(self) -> str | None:
        return self._crossing.left

    @property
    def recoveries(self) -> list[Recovery]:
        return self._crossing.recoveries

    @property
    def dodges(self) -> int:
        return self.wary.dodges

    def arrival(self, state: GameState) -> Arrival:
        return Arrival(
            self.exit, self.left or state.location.name, state, self.frames, self.problem
        )

    def _fail(self, problem: str) -> Button:
        self.done, self.problem, self.reason = True, problem, problem
        return Button.NONE

    def _note(self, choice: Choice, why: str) -> None:
        self.log.append((self.frames, choice, why))
        if self.trace is not None:
            self.trace.event("choice", choice=choice.value, why=why)

    def _restart(self) -> None:
        """Start the walk to the exit afresh, from wherever Link now is."""
        self._crossing = Crossing(self.exit, talk=self.talk, costs=self.costs)
        self.reread = True

    def update(self, state: GameState, grid: TileGrid | None, avoid: Sequence[Box] = ()) -> Button:
        """One frame. `avoid` is not used: it is there so this can stand in for a `Crossing`."""
        self.reread = False
        room = self.room
        if self.done:
            return Button.NONE
        self.frames += 1
        self.wary.look(state, grid)
        for sprite in state.enemies:
            self._kinds[sprite.slot] = sprite.kind
        if state.screen in (Screen.DYING, Screen.GAME_OVER):
            return self._fail("Link died")

        if self._fighter is not None:
            buttons = self._fighter.update(state, grid)
            self.reason = f"fighting: {self._fighter.reason}"
            if self._fighter.done:
                self.swings += self._fighter.swings
                self._fighter = None
                self._restart()
            return buttons
        if self._forager is not None:
            buttons = self._forager.update(state, grid, room)
            self.reread = self._forager.reread
            self.reason = f"getting health back: {self._forager.reason}"
            if self._forager.done:
                self.gained += self._forager.gained
                if self.trace is not None:
                    self.trace.event(
                        "recovered",
                        gained=self._forager.gained,
                        pots=self._forager.lifted,
                        health=state.link.health,
                    )
                self._spent = not self._forager.available(state, room)
                self._forager = None
                self._restart()
                return Button.NONE
            return self.wary.steer(state, grid, buttons)

        here = self._crossing.left in (None, state.location.name)
        # Swimming, he can neither fight nor stand and wait: he goes on.
        ashore = not state.link.swimming
        if here and ashore and grid is not None and state.can_act and self.frames % _THINK == 1:
            choice, threat = self._look(state, grid, room)
            if choice is Choice.HEAL:
                self._forager = Forager(self.wary)
                self._note(choice, f"health is down to {state.link.health / HEART:g} hearts")
                self._retreat = None
                return Button.NONE
            if choice is Choice.FIGHT and threat is not None:
                slot = threat.slot
                self._fighter = swordsman(lambda sprite: sprite.slot == slot, spin=False)
                self.fights += 1
                self._note(choice, f"the {threat.name} is standing in the only way")
                self._retreat = None
                return Button.NONE
            if choice is Choice.RETREAT and threat is not None:
                x, y = state.link.x, state.link.y
                last = self._waited_at
                if last is None or max(abs(x - last[0]), abs(y - last[1])) > _GOT_ON:
                    self._waited, self._waited_at = 0, (x, y)
                if self._retreat is None:
                    self._retreat = Retreat(self.wary)
                    self._note(choice, f"the {threat.name} is in the way and cannot be fought")
            elif self._retreat is not None:
                self._retreat = None
                self._restart()
        if self._retreat is not None:
            self._waited += 1
            if self._waited > _WAIT_CLEAR:
                return self._fail("an enemy that cannot be fought stayed in the only way")
            buttons = self._retreat.update(state, grid)
            self.reason = self._retreat.reason
            return buttons

        boxes = sprite_boxes(state) if grid is not None else ()
        wanted = self._crossing.update(state, grid, boxes, self.wary.field)
        self.reread = self.reread or self._crossing.reread
        self.reason = self._crossing.reason
        if self._crossing.done:
            self.done, self.problem = True, self._crossing.problem
            return Button.NONE
        if not here:
            return wanted
        buttons = self.wary.steer(state, grid, wanted)
        if self.wary.dodging is not None:
            self.reason = f"stepping out of the way of the {self.wary.dodging.name}"
        return buttons

    def _look(
        self, state: GameState, grid: TileGrid, room: RoomObjects | None
    ) -> tuple[Choice, Threat | None]:
        link = state.link
        in_way = None
        standing = [
            threat
            for threat in self.wary.threats
            if self._kinds.get(threat.slot) not in HOARDERS
            and (
                (self.fight and self._kinds.get(threat.slot) in self.fightable)
                or gap(body(link.x, link.y), threat.box) <= _WAIT_NEAR
            )
        ]
        if standing:
            in_way = blocker(grid, link, self.exit.spot, self.exit.layer, standing)
        fightable = (
            self.fight and in_way is not None and self._kinds.get(in_way.slot) in self.fightable
        )
        is_low = low(link)
        available = (
            self.forage
            and not self._spent
            and is_low
            and (bool(hearts(state)) or bool(room is not None and room.pots))
        )
        outlook = Outlook(is_low, available, in_way is not None, fightable)
        return choose(outlook), in_way


def take_carefully(
    emulator: Emulator,
    exit_: Exit,
    tiles: TileReader,
    *,
    fight: bool = True,
    forage: bool = True,
    on_frame: Callable[[GameState, Button, Careful], None] | None = None,
) -> tuple[Arrival, Careful]:
    """Go through an exit with `Careful`, stepping the game. Check `arrival.arrived`."""
    state = GameState.read(emulator)
    grid = tiles.update(emulator, state)
    room = read_room(emulator, state, grid) if grid is not None and state.is_indoors else None
    careful = Careful(exit_, fight=fight, forage=forage, room=room)
    while True:
        buttons = careful.update(state, grid)
        if careful.reread:
            tiles.invalidate()
        if careful.done:
            return careful.arrival(state), careful
        if on_frame:
            on_frame(state, buttons, careful)
        state = step(emulator, buttons)
        grid = tiles.update(emulator, state)


# --- across the world, and on after a death ---


class Persistent:
    """Follows a route to a region of the world graph, and carries on after dying.

    It plans from wherever Link is and follows the plan with a `Traveller`.
    When Link dies it answers the game over menu, finds where the game has put
    him, and plans again from there. After `lives` deaths it gives up. Unless
    `careful` is turned off, every exit on the way is taken with `Careful`.

    Call `update` once a frame with the emulator. When `done` is set,
    `problem` is None if Link is in the goal region.
    """

    def __init__(
        self,
        graph: WorldGraph,
        goal: str,
        tiles: TileReader,
        entrances: Entrances | None = None,
        *,
        vanilla: bool = False,
        lives: int = 3,
        careful: bool = True,
        trace: Trace | None = None,
    ) -> None:
        self.graph = graph
        self.careful = careful
        self.goal = goal
        self.tiles = tiles
        self.entrances = entrances
        self.vanilla = vanilla
        self.lives = lives
        self.trace = trace
        self.done = False
        self.problem: str | None = None
        self.reason = "starting"
        self.deaths = 0
        self.frames = 0
        self.traveller: Traveller | None = None
        self._continue: Continue | None = None

    def _fail(self, problem: str) -> Button:
        self.done, self.problem, self.reason = True, problem, problem
        return Button.NONE

    def update(self, emulator: Emulator) -> Button:
        if self.done:
            return Button.NONE
        self.frames += 1
        if self._continue is not None:
            state = GameState.read(emulator)
            buttons = self._continue.update(state)
            self.reason = self._continue.reason
            if self._continue.done:
                if self._continue.problem:
                    return self._fail(self._continue.problem)
                self._continue = None
                self.tiles.invalidate()
                if self.trace is not None:
                    self.trace.event("continued", place=state.location.name, deaths=self.deaths)
            return buttons
        if self.traveller is None:
            state = GameState.read(emulator)
            grid = self.tiles.update(emulator, state)
            if state.screen in (Screen.DYING, Screen.GAME_OVER):
                return self._died()
            if grid is None or not state.can_act:
                self.reason = "waiting to look round"
                return Button.NONE
            here = self.graph.locate(state, grid)
            if here is None:
                return self._fail(f"{state.location.name} is in no region of the graph")
            plan = self.graph.route(
                here.key,
                self.goal,
                having(state),
                vanilla=self.vanilla,
                keys=state.inventory.keys or 0,
            )
            if isinstance(plan, Blocked):
                return self._fail(str(plan))
            self.traveller = Traveller(
                self.graph,
                plan,
                self.tiles,
                self.entrances,
                trace=self.trace,
                cross=self._careful if self.careful else None,
            )
        buttons = self.traveller.update(emulator)
        self.reason = self.traveller.reason
        if self.traveller.done:
            problem = self.traveller.problem
            if problem is None:
                self.done = True
                return Button.NONE
            if "Link died" in problem:
                return self._died()
            return self._fail(problem)
        return buttons

    def _careful(self, exit_: Exit, room: RoomObjects | None, costs: Costs | None) -> Careful:
        return Careful(exit_, room=room, trace=self.trace, costs=costs)

    def _died(self) -> Button:
        self.deaths += 1
        self.traveller = None
        if self.deaths > self.lives:
            return self._fail(f"Link died {self.deaths} times on the way to {self.goal}")
        self._continue = Continue()
        self.reason = "Link died: continuing"
        return Button.NONE
