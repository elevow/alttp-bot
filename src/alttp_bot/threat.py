"""What can hurt Link, where it is going, and how to keep out of its way.

`threats` lists the hostile sprites with how each is moving. `danger` turns
them into ground that costs more to walk on the nearer it is to one, which the
path-finder takes as `NavGrid(danger=...)` and `Navigator.update(danger=...)`.
That keeps a planned way clear of enemies. `dodge` is for the moment a plan
is too slow for: something is about to touch Link, and he steps out of its way.

`Wary` keeps the three together for code that walks Link somewhere.
"""

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from functools import cache

from alttp_bot.emulator import Button
from alttp_bot.gamestate import GameState, Link, Sprite
from alttp_bot.movement import Outcome, clear_line
from alttp_bot.pathfinding import NavGrid, Navigator
from alttp_bot.tiles import TileGrid
from alttp_bot.tracking import SpriteTracker

type Box = tuple[int, int, int, int]
type Field = tuple[tuple[Box, int], ...]

BODY: Box = (0, 8, 16, 16)  # the part of Link that things touch, from his position

# Sprites that fly in a straight line once loosed, and cannot be fought.
PROJECTILES = frozenset(
    {
        0x0C,  # octorok stone
        0x1B,  # arrow
        0x50,  # cannonball
        0x70,  # helmasaur king fireball
        0x7B,  # agahnim's balls
        0x87,  # kodongo fire
        0x89,  # mothula beam
        0xC2,  # boulder
    }
)
FAST = 1.25  # pixels a frame at which something walking counts as charging


@dataclass(frozen=True)
class Threat:
    """One thing that hurts Link on touch, and how it has been moving."""

    slot: int
    name: str
    box: Box
    dx: float
    dy: float
    projectile: bool = False
    path: tuple[Box, ...] = ()
    """For a thing that bounces off walls, as an anti-fairy does: its hitbox on
    each frame to come, the bounces worked out from the tiles. Empty, it goes on
    straight."""

    @property
    def speed(self) -> float:
        return max(abs(self.dx), abs(self.dy))

    @property
    def charging(self) -> bool:
        """Coming on fast: a thrown thing, or an enemy running."""
        return self.projectile or self.speed >= FAST

    def at(self, frames: float) -> Box:
        """Its hitbox that many frames on, if it keeps moving as it has."""
        if self.path:
            return self.path[min(max(round(frames), 0), len(self.path) - 1)]
        x, y, width, height = self.box
        return x + round(self.dx * frames), y + round(self.dy * frames), width, height


_FIRE_BARS = {0x7E: -2, 0x7F: 2}
"""How far each fire bar turns in a frame, in 512ths of a turn: clockwise, and back."""
_BAR_ARMS = (16, 32, 48, 64)  # pixels from its middle to each of its balls of fire
_BAR_AHEAD = 60  # frames of its turning worked out


@cache
def _ball(angle: int, arm: int) -> tuple[int, int]:
    """Where a fire bar's ball is from its middle. At 256 the bar points straight up."""
    turn = (256 - angle) * math.pi / 256
    return round(arm * math.sin(turn)), round(-arm * math.cos(turn))


def _fire_bar(sprite: Sprite) -> list[Threat]:
    """The balls of a fire bar, each with its way round worked out."""
    pace = _FIRE_BARS[sprite.kind]
    found = []
    for arm in _BAR_ARMS:
        path = []
        for ahead in range(_BAR_AHEAD + 1):
            dx, dy = _ball((sprite.angle + pace * ahead) % 512, arm)
            path.append((sprite.position.x + dx + 2, sprite.position.y + dy + 2, 12, 12))
        speed_x, speed_y = (path[4][0] - path[0][0]) / 4, (path[4][1] - path[0][1]) / 4
        found.append(Threat(sprite.slot, sprite.name, path[0], speed_x, speed_y, path=tuple(path)))
    return found


BOUNCERS = frozenset({0x15})  # anti-fairies: they go diagonally, and off each wall
_BOUNCE_AHEAD = 300  # frames of a bouncer's path worked out


_WALL_CHECK = (5, 8, 6, 10)
"""The box an anti-fairy tries against the tiles, from the top left of its hitbox.
Fitted to tracks recorded in the Eastern Palace: a guess 40 frames on is out by
3 pixels with it, 13 with the hitbox."""


def bounce_path(
    threat: Threat, grid: TileGrid, layer: int, frames: int = _BOUNCE_AHEAD
) -> tuple[Box, ...]:
    """Where a thing that bounces off walls will be on each frame to come: it
    goes on as it has been moving, and turns back on an axis when the box the
    game tries against the tiles, `_WALL_CHECK`, would go into a solid tile that way."""
    x, y, width, height = threat.box
    left, top, across, down = _WALL_CHECK
    fx, fy = float(x), float(y)
    dx, dy = threat.dx, threat.dy
    path = [threat.box]
    for _ in range(frames):
        wx, wy = round(fx) + left, round(fy) + top
        ahead_x = wx + dx + (across - 1 if dx > 0 else 0)
        if dx and any(grid.solid_at(round(ahead_x), wy + h, layer) for h in (0, down - 1)):
            dx = -dx
        fx += dx
        wx = round(fx) + left
        ahead_y = wy + dy + (down - 1 if dy > 0 else 0)
        if dy and any(grid.solid_at(wx + w, round(ahead_y), layer) for w in (0, across - 1)):
            dy = -dy
        fy += dy
        path.append((round(fx), round(fy), width, height))
    return tuple(path)


def _bouncing(threat: Threat, speed: tuple[float, float], grid: TileGrid, layer: int) -> Threat:
    """A thing that bounces off walls, at the speed the game has it going, with its path."""
    moving = replace(threat, dx=speed[0], dy=speed[1])
    return replace(moving, path=bounce_path(moving, grid, layer))


def gap(a: Box, b: Box) -> int:
    """How many pixels apart two boxes are, on the axis they are further apart on; 0 if touching."""
    dx = max(a[0] - (b[0] + b[2]), b[0] - (a[0] + a[2]), 0)
    dy = max(a[1] - (b[1] + b[3]), b[1] - (a[1] + a[3]), 0)
    return max(dx, dy)


def body(x: float, y: float) -> Box:
    return round(x) + BODY[0], round(y) + BODY[1], BODY[2], BODY[3]


def threats(
    state: GameState, tracker: SpriteTracker, ignore: Iterable[int] = ()
) -> tuple[Threat, ...]:
    """The hostile sprites on Link's layer, each with its measured motion.

    `tracker` must have been given this state. `ignore` is slots to leave out,
    such as an enemy that is being fought.
    """
    layer = min(state.link.layer, 1)
    skip = set(ignore)
    found = []
    for sprite in state.enemies:
        if sprite.slot in skip or min(sprite.layer, 1) != layer:
            continue
        if sprite.kind in _FIRE_BARS:
            found += _fire_bar(sprite)
            continue
        motion = tracker.motion(sprite)
        found.append(
            Threat(
                sprite.slot,
                sprite.name,
                sprite.box,
                motion.dx,
                motion.dy,
                sprite.kind in PROJECTILES,
            )
        )
    return tuple(found)


def _grown(box: Box, by: int) -> Box:
    return box[0] - by, box[1] - by, box[2] + 2 * by, box[3] + 2 * by


def _swept(threat: Threat, frames: int, by: int) -> Box:
    """The box round everywhere a threat will be over some frames, grown by a margin.

    A thrown thing flying along one axis is grown by only `_SIDE` across it: it
    cannot turn, so ground beside its line is safe. The balls rolling down the
    Eastern Palace's hall go down one of two lanes side by side, with 2 pixels
    between Link's body in one and a ball in the other."""
    ax, ay, width, height = threat.box
    bx, by_, _, _ = threat.at(frames)
    left, top = min(ax, bx), min(ay, by_)
    swept = (left, top, max(ax, bx) - left + width, max(ay, by_) - top + height)
    if not threat.projectile or (threat.dx and threat.dy):
        return _grown(swept, by)
    across, along = (_SIDE, by) if threat.dy else (by, _SIDE)
    return swept[0] - across, swept[1] - along, swept[2] + 2 * across, swept[3] + 2 * along


_SIDE = 1  # pixels beside a thrown thing's straight line that count as in its way
NEAR, FAR = 240, 64  # the cost of ground right beside a threat, and of ground in its reach
_NEAR_FRAMES, _FAR_FRAMES = 20, 50
_NEAR_MARGIN, _FAR_MARGIN = 10, 28


def danger(found: Sequence[Threat]) -> Field:
    """Ground to keep off, as boxes with costs for the path-finder.

    Each threat gives two boxes. The inner one is where it is and will be for
    the next third of a second, with 10 pixels round it, and costs fifteen
    times what floor does: Link goes through it only if every other way is
    much longer. The outer one reaches further ahead and further round, and
    costs four times floor: he keeps out of it where that is cheap. A thrown
    thing's boxes run the length of its flight.
    """
    field: list[tuple[Box, int]] = []
    for threat in found:
        stretch = 3 if threat.projectile else 1
        field.append((_swept(threat, _FAR_FRAMES * stretch, _FAR_MARGIN // stretch), FAR))
        field.append((_swept(threat, _NEAR_FRAMES * stretch, _NEAR_MARGIN), NEAR))
    return tuple(field)


_WAYS: tuple[tuple[int, int], ...] = (
    (0, 0),
    (1, 0),
    (-1, 0),
    (0, 1),
    (0, -1),
    (1, 1),
    (1, -1),
    (-1, 1),
    (-1, -1),
)
_SOON = 24  # frames ahead that being touched is looked for
_AHEAD = 48  # frames ahead a way out is judged over: running from what is faster only puts it off
_TOUCH = 5  # pixels between Link's body and a threat that count as about to be touched
_ENOUGH = 20  # pixels of clearance past which more is no better
_STRIDE = 16  # pixels of safe ground a step out of the way needs ahead of it: a body width
_HOLD = 60  # frames Link stands still for things that keep still, before walking on


def _heading(buttons: Button) -> tuple[int, int]:
    return (
        (Button.RIGHT in buttons) - (Button.LEFT in buttons),
        (Button.DOWN in buttons) - (Button.UP in buttons),
    )


def _buttons(sx: int, sy: int) -> Button:
    buttons = Button.NONE
    if sx:
        buttons |= Button.RIGHT if sx > 0 else Button.LEFT
    if sy:
        buttons |= Button.DOWN if sy > 0 else Button.UP
    return buttons


def clearance(
    link: Link,
    way: tuple[int, int],
    found: Sequence[Threat],
    frames: int = _SOON,
    reach: float | None = None,
) -> int:
    """The nearest any threat comes to Link's body over some frames, if he walks one way.

    `way` is a step on each axis: -1, 0 or 1. He walks a pixel and a half a
    frame straight, and a pixel on each axis diagonally. `reach` is how many
    pixels on each axis he can go before a wall stops him; None is no wall.
    """
    pace = 1.0 if way[0] and way[1] else 1.5
    nearest = 10_000
    for frame in range(0, frames + 1, 2):
        walked = pace * frame if reach is None else min(pace * frame, reach)
        mine = body(link.x + way[0] * walked, link.y + way[1] * walked)
        for threat in found:
            nearest = min(nearest, gap(mine, threat.at(frame)) + _leeway(threat, mine))
    return nearest


def _leeway(threat: Threat, mine: Box) -> int:
    """Pixels to add to Link's gap from a threat: beside a thrown thing's straight
    line, a gap of more than `_SIDE` is as safe as `_ENOUGH`, since it cannot
    turn towards him. That makes stepping aside into a nook as good as running
    from it, so he does not run back the way he came (the Eastern Palace's hall)."""
    if not threat.projectile or (threat.dx and threat.dy) or not (threat.dx or threat.dy):
        return 0
    x, y, width, height = threat.box
    if threat.dy:
        beside = max(mine[0] - (x + width), x - (mine[0] + mine[2]))
    else:
        beside = max(mine[1] - (y + height), y - (mine[1] + mine[3]))
    return _ENOUGH if beside > _SIDE else 0


def _reach(grid: TileGrid, here: tuple[int, int], way: tuple[int, int], layer: int) -> int:
    """How many pixels on each axis Link can walk one way before a wall stops him,
    up to as far as he goes in `_AHEAD` frames: a nook he steps into holds him."""
    far = round((1.0 if way[0] and way[1] else 1.5) * _AHEAD)
    reach = _STRIDE
    while reach < far:
        step = min(reach + 4, far)
        end = (here[0] + step * way[0], here[1] + step * way[1])
        if not clear_line(grid, here, end, layer, 0):
            break
        reach = step
    return reach


def dodge(
    state: GameState, grid: TileGrid, found: Sequence[Threat], wanted: Button = Button.NONE
) -> Button | None:
    """The buttons that take Link out of the way of what is about to touch him.

    None means nothing is about to, walking as `wanted` says, and he should go
    on as he was. Otherwise it is the way, of the eight he can walk and of
    standing still, that keeps him furthest from every threat over the next
    48 frames, over ground that is safe. Ways that are as good as each other
    go to the one nearest to `wanted`.
    """
    link = state.link
    going = _heading(wanted)
    if not found or clearance(link, going, found) > _TOUCH:
        return None
    here = (link.x, link.y)
    layer = min(link.layer, 1)
    if any(threat.projectile for threat in found):
        # Running from a thrown thing as fast as it flies keeps him clear but
        # gets him nowhere, and back where he came from: a spot out of its line
        # that he can get to in time is better, even if it is where he stands.
        spot = refuge(link, grid, found, layer, going)
        if spot is not None:
            return _buttons(_sign(spot[0] - link.x), _sign(spot[1] - link.y))
    best: tuple[int, int, tuple[int, int]] | None = None
    for way in _WAYS:
        if way != (0, 0):
            end = (link.x + _STRIDE * way[0], link.y + _STRIDE * way[1])
            if not clear_line(grid, here, end, layer, 0):
                continue
        reach = _reach(grid, here, way, layer) if way != (0, 0) else 0
        room = min(clearance(link, way, found, _AHEAD, reach), _ENOUGH)
        along = way[0] * going[0] + way[1] * going[1]
        score = (room, along, way)
        if best is None or score[:2] > best[:2]:
            best = score
    assert best is not None  # standing still is always allowed
    return _buttons(*best[2])


def _sign(value: int) -> int:
    return (value > 0) - (value < 0)


_SEARCH = 48  # pixels round Link on each axis looked over for a refuge
_GRAIN = 4  # pixels between the spots looked at


def refuge(
    link: Link,
    grid: TileGrid,
    found: Sequence[Threat],
    layer: int,
    going: tuple[int, int],
    barred: Callable[[tuple[int, int], tuple[int, int]], bool] | None = None,
) -> tuple[int, int] | None:
    """The nearest spot Link can walk to before what is coming reaches him, and
    stand in after: out of every thrown thing's line, such as a nook in the side
    of a hall that balls roll down. None if there is no such spot near; the
    spot he is on if it is such a spot.

    He walks there as the buttons take him: on the diagonal until level on one
    axis, then straight. A spot costs the frames to get there and a frame for
    each pixel it is back from the way he was going, so a nook beside him beats
    running back down the hall. Of spots that cost the same, the one furthest
    the way he was going is taken. `barred` says of a leg of the walk, from one
    point to another, that he must not take it, as over a switch.
    """
    here = (link.x, link.y)
    best: tuple[int, int, tuple[int, int]] | None = None
    for dy in range(-_SEARCH, _SEARCH + 1, _GRAIN):
        for dx in range(-_SEARCH, _SEARCH + 1, _GRAIN):
            diagonal = min(abs(dx), abs(dy))
            corner = (here[0] + _sign(dx) * diagonal, here[1] + _sign(dy) * diagonal)
            spot = (here[0] + dx, here[1] + dy)
            frames = diagonal + round((max(abs(dx), abs(dy)) - diagonal) / 1.5)
            along = dx * going[0] + dy * going[1]
            score = (frames + max(0, -along), -along, spot)
            if best is not None and score[:2] >= best[:2]:
                continue
            if not _safe_walk(here, corner, spot, diagonal, frames, found):
                continue
            if not (
                clear_line(grid, here, corner, layer, 0)
                and clear_line(grid, corner, spot, layer, 0)
            ):
                continue
            if barred is not None and (barred(here, corner) or barred(corner, spot)):
                continue
            best = score
    return None if best is None else best[2]


def _safe_walk(
    here: tuple[int, int],
    corner: tuple[int, int],
    spot: tuple[int, int],
    diagonal: int,
    frames: int,
    found: Sequence[Threat],
) -> bool:
    """Whether walking to a spot by way of a corner, then standing there until
    `_AHEAD` frames are up, keeps clear of every threat."""
    for frame in range(0, max(frames, _AHEAD) + 1, 2):
        if frame <= diagonal:
            x = here[0] + (corner[0] - here[0]) * frame / max(diagonal, 1)
            y = here[1] + (corner[1] - here[1]) * frame / max(diagonal, 1)
        elif frame < frames:
            part = (frame - diagonal) / (frames - diagonal)
            x = corner[0] + (spot[0] - corner[0]) * part
            y = corner[1] + (spot[1] - corner[1]) * part
        else:
            x, y = spot
        mine = body(x, y)
        for threat in found:
            if gap(mine, threat.at(frame)) + _leeway(threat, mine) <= _TOUCH:
                return False
    return True


class Wary:
    """Watches the threats in a room, for code that walks Link through it.

    Call `look` once a frame with the state. Then `field` is the danger to give
    the path-finder, and `steer` turns the buttons a walk wants into the ones
    to press, stepping out of the way when something is about to touch him.
    """

    def __init__(self, ignore: Iterable[int] = ()) -> None:
        self.tracker = SpriteTracker()
        self.ignore = set(ignore)
        self.threats: tuple[Threat, ...] = ()
        self.field: Field = ()
        self.dodges = 0
        """Frames on which `steer` changed what was pressed."""
        self.dodging: Threat | None = None
        """What is being stepped away from, on a frame when something is."""
        self._held = 0
        """Frames in a row of standing still for things that keep still."""

    def look(self, state: GameState, grid: TileGrid | None = None) -> None:
        """With the tiles, the path of each thing that bounces off walls is worked out."""
        self.tracker.update(state)
        self.threats = threats(state, self.tracker, self.ignore)
        if grid is not None:
            # The game's own speed for these: what is measured lags a bounce by some frames.
            moving = {
                sprite.slot: sprite.speed
                for sprite in state.sprites
                if sprite.kind in BOUNCERS and sprite.speed != (0.0, 0.0)
            }
            layer = min(state.link.layer, 1)
            self.threats = tuple(
                # One out of the picture keeps its speed but does not move: measured, it is still.
                _bouncing(threat, moving[threat.slot], grid, layer)
                if threat.slot in moving and threat.speed
                else threat
                for threat in self.threats
            )
        self.field = danger(self.threats)

    def steer(self, state: GameState, grid: TileGrid | None, wanted: Button) -> Button:
        self.dodging = None
        if grid is None or not state.can_act or not self.threats:
            return wanted
        moves = wanted & (Button.UP | Button.DOWN | Button.LEFT | Button.RIGHT)
        if wanted & ~moves:
            return wanted  # a press that is not walking: leave it be
        away = dodge(state, grid, self.threats, moves)
        if away is None or away == moves:
            return wanted
        link = state.link
        if away == Button.NONE:
            # Standing still gets him out of the way only of what is moving. A
            # guard keeps still a moment before it strikes, so he waits a while;
            # past that, of things that keep still, the walk is as safe as it
            # ever will be, and the way round them is the path-finder's to find.
            going = _heading(moves)
            ahead = [
                threat for threat in self.threats if clearance(link, going, [threat]) <= _TOUCH
            ]
            if any(threat.speed for threat in ahead):
                self._held = 0
            else:
                self._held += 1
                if self._held > _HOLD:
                    return wanted
        else:
            self._held = 0
        self.dodges += 1
        mine = body(link.x, link.y)
        self.dodging = min(self.threats, key=lambda threat: gap(mine, threat.box))
        return away


def _walked(here: tuple[int, int], points: Sequence[tuple[int, int]]) -> list[tuple[float, float]]:
    """Where Link is on each frame as he walks through waypoints in turn: a pixel
    on each axis a frame on a diagonal, a pixel and a half straight."""
    x, y = float(here[0]), float(here[1])
    out = [(x, y)]
    for px, py in points:
        while abs(px - x) > 0.5 or abs(py - y) > 0.5:
            dx, dy = px - x, py - y
            pace = 1.0 if abs(dx) > 0.5 and abs(dy) > 0.5 else 1.5
            x += max(-pace, min(pace, dx))
            y += max(-pace, min(pace, dy))
            out.append((x, y))
    return out


def _path_safe(walk: Sequence[tuple[float, float]], found: Sequence[Threat]) -> bool:
    """Whether walking those positions, a frame each, then standing at the last for
    half of `_AHEAD` frames, keeps clear of every threat."""
    end = len(walk) + _AHEAD // 2
    for frame in range(0, end, 2):
        x, y = walk[min(frame, len(walk) - 1)]
        mine = body(x, y)
        for threat in found:
            if gap(mine, threat.at(frame)) + _leeway(threat, mine) <= _TOUCH:
                return False
    return True


_SHELTER_TIMEOUT = 3600


class Shelter:
    """Crosses a hall that thrown things fly along, from one refuge to the next.

    `refuges` are spots out of every line they fly along, in turn, the last
    where the hall is left. Standing in one, Link sets off for the next only
    when, from where each thing is and how it is going, none will touch him on
    the way the path-finder takes there, nor there for a moment after. With
    `lanes`, the way is straight there or up a lane and across, whichever
    is shortest and safe. Something new on the way, he takes another way on,
    or back to the refuge he left, and only with neither safe steps out of
    its way and goes on.
    `problem` says why it failed: Link died, there was no way to a refuge, or
    it took too long.
    """

    def __init__(self, refuges: Sequence[tuple[int, int]], lanes: Sequence[int] = ()) -> None:
        self.refuges = tuple(refuges)
        self.lanes = tuple(lanes)
        """Columns of the hall to walk up or down between refuges: each out of
        one of the lines things fly along, where a body in the middle would be
        in both."""
        self._path: list[tuple[int, int]] = []
        self._last: tuple[int, int] | None = None
        self._still = 0
        self.wary = Wary()
        self.index = 0
        self.done = False
        self.problem: str | None = None
        self.reason = "crossing from refuge to refuge"
        self.frames = 0
        self._going: Navigator | None = None

    def _fail(self, problem: str) -> Button:
        self.done, self.problem = True, problem
        return Button.NONE

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        if self.done:
            return Button.NONE
        self.frames += 1
        if self.frames > _SHELTER_TIMEOUT:
            return self._fail(f"not across after {_SHELTER_TIMEOUT} frames")
        if state.link.health == 0:
            return self._fail("Link died")
        self.wary.look(state, grid)
        if grid is None or not state.can_act:
            self.reason = "waiting until Link can move"
            return Button.NONE
        link = state.link
        spot = self.refuges[self.index]
        name = f"refuge {self.index + 1} of {len(self.refuges)} at ({spot[0]},{spot[1]})"
        if self._path:
            return self._follow(state, grid, name)
        if self._going is None and self.lanes and self.index > 0:
            way = self._way(state, grid, spot)
            if way is None:
                self.reason = f"waiting for the way to {name} to be clear"
                return Button.NONE
            self._path = way
            self._last, self._still = None, 0
            return self._follow(state, grid, name)
        if self._going is None:
            route = NavGrid(grid).plan((link.x, link.y, link.layer), spot)
            if route is None:
                return self._fail(f"no way to {name}")
            if route.legs and not _path_safe(
                _walked((link.x, link.y), route.waypoints), self.wary.threats
            ):
                self.reason = f"waiting for the way to {name} to be clear"
                return Button.NONE
            self._going = Navigator(spot, route.layer, tolerance=1)
        buttons = self._going.update(state, grid, ())
        self.reason = f"going to {name}: {self._going.reason}"
        if not self._going.done:
            away = self.wary.steer(state, grid, buttons)
            if away != buttons:
                self.reason = f"stepping out of the way on the way to {name}"
                return away
        if self._going.done:
            if self._going.outcome is not Outcome.ARRIVED:
                return self._fail(f"did not get to {name}: {self._going.reason}")
            self._going = None
            self.index += 1
            if self.index == len(self.refuges):
                self.done = True
            return Button.NONE
        return buttons

    def _follow(self, state: GameState, grid: TileGrid, name: str) -> Button:
        """Walk the corners of the way chosen to the next refuge, in turn."""
        link = state.link
        here = (link.x, link.y)
        while (
            self._path
            and max(abs(self._path[0][0] - here[0]), abs(self._path[0][1] - here[1])) <= 1
        ):
            self._path.pop(0)
        if not self._path:
            self.index += 1
            if self.index == len(self.refuges):
                self.done = True
            return Button.NONE
        if not _path_safe(_walked(here, self._path), self.wary.threats):
            # Something new is coming that was not there to see when he set
            # off: on to the refuge another way, or back to the one he left.
            spot = self.refuges[self.index]
            way = self._way(state, grid, spot)
            if way is None:
                back = self.refuges[self.index - 1]
                way = self._way(state, grid, back)
                if way is not None:
                    self.index -= 1
                    name = f"refuge {self.index + 1} of {len(self.refuges)} again"
            if way is None:
                # No way is safe: step out of the way of what is coming.
                self._last, self._still = None, 0
                self.reason = f"stepping out of the way on the way to {name}"
                return self.wary.steer(state, grid, Button.NONE)
            self._path = way
        if here == self._last:
            self._still += 1
            if self._still > _STUCK:
                return self._fail(f"stuck on the way to {name} at {here}")
        else:
            self._last, self._still = here, 0
        point = self._path[0]
        self.reason = f"going to {name}"
        return _buttons(_sign(point[0] - here[0]), _sign(point[1] - here[1]))

    def _way(
        self, state: GameState, grid: TileGrid, spot: tuple[int, int]
    ) -> list[tuple[int, int]] | None:
        """The shortest way from Link to `spot` that nothing coming will touch:
        straight there, or up or down a lane and across, if a lane is walkable."""
        link = state.link
        here = (link.x, link.y)
        ways = [[spot]] + [[(lane, here[1]), (lane, spot[1]), spot] for lane in self.lanes]
        walkable = [
            way
            for way in ways
            if all(
                clear_line(grid, start, end, link.layer, 0)
                for start, end in zip([here, *way], way, strict=False)
            )
        ]
        safe = [way for way in walkable if _path_safe(_walked(here, way), self.wary.threats)]
        return min(safe, key=lambda way: len(_walked(here, way))) if safe else None


_STUCK = 30  # frames without moving before a crossing fails


def nearest(state: GameState, found: Sequence[Threat]) -> tuple[Threat, int] | None:
    """The threat nearest Link's body, and how many pixels off it is."""
    if not found:
        return None
    mine = body(state.link.x, state.link.y)
    threat = min(found, key=lambda each: gap(mine, each.box))
    return threat, gap(mine, threat.box)


def is_projectile(sprite: Sprite) -> bool:
    return sprite.kind in PROJECTILES
