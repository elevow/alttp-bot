"""Down through the castle's dungeon to Zelda's cell, and out with her.

This is the castle as checks, the same way as the opening: places where
something may be had, and nothing said of what. A small key, the big key and
anything else are read from the game when a check gives them. The bot goes
for Zelda as far as what it holds lets it, and when a locked door stops it,
it makes the checks it can reach until one gives what opens the door.

The fights come first, and the chests only when nothing else is left that can
be reached, unless every chest on the way is asked for.
"""

from collections.abc import Sequence

from alttp_bot.goals import Goal
from alttp_bot.opening import Check, Finds, find
from alttp_bot.runlog import Trace
from alttp_bot.world import WorldGraph

CASTLE_CHECKS = (
    Check("castle_cells_1", fight=True),
    Check("castle_cells_1", chest=0),
    Check("castle_cells_4", fight=True),
    Check("castle_cells_4", chest=0),
    Check("castle_cells_6", fight=True),
    Check("zelda_cell", chest=0),  # before the talk, which ends the search
    Check("zelda_cell"),
)
"""The castle dungeon's checks, from the top down: the guards of the rooms that
have them, the chests, and the one person to talk to."""


def free_zelda(
    graph: WorldGraph,
    finds: Finds | None = None,
    *,
    checks: Sequence[Check] = CASTLE_CHECKS,
    every_chest: bool = False,
    trace: Trace | None = None,
) -> Goal:
    """Have Zelda following Link, from anywhere the castle can be reached from.

    It is met when the game says she follows him.
    """
    return find(
        graph,
        "zelda_following",
        checks,
        finds if finds is not None else Finds(),
        name="free Zelda",
        every_chest=every_chest,
        budget=40000,
        trace=trace,
    )
