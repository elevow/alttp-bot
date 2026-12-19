"""The made-up walking game with a sword and enemies in it, for testing combat.

Link's sword works as the real one was measured to: a tap of B is a swing of
13 frames whose hitbox is `combat.SWING`, and he stands still through it. B
held past the swing keeps the sword out and counts up to a spin attack, which
letting go sets off.

The enemies are simpler than the real ones. Each walks straight at Link. A hit
takes 2 health, throws it back for a few frames, and leaves it safe from the
next hit for a few more. An enemy that touches Link takes a heart from him and
throws him back. Walls stop them as they stop him. An enemy with `fly` set is a
thrown thing: it goes in a straight line until it meets a wall. Hearts lie on
the floor until Link walks into one.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from alttp_bot import memory_map as mm
from alttp_bot.catalogue import HITBOXES
from alttp_bot.combat import BODY, SPIN_BOX, SPIN_FRAMES, SWING_FRAMES, overlap, swing_box
from alttp_bot.emulator import Button
from alttp_bot.gamestate import Facing
from dumps import DYING_VALUES, HEART, KNIFE_GUARD, sprite
from walkgame import START, Box, WalkGame

SHAPE = 0x12  # a guard's hitbox
HEART_SHAPE = 0x04
ARROW = 0x1B
RECOIL, SAFE = 8, 20  # frames an enemy is thrown back for, and is safe from the next hit for


_OPEN = 120  # frames an eyegore's eye stays open once Link has come near


@dataclass
class Enemy:
    slot: int
    x: float
    y: float
    health: int = 4
    speed: float = 0.5
    """Pixels a frame it walks at Link. 0 stands still."""
    kind: int = KNIFE_GUARD
    recoil: int = 0
    safe: int = 0
    hits: int = 0
    fly: tuple[float, float] | None = None
    """For a thrown thing: pixels a frame it flies, right and down, whatever Link does.
    The sword does nothing to it, and a wall is the end of it."""
    eye: int = 0
    """For an eyegore: how near Link must come for its eye to open. It stays open
    `awake` frames after he was last that near. Shut, it is guarded and no
    arrow hurts it."""
    awake: int = 0

    @property
    def box(self) -> Box:
        dx, dy, width, height = HITBOXES[SHAPE]
        return round(self.x) + dx, round(self.y) + dy, width, height


class FightGame(WalkGame):
    def __init__(
        self,
        enemies: Sequence[Enemy],
        walls: Sequence[Box] = (),
        start: tuple[int, int] = START,
        health: int = 24,
    ) -> None:
        super().__init__(walls, start)
        self.enemies = list(enemies)
        self.health = health
        self.hearts: list[tuple[int, int, int]] = []
        """Hearts lying on the floor, as a slot and a position. Walking into one gives a heart."""
        self.touched = 0
        """How many times an enemy has touched Link."""
        self.pressed: list[Button] = []
        self.swing: int | None = None
        """Frames since B was pressed, through a swing."""
        self.charge: int | None = None
        """The spin attack's count, while the sword is held out."""
        self.spin = 0
        """Frames of a spin attack left."""
        self.spins = 0
        self.safe = 0
        self._b = False
        self._report()

    def _hit(self, blade: Box, damage: int) -> None:
        for enemy in self.enemies:
            if enemy.fly is None and not enemy.safe and overlap(blade, enemy.box):
                enemy.health -= damage
                enemy.hits += 1
                enemy.recoil, enemy.safe = RECOIL, SAFE
        self.enemies = [enemy for enemy in self.enemies if enemy.health > 0]

    def step(self, buttons: Button = Button.NONE, frames: int = 1) -> None:
        for _ in range(frames):
            self.pressed.append(buttons)
            self._one(buttons)
        self._report()

    def _one(self, buttons: Button) -> None:
        if self.health <= 0:
            super().step(Button.NONE)
            return
        b = Button.B in buttons and not self.frozen
        walk = buttons & ~Button.B
        facing = self.facing
        if self.spin:
            self.spin -= 1
            walk = Button.NONE
        elif self.swing is not None:
            self.swing += 1
            walk = Button.NONE
            if self.swing >= SWING_FRAMES:
                self.swing = None
                self.charge = 0 if b else None
        elif self.charge is not None:
            if b:
                self.charge = min(self.charge + 1, mm.SPIN_READY)
            else:
                if self.charge >= mm.SPIN_READY:
                    self.spin, self.spins = SPIN_FRAMES, self.spins + 1
                    walk = Button.NONE
                self.charge = None
        elif b and not self._b:
            self.swing = 0
            walk = Button.NONE
        self._b = b
        if self.frozen:
            self.swing = self.charge = None
            self.spin = 0
        super().step(walk)
        if self.charge is not None:
            self.facing = facing  # with the sword held out he walks without turning

        here = (self.px, self.py)
        if self.spin:
            self._hit((SPIN_BOX[0] + here[0], SPIN_BOX[1] + here[1], *SPIN_BOX[2:]), 4)
        elif self.swing is not None:
            blade = swing_box(Facing(self.facing), *here, self.swing)
            if blade is not None:
                self._hit(blade, 2)

        body = (here[0] + BODY[0], here[1] + BODY[1], BODY[2], BODY[3])
        for heart in list(self.hearts):
            left, top, wide, high = HITBOXES[HEART_SHAPE]
            if overlap(body, (heart[1] + left, heart[2] + top, wide, high)):
                self.hearts.remove(heart)
                self.health = min(self.health + 8, 24)
        self.safe = max(0, self.safe - 1)
        for enemy in self.enemies:
            x, y, width, height = enemy.box
            dx, dy = here[0] + 8 - (x + width / 2), here[1] + 16 - (y + height / 2)
            far = max(abs(dx), abs(dy), 1.0)
            enemy.safe = max(0, enemy.safe - 1)
            was = (enemy.x, enemy.y)
            if enemy.fly is not None:
                enemy.x += enemy.fly[0]
                enemy.y += enemy.fly[1]
                if any(overlap(enemy.box, wall) for wall in self.walls):
                    enemy.health = 0
                    continue
            elif enemy.recoil:
                enemy.recoil -= 1
                enemy.x -= 3 * dx / far
                enemy.y -= 3 * dy / far
            else:
                enemy.x += enemy.speed * dx / far
                enemy.y += enemy.speed * dy / far
            if enemy.fly is None and any(overlap(enemy.box, wall) for wall in self.walls):
                enemy.x, enemy.y = was  # walls stop enemies too
            if not enemy.recoil and not self.safe and overlap(body, enemy.box):
                self.health -= 8
                self.touched += 1
                self.frozen, self.safe = 16, 60
                self._walk(round(12 * dx / far), round(12 * dy / far))

    def guarded(self, enemy: Enemy) -> bool:
        """An eyegore whose eye is shut: Link has not been near it for a while."""
        return enemy.eye > 0 and enemy.awake == 0

    def _wake(self) -> None:
        for enemy in self.enemies:
            if max(abs(self.px - enemy.x), abs(self.py - enemy.y)) <= enemy.eye:
                enemy.awake = _OPEN
            elif enemy.awake:
                enemy.awake -= 1

    def _report(self) -> None:
        self.enemies = [enemy for enemy in self.enemies if enemy.health > 0]
        self._wake()
        values: dict[mm.Entry, int] = {mm.HEALTH: max(self.health, 0)}
        for slot in range(8):
            values.update(sprite(slot, 0, 0, 0, state=0))
        for slot, x, y in self.hearts:
            values.update(sprite(slot, HEART, x, y, shape=HEART_SHAPE))
        for enemy in self.enemies:
            values.update(
                sprite(
                    enemy.slot,
                    enemy.kind,
                    round(enemy.x),
                    round(enemy.y),
                    health=enemy.health,
                    shape=SHAPE,
                )
            )
            values[mm.SPRITE_RECOIL.at(enemy.slot)] = enemy.recoil
            values[mm.SPRITE_DAMAGE_TIMER.at(enemy.slot)] = enemy.safe
            values[mm.SPRITE_GUARD.at(enemy.slot)] = mm.SPRITE_GUARDED * self.guarded(enemy)
        step = 0
        if self.spin:
            step = 0x90
            values[mm.LINK_STATE] = mm.LINK_SPIN_ATTACK
        elif self.swing is not None:
            step = 1 + self.swing * 8 // SWING_FRAMES
        elif self.charge is not None:
            step = mm.SWORD_HELD_OUT
        values[mm.SWORD_STEP] = step
        values[mm.SPIN_CHARGE] = self.charge or 0
        if self.health <= 0:
            values.update({key: DYING_VALUES[key] for key in (mm.MODE, mm.SUBMODE)})
        self.values = values
