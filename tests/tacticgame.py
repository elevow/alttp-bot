"""The made-up game with enemies that need more than a swing of the sword.

Each is simpler than the real one, but works the way the real one was watched to:

- The archer stands still. It aims at Link for 60 frames, draws for 24, and
  looses an arrow half way through the draw, the way it faced when it began
  to aim. The arrow stops on Link's shield if he faces it with his sword
  away. Otherwise it takes a heart.
- The ball-and-chain trooper walks at Link until he is near, makes ready for
  24 frames, spins its ball for 48 and throws it for 31. The spinning ball
  takes a heart from him within 20 pixels, once it has been going for 24
  frames, and the thrown ball within 48. The real ball's reach was not
  measured: these are guesses that fit where it was seen to hit.
- The buzzblob takes no harm from the sword and shocks Link for a heart when hit.
- The red eyegore and the anti-fairy take no harm from the sword.
- The soldier walks at Link and faces him. Its sword is a 3 by 3 point held
  out the way it faces. A swing that touches the point before the body does
  no harm and throws them both back; a spin attack passes it by.
"""

from collections.abc import Sequence

from alttp_bot import memory_map as mm
from alttp_bot.combat import BODY, overlap
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing
from alttp_bot.movement import VECTOR
from alttp_bot.threat import gap
from fightgame import ARROW, RECOIL, Enemy
from itemgame import ItemGame
from walkgame import Box

ARCHER, TROOPER, BUZZBLOB, RED_EYEGORE, ANTIFAIRY = 0x46, 0x6A, 0x0D, 0x84, 0x15
SOLDIER = 0x42
POSE = {Facing.DOWN: 0, Facing.LEFT: 4, Facing.UP: 7, Facing.RIGHT: 11}  # a pose for each way
POINT = {  # the top left of a soldier's sword point, from its position, in those poses
    Facing.DOWN: (-3, 11),
    Facing.LEFT: (-11, 8),
    Facing.UP: (12, -10),
    Facing.RIGHT: (21, 8),
}
SWORD_PROOF = frozenset({BUZZBLOB, RED_EYEGORE, ANTIFAIRY})
AIM, DRAW, REST = 60, 24, 48
READY, SPIN, THROW = 24, 48, 31
SPIN_REACH, THROW_REACH = 20, 48  # pixels the ball reaches
WIND_UP = 24  # frames of spinning before the ball is up to speed
_RESTING, _WALKING, _MAKING_READY = 2, 0, 1


class TacticGame(ItemGame):
    def __init__(
        self,
        picture: str,
        start: tuple[int, int],
        enemies: Sequence[Enemy] = (),
        owned: Sequence[str] = (),
        arrows: int = 10,
    ) -> None:
        self.routine: dict[int, list[int]] = {}
        """For an archer or a trooper: the step it is on, and the frames left of it."""
        self.faces: dict[int, Facing] = {}
        self.blocked = 0
        """Arrows that stopped on Link's shield."""
        self.arrowed = 0
        self.balled = 0
        self.shocks = 0
        self.clinks = 0
        """Swings turned aside by a soldier's sword."""
        super().__init__(picture, start, enemies, owned=owned, arrows=arrows)

    def _body(self) -> Box:
        return self.px + BODY[0], self.py + BODY[1], BODY[2], BODY[3]

    def _hurt(self) -> None:
        self.health -= 8
        self.frozen, self.safe = 16, 60

    def _hit(self, blade: Box, damage: int) -> None:
        proof = [enemy for enemy in self.enemies if enemy.kind in SWORD_PROOF]
        if any(e.kind == BUZZBLOB and overlap(blade, e.box) for e in proof) and not self.safe:
            self.shocks += 1
            self._hurt()
        if not self.spin:
            for enemy in self.enemies:
                if enemy.kind != SOLDIER or enemy.safe or enemy.recoil:
                    continue
                dx, dy = POINT[self.faces.get(enemy.slot, Facing.DOWN)]
                if overlap(blade, (round(enemy.x) + dx, round(enemy.y) + dy, 3, 3)):
                    self.clinks += 1
                    enemy.recoil = RECOIL
                    self.frozen = max(self.frozen, 8)
                    proof.append(enemy)
        self.enemies = [enemy for enemy in self.enemies if all(enemy is not p for p in proof)]
        super()._hit(blade, damage)
        self.enemies = sorted([*self.enemies, *proof], key=lambda enemy: enemy.slot)

    def _toward_link(self, enemy: Enemy) -> Facing:
        x, y, width, height = enemy.box
        dx, dy = self.px + 8 - (x + width / 2), self.py + 16 - (y + height / 2)
        if abs(dx) >= abs(dy):
            return Facing.RIGHT if dx > 0 else Facing.LEFT
        return Facing.DOWN if dy > 0 else Facing.UP

    def _archer(self, enemy: Enemy) -> None:
        enemy.speed = 0
        routine = self.routine.setdefault(enemy.slot, [mm.ARCHER_AIMING, AIM])
        if routine == [mm.ARCHER_AIMING, AIM]:
            self.faces[enemy.slot] = self._toward_link(enemy)
        routine[1] -= 1
        if routine == [mm.ARCHER_DRAWING, DRAW // 2]:
            dx, dy = VECTOR[self.faces[enemy.slot]]
            slot = min(set(range(8)) - {each.slot for each in self.enemies})
            self.enemies.append(
                Enemy(slot, enemy.x, enemy.y, speed=0, kind=ARROW, fly=(3 * dx, 3 * dy))
            )
        if routine[1] <= 0:
            routine[:] = {
                mm.ARCHER_AIMING: [mm.ARCHER_DRAWING, DRAW],
                mm.ARCHER_DRAWING: [_RESTING, REST],
                _RESTING: [mm.ARCHER_AIMING, AIM],
            }[routine[0]]

    def _trooper(self, enemy: Enemy) -> None:
        routine = self.routine.setdefault(enemy.slot, [_WALKING, 0])
        self.faces[enemy.slot] = self._toward_link(enemy)
        near = gap(self._body(), enemy.box)
        if routine[0] == _WALKING:
            enemy.speed = 0.5
            if near < 48:
                routine[:] = [_MAKING_READY, READY]
            return
        enemy.speed = 0
        spinning = routine[0] == mm.TROOPER_SPINNING and routine[1] <= SPIN - WIND_UP
        reach = SPIN_REACH if spinning else THROW_REACH if routine[0] == mm.TROOPER_THROWING else 0
        if near < reach and not self.safe:
            self.balled += 1
            self._hurt()
        routine[1] -= 1
        if routine[1] <= 0:
            routine[:] = {
                _MAKING_READY: [mm.TROOPER_SPINNING, SPIN],
                mm.TROOPER_SPINNING: [mm.TROOPER_THROWING, THROW],
                mm.TROOPER_THROWING: [_WALKING, 0],
            }[routine[0]]

    def _arrows(self) -> None:
        """An arrow about to reach Link stops on his shield, or takes a heart."""
        mine = self._body()
        for arrow in [enemy for enemy in self.enemies if enemy.kind == ARROW and enemy.fly]:
            assert arrow.fly is not None
            x, y, width, height = arrow.box
            if not overlap(mine, (round(x + arrow.fly[0]), round(y + arrow.fly[1]), width, height)):
                continue
            self.enemies.remove(arrow)
            fx, fy = VECTOR[Facing(self.facing)]
            facing_it = (fx * arrow.fly[0] + fy * arrow.fly[1]) < 0
            if facing_it and self.swing is None and not self.spin:
                self.blocked += 1
            elif not self.safe:
                self.arrowed += 1
                self._hurt()

    def _one(self, buttons: Button) -> None:
        if not self.menu and self.health > 0:
            for enemy in list(self.enemies):
                if enemy.kind == ARCHER:
                    self._archer(enemy)
                elif enemy.kind == TROOPER:
                    self._trooper(enemy)
                elif enemy.kind in SWORD_PROOF:
                    enemy.speed = 0
                elif enemy.kind == SOLDIER:
                    self.faces[enemy.slot] = self._toward_link(enemy)
            self._arrows()
        super()._one(buttons)

    def _report(self) -> None:
        super()._report()
        values = self.values
        values[mm.SHIELD] = 1
        for enemy in self.enemies:
            if enemy.kind == SOLDIER and enemy.slot in self.faces:
                facing = self.faces[enemy.slot]
                values[mm.SPRITE_FACING.at(enemy.slot)] = mm.SPRITE_FACES.index(facing)
                values[mm.SPRITE_POSE.at(enemy.slot)] = POSE[facing]
            if enemy.slot in self.routine and enemy.kind in (ARCHER, TROOPER):
                step, timer = self.routine[enemy.slot]
                values[mm.SPRITE_STEP.at(enemy.slot)] = step
                values[mm.SPRITE_TIMER.at(enemy.slot)] = max(timer, 0)
                values[mm.SPRITE_FACING.at(enemy.slot)] = mm.SPRITE_FACES.index(
                    self.faces[enemy.slot]
                )
            if enemy.fly is not None:
                values[mm.SPRITE_SPEED_X.at(enemy.slot)] = round(enemy.fly[0] * 16) & 0xFF
                values[mm.SPRITE_SPEED_Y.at(enemy.slot)] = round(enemy.fly[1] * 16) & 0xFF
