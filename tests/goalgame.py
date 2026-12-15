"""The made-up game with rooms to be in and a death to come back from.

Two things are added to the game with things in it:

- `room` is the number of the room Link is in, which a test can change to
  put him somewhere he was not meant to be. With `outdoors` set he is on the
  overworld instead, in the area outside his house.
- Dying is as the real game was seen to do it: some frames of falling over,
  the menu, which wants A, a wait, and then Link back at `home` with his
  health given back.
"""

from collections.abc import Sequence

from alttp_bot import memory_map as mm
from alttp_bot.emulator import Button
from alttp_bot.gamestate import GameState
from alttp_bot.tiles import TileGrid
from fightgame import Enemy
from thinggame import ThingGame
from walkgame import WalkGame

HOUSE, CELLAR = 0x0104, 0x0055
_FALL = 20  # frames of dying before the menu
_BACK = 30  # frames after the menu before Link is back


class GoalGame(ThingGame):
    def __init__(
        self,
        picture: str,
        start: tuple[int, int],
        enemies: Sequence[Enemy] = (),
        health: int = 24,
    ) -> None:
        self.room = HOUSE
        self.outdoors = False
        self.home = start
        """Where Link is put after dying."""
        self.home_room = HOUSE
        self.deaths = 0
        self._fallen = 0
        super().__init__(picture, start, enemies, health)

    def _one(self, buttons: Button) -> None:
        if self.health > 0:
            super()._one(buttons)
            return
        self._fallen += 1
        if self._fallen > _FALL and Button.A in buttons:
            self.deaths += 1
            self._fallen = 0
            self.health = 24
            self.px, self.py = self.home
            self.room = self.home_room
            self.enemies = []
            self._hold(_BACK)
        WalkGame.step(self, Button.NONE)

    def _report(self) -> None:
        super()._report()
        self.values[mm.ROOM] = self.room
        if self.outdoors:
            self.values[mm.INDOORS] = 0
            self.values[mm.MODE] = 0x09
            self.values[mm.OVERWORLD_SCREEN] = 0x2C
        if self.health <= 0 and self._fallen > _FALL:
            self.values[mm.SUBMODE] = mm.GAME_OVER_MENU


class Tiles:
    """What the executor wants of a tile reader, for the made-up game."""

    def __init__(self, game: ThingGame) -> None:
        self.game = game
        self.invalidated = 0

    def update(self, emulator: object, state: GameState) -> TileGrid:
        return self.game.grid

    def invalidate(self) -> None:
        self.invalidated += 1
