"""What a ROM changes in the game's own rules, read from its code.

The item randomizer changes a few of the game's checks so that every seed can
be finished whatever is found where. The bot reads those changes from the ROM it
plays rather than assume them for one ROM or another. Each is a name that a
world graph's needs can be met by: `load_graph(rules=...)` drops the needs a
rule meets.
"""

from pathlib import Path

from alttp_bot.rom import read_rom

MANTLE_WITHOUT_LAMP = "mantle_moves_without_lamp"
"""The shelf behind the throne slides for Zelda whether or not Link has the lamp."""

# The mantle's code checks for the lamp with `LDA.l $7EF34A : BEQ .exit`, at
# $1AFC55. The randomizer puts six NOPs there.
_MANTLE_LAMP_CHECK = 0x1A * 0x8000 + (0xFC55 - 0x8000)
_MANTLE_LAMP_VANILLA = bytes.fromhex("af4af37ef03f")
_MANTLE_LAMP_REMOVED = bytes.fromhex("ea" * 6)


class RuleError(Exception):
    """The ROM's code is neither the game's own nor a change the bot knows."""


def rules_of(rom: bytes) -> frozenset[str]:
    """The rule changes in a ROM's bytes. None for the unchanged game."""
    found = set()
    code = rom[_MANTLE_LAMP_CHECK : _MANTLE_LAMP_CHECK + len(_MANTLE_LAMP_VANILLA)]
    if code == _MANTLE_LAMP_REMOVED:
        found.add(MANTLE_WITHOUT_LAMP)
    elif code != _MANTLE_LAMP_VANILLA:
        raise RuleError(f"the mantle's lamp check reads {code.hex(' ')}, which is not known")
    return frozenset(found)


def read_rules(path: Path) -> frozenset[str]:
    return rules_of(read_rom(path))
