"""How sprites are moving, measured from where they were on earlier frames.

The game stores a speed for each sprite, but that is what its own code intends,
not what happens: a guard walking into a wall keeps its speed and goes nowhere,
and a sprite being knocked back moves without any. So for predicting where
something will be, measure it. `SpriteTracker` is given each state in turn.
"""

from collections import deque
from dataclasses import dataclass

from alttp_bot.gamestate import GameState, Position, Sprite

WINDOW = 8  # frames a velocity is averaged over


@dataclass(frozen=True)
class Motion:
    """How a sprite has been moving: pixels a frame, right and down."""

    dx: float
    dy: float
    frames: int
    """How many frames this was measured over; 0 means nothing is known yet."""

    @property
    def moving(self) -> bool:
        return self.dx != 0 or self.dy != 0


STILL = Motion(0.0, 0.0, 0)


class SpriteTracker:
    """Follows each sprite slot from frame to frame.

    A slot is followed for as long as it holds the same kind of sprite in the
    same place. When the game reuses the slot, or Link changes room or screen,
    its history is thrown away.
    """

    def __init__(self, window: int = WINDOW) -> None:
        self._window = window
        self._place = ""
        self._seen: dict[int, tuple[int, deque[tuple[int, int, int]]]] = {}
        self._frame = 0

    def update(self, state: GameState, frames: int = 1) -> None:
        """Take the next state, which is `frames` frames after the last one given."""
        self._frame += frames
        if state.location.name != self._place:
            self._place = state.location.name
            self._seen.clear()
        current = {}
        for sprite in state.sprites:
            kind, history = self._seen.get(
                sprite.slot, (sprite.kind, deque(maxlen=self._window + 1))
            )
            if kind != sprite.kind:
                history = deque(maxlen=self._window + 1)
            history.append((self._frame, sprite.position.x, sprite.position.y))
            current[sprite.slot] = (sprite.kind, history)
        self._seen = current

    def motion(self, sprite: Sprite) -> Motion:
        """How the sprite has moved over the last few frames."""
        kind, history = self._seen.get(sprite.slot, (sprite.kind, deque()))
        if kind != sprite.kind or len(history) < 2:
            return STILL
        (first, x0, y0), (last, x1, y1) = history[0], history[-1]
        frames = last - first
        return Motion((x1 - x0) / frames, (y1 - y0) / frames, frames)

    def predict(self, sprite: Sprite, frames: int) -> Position:
        """Where the sprite will be after `frames` more frames if it keeps moving as it has."""
        motion = self.motion(sprite)
        return sprite.position.moved(round(motion.dx * frames), round(motion.dy * frames))
