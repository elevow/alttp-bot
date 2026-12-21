"""The made-up Armos Knights fight: the Eastern Palace's boss, simpler than the real one.

It works the way the game's code says the real one does (see `bosses`):

- Six knights stand still, and nothing hurts them, for `SLEEP` frames. Then
  they hop all the time, `HOP` pixels high and back every `HOP_FRAMES`, and
  walk at a pixel a frame to their places in a ring round the middle of the
  room, which turns once in 512 frames.
- Touching a knight on the ground, or low in a hop, takes a heart from Link
  and throws him back.
- An arrow meets a knight where it is drawn, that is with its hop: an arrow
  along a row can pass under one in the air. It takes `ARROW_DAMAGE`; the
  sword takes `SWORD_DAMAGE`.
- Once one knight is left, its health is filled. On the ground it waits
  `WAIT` frames, then jumps at where Link stands then, at two pixels a frame,
  hovers `HOVER` frames once within 16 pixels of it, and comes down. It hurts
  only on the ground.
"""

import math
from collections.abc import Sequence

from alttp_bot import memory_map as mm
from alttp_bot.bosses import ARMOS_KNIGHT
from alttp_bot.emulator import Button
from alttp_bot.items import ARROW
from fightgame import SHAPE, Enemy
from tacticgame import TacticGame
from walkgame import Box

HEALTH = 48
ARROW_DAMAGE = 16
SWORD_DAMAGE = 8
SLEEP = 120
HOP, HOP_FRAMES = 16, 24
RING = 48  # pixels from the middle of the ring to a knight
TURN = 512  # frames for the ring to go round once
WAIT, HOVER = 32, 16
STEP = 1.0  # pixels a frame a knight walks to its place
LEAP = 2.0  # pixels a frame the last knight flies at Link
_AWAY = 10000  # pixels a knight is put aside by, for a frame, where nothing can meet it


class ArmosGame(TacticGame):
    def __init__(
        self,
        picture: str,
        start: tuple[int, int],
        middle: tuple[int, int],
        knights: int = 6,
        arrows: int = 30,
        owned: Sequence[str] = ("bow",),
    ) -> None:
        self.middle = middle
        self.clock = 0
        self.heights: dict[int, int] = {}
        self.last: dict[str, float] = {}
        """For the last knight: what it is doing, and where it is going."""
        self.stomped = 0
        """Times a knight hurt Link."""
        self._ground: dict[int, tuple[float, float]] = {}
        enemies = [
            Enemy(slot, *self._place(slot), health=HEALTH, speed=0, kind=ARMOS_KNIGHT)
            for slot in range(knights)
        ]
        super().__init__(picture, start, enemies, owned=owned, arrows=arrows)
        self.equipped = "bow" if "bow" in owned else ""

    def _place(self, slot: int) -> tuple[float, float]:
        """Where a knight's place in the ring is now."""
        angle = 2 * math.pi * (slot / 6 - max(self.clock - SLEEP, 0) / TURN)
        x, y = self.middle
        return x + RING * math.sin(angle) - 8, y + RING * math.cos(angle) - 8

    def _air(self, enemy: Enemy) -> Box:
        """Where a knight is drawn, and is met by an arrow: up by its hop."""
        x, y, width, height = enemy.box
        return x, y - self.heights.get(enemy.slot, 0), width, height

    def guarded(self, enemy: Enemy) -> bool:
        return (enemy.kind == ARMOS_KNIGHT and self.clock < SLEEP) or super().guarded(enemy)

    def _aloft(self, enemy: Enemy) -> bool:
        """Too high to touch Link: high in a hop, or the last knight in its leap."""
        if enemy.kind != ARMOS_KNIGHT:
            return False
        return self.heights.get(enemy.slot, 0) >= 8 or (
            len(self.enemies) == 1 and bool(self.last.get("air"))
        )

    def _one(self, buttons: Button) -> None:
        self.clock += 1
        knights = [enemy for enemy in self.enemies if enemy.kind == ARMOS_KNIGHT]
        if len(knights) == 1 and self.clock > SLEEP:
            self._leap(knights[0])
        elif self.clock > SLEEP:
            for knight in knights:
                tx, ty = self._place(knight.slot)
                far = max(math.hypot(tx - knight.x, ty - knight.y), 1e-9)
                move = min(STEP, far)
                knight.x += move * (tx - knight.x) / far
                knight.y += move * (ty - knight.y) / far
                phase = (self.clock + 4 * knight.slot) % HOP_FRAMES
                self.heights[knight.slot] = round(HOP * math.sin(math.pi * phase / HOP_FRAMES))
        self._ground = {enemy.slot: (enemy.x, enemy.y) for enemy in knights}
        before = {enemy.slot: enemy.health for enemy in knights}
        hurt = self.health
        for enemy in knights:  # what is aloft neither touches Link nor meets his sword
            if self._aloft(enemy):
                enemy.x += _AWAY
        super()._one(buttons)
        for enemy in self.enemies:
            if enemy.slot in self._ground:
                enemy.x, enemy.y = self._ground[enemy.slot]  # no knockback here
                lost = before[enemy.slot] - enemy.health
                if lost:  # the arrow's 4, or the sword's 2, as the knights take them
                    enemy.health = before[enemy.slot] - (
                        ARROW_DAMAGE if lost >= 4 else SWORD_DAMAGE
                    )
        self.enemies = [enemy for enemy in self.enemies if enemy.health > 0]
        if self.health < hurt:
            self.stomped += 1

    def _fly(self) -> None:
        for thing in self.flying:  # the real arrow's speed (`bosses.ARROW_SPEED`)
            if thing["kind"] == ARROW and not thing.get("slowed"):
                thing["dx"], thing["dy"] = 0.75 * thing["dx"], 0.75 * thing["dy"]
                thing["slowed"] = 1.0
        # Arrows meet knights where they are drawn: up by the hop.
        for enemy in self.enemies:
            if enemy.slot in self._ground:
                x, y = self._ground[enemy.slot]
                aloft = len(self.enemies) == 1 and bool(self.last.get("air"))
                enemy.x = x + _AWAY if aloft else x
                enemy.y = y - self.heights.get(enemy.slot, 0)
        super()._fly()

    def _leap(self, knight: Enemy) -> None:
        """The last knight: wait, jump at Link, hover, come down."""
        last = self.last
        if not last:
            knight.health = HEALTH
            last.update(air=0, wait=WAIT)
        if not last["air"]:
            self.heights[knight.slot] = 0
            last["wait"] -= 1
            if last["wait"] <= 0:
                last.update(air=1, tx=self.px, ty=self.py, hover=HOVER)
            return
        self.heights[knight.slot] = HOP * 2
        far = math.hypot(last["tx"] - knight.x, last["ty"] - knight.y)
        if far > 16:
            knight.x += LEAP * (last["tx"] - knight.x) / far
            knight.y += LEAP * (last["ty"] - knight.y) / far
            return
        last["hover"] -= 1
        if last["hover"] <= 0:
            last.update(air=0, wait=WAIT)
            self.heights[knight.slot] = 0

    def _report(self) -> None:
        super()._report()
        for enemy in getattr(self, "enemies", ()):
            if enemy.kind == ARMOS_KNIGHT:
                self.values[mm.SPRITE_Z.at(enemy.slot)] = self.heights.get(enemy.slot, 0)
                self.values[mm.SPRITE_COLLISION.at(enemy.slot)] = SHAPE
