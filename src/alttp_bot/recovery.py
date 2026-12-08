"""Noticing that the bot is stuck, and deciding what to try next.

Nothing here presses a button. These are the small pieces the walking code
uses so that it never sits pushing against a wall:

- `Stall` notices that something has stopped getting better.
- `Oscillation` notices going back and forth between two states.
- `Ladder` says what to try after each failure in the same place: plan again,
  back off, read the tiles again, and at last give the goal up.
- `Watchdog` is a budget of frames for one goal.

`Navigator` uses the first three for a walk across a room, and `Traveller`
uses a watchdog for each edge of a route. See docs/recovery.md.
"""

import enum
import math
from collections import deque
from collections.abc import Hashable
from dataclasses import dataclass

type Point = tuple[int, int]


class Stall:
    """Notices that a score has not got better for `patience` updates.

    Lower is better: a distance still to go is a score. `update` gives True
    from the update on which patience runs out, until the score improves.
    """

    def __init__(self, patience: int) -> None:
        if patience < 1:
            raise ValueError("patience must be at least one frame")
        self.patience = patience
        self.best = math.inf
        self.waited = 0

    def reset(self) -> None:
        self.best, self.waited = math.inf, 0

    def update(self, score: float) -> bool:
        if score < self.best:
            self.best, self.waited = score, 0
            return False
        self.waited += 1
        return self.waited >= self.patience


class Oscillation:
    """Notices going back and forth between two states.

    Give `update` the state each time it is decided: a plan, a place, anything
    that can be compared. Only changes count. It gives True on the change that
    makes `repeats` round trips in a row between the same two states, and then
    starts counting afresh. With `within`, the round trips must all fall
    inside that many frames.
    """

    def __init__(self, repeats: int = 3, within: int | None = None) -> None:
        if repeats < 2:
            raise ValueError("one round trip is not an oscillation")
        self.repeats = repeats
        self.within = within
        self._changes: deque[tuple[Hashable, int]] = deque(maxlen=2 * repeats)

    def reset(self) -> None:
        self._changes.clear()

    def update(self, value: Hashable, frame: int = 0) -> bool:
        changes = self._changes
        if changes and changes[-1][0] == value:
            return False
        changes.append((value, frame))
        if len(changes) < 2 * self.repeats:
            return False
        if self.within is not None and frame - changes[0][1] > self.within:
            return False
        values = [seen for seen, _ in changes]
        if len(set(values)) != 2:
            return False
        changes.clear()
        return True


class Rung(enum.Enum):
    """What to try after a failure, mildest first."""

    REPLAN = "plan again"
    BACK_OFF = "back off and try again"
    REREAD = "read the tiles again"
    ABANDON = "give it up"


class Ladder:
    """Says which rung to try after each failure.

    Failures within `radius` pixels of the one before climb a rung. A failure
    anywhere else means the last thing tried got Link somewhere, so it starts
    from the bottom again. The top rung, once reached, is given every time.
    """

    def __init__(self, radius: int = 12, rungs: tuple[Rung, ...] = tuple(Rung)) -> None:
        if not rungs:
            raise ValueError("a ladder needs a rung")
        self.radius = radius
        self.rungs = rungs
        self._where: Point | None = None
        self._step = 0

    def reset(self) -> None:
        self._where, self._step = None, 0

    def climb(self, where: Point) -> Rung:
        last = self._where
        near = last is not None and (
            max(abs(where[0] - last[0]), abs(where[1] - last[1])) <= self.radius
        )
        self._step = self._step + 1 if near else 0
        self._where = where
        return self.rungs[min(self._step, len(self.rungs) - 1)]


@dataclass(frozen=True)
class Recovery:
    """One thing done about being stuck, for a log."""

    frame: int
    what: str
    at: Point
    why: str

    def __str__(self) -> str:
        return f"{self.what} at ({self.at[0]},{self.at[1]}): {self.why}"


class Watchdog:
    """A budget of frames for one goal. `tick` once a frame; True means it has run out."""

    def __init__(self, goal: str, budget: int) -> None:
        if budget < 1:
            raise ValueError("a budget must be at least one frame")
        self.goal = goal
        self.budget = budget
        self.frames = 0

    @property
    def expired(self) -> bool:
        return self.frames > self.budget

    def tick(self) -> bool:
        self.frames += 1
        return self.expired

    def __str__(self) -> str:
        return f"{self.goal} was not done within {self.budget} frames"
