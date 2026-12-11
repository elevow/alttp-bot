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
from dataclasses import replace

from alttp_bot.goals import Goal, Handling, Look
from alttp_bot.opening import Check, Finds, find, noted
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


SECRET_HEALTH = 16
"""Two hearts: the sewer's secret room is tried only with as much. Its rats can
take one, and the escape does not need what is in it."""

ESCAPE_CHECKS = (
    Check("zelda_cell", chest=0),
    Check("sewer_key", chest=0),
    Check("sewer_water_2", fight=True),
    # Behind a wall, with bombs or the boots; off the way, so not at death's door.
    Check("sewer_secret", chest=0, health=SECRET_HEALTH),
    Check("sewer_secret", chest=1, health=SECRET_HEALTH),
    Check("sewer_secret", chest=2, health=SECRET_HEALTH),
    Check("castle_cells_1", chest=0),
    Check("castle_cells_4", chest=0),
    Check("sanctuary", go=True),  # the scene that plays on the way in is what counts
)
"""The checks on the way from Zelda's cell to the sanctuary, in the order they are
passed: the chests, the rats in the flooded sewer, and the priest. With
`every_chest` they are made in this order. The way through the sewers goes one
way only, so the key room's chest comes before the rats below it, and arriving
at the sanctuary, which ends the escape, comes last. Without `every_chest`,
chests come after everything else. The castle's chests passed on the way down
are here too: in the unrandomized game nothing on the way out is in them, but
with the randomizer a key may be."""

SANCTUARY_CHEST = Check("sanctuary", chest=0)


def _go_on_without(look: Look, problem: str, failures: int) -> Handling:
    """The chest is tried like any other, but Zelda is safe either way."""
    return Handling.RETRY if failures < 2 else Handling.SKIP


def escape(
    graph: WorldGraph,
    finds: Finds | None = None,
    *,
    checks: Sequence[Check] = ESCAPE_CHECKS,
    every_chest: bool = False,
    trace: Trace | None = None,
) -> Goal:
    """Take Zelda from the castle to the sanctuary, and open the chest there.

    The way is through the throne room and the sewers. The shelf behind the
    throne moves only when Zelda follows and Link has the lamp, and two doors
    in the sewers are locked. Without what they need, the checks that can be
    reached are made until it is had. Arriving is met when the game says Zelda
    is rescued. The chest is reached by a set way round the priest, who stands
    below it (`goals.APPROACHES`), and is tried twice and then gone on without.
    """
    finds = finds if finds is not None else Finds()
    there = find(
        graph,
        "zelda_rescued",
        checks,
        finds,
        name="take Zelda to the sanctuary",
        every_chest=every_chest,
        budget=60000,
        trace=trace,
    )
    chest = replace(noted(SANCTUARY_CHEST.goal(graph), finds, trace), on_fail=_go_on_without)
    return Goal(
        "escape with Zelda to the sanctuary",
        parts=(there, chest),
        budget=70000,
        tries=1,
        anywhere=True,
    )
