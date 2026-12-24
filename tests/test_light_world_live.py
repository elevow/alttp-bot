"""Places of the Light World, each on the way to somewhere, against the real game.

Run with `pytest --emulator`. Each starts from `zelda_rescued`, plays the escape
to the sanctuary, and walks from there. What Link needs is written into memory, as
a seed might have given it by then (test only).
"""

from collections.abc import Callable

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.castle import escape
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Executor, Goal, Kit, go_to, pursue
from alttp_bot.locations import by_name, load_locations
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import load_graph

pytestmark = pytest.mark.needs_emulator

GRAPH = load_graph()
PLACES = by_name(load_locations())
HELD = {"sword": 1, "shield": 1, "boots": 1, "gloves": 1, "bombs": 10, "bombos": 1, "cape": 1}


def kit() -> Kit:
    rom = load_config().rom_path
    return Kit(TileReader(OverworldTables.load(rom)), GRAPH, Entrances.load(rom))


def equip(emulator: BizHawkEmulator, **held: int) -> None:
    """Hearts, magic, rupees and items, written into memory."""
    for name, count in {**HELD, **held}.items():
        emulator.poke(mm.ENTRIES[name].address, bytes([count]))
    abilities = emulator.read(mm.ABILITIES.address, 1)[0]
    emulator.poke(mm.ABILITIES.address, bytes([abilities | 0x84]))  # the lift and the run
    emulator.poke(mm.MAX_HEALTH.address, bytes([80]))
    emulator.poke(mm.HEALTH.address, bytes([80]))
    emulator.poke(mm.MAGIC.address, bytes([128]))
    for entry in (mm.RUPEES, mm.RUPEES_SHOWN):
        emulator.poke(entry.address, (600).to_bytes(2, "little"))
    emulator.step(Button.NONE, 2)


@pytest.mark.parametrize(
    ("places", "back"),
    [
        (("Sahasrahla's Hut - Left", "Sahasrahla's Hut - Right"), "palace_grounds"),
        (("Aginah's Cave",), "dam_yard"),
        (("Flute Spot",), "grove_south"),
        (("King Zora",), "witch_yard"),
        (("Castle Tower - Room 03",), "castle_hall"),
        (("Zora's Ledge",), "falls"),
        (("Hobo",), "house_yard"),
    ],
    ids=["hut", "aginah", "flute", "zora", "tower", "ledge", "hobo"],
)
def test_the_place_is_walked_to_had_and_left(
    emulator_at: Callable[[str], BizHawkEmulator], places: tuple[str, ...], back: str
) -> None:
    emulator = emulator_at("zelda_rescued")
    assert pursue(emulator, Executor(escape(GRAPH), kit())).problem is None
    # Issue 91: the last two are swum to, and the rest are walked to without the flippers.
    equip(emulator, flute=1, flippers=int(places[0] in ("Zora's Ledge", "Hobo")))
    before = GameState.read(emulator).inventory
    parts = []
    for name in places:
        check = PLACES[name].check()
        assert check is not None, name
        parts += [go_to(GRAPH, check.region), check.goal(GRAPH)]
    there = Goal("there", parts=tuple(parts), budget=60000)
    executor = pursue(emulator, Executor(there, kit()))
    assert executor.problem is None, executor.log
    after = GameState.read(emulator).inventory
    if places == ("King Zora",):
        assert after.has("flippers") and before.rupees - after.rupees == 500
    elif places == ("Flute Spot",):
        assert after.level("flute") == 2
    else:
        assert all(PLACES[name].collected(emulator) for name in places)
    home = pursue(emulator, Executor(go_to(GRAPH, back), kit()))
    assert home.problem is None, home.log
    assert not GameState.read(emulator).link.swimming
