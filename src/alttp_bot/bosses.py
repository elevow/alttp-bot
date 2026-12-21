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
ARROW_UP = (4, -4)
"""Where an arrow shot up starts, from Link's position (`kShootBow_X`, `kShootBow_Y`, + 8)."""
ARROW_DOWN = (4, 11)

_TRAIL = 6  # frames of each knight's path kept, to tell how it moves
_HORIZON = 20  # frames ahead that Link's body must be clear of every knight
_MARGIN = 4  # pixels kept between his body and a knight's
_AIM = 5  # pixels off a knight's middle that an arrow may still be let go at
_NEAR = 24  # pixels from Link's body that an arrow is not shot at a knight within
_SETTLE = 12  # frames after an arrow has gone before what it did is judged
_FLIGHT = 120  # frames an arrow may be in the air
_QUIET = 30  # frames with no knight alive before the fight is over
_LEAP = 28  # pixels from where the last knight will come down that Link goes to
_BAND = 8  # pixels Link may drift up or down from where he means to stand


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


def clear_of(knights: Iterable[Knight], spot: Point, frames: int = _HORIZON) -> bool:
    """Whether Link's body at a spot keeps clear of every knight for the next frames."""
    mine = grown(body_at(*spot), _MARGIN)
    return not any(overlap(mine, knight.swept(frames)) for knight in knights)


def column_shot(link: Point, knight: Knight) -> tuple[Facing, float] | None:
    """The way to shoot at a knight from where Link stands, along his column, and
    how far off its middle the arrow would pass, in pixels: where the knight
    will be when the arrow gets to it, from how it is moving now. None if it is
    level with him, or too near to shoot at."""
    x, y = link
    _, ky, _, height = knight.box
    mine = body_at(x, y)
    if ky + height <= mine[1] - _NEAR:
        facing, start = Facing.UP, ARROW_UP
    elif ky >= mine[1] + mine[3] + _NEAR:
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
        box = knight.ahead(frames)
    return facing, ax - centre(box)[0]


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
        self._health: int | None = None
        self._quiet = 0
        self._shooting = 0
        """Frames since Y was pressed, while an arrow is on its way."""
        self._shot_at: tuple[int, int] | None = None
        """The slot and health of the knight the arrow in the air was shot at."""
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
            found.append(
                Knight(
                    sprite.slot,
                    box,
                    list(trail),
                    sprite.height,
                    sprite.health,
                    sprite.timer,
                    woken=not sprite.guarded,
                )
            )
        return found

    def _standing(self, state: GameState, grid: TileGrid) -> set[Point]:
        """Every place Link can stand in the room, on the 8-pixel grid."""
        if self._floor is None:
            link = state.link
            reach = plain_grid(grid).reach((link.x, link.y, link.layer))
            self._floor = set(reach.points(link.layer))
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
        self, state: GameState, grid: TileGrid, knights: Sequence[Knight], frames: int
    ) -> Point | None:
        """The nearest place to stand that keeps clear of every knight for so long."""
        for spot in self._spots(state, grid):
            if clear_of(knights, spot, frames):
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
        if self._shooting > DRAW + 4:
            self._shooting = 0
        return Button.Y if self._shooting <= 2 else Button.NONE

    def _fire(self, knight: Knight) -> Button:
        self._shooting = 1
        self._shot_at = (knight.slot, knight.health)
        self._seen_arrow = False
        self._settle = 0
        self.arrows += 1
        self.used.add(Weapon.BOW)
        self.reason = f"shooting at the knight in slot {knight.slot}"
        return Button.Y

    def _watch_arrow(self, state: GameState) -> None:
        """Counts a hit once the arrow shot has landed."""
        if self._shot_at is None:
            return
        flying = any(thing.kind == ARROW for thing in state.ancillae)
        self._seen_arrow = self._seen_arrow or flying
        if flying and self._settle < _FLIGHT:
            self._settle += 1
            return
        self._settle += 1
        if self._settle < _SETTLE and self._seen_arrow:
            return
        slot, health = self._shot_at
        target = state.sprite(slot)
        hurt = target is None or target.kind != ARMOS_KNIGHT or not target.alive
        self.hits += hurt or (target is not None and target.health < health)
        self._shot_at = None

    # --- six knights, or more than one ---

    def _six(self, state: GameState, grid: TileGrid, knights: list[Knight]) -> Button:
        link = state.link
        here = (link.x, link.y)
        woken = [knight for knight in knights if knight.woken]
        if not clear_of(knights, here):
            refuge = self._refuge_from(state, grid, knights, _HORIZON)
            self.reason = "keeping out of the knights' way"
            return self._toward(state, refuge) if refuge is not None else Button.NONE
        if not woken:
            self.reason = "waiting for the knights to wake"
            return Button.NONE
        if cannot_use(state, "bow") is None and state.inventory.arrows > self.reserve:
            return self._bow(state, grid, woken, knights)
        return self._sword(state, grid, knights)

    def _bow(
        self, state: GameState, grid: TileGrid, woken: list[Knight], knights: list[Knight]
    ) -> Button:
        link = state.link
        here = (link.x, link.y)
        # A knight in line now, or about to be, is shot at.
        for knight in sorted(woken, key=lambda k: abs(centre(k.box)[0] - link.x - 8)):
            shot = column_shot(here, knight)
            if shot is None:
                continue
            facing, off = shot
            if abs(off) <= _AIM and self._shot_at is None:
                if link.facing is not facing:
                    self.reason = f"turning {facing.name.lower()} to shoot"
                    return Button.UP if facing is Facing.UP else Button.DOWN
                return self._fire(knight)
        # Otherwise, along the row he stands in, to the nearest place a shot would
        # meet one, keeping clear of them all.
        best: tuple[float, Point] | None = None
        row = link.y
        for spot in self._standing(state, grid):
            if abs(spot[1] - row) > _BAND or not clear_of(knights, spot):
                continue
            for knight in woken:
                shot = column_shot(spot, knight)
                if shot is None:
                    continue
                spot_x = spot[0] + shot[1]
                walk = abs(spot_x - link.x)
                if best is None or walk < best[0]:
                    best = (walk, (round(spot_x), spot[1]))
        if best is None:
            # Nowhere on this row: to the nearest place clear of the knights for longer.
            refuge = self._refuge_from(state, grid, knights, 2 * _HORIZON)
            self.reason = "looking for a line to a knight"
            return self._toward(state, refuge) if refuge is not None else Button.NONE
        self.reason = "getting in line with a knight"
        return self._toward(state, best[1], slack=0)

    def _sword(self, state: GameState, grid: TileGrid, knights: list[Knight]) -> Button:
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
        if cannot_use(state, "bow") is None and state.inventory.arrows > 0:
            shot = column_shot(here, knight)
            if shot is not None and abs(shot[1]) <= _AIM + 2 and self._shot_at is None:
                facing, _ = shot
                if link.facing is not facing:
                    self.reason = f"turning {facing.name.lower()} to shoot the last knight"
                    return Button.UP if facing is Facing.UP else Button.DOWN
                return self._fire(knight)
            self.reason = "waiting for the last knight to jump"
            return Button.NONE
        return self._sword(state, grid, [knight])

    def _away(
        self, state: GameState, grid: TileGrid, landing: Point, knight: Knight
    ) -> Point | None:
        """Where to go from where the last knight will come down.

        It comes down within 16 pixels of the spot, short of it on its own side,
        so the way on past the spot, away from the knight, is the safest, and
        straight up or down from it keeps Link in line to shoot it as it lands.
        Of the places far enough, the quickest to walk to wins, in that order."""
        floor = self._standing(state, grid)
        x, y = landing
        kx, ky = centre(knight.box)
        down = ky < y + 16  # the knight is above: go on down past the spot

        def worth(spot: Point) -> tuple[int, int, int]:
            dx, dy = spot[0] - x, spot[1] - y
            column = abs(dx) <= 4
            onward = (dy > 0) == down
            return (not column, not onward, abs(dx) + abs(dy))

        far = [
            spot
            for spot in floor
            if max(abs(spot[0] - x), abs(spot[1] - y)) >= _LEAP and clear_of([knight], spot, 1)
        ]
        return min(far, key=worth) if far else None


ARMOS_ROOM = 0xC8
"""The Eastern Palace boss's room."""

BOSSES = {ARMOS_ROOM: ArmosKnights}
"""The fight for each boss's room, by the room's number."""


def boss_for(room: int) -> Action | None:
    """A fight with the boss of a room, or None if the bot does not know how."""
    fight = BOSSES.get(room)
    return fight() if fight is not None else None
