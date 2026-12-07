"""Build the savestates the tests and scenarios start from, by replaying a recorded route.

A route is nothing but button presses: which buttons were held for how many
frames, starting from the `links_house` savestate, with names for the moments
worth keeping. Playing it back on the real game and saving at those moments
gives the fixture savestates. The savestates themselves hold game data and are
never stored in the repository; the routes can be.
"""

import json
from dataclasses import dataclass
from importlib.resources import files

from alttp_bot.emulator import Button, Emulator
from alttp_bot.gamestate import GameState
from alttp_bot.newgame import LINKS_HOUSE
from alttp_bot.states import StateLibrary

_FORMAT = "alttp-bot route 1"


class FixtureError(Exception):
    """A route did not lead where it should, so its savestates were not kept."""


@dataclass(frozen=True)
class Checkpoint:
    name: str
    frame: int
    """Frames from the start of the route."""
    description: str


@dataclass(frozen=True)
class Route:
    name: str
    start: str
    """The savestate the route begins from."""
    inputs: tuple[tuple[Button, int], ...]
    checkpoints: tuple[Checkpoint, ...]

    @property
    def frames(self) -> int:
        return sum(count for _, count in self.inputs)

    def checkpoint(self, name: str) -> Checkpoint:
        for point in self.checkpoints:
            if point.name == name:
                return point
        raise FixtureError(f"route '{self.name}' has no checkpoint called '{name}'")

    def between(self, start: str, end: str) -> list[Button]:
        """The buttons of every frame from one checkpoint to another."""
        first, last = self.checkpoint(start).frame, self.checkpoint(end).frame
        per_frame = [buttons for buttons, count in self.inputs for _ in range(count)]
        return per_frame[first:last]


def load_route(name: str) -> Route:
    data = json.loads(files("alttp_bot").joinpath("routes", f"{name}.json").read_text("utf-8"))
    if data.get("format") != _FORMAT:
        raise FixtureError(f"route '{name}' is not in a format this version reads")
    checkpoints = tuple(
        Checkpoint(point["name"], int(point["frame"]), point["description"])
        for point in sorted(data["checkpoints"], key=lambda point: int(point["frame"]))
    )
    inputs = tuple((Button(value), int(count)) for value, count in data["inputs"])
    return Route(name, data["start"], inputs, checkpoints)


CASTLE = "castle"
ROUTES = (CASTLE,)

# Where the castle route must end up, to know it played back as recorded.
_CASTLE_END_ROOM = 0x0055


def _check_castle(state: GameState) -> None:
    if state.location.room != _CASTLE_END_ROOM or not state.has("sword") or not state.pickups:
        raise FixtureError(
            "the castle route did not end in the secret passage with the sword and a dropped "
            f"heart; it ended at {state.location.name}. The route was recorded from one "
            f"particular '{LINKS_HOUSE}' savestate, and yours plays out differently."
        )


def missing_fixtures(library: StateLibrary, route: Route) -> list[str]:
    return [point.name for point in route.checkpoints if point.name not in library]


def build_fixtures(emulator: Emulator, library: StateLibrary, force: bool = False) -> list[str]:
    """Make every fixture savestate that is missing. Returns the names of those it made.

    With `force`, they are all made again. Nothing is saved to the library
    unless the route ends where it should.
    """
    made: list[str] = []
    for name in ROUTES:
        route = load_route(name)
        if not force and not missing_fixtures(library, route):
            continue
        library.load(emulator, route.start)
        pending = list(route.checkpoints)
        reached: list[Checkpoint] = []
        frame = 0
        scratch = library.root / ".building"
        scratch.mkdir(exist_ok=True)
        try:
            for buttons, count in route.inputs:
                while count:
                    run = min(count, pending[0].frame - frame) if pending else count
                    emulator.step(buttons, run)
                    frame += run
                    count -= run
                    while pending and pending[0].frame == frame:
                        point = pending.pop(0)
                        emulator.save_state(scratch / f"{point.name}.State")
                        reached.append(point)
            _check_castle(GameState.read(emulator))
            for point in reached:
                emulator.load_state(scratch / f"{point.name}.State")
                library.save(emulator, point.name, point.description)
                made.append(point.name)
        finally:
            for leftover in scratch.glob("*"):
                leftover.unlink()
            scratch.rmdir()
    return made
