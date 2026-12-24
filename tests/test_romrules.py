"""The ROM's changes to the game's own rules, and the graph under them."""

import pytest

from alttp_bot.romrules import MANTLE_WITHOUT_LAMP, RuleError, rules_of
from alttp_bot.world import Blocked, Plan, load_graph

AT = 0xD7C55  # $1AFC55, where the mantle checks for the lamp


def rom_with(code: bytes) -> bytes:
    data = bytearray(0x100000)
    data[AT : AT + len(code)] = code
    return bytes(data)


def test_the_unchanged_game_changes_no_rule() -> None:
    assert rules_of(rom_with(bytes.fromhex("af4af37ef03f"))) == frozenset()


def test_the_randomizer_lets_the_mantle_move_without_the_lamp() -> None:
    assert rules_of(rom_with(b"\xea" * 6)) == {MANTLE_WITHOUT_LAMP}


def test_code_that_is_neither_is_not_guessed_at() -> None:
    with pytest.raises(RuleError, match="not known"):
        rules_of(rom_with(b"\x00" * 6))


def mantle_needs(rules: frozenset[str]) -> tuple[object, ...]:
    graph = load_graph(rules=rules)
    (edge,) = [
        edge for edge in graph.edges if (edge.source, edge.target) == ("throne_room", "sewer_entry")
    ]
    return edge.needs


def test_under_the_randomizer_the_mantle_needs_only_zelda() -> None:
    zelda = ("zelda_following", "zelda_rescued")  # once rescued, the mantle stays slid
    assert mantle_needs(frozenset()) == (zelda, ("lamp", MANTLE_WITHOUT_LAMP))
    assert mantle_needs(frozenset({MANTLE_WITHOUT_LAMP})) == (zelda,)
    plain, changed = load_graph(), load_graph(rules=frozenset({MANTLE_WITHOUT_LAMP}))
    assert isinstance(changed.route("throne_room", "sewer_entry", {"zelda_following"}), Plan)
    assert isinstance(plain.route("throne_room", "sewer_entry", {"zelda_following"}), Blocked)
