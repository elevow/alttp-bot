"""Beating the bosses. The first is the Eastern Palace's, the Armos Knights (issue 30).

`ArmosKnights` is an action like a fight: `do` steps the game until the
knights are dead, or Link is.

```python
from alttp_bot.bosses import ArmosKnights
from alttp_bot.interact import do

fight = do(emulator, ArmosKnights(), tiles)
print(fight.report)  # {'arrows': 14, 'swings': 0, 'lost': 8, 'used': ['bow'], ...}
```

How the knights behave is the game's own code, read in the zelda3
reimplementation (`Sprite_53_ArmosKnight`, `Sprite_ArmosCrusher` and
`Overlord19_ArmosCoordinator_bounce`), and watched in the game. See
docs/bosses.md.

- **Six knights** stand still for about four seconds, shake, and wake. Woken,
  they hop on the spot all the time and walk, at a pixel a frame, to where an
  unseen coordinator tells them: round a ring that turns, shrinks and grows
  again; then to a line along the back wall, where they stand for about four
  seconds; then down the room in that line to the front, and back to the ring.
- **The last knight** has its health filled again and turns red. It jumps at
  where Link stood when it took off, hovers, and comes down there; on the
  ground it waits half a second and jumps again. It hurts him only on the ground.

The bow is the weapon. Its arrows fly along a column, up or down, because a
knight hops: an arrow shot along a row passes under it half the time, and one
shot along a column meets it whatever its height. Without arrows the sword is
used. Arrows are never bought: those in the quiver are all there is.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from alttp_bot.combat import BODY, Fighter, overlap
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing, GameState, Screen, Sprite
from alttp_bot.interact import Action
from alttp_bot.items import ARROW, Equip, cannot_use
from alttp_bot.pathfinding import plain_grid
from alttp_bot.tactics import Weapon, swordsman
from alttp_bot.tiles import TileGrid

type Box = tuple[int, int, int, int]
type Point = tuple[int, int]

ARMOS_KNIGHT = 0x53
"""The sprite of an Armos Knight."""

DRAW = 16
"""Frames from Y until the arrow leaves the bow (docs/items.md)."""
ARROW_SPEED = 3
"""Pixels a frame an arrow flies: 48 sixteenths, `AncillaAdd_Arrow`."""
ARROW_DAMAGE = 16
"""What an arrow takes from a knight, of its 48 (the sword's first blade takes 4)."""
ARROW_UP = (4, -4)
"""Where an arrow shot up starts, from Link's position (`kShootBow_X`, `kShootBow_Y`, + 8)."""
ARROW_DOWN = (4, 11)

HOP, HOP_FRAMES = 20, 32
"""How high a knight hops, in pixels, and how long a hop takes, as watched."""

_TRAIL = 6  # frames of each knight's path kept, to tell how it moves
_HORIZON = 20  # frames ahead that Link's body must be clear of every knight
_MARGIN = 4  # pixels kept between his body and a knight's
_AIM = 5  # pixels off a knight's middle that an arrow may still be let go at
_NEAR = 24  # pixels from Link's body that an arrow is not shot at a knight within
_SETTLE = 12  # frames after an arrow has gone before what it did is judged
_FLIGHT = 120  # frames an arrow may be in the air
_QUIET = 30  # frames with no knight alive before the fight is over
_BAND = 8  # pixels Link may drift up or down from where he means to stand
_REACH = 6  # pixels of a knight below the room's top wall that an arrow must have to meet
_BRUSH = 10  # frames ahead that a sword fight keeps Link's body itself clear of the knights
_CLOSE = 8  # pixels from Link's body the last knight may be shot at within
_POST = 56  # pixels from it, at most, that he waits in its column to shoot
_FOCUS = 48  # pixels of walking that one arrow fewer to kill a knight is worth
_MARCH = 160  # frames ahead to keep clear of a row of knights coming down the room


def centre(box: Box) -> tuple[float, float]:
    x, y, width, height = box
    return x + width / 2, y + height / 2


def body_at(x: float, y: float) -> Box:
    """Link's body, standing at a position."""
    return round(x) + BODY[0], round(y) + BODY[1], BODY[2], BODY[3]


def grown(box: Box, by: int) -> Box:
    x, y, width, height = box
    return x - by, y - by, width + 2 * by, height + 2 * by


@dataclass
class Knight:
    """One knight as the fight sees it: where it is, and how it has been moving."""

    slot: int
    box: Box
    """Its hitbox on the ground, without the height of its hops."""
    trail: list[Point]
    """Where its ground box's top left has been, the last frames, oldest first."""
    height: int = 0
    health: int = 0
    timer: int = 0
    woken: bool = True
    hop: int | None = None
    """Frames since it last left the ground, in its hopping; None if not known."""

    def height_in(self, frames: float) -> float:
        """How high it will be in so many frames, going on hopping as it does."""
        if self.hop is None:
            return float(self.height)
        phase = (self.hop + frames) % HOP_FRAMES
        return HOP * math.sin(math.pi * phase / HOP_FRAMES)

    @property
    def velocity(self) -> tuple[float, float]:
        """Pixels a frame, right and down, over the frames kept."""
        if len(self.trail) < 2:
            return 0.0, 0.0
        (x0, y0), (x1, y1) = self.trail[0], self.trail[-1]
        frames = len(self.trail) - 1
        return (x1 - x0) / frames, (y1 - y0) / frames

    def ahead(self, frames: float) -> Box:
        """Its ground box so many frames on, if it goes on as it has been."""
        vx, vy = self.velocity
        x, y, width, height = self.box
        return round(x + vx * frames), round(y + vy * frames), width, height

    def swept(self, frames: int) -> Box:
        """All the ground it may cover in the next frames: now and then, and between."""
        x0, y0, width, height = self.box
        x1, y1, _, _ = self.ahead(frames)
        left, top = min(x0, x1), min(y0, y1)
        return left, top, abs(x1 - x0) + width, abs(y1 - y0) + height


def ground_box(sprite: Sprite) -> Box:
    """A sprite's hitbox as if it stood on the ground: its box with its hop taken off."""
    x, y, width, height = sprite.box
    return x, y + sprite.height, width, height


def clear_of(
    knights: Iterable[Knight], spot: Point, frames: int = _HORIZON, margin: int = _MARGIN
) -> bool:
    """Whether Link's body at a spot keeps clear of every knight for the next frames."""
    mine = grown(body_at(*spot), margin)
    return not any(overlap(mine, knight.swept(frames)) for knight in knights)


def in_row(knights: Sequence[Knight]) -> bool:
    """Whether the knights stand in a row across the room, as along the back wall."""
    tops = [knight.box[1] for knight in knights]
    return len(knights) >= 2 and max(tops) - min(tops) <= 2


def coming_down(knight: Knight) -> Knight:
    """A knight as it will be coming down the room, a pixel a frame."""
    x, y = knight.trail[-1] if knight.trail else knight.box[:2]
    trail = [(x, y - 5 + frame) for frame in range(6)]
    return Knight(knight.slot, knight.box, trail, knight.height, knight.health, woken=True)


def marching(knights: Sequence[Knight]) -> bool:
    """Whether the knights are coming down the room in a row, as they do from the
    back wall to the front: all at one height, all going down. Link has to be
    in a gap in the row by the time it gets to him, and the row is as wide as
    the room, so he looks much further ahead."""
    return in_row(knights) and all(
        knight.velocity[1] >= 0.5 and abs(knight.velocity[0]) < 0.25 for knight in knights
    )


def column_shot(
    link: Point, knight: Knight, top: int | None = None, near: int = _NEAR
) -> tuple[Facing, float] | None:
    """The way to shoot at a knight from where Link stands, along his column, and
    how far off its middle the arrow would pass, in pixels: where the knight
    will be when the arrow gets to it, from how it is moving now. None if it is
    level with him, or too near to shoot at."""
    x, y = link
    _, ky, _, height = knight.box
    mine = body_at(x, y)
    if ky + height <= mine[1] - near:
        facing, start = Facing.UP, ARROW_UP
    elif ky >= mine[1] + mine[3] + near:
        facing, start = Facing.DOWN, ARROW_DOWN
    else:
        return None

    def meet(box: Box) -> int:
        """The knight's near edge: its bottom shooting up, its top shooting down."""
        return box[1] + box[3] if facing is Facing.UP else box[1]

    ax, ay = x + start[0] + 4, y + start[1]  # the arrow's middle
    frames = float(DRAW)
    box = knight.ahead(frames)
    for _ in range(3):  # the time to fly there depends on where it will be
        frames = DRAW + abs(meet(box) - ay) / ARROW_SPEED
        bx, by, width, height = knight.ahead(frames)
        box = bx, round(by - knight.height_in(frames)), width, height  # an arrow meets it as drawn
    if top is not None and facing is Facing.UP and box[1] + box[3] < top + _REACH:
        return None  # up by the wall, high in its hop: the wall stops the arrow first
    return facing, ax - centre(box)[0]


_SHORT = 16
"""Pixels from where it flies at, either way, that the last knight comes down
within (`Sprite_ArmosCrusher`)."""


def landings(knight: Knight, landing: Point) -> list[Box]:
    """Every box the last knight could come down in, flying from where it is at the
    spot Link stood on: its ground box, from the first place on the way that is
    within `_SHORT` of the spot, to the spot itself. Its position is 4 pixels
    right of and below its box's corner, and it is that which comes near the spot."""
    x0, y0, width, height = knight.box
    x0, y0 = x0 + 4, y0 + 4
    tx, ty = landing
    far = max(abs(tx - x0), abs(ty - y0), 1)
    boxes = []
    for step in range(far + 1):
        x, y = x0 + (tx - x0) * step / far, y0 + (ty - y0) * step / far
        if max(abs(tx - x), abs(ty - y)) <= _SHORT:
            boxes.append((round(x) - 4, round(y) - 4, width, height))
    return boxes


class ArmosKnights(Action):
    """Beats the Armos Knights: shoots them along columns while keeping out of
    their way, with the sword once the arrows are gone, then dodges the last
    knight's leaps and strikes it each time it comes down.

    `report` says what it took. `problem` is None once every knight is dead.
    """

    timeout = 15000

    def __init__(self, *, reserve: int = 0) -> None:
        super().__init__()
        self.reserve = reserve
        """Arrows kept back from the six, for the last knight."""
        self.arrows = 0
        self.hits = 0
        self.swings = 0
        self.lost = 0
        """Health lost, in eighths of a heart."""
        self.used: set[Weapon] = set()
        self.leaps = 0
        """Times the last knight jumped at Link."""
        self._equip: Equip | None = None
        self._floor: set[Point] | None = None
        self._trails: dict[int, list[Point]] = {}
        self._hops: dict[int, int | None] = {}
        self._top: int | None = None
        """The top of the floor: the back wall's foot."""
        self._health: int | None = None
        self._quiet = 0
        self._shooting = 0
        """Frames since Y was pressed, while an arrow is on its way."""
        self._shot_at: tuple[int, int] | None = None
        """The slot and health of the knight the arrow in the air was shot at."""
        self._healths: dict[int, int] = {}
        """Each knight's health, by slot, as last seen."""
        self._seen_arrow = False
        self._settle = 0
        self._fighter: Fighter | None = None
        self._landing: Point | None = None
        """Where the last knight will come down: where Link stood as it took off."""
        self._refuge: Point | None = None

    @property
    def report(self) -> dict[str, object]:
        """What the fight took, for a log."""
        return {
            "arrows": self.arrows,
            "hits": self.hits,
            "swings": self.swings,
            "lost": self.lost,
            "leaps": self.leaps,
            "used": sorted(arm.value for arm in self.used),
        }

    # --- what is in the room ---

    def _knights(self, state: GameState) -> list[Knight]:
        """The knights alive, with the paths they have come by."""
        found = []
        alive = {sprite.slot for sprite in state.sprites if sprite.kind == ARMOS_KNIGHT}
        for slot in list(self._trails):
            if slot not in alive:
                del self._trails[slot]
        for sprite in state.sprites:
            if sprite.kind != ARMOS_KNIGHT or not sprite.alive:
                continue
            box = ground_box(sprite)
            trail = self._trails.setdefault(sprite.slot, [])
            trail.append(box[:2])
            del trail[:-_TRAIL]
            hop = self._hops.get(sprite.slot)
            self._hops[sprite.slot] = 0 if sprite.height == 0 else None if hop is None else hop + 1
            found.append(
                Knight(
                    sprite.slot,
                    box,
                    list(trail),
                    sprite.height,
                    sprite.health,
                    sprite.timer,
                    woken=not sprite.guarded,
                    hop=self._hops[sprite.slot],
                )
            )
        return found

    def _standing(self, state: GameState, grid: TileGrid) -> set[Point]:
        """Every place Link can stand in the room, on the 8-pixel grid."""
        if self._floor is None:
            link = state.link
            reach = plain_grid(grid).reach((link.x, link.y, link.layer))
            self._floor = set(reach.points(link.layer))
            self._top = min((spot[1] for spot in self._floor), default=link.y) + BODY[1]
        return self._floor

    def _spots(self, state: GameState, grid: TileGrid) -> list[Point]:
        """Where Link can stand, nearest first."""
        link = state.link
        return sorted(
            self._standing(state, grid),
            key=lambda spot: abs(spot[0] - link.x) + abs(spot[1] - link.y),
        )

    # --- moving ---

    @staticmethod
    def _toward(state: GameState, spot: tuple[float, float], slack: int = 1) -> Button:
        link = state.link
        buttons = Button.NONE
        dx, dy = spot[0] - link.x, spot[1] - link.y
        if dx > slack:
            buttons |= Button.RIGHT
        elif dx < -slack:
            buttons |= Button.LEFT
        if dy > slack:
            buttons |= Button.DOWN
        elif dy < -slack:
            buttons |= Button.UP
        return buttons

    def _refuge_from(
        self,
        state: GameState,
        grid: TileGrid,
        knights: Sequence[Knight],
        frames: int,
        margin: int = _MARGIN,
    ) -> Point | None:
        """The nearest place to stand that keeps clear of every knight for so long."""
        for spot in self._spots(state, grid):
            if clear_of(knights, spot, frames, margin):
                return spot
        return None

    # --- the frame ---

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        self.reread = False
        if self.done:
            return Button.NONE
        self.frames += 1
        if self._before is None:
            self._before = state
        link = state.link
        if self._health is not None and link.health < self._health:
            self.lost += self._health - link.health
        self._health = link.health
        if state.screen in (Screen.DYING, Screen.GAME_OVER):
            return self._fail("Link died", state)
        if self.frames > self.timeout:
            return self._fail(f"the knights were still fighting after {self.timeout} frames", state)
        knights = self._knights(state)
        self._count_hits(knights)
        self._watch_arrow(state)
        if not knights:
            self._quiet += 1
            self.reason = "making sure no knight is left"
            if self._quiet >= _QUIET:
                return self._finish(state, "the Armos Knights are beaten")
            return Button.NONE
        self._quiet = 0
        if self._equip is None and cannot_use(state, "bow") is None:
            self._equip = Equip("bow")
        if self._equip is not None and not self._equip.done:
            # The menu is open through this, so it goes before waiting for the game.
            buttons = self._equip.update(state, grid)
            self.reason = self._equip.reason
            return buttons
        if grid is None or not state.can_act or state.screen is not Screen.PLAY:
            self.reason = "waiting for the game"
            return Button.NONE
        if self._shooting:
            return self._loose()
        # The last one left leaps at Link: the game counts the knights alive, and
        # once it is one, that one's health is filled and it turns.
        if len(knights) == 1 and knights[0].woken:
            return self._last(state, grid, knights[0])
        return self._six(state, grid, knights)

    # --- the arrow in the air ---

    def _loose(self) -> Button:
        """Y for two frames, then nothing, until the arrow is away."""
        self._shooting += 1
        self.reason = "shooting"
        pressed = self._shooting <= 2
        if self._shooting > DRAW + 4:
            self._shooting = 0
        return Button.Y if pressed else Button.NONE

    def _fire(self, knight: Knight) -> Button:
        self._shooting = 1
        self._shot_at = (knight.slot, knight.health)
        self._seen_arrow = False
        self._settle = 0
        self.arrows += 1
        self.used.add(Weapon.BOW)
        self.reason = f"shooting at the knight in slot {knight.slot}"
        return Button.Y

    def _count_hits(self, knights: Sequence[Knight]) -> None:
        """Counts each blow a knight takes, from any arrow or swing.

        An arrow aimed at one knight often meets another that walks into its
        way, and a knight's health drops some frames after the arrow is gone,
        so a hit is not judged by the shot: a knight's health dropping, or a
        knight dying, is one. The last knight's health filling again is not."""
        healths = {knight.slot: knight.health for knight in knights}
        for slot, health in self._healths.items():
            now = healths.get(slot)
            if now is None or now < health:
                self.hits += 1
        self._healths = healths

    def _watch_arrow(self, state: GameState) -> None:
        """Lets the next arrow go once the one shot has landed."""
        if self._shot_at is None or self._shooting:
            return  # nothing to judge until the arrow has left the bow
        flying = any(thing.kind == ARROW for thing in state.ancillae)
        self._seen_arrow = self._seen_arrow or flying
        if flying and self._settle < _FLIGHT:
            self._settle += 1
            return
        self._settle += 1
        if self._settle < _SETTLE and self._seen_arrow:
            return
        self._shot_at = None

    # --- six knights, or more than one ---

    def _six(self, state: GameState, grid: TileGrid, knights: list[Knight]) -> Button:
        link = state.link
        here = (link.x, link.y)
        woken = [knight for knight in knights if knight.woken]
        bow = cannot_use(state, "bow") is None and state.inventory.arrows > self.reserve
        horizon, margin, watched = _HORIZON, _MARGIN, knights
        if marching(woken) or (not bow and in_row(woken)):
            # A row coming down the room, or about to with no arrow to make a gap in
            # it: the only places are its gaps, and beside it at the room's side,
            # which is as wide as Link and no wider.
            horizon, margin, watched = _MARCH, 0, [coming_down(knight) for knight in knights]
        if not clear_of(watched, here, horizon, margin):
            refuge = self._refuge_from(state, grid, watched, horizon, margin)
            self.reason = "keeping out of the knights' way"
            return self._toward(state, refuge) if refuge is not None else Button.NONE
        if not woken:
            self.reason = "waiting for the knights to wake"
            return Button.NONE
        if bow:
            return self._bow(state, grid, woken, knights)
        return self._sword(state, grid, knights)

    def _bow(
        self, state: GameState, grid: TileGrid, woken: list[Knight], knights: list[Knight]
    ) -> Button:
        link = state.link
        here = (link.x, link.y)
        # A knight in line now, or about to be, is shot at.
        for knight in sorted(woken, key=lambda k: abs(centre(k.box)[0] - link.x - 8)):
            shot = column_shot(here, knight, self._top)
            if shot is None:
                continue
            facing, off = shot
            if abs(off) <= _AIM and self._shot_at is None:
                if link.facing is not facing:
                    self.reason = f"turning {facing.name.lower()} to shoot"
                    return Button.UP if facing is Facing.UP else Button.DOWN
                return self._fire(knight)
        # Otherwise, to the place a shot would meet one soonest, keeping clear of
        # them all: along the row he is in, or the room's bottom rows, out of the
        # way. One that fewer arrows will kill comes first: a knight dead is a
        # gap in the row they make, which is where Link stands as it comes down.
        best: tuple[float, Point] | None = None
        floor = self._standing(state, grid)
        bottom = max(spot[1] for spot in floor)
        for spot in floor:
            near_row = abs(spot[1] - link.y) <= _BAND or spot[1] >= bottom - _BAND
            if not near_row or not clear_of(knights, spot):
                continue
            for knight in woken:
                shot = column_shot(spot, knight, self._top)
                if shot is None:
                    continue
                spot_x = spot[0] - shot[1]
                arrows = -(-knight.health // ARROW_DAMAGE)
                cost = abs(spot_x - link.x) + abs(spot[1] - link.y) + _FOCUS * arrows
                if best is None or cost < best[0]:
                    best = (cost, (round(spot_x), spot[1]))
        if best is None:
            # Nowhere on this row: to the nearest place clear of the knights for longer.
            refuge = self._refuge_from(state, grid, knights, 2 * _HORIZON)
            self.reason = "looking for a line to a knight"
            return self._toward(state, refuge) if refuge is not None else Button.NONE
        self.reason = "getting in line with a knight"
        return self._toward(state, best[1], slack=0)

    def _sword(self, state: GameState, grid: TileGrid, knights: list[Knight]) -> Button:
        link = state.link
        here = (link.x, link.y)
        if not clear_of(knights, here, _BRUSH, 0) and not link.swinging:
            # The fighter steps back from what will touch him, but not from a row of
            # them coming on together: out of the way first, then back in.
            refuge = self._refuge_from(state, grid, knights, _BRUSH)
            if refuge is not None:
                self._fighter = None
                self.reason = "out of the knights' way, sword in hand"
                return self._toward(state, refuge)
        if self._fighter is None or self._fighter.done:
            self._fighter = swordsman(lambda sprite: sprite.kind == ARMOS_KNIGHT, spin=False)
        before = self._fighter.swings
        buttons = self._fighter.update(state, grid)
        self.swings += self._fighter.swings - before
        if self._fighter.swings > before:
            self.used.add(Weapon.SWORD)
        self.reason = f"with the sword: {self._fighter.reason}"
        return buttons

    # --- the last knight ---

    def _last(self, state: GameState, grid: TileGrid, knight: Knight) -> Button:
        link = state.link
        here = (link.x, link.y)
        if knight.height > 0:
            if self._landing is None:
                # It has just taken off, for where Link stands now.
                self._landing = here
                self._refuge = self._away(state, grid, here, knight)
                self.leaps += 1
            if self._refuge is not None:
                self.reason = "getting out from under the last knight"
                return self._toward(state, self._refuge)
            return Button.NONE
        self._landing = None
        self._refuge = None
        if not clear_of([knight], here, _HORIZON // 2):
            # On the ground it slides at him, and a touch there hurts.
            refuge = self._refuge_from(state, grid, [knight], _HORIZON // 2)
            self.reason = "keeping clear of the last knight"
            return self._toward(state, refuge) if refuge is not None else Button.NONE
        if cannot_use(state, "bow") is None and state.inventory.arrows > 0:
            shot = column_shot(here, knight, near=_CLOSE)
            if shot is not None and abs(shot[1]) <= _AIM + 2:
                if self._shot_at is not None:
                    self.reason = "watching the arrow"
                    return Button.NONE
                facing, _ = shot
                if link.facing is not facing:
                    self.reason = f"turning {facing.name.lower()} to shoot the last knight"
                    return Button.UP if facing is Facing.UP else Button.DOWN
                return self._fire(knight)
            # Into its column, near enough to shoot before it jumps, and far
            # enough that its next jump is a long one.
            kx = centre(knight.box)[0]
            _, ky, _, kh = knight.box
            posts = [
                spot
                for spot in self._standing(state, grid)
                if abs(spot[0] + 8 - kx) <= 2
                and _CLOSE + 8 <= max(ky - (spot[1] + 24), spot[1] + 8 - (ky + kh)) <= _POST
                and clear_of([knight], spot, _HORIZON)
            ]
            if posts:
                post = min(posts, key=lambda spot: abs(spot[0] - link.x) + abs(spot[1] - link.y))
                self.reason = "getting in line with the last knight"
                return self._toward(state, post, slack=0)
            self.reason = "waiting for the last knight to jump"
            return Button.NONE
        return self._sword(state, grid, [knight])

    def _away(
        self, state: GameState, grid: TileGrid, landing: Point, knight: Knight
    ) -> Point | None:
        """Where to go from where the last knight will come down.

        It flies at the spot Link stood on as it took off, and comes down as soon
        as it is within `_SHORT` pixels of it either way, which can be short of
        it on its own side. So every place it could come down on its way there
        is kept clear of. Of the places that are, one straight up or down from
        the spot comes first, to be in line to shoot it as it lands; then the
        nearest."""
        floor = self._standing(state, grid)
        x, y = landing
        down = [grown(box, _MARGIN) for box in landings(knight, landing)]

        def safe(spot: Point) -> bool:
            mine = body_at(*spot)
            return not any(overlap(mine, box) for box in down)

        def worth(spot: Point) -> tuple[bool, int]:
            return abs(spot[0] - x) > 4, abs(spot[0] - x) + abs(spot[1] - y)

        clear = [spot for spot in floor if safe(spot)]
        return min(clear, key=worth) if clear else None


ARMOS_ROOM = 0xC8
"""The Eastern Palace boss's room."""

BOSSES = {ARMOS_ROOM: ArmosKnights}
"""The fight for each boss's room, by the room's number."""


def boss_for(room: int) -> Action | None:
    """A fight with the boss of a room, or None if the bot does not know how."""
    fight = BOSSES.get(room)
    return fight() if fight is not None else None
