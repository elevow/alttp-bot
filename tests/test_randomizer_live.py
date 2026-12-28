"""The escape from power-on on randomizer seeds. Run with `pytest --emulator --journeys`.

The seeds are the .sfc files in the config file's seeds folder (`rom` unless it
says otherwise), and docs/randomizer.md lists the ones the bot was checked on.
Where a seed's spoiler log is beside it, what each check gave is set beside the
log (docs/locations.md).
They are not in the repository, so with none there the test is skipped.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.collect import (
    BOMBS,
    SIGHTS,
    START,
    SWITCHES,
    Collecting,
    Option,
    Progress,
    collect,
    place_targets,
)
from alttp_bot.config import load_config
from alttp_bot.control import step
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.fullrun import LIVES, REPLANS, RUNS, collecting, play
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Executor, Kit, Look, go_to, pursue
from alttp_bot.itemids import ITEM_IDS, ids_of
from alttp_bot.itemlogic import load_logic, read_seed
from alttp_bot.locations import (
    against_spoiler,
    by_name,
    load_locations,
    read_spoiler,
    spoiler_for,
)
from alttp_bot.opening import Finds
from alttp_bot.romrules import MANTLE_WITHOUT_LAMP, read_rules
from alttp_bot.runlog import Trace
from alttp_bot.screens import Boot
from alttp_bot.tiles import OverworldTables, TileReader
from alttp_bot.transitions import Entrances
from alttp_bot.world import Plan, WorldGraph, having, load_graph
from tiers import bar

pytestmark = [pytest.mark.needs_emulator, pytest.mark.journey]

SEEDS = sorted(load_config().seeds_dir.glob("*.sfc")) if Path("config.toml").exists() else []


def _code(seed: Path) -> str:
    return seed.stem.rsplit("_", 1)[-1]


GATE_SEED = next(
    (seed for seed in SEEDS if _code(seed) == "6v1abk3dv7"), SEEDS[0] if SEEDS else None
)
"""The seed whose collect run is in the gate before each commit: one the bot has
long passed on, so that a seed added later does not change the gate."""

GATE_SEEDS = [
    pytest.param(seed, id=_code(seed), marks=[pytest.mark.gate] if seed == GATE_SEED else [])
    for seed in SEEDS
]


@pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")
@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: seed.stem.rsplit("_", 1)[-1])
def test_zelda_is_taken_to_the_sanctuary_on_a_seed(
    seed: Path,
    on_seed: Callable[[Path], BizHawkEmulator],
    escapes: dict[Path, Path | str],
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    emulator = on_seed(seed)
    rules = read_rules(seed)
    assert MANTLE_WITHOUT_LAMP in rules
    graph = load_graph(rules=rules)
    kit = Kit(TileReader(OverworldTables.load(seed)), graph, Entrances.load(seed))
    outcome = play(emulator, kit, RUNS["escape"])
    assert outcome.success, f"{outcome.problem} while: {' > '.join(outcome.failing)}"
    assert GameState.read(emulator).progress == 2
    if seed not in escapes:  # the tests that start after the escape need not play it
        escapes[seed] = _keep(emulator, seed, tmp_path_factory)
    # Issue 33: every place the bot checked gave what the seed's spoiler log says it holds.
    if spoiler_for(seed).is_file():
        spoiler = read_spoiler(spoiler_for(seed))
        compared = against_spoiler(outcome.finds, load_locations(), graph, spoiler)
        assert len(compared) >= 7, [str(each) for each in compared]
        assert [str(each) for each in compared if not each.agrees] == []


def _kit(seed: Path) -> Kit:
    graph = load_graph(rules=read_rules(seed))
    return Kit(TileReader(OverworldTables.load(seed)), graph, Entrances.load(seed))


def _keep(emulator: BizHawkEmulator, seed: Path, factory: pytest.TempPathFactory) -> Path:
    """A savestate of where the escape on a seed ended (test only)."""
    keep = factory.mktemp("escaped") / f"{_code(seed)}.State"
    emulator.save_state(keep)
    return keep


@pytest.fixture(scope="session")
def escapes() -> dict[Path, Path | str]:
    """For each seed whose escape has been played in this session, a savestate of
    where it ended, or the problem it ended with."""
    return {}


@pytest.fixture
def escaped(
    on_seed: Callable[[Path], BizHawkEmulator],
    escapes: dict[Path, Path | str],
    tmp_path_factory: pytest.TempPathFactory,
) -> Callable[[Path], BizHawkEmulator]:
    """Load a seed with the escape played on it, Zelda in the sanctuary. The escape
    is played once a session for each seed, and the tests after the first start
    from a savestate of where it ended (test only), which saves minutes each."""

    def load(seed: Path) -> BizHawkEmulator:
        emulator = on_seed(seed)
        known = escapes.get(seed)
        if isinstance(known, str):
            pytest.fail(f"the escape on this seed failed earlier: {known}")
        if known is not None:
            emulator.load_state(known)
            return emulator
        outcome = play(emulator, _kit(seed), RUNS["escape"])
        if not outcome.success:
            problem = f"{outcome.problem} while: {' > '.join(outcome.failing)}"
            escapes[seed] = problem
            pytest.fail(problem)
        escapes[seed] = _keep(emulator, seed, tmp_path_factory)
        return emulator

    return load


@pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")
@pytest.mark.parametrize("seed", GATE_SEEDS)
def test_the_collect_loop_plays_the_escape_on_a_seed(
    seed: Path,
    on_seed: Callable[[Path], BizHawkEmulator],
    tmp_path: Path,
) -> None:
    """Issue 35: after the sword, every check is chosen by the loop, from the item
    logic, the walk and the worth, and what each showed is kept."""
    emulator = on_seed(seed)
    kit = _kit(seed)
    store = tmp_path / "progress.json"
    outcome = play(emulator, kit, collecting(store, "seed"))
    assert outcome.success, f"{outcome.problem} while: {' > '.join(outcome.failing)}"
    assert GameState.read(emulator).progress == 2
    progress = Progress.load(store, "seed")
    assert progress.slot is not None
    assert {"Link's House", "Hyrule Castle - Zelda's Cell"} <= set(progress.seen)
    # Issue 49: the tree's item is seen from the cave's foot, long before Agahnim.
    assert "Lumberjack Tree" in progress.seen
    if spoiler_for(seed).is_file():
        spoiler = read_spoiler(spoiler_for(seed))
        assert kit.graph is not None
        compared = against_spoiler(outcome.finds, load_locations(), kit.graph, spoiler)
        assert [str(each) for each in compared if not each.agrees] == []
        # What was kept is what the log says, place by place.
        logic = load_logic()
        logged = read_seed(spoiler_for(seed), logic)
        wrong = {
            place: (item, logged.placement[place])
            for place, item in progress.seen.items()
            if item != logged.placement[place]
            and ITEM_IDS.get(item) not in ids_of(logged.placement[place])
        }
        assert wrong == {}


@pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")
def test_a_collect_run_goes_on_in_its_file_after_the_power_goes(
    on_seed: Callable[[Path], BizHawkEmulator],
    tmp_path: Path,
) -> None:
    """Issue 35: the console is reset with nothing saved by hand, as a crash would.
    The next run goes on in the same file, knowing what it learned, and finishes."""
    seed = GATE_SEED
    assert seed is not None
    emulator = on_seed(seed)
    kit = _kit(seed)
    store = tmp_path / "progress.json"
    first = play(emulator, kit, collecting(store, "seed"))
    assert first.success, f"{first.problem} while: {' > '.join(first.failing)}"
    kept = Progress.load(store, "seed")
    assert kept.slot is not None and kept.seen

    again = play(emulator, kit, collecting(store, "seed"))
    assert again.success, f"{again.problem} while: {' > '.join(again.failing)}"
    names = [goal for entry in again.log for goal in entry.get("goals", [])]
    assert f"go on collecting in file {kept.slot + 1}" in names
    assert "make a new file and name it" not in names
    assert GameState.read(emulator).progress == 2
    after = Progress.load(store, "seed")
    assert after.slot == kept.slot
    assert set(kept.seen) <= set(after.seen)


@pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")
def test_the_bottle_merchant_sells_his_item_once_link_has_100_rupees(
    escaped: Callable[[Path], BizHawkEmulator],
) -> None:
    """Issue 58: in Kakariko, among the townsfolk, Link walks to the merchant,
    buys what he sells, and what it was is read from the game."""
    seed = GATE_SEED
    assert seed is not None
    emulator = escaped(seed)
    kit = _kit(seed)
    graph = kit.graph
    assert graph is not None
    merchant = by_name(load_locations())["Bottle Merchant"]
    logic = load_logic()

    def work() -> Collecting:
        targets = place_targets([merchant])
        return Collecting(logic, graph, targets, {merchant.name: merchant}, Progress("seed"))

    # Test only: the rupees are written into memory, as checks might have given them.
    emulator.poke(mm.RUPEES.address, (99).to_bytes(2, "little"))
    step(emulator)
    short = work()
    assert pursue(emulator, Executor(collect(short), kit)).problem is None
    assert not merchant.collected(emulator) and short.finds.made == []

    emulator.poke(mm.RUPEES.address, (150).to_bytes(2, "little"))
    step(emulator)
    buying = work()
    executor = pursue(emulator, Executor(collect(buying), kit))
    assert executor.problem is None, executor.log
    assert merchant.collected(emulator)
    assert GameState.read(emulator).inventory.rupees == 50
    got = buying.progress.seen.get(merchant.name)
    assert got is not None and got != "Nothing", buying.progress.seen
    if spoiler_for(seed).is_file():
        logged = read_seed(spoiler_for(seed), logic).placement[merchant.name]
        assert got == logged or ITEM_IDS.get(got) in ids_of(logged), (got, logged)


@pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")
def test_the_library_and_the_race_prize_are_seen_and_a_prize_worth_it_is_had(
    escaped: Callable[[Path], BizHawkEmulator],
) -> None:
    """Issue 59: south of Kakariko the library's item is seen from its door and
    the race game's from the field below. On this seed the race holds the boots,
    so Link bombs through the quarreling brothers' wall, cuts into the course and
    takes them."""
    seed = GATE_SEED
    assert seed is not None
    emulator = escaped(seed)
    kit = _kit(seed)
    graph = kit.graph
    assert graph is not None
    locations = by_name(load_locations())
    race = locations["Maze Race"]
    sights = [target for target in SIGHTS if target.sees in ("Library", "Maze Race")]
    work = Collecting(
        load_logic(),
        graph,
        [*sights, *place_targets([race])],
        {name: locations[name] for name in ("Library", "Maze Race")},
        Progress("seed"),
    )
    executor = pursue(emulator, Executor(collect(work), kit))
    assert executor.problem is None, executor.log
    seen = work.progress.seen
    assert set(seen) == {"Library", "Maze Race"}, seen
    if spoiler_for(seed).is_file():
        placement = read_seed(spoiler_for(seed), load_logic()).placement
        for name in seen:
            assert seen[name] == placement[name], (name, seen[name], placement[name])
    assert race.collected(emulator) is work.worth_having("Maze Race")


@pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")
def test_with_the_flippers_the_four_places_across_deep_water_are_collected(
    escaped: Callable[[Path], BizHawkEmulator],
) -> None:
    """Issue 91: the collect loop has no target among the four without the flippers.
    With them it makes each and swims back to land. The escape on this seed finds the
    flippers, so they are taken away and given back in memory (test only)."""
    seed = GATE_SEED
    assert seed is not None
    emulator = escaped(seed)
    kit = _kit(seed)
    graph = kit.graph
    assert graph is not None
    locations = by_name(load_locations())
    places = [locations[name] for name in SWUM]

    def work() -> Collecting:
        known = {place.name: place for place in places}
        held = GameState.read(emulator).inventory.has("flippers")
        start = (*START, "Flippers") if held else START
        targets = place_targets(places)
        return Collecting(load_logic(), graph, targets, known, Progress("seed"), start=start)

    def chosen() -> Option | None:
        kit.tiles.invalidate()
        state = GameState.read(emulator)
        return work().next(Look(emulator, state, kit.tiles.update(emulator, state), kit))

    emulator.poke(mm.ENTRIES["flippers"].address, bytes([0]))
    assert chosen() is None
    emulator.poke(mm.ENTRIES["gloves"].address, bytes([1]))
    emulator.poke(mm.ENTRIES["flippers"].address, bytes([1]))
    for entry in (mm.MAX_HEALTH, mm.HEALTH):
        emulator.poke(entry.address, bytes([80]))
    assert chosen() is not None
    executor = pursue(emulator, Executor(collect(work()), kit))
    assert executor.problem is None, executor.log
    assert [place.name for place in places if not place.collected(emulator)] == []
    home = pursue(emulator, Executor(go_to(graph, "house_yard"), kit))
    assert home.problem is None and not GameState.read(emulator).link.swimming, home.log


MOUNTAIN = ("Old Man", "Spectacle Rock Cave", "Spectacle Rock")
"""The checks on Death Mountain west of the broken bridge."""

MOUNTAIN_SEED = next((seed for seed in SEEDS if _code(seed) == "Rv2lBbp2Gl"), None)
"""A seed that has the glove, the lamp and the mirror early, so that the mountain
opens there as soon as it can on any."""


@pytest.mark.skipif(MOUNTAIN_SEED is None, reason="no seed Rv2lBbp2Gl in the seeds folder")
def test_death_mountain_is_climbed_and_its_three_checks_collected(
    escaped: Callable[[Path], BizHawkEmulator],
) -> None:
    """Issue 66: the collect loop brings the old man home, and takes what is in the
    cave in Spectacle Rock and on top of it, by the Dark World and the mirror. Then
    a file can be started at the old man's home."""
    seed = MOUNTAIN_SEED
    assert seed is not None
    emulator = escaped(seed)
    kit = _kit(seed)
    graph = kit.graph
    assert graph is not None
    # Test only: what the seed gives by then, written into memory, with five hearts.
    for name, count in {"gloves": 1, "lamp": 1, "mirror": 2}.items():
        emulator.poke(mm.ENTRIES[name].address, bytes([count]))
    emulator.poke(mm.MAGIC.address, bytes([128]))
    for entry in (mm.MAX_HEALTH, mm.HEALTH):
        emulator.poke(entry.address, bytes([40]))
    step(emulator)
    locations = by_name(load_locations())
    places = {name: locations[name] for name in MOUNTAIN}
    start = (*START, "ProgressiveGlove", "Lamp", "MagicMirror")
    targets = place_targets(places.values())
    work = Collecting(load_logic(), graph, targets, places, Progress("seed"), start=start)
    executor = pursue(emulator, Executor(collect(work), kit))
    assert executor.problem is None, executor.log
    assert [name for name in places if not places[name].collected(emulator)] == []
    if spoiler_for(seed).is_file():
        placement = read_seed(spoiler_for(seed), load_logic()).placement
        for name, got in work.progress.seen.items():
            assert ITEM_IDS[got] in ids_of(placement[name]), (name, got, placement[name])
    cave = pursue(emulator, Executor(go_to(graph, "old_man_home"), kit))
    assert cave.problem is None, cave.log
    assert cave.frames < 1500 and GameState.read(emulator).location.name == "room 00E4"


EAST = (
    "Paradox Cave Lower - Far Left",
    "Paradox Cave Lower - Left",
    "Paradox Cave Lower - Right",
    "Paradox Cave Lower - Far Right",
    "Paradox Cave Lower - Middle",
    "Paradox Cave Upper - Left",
    "Paradox Cave Upper - Right",
    "Spiral Cave",
    "Ether Tablet",
)
"""The checks east of the broken bridge, and the tablet before the Tower of Hera."""


@pytest.mark.skipif(MOUNTAIN_SEED is None, reason="no seed Rv2lBbp2Gl in the seeds folder")
def test_the_east_of_death_mountain_and_the_ether_tablet_are_collected(
    escaped: Callable[[Path], BizHawkEmulator],
) -> None:
    """Issue 66: the collect loop crosses the broken bridge with the hookshot, has
    what is in Paradox Cave and Spiral Cave, and reads the tablet with the book."""
    seed = MOUNTAIN_SEED
    assert seed is not None
    emulator = escaped(seed)
    kit = _kit(seed)
    graph = kit.graph
    assert graph is not None
    # Test only: what opens the mountain, written into memory, with five hearts.
    owned = {"gloves": 1, "lamp": 1, "mirror": 2, "sword": 2, "bombs": 10}
    for name, count in {**owned, "hookshot": 1, "hammer": 1, "book": 1}.items():
        emulator.poke(mm.ENTRIES[name].address, bytes([count]))
    emulator.poke(mm.MAGIC.address, bytes([128]))
    for entry in (mm.MAX_HEALTH, mm.HEALTH):
        emulator.poke(entry.address, bytes([40]))
    step(emulator)
    locations = by_name(load_locations())
    places = {name: locations[name] for name in EAST}
    tools = ("ProgressiveGlove", "Lamp", "MagicMirror", "Hookshot", "Hammer", "BookOfMudora")
    start = (*START, *tools, "ProgressiveSword")
    targets = place_targets(places.values())
    work = Collecting(load_logic(), graph, targets, places, Progress("seed"), start=start)
    executor = pursue(emulator, Executor(collect(work), kit))
    assert executor.problem is None, executor.log
    assert [name for name in places if not places[name].collected(emulator)] == []
    if spoiler_for(seed).is_file():
        placement = read_seed(spoiler_for(seed), load_logic()).placement
        for name, got in work.progress.seen.items():
            assert ITEM_IDS[got] in ids_of(placement[name]), (name, got, placement[name])


SWUM = ("Zora's Ledge", "Waterfall Fairy - Left", "Waterfall Fairy - Right", "Hobo")
"""The checks across deep water."""

WALLED = ("Blind's Hideout - Top", "Kakariko Well - Top", "Chicken House")
"""Kakariko's checks behind cracked walls, one bomb each."""


def _walled(graph: WorldGraph | None, chosen: list[str]) -> Collecting:
    """A collect loop for the walled checks that writes down each target chosen."""
    locations = by_name(load_locations())
    assert graph is not None
    work = Collecting(
        load_logic(),
        graph,
        place_targets([locations[name] for name in WALLED]),
        {name: locations[name] for name in WALLED},
        Progress("seed"),
    )
    choosing = work.next

    def next_(look: Look) -> Option | None:
        best = choosing(look)
        if best is not None and (not chosen or chosen[-1] != best.target.name):
            chosen.append(best.target.name)
        return best

    work.next = next_  # type: ignore[method-assign]
    return work


def _supplied(emulator: BizHawkEmulator, bombs: int, rupees: int) -> None:
    # Test only: what Link holds is written into memory, as the escape might leave it.
    emulator.poke(mm.ENTRIES["bombs"].address, bytes([bombs]))
    emulator.poke(mm.RUPEES.address, rupees.to_bytes(2, "little"))
    emulator.poke(mm.RUPEES_SHOWN.address, rupees.to_bytes(2, "little"))
    step(emulator)


@pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")
def test_bombs_are_bought_for_kakarikos_walls_8_times_in_10(
    escaped: Callable[[Path], BizHawkEmulator], tmp_path: Path
) -> None:
    """Issue 62: with no bombs and 150 rupees, the loop buys ten bombs at
    Kakariko's shop and makes the three checks behind the cracked walls."""
    seed = GATE_SEED
    assert seed is not None
    emulator = escaped(seed)
    start = tmp_path / "escaped.State"
    emulator.save_state(start)
    kit = _kit(seed)
    wanted = bar(10, 8)
    failures: list[str] = []
    for run in range(wanted.runs):
        emulator.load_state(start)
        step(emulator, frames=1 + 7 * run)  # a little different each time
        _supplied(emulator, bombs=0, rupees=150)
        chosen: list[str] = []
        work = _walled(kit.graph, chosen)
        executor = pursue(emulator, Executor(collect(work), kit))
        missed = [name for name in WALLED if not work.locations[name].collected(emulator)]
        if executor.problem is not None or missed or chosen[:1] != [BOMBS.name]:
            failures.append(f"run {run}: {executor.problem}, missed {missed}, chose {chosen}")
    assert wanted.runs - len(failures) >= wanted.needed, failures


@pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")
def test_with_bombs_enough_link_does_not_go_to_the_shop(
    escaped: Callable[[Path], BizHawkEmulator],
) -> None:
    """Issue 62: with three bombs, one for each wall, no bombs are bought."""
    seed = GATE_SEED
    assert seed is not None
    emulator = escaped(seed)
    kit = _kit(seed)
    _supplied(emulator, bombs=3, rupees=150)
    chosen: list[str] = []
    work = _walled(kit.graph, chosen)
    executor = pursue(emulator, Executor(collect(work), kit))
    assert executor.problem is None, executor.log
    assert BOMBS.name not in chosen, chosen
    assert sorted(chosen) == sorted(WALLED), chosen


SOUTH = (
    "Floodgate Chest",
    "Sunken Treasure",
    "Mini Moldorm Cave - Far Left",
    "Mini Moldorm Cave - Left",
    "Mini Moldorm Cave - Right",
    "Mini Moldorm Cave - Far Right",
    "Mini Moldorm Cave - NPC",
    "Ice Rod Cave",
)


@pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")
def test_the_south_is_collected_the_dam_the_moldorms_cave_and_the_ice_rods(
    escaped: Callable[[Path], BizHawkEmulator],
) -> None:
    """Issue 45: south of Link's house, the dam's chest behind its blocks, the
    lever that drains the dam and what it uncovers; then the cave on the lake's
    south shore, bombed open, its four mini moldorms fought strip by strip, its
    four chests and the man in it; then the cave in the cliffs east of the lake."""
    seed = GATE_SEED
    assert seed is not None
    emulator = escaped(seed)
    kit = _kit(seed)
    graph = kit.graph
    assert graph is not None
    locations = by_name(load_locations())
    south = {name: locations[name] for name in SOUTH}
    work = Collecting(
        load_logic(),
        graph,
        [*place_targets(south.values()), *SWITCHES],
        south,
        Progress("seed"),
    )
    executor = pursue(emulator, Executor(collect(work), kit))
    assert executor.problem is None, executor.log
    seen = work.progress.seen
    assert set(seen) == set(SOUTH), seen
    assert all(location.collected(emulator) for location in south.values())
    if spoiler_for(seed).is_file():
        placement = read_seed(spoiler_for(seed), load_logic()).placement
        wrong = {
            name: (seen[name], placement[name])
            for name in seen
            if seen[name] != placement[name]
            and ITEM_IDS.get(seen[name]) not in ids_of(placement[name])
        }
        assert wrong == {}


_CELLS = 0x72  # the castle dungeon's first floor down, with its locked door 0


def _past_the_first_door(state: GameState, emulator: BizHawkEmulator) -> bool:
    """The first locked door is open for good and Link has left its room."""
    word = mm.ROOM_FLAGS.at(_CELLS)
    opened = word.decode(emulator.read(*word.range)) & 0x8000
    return bool(opened) and state.can_act and state.location.name != f"room {_CELLS:04X}"


@pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")
def test_a_collect_run_goes_on_after_dying_past_a_door_it_unlocked(
    on_seed: Callable[[Path], BizHawkEmulator],
    tmp_path: Path,
) -> None:
    """Issue 55: Link dies in the castle after the key of its first locked door
    was spent, and the file is saved with the door open. Played again, the run
    goes through the door with no key, and Zelda is taken to the sanctuary.

    It is issue 44's file saved partway through the escape, too: the console is
    reset before the run is played again, as if the power went, and the file
    starts Link in his uncle's passage with Zelda still in her cell."""
    seed = GATE_SEED
    assert seed is not None
    emulator = on_seed(seed)
    kit = _kit(seed)
    assert kit.graph is not None
    store = tmp_path / "progress.json"
    run = collecting(store, "seed")
    emulator.reset()
    executor = Executor(
        run.goal(kit.graph, Boot(), Finds(), Trace()), kit, lives=LIVES, replans=REPLANS
    )
    dying = False
    for frame in range(60_000):
        state = GameState.read(emulator)
        dying = dying or _past_the_first_door(state, emulator)
        if dying and not executor.deaths and state.link.health and frame % 60 == 0:
            # Test only: the game takes all his health, as a guard's hits might.
            emulator.poke(mm.DAMAGE_QUEUED.address, bytes([state.link.health]))
        if dying and executor.deaths and state.can_act:
            break
        buttons = executor.update(emulator)
        assert not executor.done, executor.problem
        step(emulator, buttons)
    else:
        pytest.fail("Link did not die past the first locked door in time")
    assert GameState.read(emulator).progress == 1
    kept = Progress.load(store, "seed")
    assert kept.slot is not None

    again = play(emulator, kit, collecting(store, "seed"))
    assert again.success, f"{again.problem} while: {' > '.join(again.failing)}"
    names = [goal for entry in again.log for goal in entry.get("goals", [])]
    assert f"go on collecting in file {kept.slot + 1}" in names
    assert GameState.read(emulator).progress == 2


@pytest.mark.skipif(not SEEDS, reason="no randomizer seeds in the seeds folder")
def test_once_zelda_is_rescued_link_restarts_at_his_house_or_the_sanctuary(
    escaped: Callable[[Path], BizHawkEmulator],
) -> None:
    """Issue 44: once Zelda is in the sanctuary and nobody follows Link, the
    quick way back to his house or to the sanctuary is to save and quit and
    load the file again. The route takes it, and Link starts where it chose."""
    seed = GATE_SEED
    assert seed is not None
    emulator = escaped(seed)
    kit = _kit(seed)
    graph = kit.graph
    assert graph is not None
    assert {"zelda_rescued", "no_follower"} <= having(GameState.read(emulator))
    for region, place in (("links_house", "room 0104"), ("sanctuary", "room 0012")):
        state = GameState.read(emulator)
        look = Look(emulator, state, kit.tiles.update(emulator, state), kit)
        assert look.region is not None and look.region != region
        route = graph.route(look.region, region, look.held, keys=look.keys)
        assert isinstance(route, Plan) and [edge.restarts for edge in route.edges] == [True]
        executor = pursue(emulator, Executor(go_to(graph, region), kit))
        assert executor.problem is None, executor.log
        assert executor.frames < 1500, executor.frames  # the walk is thousands
        after = GameState.read(emulator)
        assert after.location.name == place and after.can_act
        assert after.progress == mm.PROGRESS_ZELDA_RESCUED
