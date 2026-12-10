"""What can hurt Link, where it is going, and how to keep out of its way.

`threats` lists the hostile sprites with how each is moving. `danger` turns
them into ground that costs more to walk on the nearer it is to one, which the
path-finder takes as `NavGrid(danger=...)` and `Navigator.update(danger=...)`.
That keeps a planned way clear of enemies. `dodge` is for the moment a plan
is too slow for: something is about to touch Link, and he steps out of its way.

`Wary` keeps the three together for code that walks Link somewhere.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from alttp_bot.emulator import Button
from alttp_bot.gamestate import GameState, Link, Sprite
from alttp_bot.movement import clear_line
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

    @property
    def speed(self) -> float:
        return max(abs(self.dx), abs(self.dy))

    @property
    def charging(self) -> bool:
        """Coming on fast: a thrown thing, or an enemy running."""
        return self.projectile or self.speed >= FAST

    def at(self, frames: float) -> Box:
        """Its hitbox that many frames on, if it keeps moving as it has."""
        x, y, width, height = self.box
        return x + round(self.dx * frames), y + round(self.dy * frames), width, height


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
    """The box round everywhere a threat will be over some frames, grown by a margin."""
    ax, ay, width, height = threat.box
    bx, by_, _, _ = threat.at(frames)
    left, top = min(ax, bx), min(ay, by_)
    return _grown((left, top, max(ax, bx) - left + width, max(ay, by_) - top + height), by)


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
_STRIDE = 18  # pixels of safe ground a step out of the way needs ahead of it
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
    link: Link, way: tuple[int, int], found: Sequence[Threat], frames: int = _SOON
) -> int:
    """The nearest any threat comes to Link's body over some frames, if he walks one way.

    `way` is a step on each axis: -1, 0 or 1. He walks a pixel and a half a
    frame straight, and a pixel on each axis diagonally.
    """
    pace = 1.0 if way[0] and way[1] else 1.5
    nearest = 10_000
    for frame in range(0, frames + 1, 2):
        mine = body(link.x + way[0] * pace * frame, link.y + way[1] * pace * frame)
        for threat in found:
            nearest = min(nearest, gap(mine, threat.at(frame)))
    return nearest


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
    best: tuple[int, int, tuple[int, int]] | None = None
    for way in _WAYS:
        if way != (0, 0):
            end = (link.x + _STRIDE * way[0], link.y + _STRIDE * way[1])
            if not clear_line(grid, here, end, layer, 0):
                continue
        room = min(clearance(link, way, found, _AHEAD), _ENOUGH)
        along = way[0] * going[0] + way[1] * going[1]
        score = (room, along, way)
        if best is None or score[:2] > best[:2]:
            best = score
    assert best is not None  # standing still is always allowed
    return _buttons(*best[2])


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

    def look(self, state: GameState) -> None:
        self.tracker.update(state)
        self.threats = threats(state, self.tracker, self.ignore)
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


def nearest(state: GameState, found: Sequence[Threat]) -> tuple[Threat, int] | None:
    """The threat nearest Link's body, and how many pixels off it is."""
    if not found:
        return None
    mine = body(state.link.x, state.link.y)
    threat = min(found, key=lambda each: gap(mine, each.box))
    return threat, gap(mine, threat.box)


def is_projectile(sprite: Sprite) -> bool:
    return sprite.kind in PROJECTILES
