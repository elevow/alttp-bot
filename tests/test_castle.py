"""The castle's goals, built without the game."""

from types import SimpleNamespace
from typing import cast

from alttp_bot.castle import (
    CASTLE_CHECKS,
    ESCAPE_CHECKS,
    SANCTUARY_CHEST,
    SECRET_HEALTH,
    escape,
)
from alttp_bot.goals import APPROACHES, Handling, Look
from alttp_bot.opening import Check
from alttp_bot.world import Blocked, load_graph

GRAPH = load_graph()
NOWHERE = cast(Look, SimpleNamespace())


def test_every_check_is_in_a_region_of_the_graph() -> None:
    for check in (*CASTLE_CHECKS, *ESCAPE_CHECKS, SANCTUARY_CHEST):
        assert GRAPH.region(check.region) is not None


def test_the_sanctuary_chest_is_gone_to_down_and_round_the_priest() -> None:
    sanctuary = GRAPH.region("sanctuary")
    approach = APPROACHES[(sanctuary.place, 0)]
    assert SANCTUARY_CHEST.chest == 0
    (down, left) = approach.via
    anchor = sanctuary.anchor
    assert anchor is not None
    assert down[0] == anchor[0] and down[1] > anchor[1]  # straight down from where the scene ends
    assert left[1] == down[1] and left[0] < down[0]  # then left, below the priest
    assert approach.shift < 0  # and up to the chest a little left of its middle


def test_a_go_check_only_gets_there() -> None:
    goal = Check("sanctuary", go=True).goal(GRAPH)
    assert goal.name == "go into the sanctuary" and goal.lasting and goal.task is not None


def test_the_escape_takes_zelda_there_and_then_tries_the_chest() -> None:
    goal = escape(GRAPH)
    assert goal.parts is not None and not callable(goal.parts)
    there, chest = goal.parts
    assert there.name == "take Zelda to the sanctuary"
    assert chest.name == "open chest 0 in the sanctuary"
    assert chest.on_fail is not None
    assert chest.on_fail(NOWHERE, "the priest is in the way", 1) is Handling.RETRY
    assert chest.on_fail(NOWHERE, "the priest is in the way", 2) is Handling.SKIP


def test_the_way_out_needs_zelda_and_the_lamp_for_the_shelf() -> None:
    blocked = GRAPH.route("throne_room", "sewer_entry", frozenset({"zelda_following"}))
    assert "lamp" in str(blocked)
    way = GRAPH.route(
        "throne_room", "sanctuary", frozenset({"zelda_following", "lamp", "small_key"})
    )
    assert not isinstance(way, Blocked)


def link_with(health: int) -> Look:
    return cast(Look, SimpleNamespace(state=SimpleNamespace(link=SimpleNamespace(health=health))))


def test_the_secret_room_is_tried_only_with_two_hearts_left() -> None:
    secret = [check for check in ESCAPE_CHECKS if check.region == "sewer_secret"]
    assert len(secret) == 3
    assert all(check.health == SECRET_HEALTH == 16 for check in secret)
    assert all(check.safe(link_with(16)) and not check.safe(link_with(10)) for check in secret)
    assert Check("sewer_key", chest=0).safe(link_with(1))


def test_health_does_not_make_another_check() -> None:
    assert Check("sewer_secret", chest=0, health=16) == Check("sewer_secret", chest=0)
