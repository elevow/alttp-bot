"""Fight with the sword: where it reaches, when to swing, and a controller that does it.

The game works out the sword's hitbox afresh on every frame of a swing, from
where it has drawn the blade and a table in the ROM. `SWING` is those boxes as
measured in the game, one per frame from the press of B, for each way Link can
face. `SwordTables` works the same box out live, which is how a test keeps
`SWING` honest.

`Fighter` is asked for buttons once a frame. It picks an enemy, walks to where
a swing will reach it without Link's body touching it, swings as it comes into
reach, and steps back from anything about to touch him.
"""

import itertools
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from alttp_bot import memory_map as mm
from alttp_bot.control import step
from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import Facing, GameState, Link, Screen, Sprite
from alttp_bot.movement import BUTTON, VECTOR, Point, clear_line
from alttp_bot.pathfinding import NavGrid, Navigator, Reach
from alttp_bot.rom import read_rom
from alttp_bot.tiles import Terrain, TileGrid, TileReader, terrain
from alttp_bot.tracking import SpriteTracker

type Box = tuple[int, int, int, int]


def _swing(first: Box, second: Box, full: Box, last: Box) -> tuple[Box | None, ...]:
    """The boxes of one swing, by frames since B was pressed. None is a frame that cannot hit."""
    return (None, None, None, first, second, full, full, full, full, last, None, None, None)


# Each box is x, y, width and height, measured from Link's position. His body is (0, 8, 16, 16).
SWING: dict[Facing, tuple[Box | None, ...]] = {
    Facing.UP: _swing((6, -5, 8, 12), (3, -7, 8, 8), (1, -11, 12, 12), (-5, -2, 8, 8)),
    Facing.DOWN: _swing((3, 21, 8, 12), (5, 24, 8, 12), (4, 23, 12, 12), (8, 25, 11, 4)),
    Facing.LEFT: _swing((-11, 6, 10, 8), (-14, 9, 14, 8), (-16, 8, 15, 12), (-11, 17, 4, 4)),
    Facing.RIGHT: _swing((17, 6, 10, 8), (20, 9, 14, 8), (18, 8, 15, 12), (23, 17, 4, 4)),
}
SWING_FRAMES = 13  # from the press of B until Link can do anything else
FULL = 5  # the frame of a swing on which the sword is first right out; it stays there four frames
SPIN_BOX: Box = (-14, -10, 44, 45)  # the hitbox all through a spin attack, whichever way he faces
SPIN_FRAMES = 33
SPIN_CHARGE_FRAMES = 60  # of holding B, from the press, until a spin is ready
BODY: Box = (0, 8, 16, 16)


def overlap(a: Box, b: Box) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def gap(a: Box, b: Box) -> int:
    """How many pixels apart two boxes are, on the axis they are further apart on; 0 if touching."""
    dx = max(a[0] - (b[0] + b[2]), b[0] - (a[0] + a[2]), 0)
    dy = max(a[1] - (b[1] + b[3]), b[1] - (a[1] + a[3]), 0)
    return max(dx, dy)


def outside(area: Box, grid: TileGrid) -> tuple[Box, ...]:
    """Four boxes that cover all of a grid but an area: Link's body, kept off
    them, stays in the area."""
    x, y, width, height = area
    left, top = grid.x, grid.y
    right, bottom = left + grid.width * 8, top + grid.height * 8
    return (
        (left, top, right - left, y - top),
        (left, y + height, right - left, bottom - y - height),
        (left, y, x - left, height),
        (x + width, y, right - x - width, height),
    )


def _at(box: Box, x: int, y: int) -> Box:
    return box[0] + x, box[1] + y, box[2], box[3]


def swing_box(facing: Facing, x: int, y: int, frame: int = FULL) -> Box | None:
    """The sword's hitbox on a frame of a swing, with Link at a position."""
    box = SWING[facing][frame] if 0 <= frame < SWING_FRAMES else None
    return None if box is None else _at(box, x, y)


def stance(facing: Facing, enemy: Box, bite: int = 7) -> Point:
    """Where Link should stand, facing that way, for the sword right out to reach an enemy.

    The blade's far edge goes `bite` pixels into the enemy's near edge, and
    the blade is centred on the enemy across the swing. That leaves 4 to 12
    pixels between Link's body and the enemy, least when he faces down.
    """
    bx, by, bw, bh = SWING[facing][FULL] or BODY
    ex, ey, ew, eh = enemy
    if facing is Facing.RIGHT:
        return ex + bite - (bx + bw), ey + eh // 2 - (by + bh // 2)
    if facing is Facing.LEFT:
        return ex + ew - bite - bx, ey + eh // 2 - (by + bh // 2)
    if facing is Facing.DOWN:
        return ex + ew // 2 - (bx + bw // 2), ey + bite - (by + bh)
    return ex + ew // 2 - (bx + bw // 2), ey + eh - bite - by


_SHIFTS = (0, -2, 2, -4, 4, -6, 6)  # pixels across the swing to try standing, best first
_BITES = (7, 5, 9, 3)


def stances(facing: Facing, enemy: Box) -> list[Point]:
    """Every place to stand, facing that way, from which the sword right out reaches an enemy.

    The first is `stance`: the blade centred on the enemy. The rest are a few
    pixels to either side, or nearer or further, for when a wall is where the
    best place would be. From all of them Link's body is clear of the enemy.
    """
    fx, fy = VECTOR[facing]
    found = []
    for bite in _BITES:
        x, y = stance(facing, enemy, bite)
        for shift in _SHIFTS:
            spot = (x + shift * abs(fy), y + shift * abs(fx))
            blade = swing_box(facing, *spot)
            assert blade is not None
            if overlap(blade, enemy) and gap(_at(BODY, *spot), enemy) >= 2:
                found.append(spot)
    return found


@dataclass(frozen=True)
class SwordTables:
    """The ROM's table of sword hitboxes, for working out the box the game is using now."""

    data: bytes

    @classmethod
    def from_rom(cls, rom: bytes) -> Self:
        offset, length = mm.ROM_SWORD_BOXES
        return cls(rom[offset : offset + length])

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls.from_rom(read_rom(path))

    def box(self, link: Link) -> Box | None:
        """The sword's hitbox on this frame, in world pixels, or None if it cannot hit."""
        if link.sword_step >= 0x80:
            return _at(SPIN_BOX, link.x, link.y)
        step = link.sword_step
        # Thirteen flags follow four tables of 65: which steps of a swing have no hitbox.
        if link.sword_offset is None or step > 12 or self.data[260 + step]:
            return None
        index = link.facing.value * 8 + step + 1

        def signed(value: int) -> int:
            return value - 256 if value >= 128 else value

        ox, oy = link.sword_offset
        return (
            link.x + ox + signed(self.data[index]),
            link.y + oy + signed(self.data[130 + index]),
            self.data[65 + index],
            self.data[195 + index],
        )


def choose_target(
    state: GameState, enemies: Sequence[Sprite], path: Sequence[Point] = ()
) -> Sprite | None:
    """The enemy to fight: the first one standing on the path, or else the nearest to Link.

    `path` is Link's positions along a way he means to walk, as a navigator gives them.
    """
    if not enemies:
        return None
    link = state.link
    here = (link.x, link.y)
    points = [here, *path]
    for start, end in itertools.pairwise(points):
        steps = max(1, max(abs(end[0] - start[0]), abs(end[1] - start[1])) // 4)
        for index in range(steps + 1):
            x = start[0] + (end[0] - start[0]) * index // steps
            y = start[1] + (end[1] - start[1]) * index // steps
            body = _at(BODY, x, y)
            for enemy in enemies:
                if gap(body, enemy.box) <= 4:
                    return enemy
    return min(enemies, key=lambda enemy: (gap(_at(BODY, *here), enemy.box), enemy.slot))


_LOOK_AHEAD = 8  # frames ahead an enemy's place is guessed for choosing where to stand
_TOO_CLOSE = 3  # pixels between Link's body and an enemy at which he steps back
_SOON = 6  # frames ahead that being too close is looked for
_COMING = 16  # pixels nearer an enemy must be getting, a second on, to count as coming at Link
_HOLD = 90  # frames to stand with a spin ready before carrying it to the enemy
_UNDRAWN = 4  # frames B may be held to charge with the sword not out before letting go
_OUT_OF_REACH = 600  # frames to leave alone an enemy there was no way to
_NOT_MOVING = (
    120  # frames of going round to an enemy without moving before it counts as out of reach
)
_MOVED = 4  # pixels Link must have gone for going round to count as getting somewhere
_REFRESH = 20  # frames after which what Link can walk to is worked out again
_PATIENCE = 60  # frames of there being no way to an enemy before it counts as out of reach
_CHARGE_ROOM = 72  # pixels: with every enemy at least this far off there is time to charge
_STICK = 16  # pixels nearer another enemy has to be before Link turns from his target to it
_HAVEN = 56  # pixels from every pit that is far enough to be thrown back in
_GONE = 20  # frames with no enemy left before the fight is called over


class Fighter:
    """Fights the enemies in the room with the sword, one frame at a time.

    Call `update` once a frame with the state and the tile grid and hold the
    buttons it gives. When `done` is set, `problem` is None if no enemy is left.

    `wanted` picks which enemies to fight; left out, it is every hostile sprite
    that is alive. `path` makes the first target whatever stands on that way.
    `angles` gives, for an enemy, the ways Link may face as he goes in to strike
    it; left out, or if none of them can be got to, it is any way. `sword_point`
    gives, for an enemy, a box that turns a swing aside if the swing touches it
    before the body, as a soldier's sword does; he does not begin such a swing,
    or go to stand where he would have to. `shield`
    gives, for an enemy, the way Link must face and stand, with his sword away,
    to take what it is about to shoot on his shield; None when nothing is coming.
    `stand_off` gives, for an enemy, how many pixels Link must keep from it for
    now, because of what it is doing; 0 when he may go in. With `one_hit` the
    fight is over, with no problem, the moment a wanted enemy takes a hit: one
    thrown back is far enough off for Link to go on his way.
    """

    def __init__(
        self,
        wanted: Callable[[Sprite], bool] | None = None,
        *,
        path: Sequence[Point] = (),
        spin: bool = True,
        timeout: int = 3600,
        angles: Callable[[Sprite], Collection[Facing]] | None = None,
        sword_point: Callable[[Sprite], Box | None] | None = None,
        shield: Callable[[GameState, Sprite], Facing | None] | None = None,
        stand_off: Callable[[Sprite], int] | None = None,
        one_hit: bool = False,
        area: Box | None = None,
        leash: int | None = None,
        throws: Callable[[Sprite], int] | None = None,
    ) -> None:
        self.wanted = wanted
        self.throws = throws
        """How far, in pixels, an enemy throws Link back when he strikes it, if it does
        (0 for most). He strikes one that does only where that way back is floor or
        a wall, not a pit, and otherwise draws it away from the edge."""
        self._haven: tuple[TileGrid, Point] | None = None
        self.leash = leash
        """How far, in pixels, an enemy may be from where Link stood when the fight
        began and still be fought, if not anywhere: one that goes farther is let go,
        and the fight is over once none is left near (issue 88). Link is not to chase
        one across a room. One he has hit is never let go: his own blow knocks it
        back, and it is fought until dead."""
        self._spot: Box | None = None  # Link's body where the fight began, for the leash
        self._hit: set[int] = set()  # the slots of enemies hit in this fight
        self.one_hit = one_hit
        self.area = area
        """Where Link may stand to fight, if not anywhere: he waits there for enemies
        to come near. In the cave on the lake's south shore every strip of floor
        between the pits is narrower than a hit throws him."""
        self._flinched: dict[int, int] = {}  # each enemy's damage timer, as last seen
        self.angles = angles
        self.sword_point = sword_point
        self.shield = shield
        self.stand_off = stand_off
        self.stood_off = 0
        """Frames spent keeping back from an enemy that could not be gone in on."""
        self.shielded = 0
        """Frames spent standing behind the shield."""
        self.path = tuple(path)
        self.spin = spin
        self.timeout = timeout
        self.done = False
        self.problem: str | None = None
        self.reason = "starting"
        self.frames = 0
        self.swings = 0
        self.spins = 0
        self.target: Sprite | None = None
        """The enemy being fought, as last seen."""
        self.tracker = SpriteTracker()
        self._busy = 0
        self._charging = False
        self._navigator: Navigator | None = None
        self._quiet = 0
        self._health: int | None = None
        self.lost = 0
        """Health lost since the fight began, in eighths of a heart."""
        self._held = 0
        self._undrawn = 0  # frames of a charge with B held and the sword still away
        self._unreachable: dict[int, int] = {}
        self._no_way: dict[int, int] = {}
        self._reached: tuple[TileGrid, Point, Reach, int] | None = None
        self._round: tuple[Point, int] | None = None
        """Where Link was when going round last got him somewhere, and the frames since."""

    def _end(self, problem: str | None, reason: str) -> Button:
        self.done, self.problem, self.reason = True, problem, reason
        return Button.NONE

    def enemies(self, state: GameState) -> list[Sprite]:
        """The enemies to fight: wanted, on Link's layer, and not just found out of reach."""
        link = state.link
        return [
            enemy
            for enemy in state.enemies
            if (self.wanted is None or self.wanted(enemy))
            and min(enemy.layer, 1) == min(link.layer, 1)
            and self._unreachable.get(enemy.slot, 0) <= self.frames
            and (self.leash is None or self._leashed(link, enemy))
        ]

    def _leashed(self, link: Link, enemy: Sprite) -> bool:
        """Whether an enemy is still on the leash: hit in this fight, or near where it began."""
        if enemy.recoil or enemy.damage_timer:
            self._hit.add(enemy.slot)
        leash = self.leash
        if leash is None or enemy.slot in self._hit:
            return True
        return gap(self._began(link), enemy.box) <= leash

    def _began(self, link: Link) -> Box:
        """Link's body where the fight began."""
        if self._spot is None:
            self._spot = _at(BODY, link.x, link.y)
        return self._spot

    def _future(self, enemy: Sprite, frames: int) -> Box:
        """Where an enemy's hitbox will be, if it keeps moving as it has."""
        motion = self.tracker.motion(enemy)
        x, y, width, height = enemy.box
        return x + round(motion.dx * frames), y + round(motion.dy * frames), width, height

    def _hits(self, link: Link, facing: Facing, enemy: Sprite, x: int, y: int) -> bool:
        """Whether a swing begun now, facing that way from a position, would reach an enemy."""
        if enemy.recoil or enemy.damage_timer:
            # Flying back from the last hit, where it lands is anyone's guess. And
            # for a moment after one hit, the next does it no harm.
            return False
        point = None if self.sword_point is None else self.sword_point(enemy)
        motion = self.tracker.motion(enemy)
        for frame in range(SWING_FRAMES):
            box = swing_box(facing, x, y, frame)
            if box is None:
                continue
            # The state after a press shows frame 0, so frame n is n + 1 frames away.
            if point is not None:
                ahead = frame + 1
                px, py, width, height = point
                moved = (
                    px + round(motion.dx * ahead),
                    py + round(motion.dy * ahead),
                    width,
                    height,
                )
                if overlap(box, moved):
                    return False  # it would meet the enemy's sword before its body
            if overlap(box, self._future(enemy, frame + 1)):
                return True
        return False

    def _lands(self, enemy: Sprite, box: Box, x: int, y: int, grid: TileGrid, layer: int) -> bool:
        """Whether striking an enemy whose hitbox is `box` then, from a position, leaves
        Link on the floor: thrown straight away from it, he meets no pit."""
        far = self.throws(enemy) if self.throws is not None else 0
        if not far:
            return True
        dx = x + 8 - (box[0] + box[2] / 2)
        dy = y + 16 - (box[1] + box[3] / 2)
        size = max(abs(dx), abs(dy), 1.0)
        for gone in range(4, far + 1, 4):
            bx, by = round(x + dx / size * gone), round(y + dy / size * gone)
            under = [
                grid.terrain_at(bx + cx, by + 8 + cy, layer)
                for cx in (0, 8, 15)
                for cy in (0, 8, 15)
            ]
            if any(each.solid for each in under):
                return True  # a wall stops him first
            if Terrain.PIT in under:
                return False
        return True

    def _to_haven(self, state: GameState, grid: TileGrid, target: Sprite) -> Button:
        """Toward the place furthest from any pit, for an enemy to follow Link there."""
        link = state.link
        layer = min(link.layer, 1)
        if self._haven is None or self._haven[0] is not grid:
            pits = [
                (x + 4, y + 4) for x, y, tile in grid.tiles(layer) if terrain(tile) is Terrain.PIT
            ]
            reach = self._reach(link, grid)

            def worth(spot: Point) -> tuple[float, float]:
                x, y = spot[0] + 8, spot[1] + 16
                room = min((max(abs(px - x), abs(py - y)) for px, py in pits), default=0)
                return -min(room, _HAVEN), reach.frames_to(*spot, layer) or 0.0

            spots = list(reach.points(layer))
            if not spots:
                return Button.NONE
            self._haven = (grid, min(spots, key=worth))
            self._navigator = None
        spot = self._haven[1]
        self.reason = f"drawing the {target.name} away from the edge"
        if gap((*spot, 1, 1), (link.x, link.y, 1, 1)) <= 4:
            return Button.NONE
        navigator = self._navigator
        if navigator is None or navigator.goal != spot:
            navigator = Navigator(spot, layer, tolerance=3)
        buttons = navigator.update(state, grid)
        self._navigator = None if navigator.done else navigator
        return buttons

    def _turned_aside(self, facing: Facing, enemy: Sprite, body: Box, x: int, y: int) -> bool:
        """Whether a swing from a stance would meet the enemy's sword before its body,
        the enemy standing where `body` is."""
        point = None if self.sword_point is None else self.sword_point(enemy)
        if point is None:
            return False
        shift_x, shift_y = body[0] - enemy.box[0], body[1] - enemy.box[1]
        point = (point[0] + shift_x, point[1] + shift_y, point[2], point[3])
        for frame in range(SWING_FRAMES):
            box = swing_box(facing, x, y, frame)
            if box is None:
                continue
            if overlap(box, point):
                return True
            if overlap(box, body):
                return False
        return False

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        if self.done:
            return Button.NONE
        self.frames += 1
        self.tracker.update(state)
        link = state.link
        if self._health is not None and link.health < self._health:
            self.lost += self._health - link.health
        self._health = link.health
        if state.screen in (Screen.DYING, Screen.GAME_OVER):
            return self._end("Link died", "Link died")
        if self.frames > self.timeout:
            return self._end(f"still fighting after {self.timeout} frames", "out of time")
        if self._busy:
            self._busy -= 1
        enemies = self.enemies(state)
        if self.one_hit:
            seen, self._flinched = self._flinched, {e.slot: e.damage_timer for e in enemies}
            for enemy in enemies:
                if enemy.damage_timer and seen.get(enemy.slot) == 0:
                    return self._end(None, f"hit the {enemy.name}: going on")
        if not enemies:
            self._quiet += 1
            self._charging = False
            if self._quiet >= _GONE:
                left = [slot for slot, until in self._unreachable.items() if until > self.frames]
                if left and any(state.sprite(slot) in state.enemies for slot in left):
                    return self._end(f"{len(left)} out of reach", "the rest are out of reach")
                return self._end(None, "no enemy is left")
            self.reason = "making sure nothing is left"
            return Button.NONE
        self._quiet = 0
        if state.screen is not Screen.PLAY or grid is None:
            self.reason = "waiting for the game"
            return Button.NONE
        if not state.can_act:
            # Thrown back, or spinning. Nothing pressed now does anything.
            self._charging = False
            self._navigator = None
            self.reason = "spinning" if link.sword_step >= 0x80 else "thrown back"
            return Button.NONE

        body = _at(BODY, link.x, link.y)
        nearest = min(enemies, key=lambda enemy: (gap(body, enemy.box), enemy.slot))
        target = self._pick(state, enemies, body)
        self.target = target

        if self._charging:
            return self._charge(link, enemies, body, grid, target)
        if self._busy or link.swinging:
            self.reason = "swinging"
            return Button.NONE
        if self.shield is not None:
            # 0. Something is about to be shot at him: face it, and keep the sword away.
            for enemy in enemies:
                facing = self.shield(state, enemy)
                if facing is not None:
                    self._navigator = None
                    self.shielded += 1
                    self.reason = f"behind the shield, facing the {enemy.name}"
                    return Button.NONE if link.facing is facing else BUTTON[facing]
        if self.stand_off is not None:
            # 0. An enemy is doing something that reaches further than the sword: keep back.
            for enemy in sorted(enemies, key=lambda enemy: gap(body, enemy.box)):
                room = self.stand_off(enemy)
                if not room:
                    continue
                self._navigator = None
                self.stood_off += 1
                if gap(body, enemy.box) >= room:
                    self.reason = f"keeping back from the {enemy.name}"
                    return Button.NONE
                self.reason = f"getting back from the {enemy.name}"
                return self._away(link, enemy, grid)

        # 1. Anything a swing would reach, the way Link faces now: swing.
        for enemy in sorted(enemies, key=lambda enemy: gap(body, enemy.box)):
            if self._hits(link, link.facing, enemy, link.x, link.y) and self._lands(
                enemy, enemy.box, link.x, link.y, grid, min(link.layer, 1)
            ):
                return self._swing(f"swinging at the {enemy.name}")
        # 2. Anything a swing would reach if he faced another way: turn to it.
        for enemy in (nearest, target):
            for facing in Facing:
                dx, dy = VECTOR[facing]
                # A turn is a step, which carries him a pixel or two that way.
                if (
                    facing is not link.facing
                    and self._hits(link, facing, enemy, link.x + dx, link.y + dy)
                    and self._lands(enemy, enemy.box, link.x, link.y, grid, min(link.layer, 1))
                ):
                    self._navigator = None
                    self.reason = f"turning {facing.name.lower()} to the {enemy.name}"
                    return BUTTON[facing]
        # 3. Something about to touch him that he cannot hit first: step back from it.
        for enemy in sorted(enemies, key=lambda enemy: gap(body, enemy.box)):
            if enemy.recoil:
                continue
            soon = min(gap(body, self._future(enemy, frames)) for frames in (0, _SOON))
            if soon <= _TOO_CLOSE:
                away = self._away(link, enemy, grid)
                if away is not Button.NONE:
                    self._navigator = None
                    self.reason = f"stepping back from the {enemy.name}"
                    return away
        # 4. Room and time to charge a spin: do, with enemies on more sides than one.
        if self.spin and self._worth_charging(enemies, body):
            self._charging = True
            self._held = self._undrawn = 0
            self._navigator = None
            self._busy = SWING_FRAMES
            self.swings += 1
            self.reason = "charging a spin attack"
            return Button.B
        # 5. Go to where a swing will reach the target.
        return self._approach(state, grid, target)

    def _pick(self, state: GameState, enemies: list[Sprite], body: Box) -> Sprite:
        chosen = choose_target(state, enemies, self.path)
        assert chosen is not None
        last = self.target
        if last is not None:
            for enemy in enemies:
                # Keep the enemy already being fought unless another is a good deal nearer.
                same = enemy.slot == last.slot and enemy.kind == last.kind
                if same and gap(body, enemy.box) <= gap(body, chosen.box) + _STICK:
                    return enemy
        return chosen

    def _swing(self, reason: str) -> Button:
        self._busy = SWING_FRAMES
        self._navigator = None
        self.swings += 1
        self.reason = reason
        return Button.B

    def _away(self, link: Link, enemy: Sprite, grid: TileGrid) -> Button:
        """The buttons that take Link straight away from an enemy, over safe ground."""
        centre = enemy.centre
        dx, dy = link.x + 8 - centre.x, link.y + 16 - centre.y
        ways = sorted(
            ((abs(dx), (1 if dx >= 0 else -1, 0)), (abs(dy), (0, 1 if dy >= 0 else -1))),
            reverse=True,
        )
        for _, (sx, sy) in ways:
            end = (link.x + 12 * sx, link.y + 12 * sy)
            if clear_line(grid, (link.x, link.y), end, min(link.layer, 1), 0):
                return _buttons(sx, sy)
        return Button.NONE

    def _worth_charging(self, enemies: list[Sprite], body: Box) -> bool:
        """There is more than one, none is near yet, and one is on its way."""
        if len(enemies) < 2:
            return False
        if min(gap(body, enemy.box) for enemy in enemies) < _CHARGE_ROOM:
            return False
        return any(
            gap(body, self._future(enemy, 60)) <= gap(body, enemy.box) - _COMING
            and gap(body, enemy.box) <= 2 * _CHARGE_ROOM
            for enemy in enemies
        )

    def _charge(
        self, link: Link, enemies: list[Sprite], body: Box, grid: TileGrid, target: Sprite
    ) -> Button:
        if link.sword_step == 0:
            # The game draws the sword only on a fresh press of B. A press it did not
            # take, as on the frame a spin attack ends, leaves B held down and the
            # sword away for good: in the flooded sewer Link stood like that until
            # the fight ran out of time. Let go, and the next press is a fresh one.
            self._undrawn += 1
            if self._undrawn > _UNDRAWN:
                self._charging = False
                self.reason = "letting go of B: the sword did not come out"
                return Button.NONE
        else:
            self._undrawn = 0
        spin = _at(SPIN_BOX, link.x, link.y)
        inside = [enemy for enemy in enemies if overlap(spin, self._future(enemy, 2))]
        if link.spin_charge >= mm.SPIN_READY:
            if inside:
                self._charging = False
                self._busy = 2
                self.spins += 1
                self.reason = f"spinning through {len(inside)}"
                return Button.NONE  # letting go is what sets it off
            self._held += 1
            if self._held <= _HOLD:
                self.reason = "holding a spin attack ready"
                return Button.B
            # Nothing came. Carry it to the target: he walks with the sword held out.
            centre = target.centre
            dx, dy = centre.x - (link.x + 8), centre.y - (link.y + 16)
            sx, sy = (dx > 2) - (dx < -2), (dy > 2) - (dy < -2)
            end = (link.x + 8 * sx, link.y + 8 * sy)
            if not clear_line(grid, (link.x, link.y), end, min(link.layer, 1), 0):
                # No straight way. Spend it, and go round the plain way.
                self._charging = False
                self._busy = 2
                self.reason = "letting the spin go: no straight way to carry it"
                return Button.NONE
            self.reason = f"carrying a spin attack to the {target.name}"
            return Button.B | _buttons(sx, sy)
        if any(gap(body, self._future(enemy, _SOON)) <= _TOO_CLOSE + 8 for enemy in enemies):
            # Not ready, and one is on him. Let go, and fight it the plain way.
            self._charging = False
            self._busy = 2
            self.reason = "giving up the charge: one is too near"
            return Button.NONE
        self.reason = "charging a spin attack"
        return Button.B

    def _reach(self, link: Link, grid: TileGrid) -> Reach:
        """What Link can walk to from about here, worked out afresh as he or the tiles change."""
        here = (link.x, link.y)
        last = self._reached
        if (
            last is None
            or last[0] is not grid
            or gap((*last[1], 1, 1), (*here, 1, 1)) > 8
            or self.frames - last[3] > _REFRESH
        ):
            if last is not None and last[0] is grid:
                nav = last[2].nav
            else:
                nav = NavGrid(grid, obstacles=outside(self.area, grid) if self.area else ())
            last = (grid, here, nav.reach((link.x, link.y, link.layer)), self.frames)
            self._reached = last
        return last[2]

    def _approach(self, state: GameState, grid: TileGrid, target: Sprite) -> Button:
        link = state.link
        here = (link.x, link.y)
        layer = min(link.layer, 1)
        ahead = self._future(target, 0 if target.recoil else _LOOK_AHEAD)
        reach = self._reach(link, grid)
        allowed = set(Facing) if self.angles is None else set(self.angles(target))
        spots = []
        edgy = False
        for facings in (allowed, set(Facing) - allowed):
            for facing in sorted(facings):
                for x, y in stances(facing, ahead):
                    if self._turned_aside(facing, target, ahead, x, y):
                        continue
                    if not self._lands(target, ahead, x, y, grid, layer):
                        edgy = True
                        continue
                    frames = reach.frames_to(x, y, layer)
                    if frames is not None:
                        spots.append((frames, facing.value, facing, (x, y)))
                        break
            if spots:
                break
        if not spots and edgy:
            return self._to_haven(state, grid, target)
        if not spots:
            # No way to anywhere a swing would reach it from. Only if that lasts is it left alone.
            count = self._no_way.get(target.slot, 0) + 1
            self._no_way[target.slot] = count
            if count >= _PATIENCE:
                del self._no_way[target.slot]
                self._unreachable[target.slot] = self.frames + _OUT_OF_REACH
            self._navigator = None
            self.reason = f"no way to where a swing would reach the {target.name}"
            return Button.NONE
        self._no_way.pop(target.slot, None)
        _, _, facing, spot = min(spots)
        if clear_line(grid, here, spot, layer, 0):
            self._navigator = None
            self.reason = f"closing on the {target.name} to swing {facing.name.lower()}"
            return _toward(here, spot, facing)
        # Something is between them. Walk round by the room's own tiles. If that
        # leaves Link where he is, the way the tiles show is not there: as when he
        # is pressed against a house the tiles have wrong, he is not getting round.
        last = self._round
        if last is None or gap((*last[0], 1, 1), (*here, 1, 1)) > _MOVED:
            self._round = (here, 0)
        else:
            self._round = (last[0], last[1] + 1)
            if last[1] + 1 >= _NOT_MOVING:
                self._round = None
                self._navigator = None
                self._unreachable[target.slot] = self.frames + _OUT_OF_REACH
                self.reason = f"not getting round to the {target.name}"
                return Button.NONE
        navigator = self._navigator
        if navigator is None or gap((*navigator.goal, 1, 1), (*spot, 1, 1)) > 16:
            navigator = Navigator(spot, layer, tolerance=3)  # the target has moved on
        buttons = navigator.update(state, grid)
        self._navigator = None if navigator.done else navigator
        self.reason = f"going round to the {target.name}"
        return buttons


def _buttons(sx: int, sy: int) -> Button:
    buttons = Button.NONE
    if sx:
        buttons |= Button.RIGHT if sx > 0 else Button.LEFT
    if sy:
        buttons |= Button.DOWN if sy > 0 else Button.UP
    return buttons


def _toward(here: Point, spot: Point, facing: Facing) -> Button:
    """One frame of walking to a spot so as to arrive facing the way the swing goes.

    Link faces the way he last walked. So he gets into line across the swing
    first, and takes the last steps along it.
    """
    dx, dy = spot[0] - here[0], spot[1] - here[1]
    fx, fy = VECTOR[facing]
    along = dx * fx + dy * fy
    across = dx * fy + dy * fx  # the part of the way that is not along the swing
    sx, sy = (dx > 0) - (dx < 0), (dy > 0) - (dy < 0)
    if abs(across) > 1:
        # Diagonally while there is far to go both ways, else straight across.
        if along > abs(across):
            return _buttons(sx, sy)
        return _buttons(sx if fy else 0, sy if fx else 0)
    if along > 0:
        return BUTTON[facing]
    if along < -1:
        return _buttons(-fx, -fy)  # too near: back up, and turn again after
    return BUTTON[facing]  # in place: a step forward turns him to face it


def fight(
    emulator: Emulator,
    tiles: TileReader,
    wanted: Callable[[Sprite], bool] | None = None,
    *,
    path: Iterable[Point] = (),
    spin: bool = True,
    timeout: int = 3600,
    angles: Callable[[Sprite], Collection[Facing]] | None = None,
    sword_point: Callable[[Sprite], Box | None] | None = None,
    shield: Callable[[GameState, Sprite], Facing | None] | None = None,
    stand_off: Callable[[Sprite], int] | None = None,
    one_hit: bool = False,
    on_frame: Callable[[GameState, Button, Fighter], None] | None = None,
) -> Fighter:
    """Fight until no wanted enemy is left, or one is hit with `one_hit`, stepping the game.
    Check `fighter.problem`."""
    fighter = Fighter(
        wanted,
        path=tuple(path),
        spin=spin,
        timeout=timeout,
        angles=angles,
        sword_point=sword_point,
        shield=shield,
        stand_off=stand_off,
        one_hit=one_hit,
    )
    state = GameState.read(emulator)
    while True:
        buttons = fighter.update(state, tiles.update(emulator, state))
        if fighter.done:
            return fighter
        if on_frame:
            on_frame(state, buttons, fighter)
        state = step(emulator, buttons)
