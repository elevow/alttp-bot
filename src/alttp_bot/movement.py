"""Walk Link to a pixel, along a list of waypoints, or turn him on the spot.

This is the layer that turns "be at (x, y)" into button presses. It does not
find a way round anything: it walks straight at each waypoint, and says so if
something stops it. Finding the waypoints is path-finding's job.

A `Mover` is asked for the buttons to hold once a frame, so it fits anything
that steps the game itself. `move_to` and `follow` step the game for you.

How Link moves, as measured in the game and read from its walking code:

- Straight, he covers 1.5 pixels a frame: 1, 2, 1, 2. Diagonally, 1 pixel on
  each axis. Slower speeds are in `pace`.
- He stops on the frame the buttons are let go.
- After a frame with no direction held, the first frame of walking moves him
  exactly 1 pixel right or down, or exactly 2 pixels left or up. `Mover` uses
  that to land on an exact pixel.
- Walking into the corner of something, the game slides him round it by itself.
"""

import enum
import itertools
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from alttp_bot import memory_map as mm
from alttp_bot.control import step
from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import Facing, GameState, Link, Screen
from alttp_bot.tiles import TileGrid

type Point = tuple[int, int]

BUTTON: dict[Facing, Button] = {
    Facing.UP: Button.UP,
    Facing.DOWN: Button.DOWN,
    Facing.LEFT: Button.LEFT,
    Facing.RIGHT: Button.RIGHT,
}
VECTOR: dict[Facing, Point] = {
    Facing.UP: (0, -1),
    Facing.DOWN: (0, 1),
    Facing.LEFT: (-1, 0),
    Facing.RIGHT: (1, 0),
}
OPPOSITE: dict[Facing, Facing] = {
    Facing.UP: Facing.DOWN,
    Facing.DOWN: Facing.UP,
    Facing.LEFT: Facing.RIGHT,
    Facing.RIGHT: Facing.LEFT,
}

# The game's own walking speeds, in sixteenths of a pixel a frame: (straight, diagonal).
_WALK = (24, 16)
_SLOW = (20, 13)  # carrying something, or feet in shallow water or tall grass
_SLOWEST = (16, 8)  # both at once
_STAIRS = (11, 11)  # the table's 10, and 1 more the game adds while on stairs
_DASH = (64, 42)

DEFAULT_TOLERANCE = 1
PASS_RADIUS = 3  # how near a waypoint that is not the last counts as reaching it
PATIENCE = 60  # frames without getting any nearer before giving up
_STALL = 4  # frames of not moving at all before an axis is taken to be blocked
_BLOCK = 20  # frames to leave a blocked axis alone


def pace(link: Link, diagonal: bool = False) -> float:
    """How many pixels a frame Link covers now, on each axis he is moving along."""
    if link.speed_mode == mm.SPEED_DASH:
        table = _DASH
    elif link.stair_drag or link.speed_mode == mm.SPEED_STAIRS:
        table = _STAIRS
    else:
        carrying = link.speed_mode == mm.SPEED_CARRYING
        if carrying and link.wading:
            table = _SLOWEST
        elif carrying or link.wading:
            table = _SLOW
        else:
            table = _WALK
    return table[1 if diagonal else 0] / 16


class Outcome(enum.Enum):
    ARRIVED = "arrived"
    BLOCKED = "blocked"  # something is in the way: Link stopped getting nearer
    TIMED_OUT = "timed out"
    INTERRUPTED = "interrupted"  # a text box came up, or Link left the place
    UNREACHABLE = "unreachable"  # path-finding found no way there; see `pathfinding`


@dataclass(frozen=True)
class MoveResult:
    outcome: Outcome
    state: GameState
    """The game after the last frame."""
    target: Point
    """The waypoint Link was walking to when it ended: the last one, if he arrived."""
    frames: int

    @property
    def arrived(self) -> bool:
        return self.outcome is Outcome.ARRIVED

    @property
    def offset(self) -> Point:
        """How far Link is from the target, as (x, y) pixels."""
        return self.state.link.x - self.target[0], self.state.link.y - self.target[1]

    def __str__(self) -> str:
        link = self.state.link
        return (
            f"{self.outcome.value} after {self.frames} frames at ({link.x},{link.y}), "
            f"going to ({self.target[0]},{self.target[1]})"
        )


def _sign(value: int) -> int:
    return (value > 0) - (value < 0)


def _buttons(dx: int, dy: int) -> Button:
    """The buttons that move Link along the signs of dx and dy."""
    buttons = Button.NONE
    if dx:
        buttons |= Button.RIGHT if dx > 0 else Button.LEFT
    if dy:
        buttons |= Button.DOWN if dy > 0 else Button.UP
    return buttons


_HORIZONTAL = Button.LEFT | Button.RIGHT
_VERTICAL = Button.UP | Button.DOWN


def steer(
    position: Point,
    target: Point,
    origin: Point,
    straight: float = 1.5,
    diagonal: float = 1.0,
    blocked: tuple[bool, bool] = (False, False),
) -> Button:
    """The buttons that take Link one frame along the line from `origin` to `target`.

    Link has eight directions, so he follows a line of any other slope by
    mixing straight frames with diagonal ones. Of the moves that bring him
    nearer on some axis, this picks the one that leaves him closest to the line.
    `blocked` rules out moves along x or y. With no move left it gives NONE.
    """
    dx, dy = target[0] - position[0], target[1] - position[1]
    sx, sy = _sign(dx), _sign(dy)
    ax, ay = abs(dx), abs(dy)
    moves: list[tuple[float, float]] = []
    # One pixel left on an axis is covered by a diagonal frame, which moves exactly one.
    if sx and not blocked[0] and (ax > 1 or not ay):
        moves.append((sx * straight, 0.0))
    if sy and not blocked[1] and (ay > 1 or not ax):
        moves.append((0.0, sy * straight))
    if sx and sy and not any(blocked):
        moves.append((sx * diagonal, sy * diagonal))
    if not moves:
        return Button.NONE
    lx, ly = target[0] - origin[0], target[1] - origin[1]
    length = math.hypot(lx, ly)

    def cost(move: tuple[float, float]) -> tuple[float, float]:
        x, y = position[0] + move[0], position[1] + move[1]
        off_line = abs((x - origin[0]) * ly - (y - origin[1]) * lx) / length if length else 0.0
        return round(off_line, 3), math.hypot(target[0] - x, target[1] - y)

    mx, my = min(moves, key=cost)
    return _buttons(_sign(int(mx * 16)), _sign(int(my * 16)))


class Mover:
    """Walks Link through `waypoints`, one frame at a time.

    Call `update` with each frame's state and hold the buttons it gives for the
    next frame. When `outcome` is set the walk is over and `update` gives NONE.

    Link passes the waypoints before the last without stopping, as soon as he
    is within `pass_radius` of one or has gone past it. He stops on the last
    one, within `tolerance` pixels on both axes. A tolerance of 0 is allowed.

    The walk ends early, with an outcome other than ARRIVED, if Link gets no
    nearer for `patience` frames, if `timeout` frames pass, if a text box
    opens, or if Link leaves the room or area he started in.
    """

    def __init__(
        self,
        waypoints: Sequence[Point],
        tolerance: int = DEFAULT_TOLERANCE,
        *,
        pass_radius: int = PASS_RADIUS,
        patience: int = PATIENCE,
        timeout: int | None = None,
    ) -> None:
        if not waypoints:
            raise ValueError("a walk needs at least one waypoint")
        if tolerance < 0:
            raise ValueError("tolerance cannot be negative")
        self.waypoints = tuple(waypoints)
        self.tolerance = tolerance
        self.pass_radius = pass_radius
        self.patience = patience
        self.timeout = timeout
        self.outcome: Outcome | None = None
        self.frames = 0
        self.reason = "starting"
        """What the last `update` did, in words, for a run log."""
        self._index = 0
        self._origin: Point | None = None
        self._place: str | None = None
        self._last: Point | None = None
        self._held = Button.NONE
        self._stalled = 0
        self._blocked = [0, 0]
        self._best = math.inf
        self._since_best = 0

    @property
    def target(self) -> Point:
        """The waypoint Link is walking to now."""
        return self.waypoints[self._index]

    @property
    def done(self) -> bool:
        return self.outcome is not None

    def _end(self, outcome: Outcome, reason: str) -> Button:
        self.outcome = outcome
        self.reason = reason
        self._held = Button.NONE
        return Button.NONE

    def _budget(self, start: Point, link: Link) -> int:
        points = (start, *self.waypoints)
        length = sum(
            abs(bx - ax) + abs(by - ay) for (ax, ay), (bx, by) in itertools.pairwise(points)
        )
        return int(2 * length / pace(link, diagonal=True)) + 240

    def update(self, state: GameState) -> Button:
        if self.outcome is not None:
            return Button.NONE
        link = state.link
        here = (link.x, link.y)
        if self._place is None:
            self._place = state.location.name
            self._origin = here
            if self.timeout is None:
                self.timeout = self._budget(here, link)
        elif state.location.name != self._place:
            return self._end(Outcome.INTERRUPTED, f"left {self._place} for {state.location.name}")
        if state.screen is Screen.DIALOG:
            return self._end(Outcome.INTERRUPTED, "a text box opened")
        assert self._origin is not None and self.timeout is not None
        if self.frames >= self.timeout:
            return self._end(Outcome.TIMED_OUT, f"not there after {self.frames} frames")
        self.frames += 1
        if not state.can_act:
            # Thrown back, hopping a ledge, or the screen is scrolling: wait it out.
            self._last, self._held, self._stalled = None, Button.NONE, 0
            self.reason = "waiting until Link can move"
            return Button.NONE

        self._notice(here)
        # Pass every waypoint but the last without stopping.
        while self._index < len(self.waypoints) - 1 and self._passed(here):
            self._origin = self.target
            self._index += 1
            self._best, self._since_best = math.inf, 0

        tx, ty = self.target
        dx, dy = tx - here[0], ty - here[1]
        ax, ay = abs(dx), abs(dy)
        final = self._index == len(self.waypoints) - 1
        if final and ax <= self.tolerance and ay <= self.tolerance:
            return self._end(Outcome.ARRIVED, f"at ({tx},{ty})")

        if ax + ay < self._best:
            self._best, self._since_best = ax + ay, 0
        else:
            self._since_best += 1
            if self._since_best >= self.patience:
                return self._end(
                    Outcome.BLOCKED, f"no nearer to ({tx},{ty}) for {self.patience} frames"
                )

        if final and ax + ay == 1:
            # A held step could be 2 pixels and carry Link past. Everywhere else a
            # straight step has 2 pixels of room, or a diagonal one covers exactly 1.
            buttons = self._tap(dx, dy)
        else:
            blocked = (self._blocked[0] > 0, self._blocked[1] > 0)
            buttons = steer(
                here, self.target, self._origin, pace(link), pace(link, diagonal=True), blocked
            )
            if buttons is Button.NONE:  # every way is blocked: lean on it and let the game slide
                buttons = _buttons(dx, dy)
            self.reason = f"walking to ({tx},{ty})"
        self._last, self._held = here, buttons
        return buttons

    def _passed(self, here: Point) -> bool:
        assert self._origin is not None
        tx, ty = self.target
        if max(abs(tx - here[0]), abs(ty - here[1])) <= self.pass_radius:
            return True
        # Past the end of the line that leads to it.
        ox, oy = self._origin
        along = (here[0] - tx) * (tx - ox) + (here[1] - ty) * (ty - oy)
        return along >= 0 and (tx, ty) != (ox, oy)

    def _notice(self, here: Point) -> None:
        """Compare where Link is with where the last buttons should have put him."""
        for axis in (0, 1):
            self._blocked[axis] = max(0, self._blocked[axis] - 1)
        if self._last is None or self._held is Button.NONE:
            self._stalled = 0
            return
        moved = (here[0] != self._last[0], here[1] != self._last[1])
        pressed = (bool(self._held & _HORIZONTAL), bool(self._held & _VERTICAL))
        if not any(moved):
            self._stalled += 1
            if self._stalled >= _STALL:
                for axis in (0, 1):
                    if pressed[axis]:
                        self._blocked[axis] = _BLOCK
                self._stalled = 0
        else:
            self._stalled = 0
        if moved != pressed:
            # A wall stopped one axis, or the game slid Link round a corner. Take the
            # line from here, so the next frames do not fight to get back to the old one.
            self._origin = here

    def _tap(self, dx: int, dy: int) -> Button:
        """The last pixel: one-frame presses, each after a frame of nothing.

        Such a press moves Link 1 pixel right or down, or 2 left or up. So a last
        pixel left or up is reached by stepping 2 past it and 1 back.
        """
        tx, ty = self.target
        self.reason = f"stepping onto ({tx},{ty})"
        if self._held is not Button.NONE:
            return Button.NONE
        if abs(dx) > self.tolerance:
            return _buttons(dx, 0)
        return _buttons(0, dy)

    def result(self, state: GameState) -> MoveResult:
        """The result so far, given the state after the last frame."""
        return MoveResult(self.outcome or Outcome.TIMED_OUT, state, self.target, self.frames)


def follow(
    emulator: Emulator,
    waypoints: Sequence[Point],
    tolerance: int = DEFAULT_TOLERANCE,
    *,
    timeout: int | None = None,
    on_frame: Callable[[GameState, Button], None] | None = None,
) -> MoveResult:
    """Walk Link through the waypoints, stepping the game until the walk ends.

    It does not raise when Link fails to arrive: check `result.arrived`.
    `on_frame` is called before each frame with the state and the buttons chosen.
    """
    mover = Mover(waypoints, tolerance, timeout=timeout)
    state = GameState.read(emulator)
    while True:
        buttons = mover.update(state)
        if mover.done:
            return mover.result(state)
        if on_frame:
            on_frame(state, buttons)
        state = step(emulator, buttons)


def move_to(
    emulator: Emulator,
    x: int,
    y: int,
    tolerance: int = DEFAULT_TOLERANCE,
    *,
    timeout: int | None = None,
) -> MoveResult:
    """Walk Link straight to (x, y), to within `tolerance` pixels on both axes."""
    return follow(emulator, [(x, y)], tolerance, timeout=timeout)


class Turner:
    """Turns Link to face a direction, one frame at a time. See `face`.

    Call `update` with each frame's state and hold the buttons it gives. When
    `done` is set, `turned` says whether Link faces the right way.
    """

    def __init__(self, facing: Facing, exact: bool = True) -> None:
        self.facing = facing
        self.exact = exact
        self.done = False
        self.turned = False
        self.reason = f"turning to face {facing.name.lower()}"
        self._start: Point | None = None
        self._frame = 0
        self._stepped_back = False
        self._settling = False

    def _ahead(self, state: GameState) -> int:
        """How far forward of the start Link is. Negative is behind it."""
        assert self._start is not None
        vx, vy = VECTOR[self.facing]
        return (state.link.x - self._start[0]) * vx + (state.link.y - self._start[1]) * vy

    def _finish(self, state: GameState) -> Button:
        self.done = True
        self.turned = state.link.facing is self.facing
        return Button.NONE

    def update(self, state: GameState) -> Button:
        if self.done:
            return Button.NONE
        if self._start is None:
            self._start = (state.link.x, state.link.y)
            if state.link.facing is self.facing or not state.can_act:
                return self._finish(state)
        if self._settling:
            return self._finish(state)
        frame, self._frame = self._frame, self._frame + 1
        back = 2 if self.exact else 0
        if frame < back:
            return BUTTON[OPPOSITE[self.facing]]
        if frame == back:
            self._stepped_back = self._ahead(state) < 0
        elif not self._stepped_back or self._ahead(state) >= 0 or frame >= back + 4:
            # Back where he started, or as near as a wall behind him allows.
            self._settling = True
            return Button.NONE
        return BUTTON[self.facing]


class FacingFailed(RuntimeError):
    """Link could not be turned. `state` is how the game was left."""

    def __init__(self, message: str, state: GameState) -> None:
        super().__init__(message)
        self.state = state


def face(emulator: Emulator, facing: Facing, exact: bool = True) -> GameState:
    """Turn Link to face a direction, and return the state after.

    Link only turns by walking, so a turn costs a step. Up against something
    solid, which is where interactions happen, the step goes nowhere. In the
    open, `exact` makes Link take two frames back and two forward, which puts
    him on the pixel he started on; without it he ends 1 or 2 pixels forward.
    With a wall close behind him the step back is cut short and he ends a
    pixel or two forward: compare positions if that matters.
    """
    turner = Turner(facing, exact)
    state = GameState.read(emulator)
    while True:
        buttons = turner.update(state)
        if turner.done:
            break
        state = step(emulator, buttons)
    if not turner.turned:
        raise FacingFailed(f"Link is facing {state.link.facing.name}, not {facing.name}", state)
    return state


def clear_line(grid: TileGrid, start: Point, end: Point, layer: int = 0, margin: int = 1) -> bool:
    """Whether Link's body stays on safe ground walking the straight line between two points.

    The points are Link's positions, as `link.x` and `link.y`. This knows
    nothing about sprites, and Link's real path wobbles a pixel either side of
    the line, so the body is checked with `margin` pixels to spare all round.
    """
    steps = max(abs(end[0] - start[0]), abs(end[1] - start[1]), 1)
    for index in range(steps + 1):
        x = start[0] + (end[0] - start[0]) * index // steps
        y = start[1] + (end[1] - start[1]) * index // steps
        if not grid.box_is_safe(
            (x - margin, y + 8 - margin, 16 + 2 * margin, 16 + 2 * margin), layer
        ):
            return False
    return True
