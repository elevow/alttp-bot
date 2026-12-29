"""Beating the bosses: the Eastern Palace's, the Armos Knights (issue 30), and the
Tower of Hera's, Moldorm (issue 68), and the Desert Palace's, the Lanmolas (issue 67).
`Moldorm` and `Lanmolas` have their own notes below.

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
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace

from alttp_bot.catalogue import HITBOXES
from alttp_bot.combat import BODY, SWING_FRAMES, Fighter, gap, overlap, stances, swing_box
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing, GameState, Screen, Sprite
from alttp_bot.interact import Action
from alttp_bot.items import ARROW, Equip, cannot_use
from alttp_bot.movement import BUTTON, VECTOR
from alttp_bot.pathfinding import plain_grid
from alttp_bot.tactics import Weapon, swordsman
from alttp_bot.tiles import Terrain, TileGrid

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


# --- Moldorm ---

MOLDORM = 0x09
"""The sprite of the Tower of Hera's boss."""

_TAIL_BACK = 0x30  # steps of its path the tail is behind the head (`SpriteDraw_Moldorm_Tail`)
_TAIL_SHAPE, _HEAD_SHAPE = 0x00, 0x09
"""The hitbox shapes the game gives its tail and its head (`Moldorm_HandleTail`)."""
_HURRIED = 3
"""Below this health it goes half as fast again, and its tail follows two steps a frame."""
_FLINCH = 64
"""Frames after it moves again from a hit that its tail cannot be hurt."""
_WAYS = [
    (24, 0), (22, 9), (17, 17), (9, 22), (0, 24), (-9, 22), (-17, 17), (-22, 9),
    (-24, 0), (-22, -9), (-17, -17), (-9, -22), (0, -24), (9, -22), (17, -17), (22, -9),
]  # fmt: skip
"""How far it goes, right and down, in sixteenths of a pixel a frame, by its `heading`."""
_STRAIGHT_ON, _TURNING, _LUNGING = 0, 1, 2
"""The steps of its routine (`Sprite.step`): straight on; turning a sixteenth every four
frames; and turning at Link until it points at him, which it does every third time."""
_FEELERS = {(1, 0): (14, 13), (-1, 0): (2, 13), (0, -1): (8, 6), (0, 1): (8, 20)}
"""The points of its head that turn it back when they are off the floor, by the way it is
going. Fitted to 200 bounces: these foretell 96 in 100."""
_FORESEEN = 48  # frames ahead its head is worked out
_EVERY = 2  # frames between the moments of those that are looked at
_REPLAN = 3  # frames Link keeps to a way before looking again
_SWORD_CLEAR = 4  # pixels a swing keeps from its head: meeting it throws Link a long way
_THROWN = 64  # pixels its head throws Link
_TURN = 2  # frames to turn on the spot
_BITE = 6  # frames from the press of B until the blade is right out


def _shaped(shape: int, spot: tuple[float, float]) -> Box:
    dx, dy, width, height = HITBOXES[shape]
    return round(spot[0]) + dx, round(spot[1]) + dy, width, height


def _walks() -> tuple[tuple[Button, float, float], ...]:
    """Every way Link can walk, or not, with the pixels a frame it takes him each way."""
    ways: list[tuple[Button, float, float]] = [(Button.NONE, 0.0, 0.0)]
    for across, dx in ((Button.NONE, 0), (Button.LEFT, -1), (Button.RIGHT, 1)):
        for along, dy in ((Button.NONE, 0), (Button.UP, -1), (Button.DOWN, 1)):
            if dx or dy:
                pace = 1.0625 if dx and dy else 1.5
                ways.append((across | along, dx * pace, dy * pace))
    return tuple(ways)


_DOORSTEP = (3832, 328)  # where Link has just come up onto its floor, from the south
_ROOM_TO_LAND = 24  # pixels round there that its head is to keep off as he comes up
_WAIT_OUT = 600  # frames to wait for that, below


class _Ground:
    """Where Link can stand wholly on the floor, remembered for one grid."""

    def __init__(self) -> None:
        self._known: dict[Point, bool] = {}
        self._of: TileGrid | None = None

    def floor(self, grid: TileGrid, x: float, y: float, layer: int) -> bool:
        if self._of is not grid:
            self._of, self._known = grid, {}
        spot = (round(x), round(y))
        known = self._known.get(spot)
        if known is None:
            known = all(
                grid.terrain_at(spot[0] + across, spot[1] + down, layer) is Terrain.FLOOR
                for across in (0, 8, 15)
                for down in (8, 16, 23)
            )
            self._known[spot] = known
        return known


class Moldorm(Action):
    """Beats Moldorm with the sword, on its tail, which is all of it that can be hurt.

    Its body does nothing to Link: only its head hurts him, and throws him 60
    pixels, off the floor if he is near the edge or the hole in the middle. A
    swing that meets the head throws him too.

    The tail goes exactly where the head went 48 steps before (the game keeps its
    path and draws the tail from it), so where it will be is known. The head
    follows a routine that is known but for the lengths and the sides of its
    turns, so it is worked out ahead for each way it may turn (`courses`). Link
    tries every way he can walk against those: first one way, then another
    (`_walk`), and takes the one that keeps him clear of the head in all of them
    and brings him soonest to where the blade will meet the tail.

    `report` says what it took. `problem` is None once it is dead.
    """

    timeout = 15000

    def __init__(self) -> None:
        super().__init__()
        self.hits = 0
        self.swings = 0
        self.lost = 0
        """Health lost, in eighths of a heart."""
        self._path: dict[int, Point] = {}
        """Where its head has been, by the step it was there on."""
        self._step = 0
        self._shaken = -_FLINCH
        """The last frame on which it was shaken from a hit."""
        self._health: int | None = None
        self._its_health: int | None = None
        self._last: Sprite | None = None
        self._sense = 0
        """Which way it is turning, 1 or -1. 0 if it has not been seen."""
        self._lunged: int | None = None
        """How many times it has set off straight since it last lunged, if one was seen."""
        self._quiet = 0
        self._busy = 0
        self._plan: tuple[int, Button] = (0, Button.NONE)
        self._ground = _Ground()
        self._waited = 0

    @property
    def report(self) -> dict[str, object]:
        """What the fight took, for a log."""
        return {
            "hits": self.hits,
            "swings": self.swings,
            "lost": self.lost,
        }

    # --- where it will be ---

    def _look(self, boss: Sprite) -> None:
        """Note where its head is, which way it turns, and what a hit did."""
        pace = 2 if boss.health < _HURRIED else 1
        self._step += pace
        self._path[self._step] = (boss.position.x, boss.position.y)
        self._path.pop(self._step - 2 * _TAIL_BACK, None)
        self._path.pop(self._step - 2 * _TAIL_BACK - 1, None)
        if self._its_health is not None and boss.health < self._its_health:
            self.hits += 1
        self._its_health = boss.health
        if boss.recoil:
            self._shaken = self.frames
        last, self._last = self._last, boss
        if last is None:
            return
        if boss.step != last.step:
            if boss.step == _TURNING:
                self._sense = 0
                if self._lunged is not None:
                    self._lunged += 1
            elif boss.step == _LUNGING:
                self._lunged = 0
        turned = (boss.heading - last.heading) % 16
        if boss.step == _TURNING and turned in (1, 15):
            self._sense = 1 if turned == 1 else -1

    def tail(self, boss: Sprite, ahead: int) -> Box | None:
        """Its tail's hitbox so many frames on, if its head has been watched for long enough."""
        pace = 2 if boss.health < _HURRIED else 1
        spot = self._path.get(self._step - _TAIL_BACK + (ahead - 1) * pace)
        return None if spot is None else _shaped(_TAIL_SHAPE, spot)

    def courses(self, boss: Sprite, grid: TileGrid, link: Point) -> list[list[Box]]:
        """Its head's hitbox on each of the frames to come, for each way it may go."""
        after = self._after_straight()
        ends = boss.step == _STRAIGHT_ON and boss.timer < _FORESEEN
        senses = (1, -1)
        if boss.step == _TURNING:
            return [
                self._course(boss, grid, link, sense, _TURNING)
                for sense in ((self._sense,) if self._sense else senses)
            ]
        if not ends:
            return [self._course(boss, grid, link, 0, _TURNING)]
        found = []
        if _TURNING in after:
            found += [self._course(boss, grid, link, sense, _TURNING) for sense in senses]
        if _LUNGING in after:
            found.append(self._course(boss, grid, link, 0, _LUNGING))
        return found

    def _after_straight(self) -> tuple[int, ...]:
        """What it may do when it is done going straight: it lunges every third time."""
        if self._lunged is None:
            return (_TURNING, _LUNGING)
        return (_LUNGING,) if self._lunged % 3 == 2 else (_TURNING,)

    def _course(
        self, boss: Sprite, grid: TileGrid, link: Point, sense: int, after: int
    ) -> list[Box]:
        x, y = float(boss.position.x), float(boss.position.y)
        heading, step, timer = boss.heading & 15, boss.step, boss.timer
        layer = min(boss.layer, 1)
        fast = 1.5 if boss.health < _HURRIED else 1.0
        still = 4 * boss.recoil
        course = []
        for ahead in range(1, _FORESEEN + _BITE + 1):
            if ahead > still:
                dx, dy = _WAYS[heading]
                x += dx * fast / 16
                y += dy * fast / 16
                if self._turned_back(grid, x, y, dx, dy, layer):
                    heading = (heading + 8) % 16
                timer = max(timer - 1, 0)
                if step == _STRAIGHT_ON:
                    if not timer:
                        step, timer = after, 48
                elif step == _TURNING:
                    if not timer:
                        step, timer = _STRAIGHT_ON, 64
                    elif timer % 4 == 0:
                        heading = (heading + sense) % 16
                elif ahead % 4 == 0:
                    aim = math.atan2(link[1] - y, link[0] - x)
                    off = (round(aim * 8 / math.pi) - heading) % 16
                    if off == 0:
                        step, timer = _STRAIGHT_ON, 48
                    else:
                        heading = (heading + (1 if off < 8 else -1)) % 16
            course.append(_shaped(_HEAD_SHAPE, (x, y)))
        return course

    def _turned_back(
        self, grid: TileGrid, x: float, y: float, dx: int, dy: int, layer: int
    ) -> bool:
        for way, (px, py) in _FEELERS.items():
            if (way[0] * dx > 0 or way[1] * dy > 0) and grid.terrain_at(
                round(x) + px, round(y) + py, layer
            ) is not Terrain.FLOOR:
                return True
        return False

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
        if state.location != self._before.location:
            return self._fail("Link was thrown off the edge", state)
        if self.frames > self.timeout:
            return self._fail(f"Moldorm was still fighting after {self.timeout} frames", state)
        boss = next((sprite for sprite in state.sprites if sprite.kind == MOLDORM), None)
        if boss is None:
            self._quiet += 1
            self.reason = "making sure Moldorm is gone"
            if self._quiet >= _QUIET and state.can_act:
                return self._finish(state, "Moldorm is beaten")
            return Button.NONE
        self._quiet = 0
        self._look(boss)
        if not boss.alive or boss.health == 0:
            self.reason = "watching Moldorm break up"
            return Button.NONE
        if self._busy:
            self._busy -= 1
        if grid is None or state.screen is not Screen.PLAY or not state.can_act:
            self._plan = (0, Button.NONE)
            self.reason = "waiting for the game"
            return Button.NONE
        if self._busy or link.swinging:
            self._plan = (0, Button.NONE)
            self.reason = "swinging"
            return Button.NONE
        if link.y > _DOORSTEP[1]:
            return self._enter(state, grid, boss)
        return self._fight(state, grid, boss)

    def _enter(self, state: GameState, grid: TileGrid, boss: Sprite) -> Button:
        """Up onto its floor from the passage below, when its head is not about to be there."""
        link = state.link
        if link.y > _DOORSTEP[1] + 40 and self._waited < _WAIT_OUT:
            step = grown(body_at(*_DOORSTEP), _ROOM_TO_LAND)
            courses = self.courses(boss, grid, (link.x, link.y))
            if any(overlap(step, head) for course in courses for head in course):
                self._waited += 1
                self.reason = "waiting for its head to go by the way in"
                return Button.NONE
        self.reason = "going up onto its floor"
        off = link.x - _DOORSTEP[0]
        if abs(off) > 2:
            return Button.LEFT if off > 0 else Button.RIGHT
        return Button.UP

    def _fight(self, state: GameState, grid: TileGrid, boss: Sprite) -> Button:
        link = state.link
        here = (link.x, link.y)
        courses = self.courses(boss, grid, here)
        if self._bites(boss, courses, link.facing, *here, 0):
            self._busy = SWING_FRAMES
            self.swings += 1
            self.reason = "swinging at its tail"
            return Button.B
        for facing in Facing:
            dx, dy = VECTOR[facing]
            if facing is not link.facing and self._bites(
                boss, courses, facing, link.x + dx, link.y + dy, _TURN
            ):
                self.reason = f"turning {facing.name.lower()} to its tail"
                self._plan = (0, Button.NONE)
                return BUTTON[facing]
        left, buttons = self._plan
        if left <= 0:
            buttons = self._walk(here, grid, min(link.layer, 1), boss, courses)
            left = _REPLAN
        self._plan = (left - 1, buttons)
        return buttons

    def _hurts(self, boss: Sprite, frames: int) -> bool:
        """Whether its tail can be hurt so many frames on."""
        if boss.recoil:
            return frames > 4 * boss.recoil + _FLINCH
        return self.frames + frames > self._shaken + _FLINCH

    def _bites(
        self,
        boss: Sprite,
        courses: list[list[Box]],
        facing: Facing,
        x: int,
        y: int,
        wait: int,
    ) -> bool:
        """Whether a swing begun so many frames on from a position would meet its tail,
        and neither the blade nor Link its head."""
        meets = False
        for frame in range(SWING_FRAMES + 4):
            ahead = frame + 1 + wait
            heads = [course[ahead - 1] for course in courses]
            if any(overlap(grown(body_at(x, y), 1), head) for head in heads):
                return False
            blade = swing_box(facing, x, y, frame)
            if blade is None or meets:
                continue
            tail = self.tail(boss, ahead)
            if any(overlap(grown(blade, _SWORD_CLEAR), head) for head in heads):
                return False
            if tail is not None and self._hurts(boss, ahead) and overlap(blade, tail):
                meets = True
        return meets

    # --- the walk ---

    def _walk(
        self, here: Point, grid: TileGrid, layer: int, boss: Sprite, courses: list[list[Box]]
    ) -> Button:
        """The way to walk now: the start of the best of every walk one way and then another."""

        def floor(x: float, y: float) -> bool:
            return self._ground.floor(grid, x, y, layer)

        goals = {}
        ready = set()
        for ahead in _MOMENTS:
            tail = self.tail(boss, ahead + _BITE)
            if tail is not None:
                goals[ahead] = [stances(facing, tail)[0] for facing in Facing]
            if self._hurts(boss, ahead + _BITE):
                ready.add(ahead)
        outlook = _Outlook(courses, goals, ready, floor)
        best = (math.inf, 0.0, Button.NONE)
        for first in _WALKS:
            walked = _Walked(here)
            for ahead in _MOMENTS:
                outlook.go(walked, first, ahead)
                if ahead not in _BRANCHES:
                    continue
                for then in _WALKS:
                    if then is not first:
                        other = replace(walked)
                        for later in range(ahead + _EVERY, _FORESEEN + 1, _EVERY):
                            outlook.go(other, then, later)
                        best = min(best, (other.cost, other.danger, first[0]), key=lambda it: it[0])
            best = min(best, (walked.cost, walked.danger, first[0]), key=lambda it: it[0])
        self.reason = "keeping clear of its head" if best[1] > 5 else "going for its tail"
        return best[2]


_WALKS = _walks()
_MOMENTS = range(_EVERY, _FORESEEN + 1, _EVERY)
_BRANCHES = (6, 14, 26)  # frames after which a walk may go another way
_NEAR_HEAD = 14  # pixels from its head at which it begins to matter


@dataclass
class _Walked:
    """A walk Link might take, as far as it has been followed."""

    spot: tuple[float, float]
    danger: float = 0.0
    """What its head's coming near him costs."""
    reach: float = 200.0
    """How far off the tail he is at best, in pixels and in time."""

    @property
    def cost(self) -> float:
        return self.danger + self.reach


@dataclass(frozen=True)
class _Outlook:
    """What is known of the frames ahead, to follow a walk against."""

    courses: list[list[Box]]
    """Its head on each frame, for each way it may go."""
    goals: dict[int, list[Point]]
    """Where to stand on a frame to swing at its tail."""
    ready: set[int]
    """The frames on which its tail could be hurt."""
    floor: Callable[[float, float], bool]

    def go(self, walked: _Walked, way: tuple[Button, float, float], ahead: int) -> None:
        """Follow a walk to the next moment."""
        walked.spot = _slide(self.floor, walked.spot, way)
        x, y = walked.spot
        walked.danger += self._danger(x, y, ahead)
        if ahead not in self.goals:
            return
        far = min(max(abs(x - gx), abs(y - gy)) for gx, gy in self.goals[ahead])
        if ahead in self.ready:
            walked.reach = min(walked.reach, far + 0.4 * ahead)
        elif ahead == _FORESEEN:
            walked.reach = min(walked.reach, far + 40)

    def _danger(self, x: float, y: float, ahead: int) -> float:
        """What being there then costs, for its head: most where it would throw him off."""
        danger = 0.0
        body = body_at(x, y)
        for course in self.courses:
            head = course[ahead - 1]
            apart = gap(body, head)
            if apart >= _NEAR_HEAD:
                continue
            if apart > 2:
                danger += (_NEAR_HEAD - apart) * 0.4
                continue
            dx, dy = x + 8 - head[0] - head[2] / 2, y + 16 - head[1] - head[3] / 2
            size = max(math.hypot(dx, dy), 1.0)
            lands = all(
                self.floor(x + dx / size * far, y + dy / size * far)
                for far in (_THROWN // 2, _THROWN)
            )
            danger += (150.0 if lands else 400.0) - 2 * ahead
        danger /= len(self.courses)
        return danger if self.floor(x, y) else danger + 100


# --- Lanmolas ---

LANMOLAS = 0x54
"""The sprite of each of Desert Palace's three worms, by its head."""
SHARD = 0xC2
"""The sprite of a piece of the ground one throws up as it comes out."""

_HIDDEN, _MOUND, _RISING, _FALLING, _BURROWED = range(5)
"""The steps of a worm's routine (`Sprite.step`)."""
_LEAP, _SWAY, _DIVE = 24, 16, -21
"""How fast it goes up as it comes out, the most it goes up or down while it sways, and
the fastest it comes down, in sixteenths of a pixel a frame."""
_SHARD_PACE = 1.75  # pixels a frame a shard goes, across and down
_SHARD_LIFE = 40  # frames until it is out of the way
_SURE = 14  # frames after it comes out that a worm is still near its mound, whichever way it goes
_AHEAD = 40  # frames ahead everything is worked out
_NEAR_WORM = 10  # pixels from a head or a shard at which it begins to matter


@dataclass
class _Worm:
    """One worm, with how fast it goes up, which is worked out from its routine."""

    step: int = _HIDDEN
    rise: int = _LEAP
    swaying: int = 0
    """0 while it goes up out of the ground, then 1 or -1: which way its rise changes."""

    def look(self, step: int) -> None:
        """A frame has gone by, and it is at this step now."""
        if step == _RISING and self.step != _RISING:
            self.rise, self.swaying = _LEAP, 0
        elif step in (_RISING, _FALLING):
            self.go(step)
        self.step = step

    def go(self, step: int) -> None:
        """Its rise a frame later."""
        if step == _FALLING:
            self.rise = max(self.rise - 1, _DIVE)
            return
        if self.swaying == 0:
            self.rise -= 1
            if self.rise <= 0:
                self.swaying = 1
            return
        self.rise += self.swaying
        if abs(self.rise) >= _SWAY:
            self.swaying = -self.swaying


class Lanmolas(Action):
    """Beats the Lanmolas with the sword, on their heads.

    Each worm waits under the ground, shows a mound of sand for two seconds where
    it will come out, leaps out of it throwing four shards off at the corners, sways
    across the room in the air and dives back in. Only its head hurts, and only its
    head can be hurt. It can be reached all the while it is low, because the blade
    meets it as it is drawn.

    So where the heads and the shards will be is worked out for the frames ahead,
    and Link takes the walk that keeps him clear of them all and brings him soonest
    to where the blade will meet a head: one in the air, or one about to come out.

    `report` says what it took. `problem` is None once all three are dead.
    """

    timeout = 15000

    def __init__(self) -> None:
        super().__init__()
        self.hits = 0
        self.swings = 0
        self.lost = 0
        """Health lost, in eighths of a heart."""
        self._worms: dict[int, _Worm] = {}
        self._health: int | None = None
        self._healths: dict[int, int] = {}
        self._quiet = 0
        self._busy = 0
        self._plan: tuple[int, Button] = (0, Button.NONE)
        self._ground = _Ground()

    @property
    def report(self) -> dict[str, object]:
        """What the fight took, for a log."""
        return {"hits": self.hits, "swings": self.swings, "lost": self.lost}

    # --- where they will be ---

    def _look(self, heads: list[Sprite]) -> None:
        healths = {head.slot: head.health for head in heads}
        for slot, health in self._healths.items():
            if healths.get(slot, 0) < health:
                self.hits += 1
        self._healths = healths
        for head in heads:
            self._worms.setdefault(head.slot, _Worm(head.step)).look(head.step)

    def course(self, head: Sprite) -> list[Box | None]:
        """A head's hitbox on each of the frames to come; None while it is underground."""
        found: list[Box | None] = []
        worm = replace(self._worms.get(head.slot, _Worm(head.step)))
        x, y = float(head.position.x), float(head.position.y)
        if head.step == _MOUND:
            wait, height, (vx, vy) = head.timer + 1, 0.0, (0.0, 0.0)
            worm.step, worm.rise, worm.swaying = _RISING, _LEAP, 0
        elif head.step in (_RISING, _FALLING):
            wait, height, (vx, vy) = 0, float(head.height), head.speed
        else:
            return [None] * _AHEAD
        if height > 128:
            height = 0.0
        for ahead in range(1, _AHEAD + 1):
            if ahead <= wait or (head.step == _MOUND and ahead > wait + _SURE):
                found.append(None)
                continue
            x, y, height = x + vx, y + vy, height + worm.rise / 16
            if height < 0:
                found.extend([None] * (_AHEAD - len(found)))
                break
            worm.go(worm.step)
            found.append(_shaped(head.shape, (x, y - height)))
        return found

    def shards(self, state: GameState, heads: list[Sprite]) -> list[list[Box | None]]:
        """The hitboxes of the shards in the air, and of those about to be."""
        found: list[list[Box | None]] = []
        for shard in state.sprites:
            if shard.kind == SHARD and shard.alive:
                x, y, width, height = shard.box
                vx, vy = shard.speed
                found.append(
                    [
                        (round(x + vx * ahead), round(y + vy * ahead), width, height)
                        for ahead in range(1, _AHEAD + 1)
                    ]
                )
        for head in heads:
            if head.step != _MOUND or head.timer >= _AHEAD:
                continue
            x, y = head.position.x + 7, head.position.y + 7
            for dx in (-_SHARD_PACE, _SHARD_PACE):
                for dy in (-_SHARD_PACE, _SHARD_PACE):
                    course: list[Box | None] = []
                    for ahead in range(1, _AHEAD + 1):
                        out = ahead - head.timer - 1
                        course.append(
                            (round(x + dx * out), round(y + dy * out), 2, 2)
                            if 0 <= out < _SHARD_LIFE
                            else None
                        )
                    found.append(course)
        return found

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
            return self._fail(
                f"the Lanmolas were still fighting after {self.timeout} frames", state
            )
        heads = [sprite for sprite in state.sprites if sprite.kind == LANMOLAS]
        self._look(heads)
        if not heads:
            self._quiet += 1
            self.reason = "making sure no worm is left"
            if self._quiet >= _QUIET and state.can_act:
                return self._finish(state, "the Lanmolas are beaten")
            return Button.NONE
        self._quiet = 0
        if self._busy:
            self._busy -= 1
        if grid is None or state.screen is not Screen.PLAY or not state.can_act:
            self._plan = (0, Button.NONE)
            self.reason = "waiting for the game"
            return Button.NONE
        if self._busy or link.swinging:
            self._plan = (0, Button.NONE)
            self.reason = "swinging"
            return Button.NONE
        return self._fight(state, grid, [head for head in heads if head.alive and head.health])

    def _fight(self, state: GameState, grid: TileGrid, heads: list[Sprite]) -> Button:
        link = state.link
        courses = {head.slot: self.course(head) for head in heads}
        targets = [self._open(head, courses[head.slot]) for head in heads]
        hazards = [*courses.values(), *self.shards(state, heads)]
        if self._bites(targets, hazards, link.facing, link.x, link.y, 0):
            self._busy = SWING_FRAMES
            self.swings += 1
            self.reason = "swinging at a head"
            return Button.B
        for facing in Facing:
            dx, dy = VECTOR[facing]
            if facing is not link.facing and self._bites(
                targets, hazards, facing, link.x + dx, link.y + dy, _TURN
            ):
                self.reason = f"turning {facing.name.lower()} to a head"
                self._plan = (0, Button.NONE)
                return BUTTON[facing]
        left, buttons = self._plan
        if left <= 0:
            buttons = self._walk((link.x, link.y), grid, min(link.layer, 1), targets, hazards)
            left = _REPLAN
        self._plan = (left - 1, buttons)
        return buttons

    @staticmethod
    def _open(head: Sprite, course: list[Box | None]) -> list[Box | None]:
        """The frames of its course on which a head can be hurt: a hit guards it for a while.
        (Its `recoil` is no sign of that: it stays set for the rest of the fight.)"""
        shut = head.damage_timer & 0x7F
        return [None] * min(shut, _AHEAD) + course[shut:]

    def _bites(
        self,
        targets: list[list[Box | None]],
        hazards: list[list[Box | None]],
        facing: Facing,
        x: int,
        y: int,
        wait: int,
    ) -> bool:
        """Whether a swing begun so many frames on from a position would meet a head, and
        nothing would meet Link before he could walk again."""
        body = grown(body_at(x, y), 1)
        meets = False
        for frame in range(SWING_FRAMES + 2):
            ahead = frame + wait
            blade = swing_box(facing, x, y, frame)
            if blade is not None and not meets:
                meets = any(
                    (head := course[ahead]) is not None and overlap(blade, head)
                    for course in targets
                )
            if any(
                (thing := course[ahead]) is not None and overlap(body, thing) for course in hazards
            ):
                return False
        return meets

    def _walk(
        self,
        here: Point,
        grid: TileGrid,
        layer: int,
        targets: list[list[Box | None]],
        hazards: list[list[Box | None]],
    ) -> Button:
        """The way to walk now: the start of the best of every walk one way and then another."""

        def floor(x: float, y: float) -> bool:
            return self._ground.floor(grid, x, y, layer)

        mine = body_at(*here)
        moments = range(_EVERY, _AHEAD - _BITE + 1, _EVERY)
        near = {
            ahead: [
                thing
                for course in hazards
                if (thing := course[ahead - 1]) is not None
                and gap(mine, thing) < 2 * ahead + _NEAR_WORM
            ]
            for ahead in moments
        }
        goals = {
            ahead: [
                stances(facing, head)[0]
                for course in targets
                if (head := course[ahead + _BITE - 1]) is not None
                for facing in Facing
            ]
            for ahead in moments
        }
        goals = {ahead: [spot for spot in spots if floor(*spot)] for ahead, spots in goals.items()}

        def go(walked: _Walked, way: tuple[Button, float, float], ahead: int) -> None:
            walked.spot = _slide(floor, walked.spot, way)
            x, y = walked.spot
            body = body_at(x, y)
            for thing in near[ahead]:
                apart = gap(body, thing)
                if apart < 1:
                    walked.danger += 150.0 - 2 * ahead
                elif apart < _NEAR_WORM:
                    walked.danger += (_NEAR_WORM - apart) * 0.3
            for gx, gy in goals[ahead]:
                far = max(abs(x - gx), abs(y - gy))
                walked.reach = min(walked.reach, far + 0.4 * ahead)

        best = (math.inf, 0.0, Button.NONE)
        for first in _WALKS:
            walked = _Walked(here)
            for ahead in moments:
                go(walked, first, ahead)
                if ahead not in _BRANCHES:
                    continue
                for then in _WALKS:
                    if then is not first:
                        other = replace(walked)
                        for later in range(ahead + _EVERY, moments.stop, _EVERY):
                            go(other, then, later)
                        best = min(best, (other.cost, other.danger, first[0]), key=lambda it: it[0])
            best = min(best, (walked.cost, walked.danger, first[0]), key=lambda it: it[0])
        self.reason = "keeping clear of the worms" if best[1] > 5 else "going for a head"
        return best[2]


def _slide(
    floor: Callable[[float, float], bool],
    spot: tuple[float, float],
    way: tuple[Button, float, float],
) -> tuple[float, float]:
    """Where a moment's walk takes Link: along the edge of the floor, not over it."""
    x, y = spot[0] + way[1] * _EVERY, spot[1] + way[2] * _EVERY
    if floor(x, y) or not floor(*spot):
        return x, y
    if way[1] and floor(x, spot[1]):
        return x, spot[1]
    if way[2] and floor(spot[0], y):
        return spot[0], y
    return spot


ARMOS_ROOM = 0xC8
"""The Eastern Palace boss's room."""
MOLDORM_ROOM = 0x07
"""The Tower of Hera boss's room, at its top."""
LANMOLAS_ROOM = 0x33
"""The Desert Palace boss's room."""

BOSSES: dict[int, type[Action]] = {
    ARMOS_ROOM: ArmosKnights,
    MOLDORM_ROOM: Moldorm,
    LANMOLAS_ROOM: Lanmolas,
}
"""The fight for each boss's room, by the room's number."""


def boss_for(room: int) -> Action | None:
    """A fight with the boss of a room, or None if the bot does not know how."""
    fight = BOSSES.get(room)
    return fight() if fight is not None else None
