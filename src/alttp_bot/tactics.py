"""How to deal with each kind of enemy: which weapon, from which side, or not at all.

`TACTICS` is the table. `Battle` fights what is in a room by it, and `Pass`
walks through a room keeping clear of what it says to leave alone.
"""

import enum
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass

from alttp_bot import memory_map as mm
from alttp_bot.combat import BODY, SWING_FRAMES, Fighter, overlap, swing_box
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing, GameState, Link, Screen, Sprite
from alttp_bot.interact import Action
from alttp_bot.items import Shoot, cannot_use
from alttp_bot.movement import BUTTON, VECTOR, Outcome
from alttp_bot.pathfinding import Navigator, sprite_boxes
from alttp_bot.threat import PROJECTILES, Wary, body, gap
from alttp_bot.tiles import TileGrid

type Box = tuple[int, int, int, int]
type Point = tuple[int, int]


class Weapon(enum.Enum):
    SWORD = "sword"
    BOW = "bow"


class Angle(enum.Enum):
    """The side to come at an enemy from."""

    ANY = "any side"
    HEAD_ON = "head on, behind the shield"
    IN_LINE = "in line along a row or column, from a distance"


@dataclass(frozen=True)
class Tactic:
    """What to do about one kind of enemy."""

    name: str
    kinds: tuple[int, ...]
    """The game's sprite numbers it covers."""
    weapons: tuple[Weapon, ...]
    """What to fight it with, best first. Empty for an enemy to keep away from."""
    angle: Angle | None
    """The side to come at it from with the first weapon. None if it is not fought."""
    note: str

    @property
    def avoid_only(self) -> bool:
        return not self.weapons


_SWORD, _BOW = (Weapon.SWORD,), (Weapon.BOW,)

TACTICS: tuple[Tactic, ...] = (
    Tactic(
        "green soldier",
        (0x42, 0x4B),
        _SWORD,
        Angle.ANY,
        "Two hits with the first sword. A swing that meets the green guard's sword "
        "before its body does no harm, and throws them both back. The knife guard has "
        "no such sword.",
    ),
    Tactic(
        "blue soldier",
        (0x41,),
        _SWORD,
        Angle.ANY,
        "Three hits. Its sword turns a swing aside as the green guard's does.",
    ),
    Tactic(
        "charging blue soldier",
        (0x44,),
        _SWORD,
        Angle.ANY,
        "Three hits. It runs at Link, as the pair before the chest of Agahnim's tower do. "
        "Killing both took 290 to 490 frames and up to a heart and a half; in one try "
        "of five they were not dead in 900.",
    ),
    Tactic(
        "archer",
        (0x46,),
        _SWORD,
        Angle.HEAD_ON,
        "Its arrows stop on the shield if Link faces it with his sword away. "
        "It shoots every 72 frames; he strikes in between.",
    ),
    Tactic(
        "ball-and-chain trooper",
        (0x6A,),
        _SWORD,
        Angle.ANY,
        "Eight hits. Link strikes while it walks or makes ready, and stands 64 pixels "
        "off while it spins and throws the ball.",
    ),
    Tactic("rat", (0x6D,), _SWORD, Angle.ANY, "One hit."),
    Tactic("bat", (0x6F,), _SWORD, Angle.ANY, "One hit, when it comes down to him."),
    Tactic("snake", (0x6E,), _SWORD, Angle.ANY, "Two hits."),
    Tactic("stalfos", (0xA7,), _SWORD, Angle.ANY, "It jumps back from a swing. Two hits."),
    Tactic("blob", (0x8F,), _SWORD, Angle.ANY, "What Quake makes of an enemy. One hit."),
    Tactic("popo", (0x4E, 0x4F), _SWORD, Angle.ANY, "One hit."),
    Tactic("anti-fairy", (0x15,), (), None, "Eight swings of the sword did nothing to it."),
    Tactic(
        "green eyegore",
        (0x83,),
        (Weapon.BOW, Weapon.SWORD),
        Angle.IN_LINE,
        "Two arrows. The sword works only while its eye is open, and takes about 25 swings.",
    ),
    Tactic(
        "red eyegore",
        (0x84,),
        _BOW,
        Angle.IN_LINE,
        "Three arrows. Seventeen swings of the sword did nothing.",
    ),
    Tactic(
        "deadrock",
        (0x27,),
        _SWORD,
        Angle.ANY,
        "It cannot be killed. One hit turns it to stone for some 500 frames: it stands "
        "still, and its touch, which costs a heart, does no harm.",
    ),
    Tactic("rolling cannonball", (0x50,), (), None, "It cannot be hurt. Keep out of its lane."),
    Tactic("octorok", (0x08, 0x0A), _SWORD, Angle.ANY, "One hit."),
    Tactic(
        "crab",
        (0x58,),
        _SWORD,
        Angle.ANY,
        "One hit, but a touch costs up to two hearts. Those on the shore by the ice "
        "rod's cave killed Link in 3 walks of 14 past them, and in none once he fought.",
    ),
    Tactic(
        "mini moldorm",
        (0x18,),
        _SWORD,
        Angle.ANY,
        "One hit each, but a touch costs a heart. In the cave on the lake's south shore, "
        "fight from the middle strip, then the left, then the right.",
    ),
    Tactic(
        "hardhat beetle",
        (0x26,),
        _SWORD,
        Angle.ANY,
        "Three hits with the first sword, and each throws Link back as far as it does the beetle.",
    ),
    Tactic(
        "armos statue",
        (0x51,),
        _SWORD,
        Angle.ANY,
        "Four hits with the first sword, each knocking it back. The statues on the "
        "path to the Eastern Palace stand where Link has to pass.",
    ),
    Tactic(
        "leever",
        (0x71,),
        _SWORD,
        Angle.ANY,
        "Two hits. Left alone, those round the Desert Palace's map chest cost four "
        "hearts on the way to it, and fought, one.",
    ),
    Tactic(
        "raven",
        (0x00,),
        _SWORD,
        Angle.ANY,
        "It sits until Link is near and flies at him. In the Dark World it costs two "
        "hearts through the blue mail, and three without a mail.",
    ),
    Tactic(
        "moblin",
        (0x12,),
        _SWORD,
        Angle.ANY,
        "It throws spears. Walked past, those by the big rock on the way to the witch's "
        "hut of the Dark World killed him run after run.",
    ),
    Tactic(
        "stal",
        (0xD3,),
        _SWORD,
        Angle.ANY,
        "A skull that lies still until Link is near, and hops after him from then on.",
    ),
    Tactic(
        "snap dragon",
        (0x0E,),
        _SWORD,
        Angle.ANY,
        "It hops about. A touch costs three hearts without a mail.",
    ),
    Tactic("ropa", (0x22,), _SWORD, Angle.ANY, "It hops slowly. A touch costs two hearts."),
    Tactic(
        "buzzblob",
        (0x0D,),
        _BOW,
        Angle.IN_LINE,
        "One arrow. A sword hit shocks Link and does it no harm: never the sword.",
    ),
)

_BY_KIND = {kind: tactic for tactic in TACTICS for kind in tactic.kinds}
SWORD_KINDS = frozenset(kind for kind, each in _BY_KIND.items() if Weapon.SWORD in each.weapons)
"""The enemies the sword is a way to fight."""
LONG_FIGHTS = frozenset({0x83})
"""Enemies the sword takes so long to kill that Link walks round one that is only
near, and fights it when it is in the only way: the green eyegore, at 25 swings. With
the leevers about it in the Desert Palace, fights with it cost him his life."""
PASSED_BY = frozenset({0x71})
"""Enemies not fought for being close while Link walks somewhere: the leever, which he
is past before it is up. Over a round trip through the Desert Palace's sand he lost at
most a heart and a half walking on, and four to seven fighting each that came near."""
WOKEN_BY_TOUCH = frozenset({0x51})
"""Enemies that stand still, and cannot be hurt, until Link walks into them: the
armos statue. Woken, about 25 frames later, it hops after him and can be hit. Never
moving by itself, one in the way has to be gone up to, not waited out."""


def tactic(kind: int) -> Tactic | None:
    """The tactic for a kind of sprite. None for one the table does not have: keep away."""
    return _BY_KIND.get(kind)


def weapon(state: GameState, kind: int) -> Weapon | None:
    """What Link should fight a kind of enemy with now. None means keep away from it."""
    found = _BY_KIND.get(kind)
    if found is None:
        return None
    for each in found.weapons:
        if each is Weapon.SWORD and "sword" in state.inventory.owned:
            return each
        if each is Weapon.BOW and cannot_use(state, "bow") is None:
            return each
    return None


def markdown_table() -> str:
    """The table, for the docs."""
    rows = ["| Enemy | Weapon | Come at it | Avoid only | Notes |", "|---|---|---|---|---|"]
    for each in TACTICS:
        weapons = ", then ".join(arm.value for arm in each.weapons) or "none"
        angle = each.angle.value if each.angle else "keep away"
        rows.append(
            f"| {each.name} | {weapons} | {angle} | {'yes' if each.avoid_only else 'no'} "
            f"| {each.note} |"
        )
    return "\n".join(rows)


# --- the archer, and anything else that shoots ---

_SHOT_KINDS = frozenset({0x0C, 0x1B})  # an octorok's stone, an arrow: the shield stops both
_LANE = 10  # pixels to either side of a shot's line that it can hit in
_RANGE = 176  # pixels a shot is watched for
_EARLY = SWING_FRAMES + 2  # frames before an archer draws that a swing must not begin


def _opposite(facing: Facing) -> Facing:
    dx, dy = VECTOR[facing]
    return next(each for each in Facing if VECTOR[each] == (-dx, -dy))


def _lane(centre: Point, facing: Facing) -> Box:
    """The ground a shot from a point covers, flying one way."""
    dx, dy = VECTOR[facing]
    x, y = centre
    if dx:
        return (x if dx > 0 else x - _RANGE, y - _LANE, _RANGE, 2 * _LANE)
    return (x - _LANE, y if dy > 0 else y - _RANGE, 2 * _LANE, _RANGE)


def _body(state: GameState) -> Box:
    dx, dy, width, height = BODY
    return state.link.x + dx, state.link.y + dy, width, height


def behind_shield(state: GameState, enemy: Sprite) -> Facing | None:
    """The way Link must face, standing with his sword away, to block what is coming.

    That is an arrow or a stone already flying at him, or an archer about to
    loose one down the line he stands in. None if nothing is, or if Link has no
    shield: standing still for the arrow is then only being shot.
    """
    if not state.inventory.has("shield"):
        return None
    mine = _body(state)
    for shot in state.sprites:
        if shot.kind not in _SHOT_KINDS or not shot.alive:
            continue
        dx, dy = shot.speed
        if abs(dx) < 0.5 and abs(dy) < 0.5:
            continue
        if abs(dx) >= abs(dy):
            flying = Facing.RIGHT if dx > 0 else Facing.LEFT
        else:
            flying = Facing.DOWN if dy > 0 else Facing.UP
        centre = shot.centre
        if overlap(mine, _lane((centre.x, centre.y), flying)):
            return _opposite(flying)
    if enemy.kind != 0x46 or enemy.facing is None:
        return None
    about_to = enemy.step == mm.ARCHER_DRAWING or (
        enemy.step == mm.ARCHER_AIMING and enemy.timer <= _EARLY
    )
    centre = enemy.centre
    if about_to and overlap(mine, _lane((centre.x, centre.y), enemy.facing)):
        return _opposite(enemy.facing)
    return None


def angles(enemy: Sprite) -> Collection[Facing]:
    """The ways Link may face as he goes in to strike an enemy with the sword."""
    found = _BY_KIND.get(enemy.kind)
    if found is not None and found.angle is Angle.HEAD_ON and enemy.facing is not None:
        return (_opposite(enemy.facing),)
    return tuple(Facing)


# Where a guard's sword point is, from its position, for each of its drawings
# (its pose): the top left of a 3 by 3 box. Poses 0 to 3 face down, 4 to 6 left, 7
# to 10 up and 11 to 13 right. These are the game's own offsets for the sword's
# tile, which its parry routine reads back (kSoldier_Draw3_Xd and _Yd in zelda3).
_SWORD_POINT = (
    (-3, 11),
    (-4, 11),
    (-4, 10),
    (-4, 14),
    (-11, 8),
    (-11, 8),
    (-16, 6),
    (12, -10),
    (12, -9),
    (12, -9),
    (12, -16),
    (21, 8),
    (21, 8),
    (24, 6),
)
_PARRIES = mm.GUARDS_WITH_PROBES  # the blue, green and red guards: the knife guard has no parry
_POINT_MARGIN = 1  # pixels added all round, for the frame it may change to mid-swing


def sword_point(enemy: Sprite) -> Box | None:
    """The box a swing must not touch before the body: a guard's sword point. None for others.

    The game checks it ahead of the body each frame of a swing, and a swing
    that meets it does no harm and throws Link and the guard back. A spin
    attack is not turned aside.
    """
    if enemy.kind not in _PARRIES or enemy.probe or enemy.pose >= len(_SWORD_POINT):
        return None
    dx, dy = _SWORD_POINT[enemy.pose]
    margin = _POINT_MARGIN
    x, y = enemy.position.x, enemy.position.y
    return x + dx - margin, y + dy - margin, 3 + 2 * margin, 3 + 2 * margin


_TROOPER = 0x6A
_BALL = 64  # pixels the ball is kept clear of


def stand_off(enemy: Sprite) -> int:
    """How far Link must keep from an enemy for now. 0 if he may go in.

    The ball-and-chain trooper spins its ball for 48 frames or more and then
    throws it at him. While it does either he keeps out of the ball's reach,
    and goes in while it walks or stands to make ready.
    """
    if enemy.kind == _TROOPER and enemy.step in (mm.TROOPER_SPINNING, mm.TROOPER_THROWING):
        return _BALL
    return 0


_THROWS = {0x26: 40}
"""How far, in pixels, an enemy struck throws Link back: the hardhat beetle, two
pixels a frame for 16 frames (`Sprite_CheckDamageFromLink`), and a little over."""


def throws(enemy: Sprite) -> int:
    """How far an enemy throws Link back when he strikes it. 0 for most."""
    return _THROWS.get(enemy.kind, 0)


def swordsman(
    wanted: Callable[[Sprite], bool] | None = None,
    *,
    spin: bool = True,
    timeout: int = 3600,
    one_hit: bool = False,
    area: Box | None = None,
    leash: int | None = None,
) -> Fighter:
    """A sword fighter that comes at each enemy from its side of the table and uses the shield."""
    return Fighter(
        wanted,
        spin=spin,
        timeout=timeout,
        one_hit=one_hit,
        area=area,
        leash=leash,
        angles=angles,
        sword_point=sword_point,
        shield=behind_shield,
        stand_off=stand_off,
        throws=throws,
    )


# --- fighting a room ---

_NEAR = 64  # pixels within which an enemy for the sword is dealt with before one for the bow
_QUIET = 20  # frames with nothing left to fight before the battle is called over
_TRIES = 3  # times the bow may fail against one enemy before it is left
_TOO_CLOSE = 16  # pixels from Link within which what the bow is aimed at is dodged all the same
_DODGES = 60  # frames running of dodging in a sword fight before the fight has its way as long


_WAKE = 20
"""Pixels from an enemy that cannot be hurt yet that Link goes to, to wake it."""


_TILE = 0x94
"""A floor tile that rises and flies at Link. The same sprite is the pirogusu, of
the Swamp Palace."""
_TILE_STEPS = range(4, 9)  # the frames of a swing on which the blade is counted on
_TILE_BITE = 3  # pixels the blade is to go into a tile: grazed, it flies on
_TILES_OVER = 300  # frames without a tile for them to be done: the first is slow to come


class Swat(Action):
    """Stands in a room whose floor tiles fly at Link, and breaks each as it comes.

    The tiles rise one after another, aim at him as they set off, and go on
    straight. The room's shutter opens once the last has flown. `stands` is
    where to wait for them: best with all of them on one side of him, far
    enough off that he can turn to each.
    """

    timeout = 4500

    def __init__(self, stands: tuple[int, int]) -> None:
        super().__init__()
        self.stands = stands
        self.swings = 0
        self._busy = 0
        self._quiet = 0
        self._home: Navigator | None = None

    def update(self, state: GameState, grid: TileGrid | None) -> Button:
        self.reread = False
        if self.done:
            return Button.NONE
        self.frames += 1
        if self._before is None:
            self._before = state
        if self.frames > self.timeout:
            return self._fail("the tiles kept coming", state)
        tiles = [sprite for sprite in state.sprites if sprite.kind == _TILE and sprite.alive]
        self._quiet = 0 if tiles else self._quiet + 1
        if self._quiet > _TILES_OVER:
            self.reread = True
            return self._finish(state, "the tiles are done")
        self._busy = max(self._busy - 1, 0)
        link = state.link
        if not state.can_act or self._busy or link.swinging:
            return Button.NONE
        flying = [tile for tile in tiles if max(map(abs, tile.speed)) >= 1]
        if not flying:
            away = max(abs(link.x - self.stands[0]), abs(link.y - self.stands[1]))
            if away > _AT_HOME:
                if self._home is None or self._home.done:
                    self._home = Navigator(self.stands, link.layer)
                self.reason = "going to where the tiles are met"
                return self._home.update(state, grid)
        self._home = None
        self.reason = "waiting for the tiles"
        if any(self._breaks(link, tile) for tile in flying):
            self._busy = SWING_FRAMES
            self.swings += 1
            self.reason = "breaking a tile"
            return Button.B
        if not tiles:
            return Button.NONE
        near = body(link.x, link.y)
        if flying:
            tile = min(flying, key=lambda tile: gap(tile.box, near))
            for facing in sorted(Facing, key=lambda each: each is not link.facing):
                turn = 0 if facing is link.facing else _TILE_TURN
                if any(
                    self._breaks(link, tile, facing, turn + wait) for wait in range(_TILE_AHEAD)
                ):
                    return Button.NONE if facing is link.facing else BUTTON[facing]
            if self._meets(link, tile):
                # No swing gets it: step out of its way, off the line it flies along.
                self.reason = "stepping out of a tile's way"
                return self._step_off(link, tile)
            return Button.NONE
        else:
            tile = min(tiles, key=lambda tile: tile.timer)
        x, y, width, height = tile.box
        dx, dy = x + width // 2 - (link.x + 8), y + height // 2 - (link.y + 16)
        if abs(dx) > abs(dy):
            facing = Facing.RIGHT if dx > 0 else Facing.LEFT
        else:
            facing = Facing.DOWN if dy > 0 else Facing.UP
        return Button.NONE if facing is link.facing else BUTTON[facing]

    @staticmethod
    def _meets(link: Link, tile: Sprite) -> bool:
        """Whether a tile will fly into him if he stays where he is."""
        x, y, width, height = tile.box
        near = body(link.x, link.y)
        return any(
            overlap(
                (x + round(tile.speed[0] * on), y + round(tile.speed[1] * on), width, height), near
            )
            for on in range(_TILE_AHEAD)
        )

    @staticmethod
    def _step_off(link: Link, tile: Sprite) -> Button:
        """The way to walk that keeps him clear of a tile longest, and farthest from it."""
        x, y, width, height = tile.box

        def clear(way: tuple[int, int]) -> tuple[int, float]:
            nearest = float("inf")
            for on in range(_TILE_AHEAD):
                gone = round(_WALK * max(on - 1, 0))
                near = body(link.x + way[0] * gone, link.y + way[1] * gone)
                now = (x + round(tile.speed[0] * on), y + round(tile.speed[1] * on), width, height)
                if overlap(now, near):
                    return on, 0
                nearest = min(nearest, gap(now, near))
            return _TILE_AHEAD, nearest

        ways = {
            Button.UP: (0, -1),
            Button.DOWN: (0, 1),
            Button.LEFT: (-1, 0),
            Button.RIGHT: (1, 0),
        }
        return max(ways, key=lambda button: clear(ways[button]))

    @staticmethod
    def _breaks(link: Link, tile: Sprite, facing: Facing | None = None, wait: int = 0) -> bool:
        """Whether a swing begun now, or `wait` frames on, would break a tile before
        it is on him."""
        facing = link.facing if facing is None else facing
        x, y, width, height = tile.box
        near = body(link.x, link.y)
        for on in range(wait):
            if overlap(
                (x + round(tile.speed[0] * on), y + round(tile.speed[1] * on), width, height), near
            ):
                return False
        x, y = x + round(tile.speed[0] * wait), y + round(tile.speed[1] * wait)
        for ahead in range(1, _TILE_STEPS.stop + 1):
            now = (x + round(tile.speed[0] * ahead), y + round(tile.speed[1] * ahead))
            if overlap((*now, width, height), near):
                return False
            if ahead - 1 not in _TILE_STEPS:
                continue
            blade = swing_box(facing, link.x, link.y, ahead - 1)
            core = (
                now[0] + _TILE_BITE,
                now[1] + _TILE_BITE,
                width - 2 * _TILE_BITE,
                height - 2 * _TILE_BITE,
            )
            if blade is not None and overlap(blade, core):
                return True
        return False


_TILE_TURN = 3  # frames it takes to turn before a swing
_TILE_AHEAD = 60  # how many frames on a tile's flight is looked at
_WALK = 1.5  # pixels a frame
_AT_HOME = 6  # pixels from where he is to stand that will do


class Battle(Action):
    """Fights the enemies in the room, each with the weapon its tactic names.

    Enemies for the sword are fought by a `Fighter`, and those for the bow are
    shot one arrow at a time until they are dead. An enemy the table says to
    avoid, or one whose weapon Link has not got, is left alone and named in
    `left`. `problem` is None if nothing that could be fought is still alive.

    With `areas`, Link's body stays in one of them while he fights, and he
    waits there for enemies to come near. When none he can strike from there is
    left in reach for a while, he walks to the next, and so round them in turn.
    """

    timeout = 3600

    def __init__(
        self,
        wanted: Callable[[Sprite], bool] | None = None,
        *,
        spin: bool = True,
        areas: Sequence[Box] = (),
        timeout: int | None = None,
    ) -> None:
        super().__init__()
        self.wanted = wanted
        self.spin = spin
        self.areas = tuple(areas)
        """Where Link's body may be while he fights, if not anywhere (see `Fighter`)."""
        if timeout is not None:
            self.timeout = timeout
        self._area = 0
        self._moving: Navigator | None = None
        self.swings = 0
        self.arrows = 0
        self.lost = 0
        """Health lost, in eighths of a heart."""
        self.used: set[Weapon] = set()
        self.left: list[str] = []
        """The enemies still alive at the end, by name."""
        self._fighter: Fighter | None = None
        self._shot: Shoot | None = None
        self._failed: dict[int, int] = {}
        self._given_up: set[int] = set()
        self._quiet = 0
        self._health: int | None = None
        self.wary = Wary()
        self._hazards = Wary()
        self._dodged = 0
        """What the sword is not fighting, as an anti-fairy, kept clear of in a sword fight."""
        self._waking: Navigator | None = None

    @property
    def report(self) -> dict[str, object]:
        """What the fight took, for a log."""
        return {
            "swings": self.swings,
            "arrows": self.arrows,
            "lost": self.lost,
            "used": sorted(arm.value for arm in self.used),
            "left": list(self.left),
        }

    def _clear_of_hazards(self, state: GameState, grid: TileGrid | None, wanted: Button) -> Button:
        """The sword fighter's buttons, turned aside from what it is not fighting.

        The guess of where such a thing goes can be wrong, as of anti-fairies
        going round in a ring, and keep him dodging for good: after `_DODGES`
        frames of it running, the fighter has its way for `_DODGES` frames.
        """
        if self._dodged >= _DODGES:
            self._dodged = self._dodged + 1 if self._dodged < 2 * _DODGES else 0
            return wanted
        self._hazards.ignore = {enemy.slot for enemy in state.enemies if enemy.kind in SWORD_KINDS}
        self._hazards.look(state, grid)
        buttons = self._hazards.steer(state, grid, wanted)
        self._dodged = self._dodged + 1 if buttons != wanted else 0
        return buttons

    def _foes(self, state: GameState) -> list[Sprite]:
        layer = min(state.link.layer, 1)
        return [
            enemy
            for enemy in state.enemies
            if enemy.kind not in PROJECTILES
            and min(enemy.layer, 1) == layer
            # In a dungeon, what is out of the picture is in another part of the
            # room: it keeps still, and the fight here is not with it.
            and (state.shows(enemy) or not state.location.indoors)
            and (self.wanted is None or self.wanted(enemy))
        ]

    def _arm(self, state: GameState, enemy: Sprite) -> Weapon | None:
        return None if enemy.slot in self._given_up else weapon(state, enemy.kind)

    def _end(self, state: GameState) -> Button:
        foes = self._foes(state)
        self.left = [enemy.name for enemy in foes]
        beatable = [enemy.name for enemy in foes if weapon(state, enemy.kind) is not None]
        if beatable:
            return self._fail(f"could not kill the {beatable[0]}", state)
        if foes:
            return self._finish(state, f"left the {self.left[0]} alone")
        return self._finish(state, "no enemy is left")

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
            return self._fail(f"still fighting after {self.timeout} frames", state)

        if self._shot is not None:
            buttons = self._shot.update(state, grid)
            self.reread = self._shot.reread
            self.reason = self._shot.reason
            target = state.sprite(self._shot.slot)
            close = target is not None and gap(_body(state), target.box) < _TOO_CLOSE
            if not self._shot.done and (not self._shot.aiming or close):
                # Lining up or waiting for a line, he still keeps out of the way.
                self.wary.look(state, grid)
                buttons = self.wary.steer(state, grid, buttons)
            if self._shot.done:
                spent = self._shot.got.get("arrows")
                self.arrows += spent[0] - spent[1] if spent else 0
                slot = self._shot.slot
                shut = any(enemy.slot == slot and enemy.guarded for enemy in state.enemies)
                if self._shot.problem and not shut:
                    self._failed[slot] = self._failed.get(slot, 0) + 1
                    if self._failed[slot] >= _TRIES:
                        self._given_up.add(slot)
                self._shot = None
            return buttons
        if self._fighter is not None:
            before = self._fighter.swings
            buttons = self._fighter.update(state, grid)
            self.swings += self._fighter.swings - before
            self.reason = self._fighter.reason
            if not self._fighter.done:
                buttons = self._clear_of_hazards(state, grid, buttons)
            if self._fighter.done:
                if self._fighter.problem == "Link died":
                    return self._fail("Link died", state)
                if self._fighter.problem and self.areas:
                    # Nothing could be got at from this area: on to the next.
                    self._area = (self._area + 1) % len(self.areas)
                    x, y, width, height = self.areas[self._area]
                    middle = (x + (width - 16) // 2 // 8 * 8, y - 8 + (height - 16) // 2 // 8 * 8)
                    self._moving = Navigator(middle, link.layer, tolerance=4)
                elif self._fighter.problem:
                    # What is left of the sword's enemies could not be got at.
                    self._given_up.update(
                        enemy.slot
                        for enemy in self._foes(state)
                        if self._arm(state, enemy) is Weapon.SWORD
                    )
                self._fighter = None
            return buttons
        if self._moving is not None:
            buttons = self._moving.update(state, grid, sprite_boxes(state))
            self.reread = self._moving.reread
            self.reason = f"going to fight from elsewhere: {self._moving.reason}"
            if self._moving.done:
                self._moving = None
            return buttons

        foes = self._foes(state)
        mine = _body(state)
        armed = {enemy.slot: self._arm(state, enemy) for enemy in foes}
        for_sword = [enemy for enemy in foes if armed[enemy.slot] is Weapon.SWORD]
        for_bow = [enemy for enemy in foes if armed[enemy.slot] is Weapon.BOW]
        # One that nothing can hurt now (an eyegore with its eye shut) is waited for.
        closed = [enemy for enemy in for_bow if enemy.guarded]
        for_bow = [enemy for enemy in for_bow if not enemy.guarded]
        if not for_sword and not for_bow and closed:
            self._quiet = 0
            self.wary.look(state, grid)
            if grid is None or not state.can_act:
                self.reason = "waiting for the game"
                return Button.NONE
            # Some, as an eyegore, open up only once Link is near: go up close
            # enough to wake the nearest, then keep out of its way until it can be hurt.
            nearest = min(closed, key=lambda enemy: (gap(mine, enemy.box), enemy.slot))
            if gap(mine, nearest.box) > _WAKE:
                x, y = nearest.position.x, nearest.position.y
                if self._waking is None or self._waking.done:
                    self._waking = Navigator((x, y), link.layer, tolerance=_WAKE - 8)
                buttons = self._waking.update(state, grid, sprite_boxes(state))
                self.reason = f"going near the {nearest.name} to wake it"
                return self.wary.steer(state, grid, buttons)
            self._waking = None
            self.reason = f"keeping out of the way of the {nearest.name} until it can be hurt"
            return self.wary.steer(state, grid, Button.NONE)
        if not for_sword and not for_bow:
            self._quiet += 1
            self.reason = "making sure nothing is left"
            return self._end(state) if self._quiet >= _QUIET else Button.NONE
        self._quiet = 0
        if grid is None or not state.can_act or state.screen is not Screen.PLAY:
            self.reason = "waiting for the game"
            return Button.NONE
        near = min((gap(mine, enemy.box) for enemy in for_sword), default=None)
        if for_sword and (not for_bow or (near is not None and near <= _NEAR)):
            self.used.add(Weapon.SWORD)
            given_up = self._given_up
            self._fighter = swordsman(
                lambda sprite: (
                    sprite.kind in SWORD_KINDS
                    and sprite.slot not in given_up
                    and (self.wanted is None or self.wanted(sprite))
                ),
                spin=self.spin,
                timeout=self.timeout,
                area=self.areas[self._area] if self.areas else None,
            )
            self.reason = "drawing the sword"
            return Button.NONE
        target = min(for_bow, key=lambda enemy: (gap(mine, enemy.box), enemy.slot))
        self.used.add(Weapon.BOW)
        self._shot = Shoot(target.slot, tries=1)
        self.reason = f"taking the bow to the {target.name}"
        return Button.NONE


# --- walking past what cannot be fought ---


class Pass(Action):
    """Walks to a spot, keeping clear of every enemy on the way and never swinging.

    For rooms with enemies the table says to avoid. `lost` is the health it cost.
    """

    timeout = 1800

    def __init__(self, spot: Point, layer: int = 0) -> None:
        super().__init__()
        self.spot = spot
        self.lost = 0
        self.wary = Wary()
        self._walk = Navigator(spot, layer, tolerance=3)
        self._health: int | None = None

    @property
    def heading(self) -> Point | None:
        return self.spot

    @property
    def report(self) -> dict[str, object]:
        """What the walk took, for a log."""
        return {"lost": self.lost, "dodges": self.wary.dodges}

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
            return self._fail(f"not there after {self.timeout} frames", state)
        self.wary.look(state, grid)
        boxes = sprite_boxes(state) if grid is not None else ()
        wanted = self._walk.update(state, grid, boxes, self.wary.field)
        self.reread = self._walk.reread
        self.reason = self._walk.reason
        if self._walk.done:
            if self._walk.outcome is Outcome.ARRIVED:
                return self._finish(state, f"at ({self.spot[0]},{self.spot[1]})")
            return self._fail(f"did not get there: {self._walk.reason}", state)
        buttons = self.wary.steer(state, grid, wanted)
        if self.wary.dodging is not None:
            self.reason = f"stepping out of the way of the {self.wary.dodging.name}"
        return buttons
