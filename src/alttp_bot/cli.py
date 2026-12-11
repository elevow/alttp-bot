"""Command line entry point. Subcommands are added as the bot grows."""

import argparse
import dataclasses
import itertools
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from alttp_bot import __version__
from alttp_bot.benchmark import format_results, run_benchmark
from alttp_bot.bridge import BridgeError
from alttp_bot.capture import save_gif
from alttp_bot.collect import Progress
from alttp_bot.config import Config, ConfigError, load_config
from alttp_bot.emulator import BizHawkEmulator, Button, EmulatorError, Recording
from alttp_bot.fixtures import FixtureError, build_fixtures
from alttp_bot.fullrun import RUNS, Report, collecting, play
from alttp_bot.gamestate import GameState
from alttp_bot.goals import Kit
from alttp_bot.harness import RunResult, draw_surroundings, run_scenario
from alttp_bot.journey import EdgeCheck, Verdict, validate
from alttp_bot.launcher import SNES_CORE, LaunchError, connect
from alttp_bot.locations import against_spoiler, load_locations, read_spoiler, spoiler_for
from alttp_bot.memory_map import ENTRIES, markdown_table
from alttp_bot.newgame import LINKS_HOUSE, LINKS_HOUSE_DESCRIPTION, start_new_game
from alttp_bot.opening import play_opening
from alttp_bot.overlay import (
    SCREEN_HEIGHT,
    SCREEN_WIDTH,
    Overlay,
    draw_world,
    parse_layers,
)
from alttp_bot.replay import POWER_ON, Replay, ReplayError, start_replay, wram_sha256
from alttp_bot.rom import RomError, inspect_rom, verify_rom
from alttp_bot.romrules import read_rules
from alttp_bot.rooms import read_dungeon_items, read_room
from alttp_bot.runlog import (
    Entry,
    LogError,
    entry_at,
    format_log,
    log_path_for,
    read_log,
    write_log,
)
from alttp_bot.scenarios import SCENARIOS
from alttp_bot.states import StateError, StateLibrary
from alttp_bot.tiles import LOWER, UPPER, OverworldTables, TileReader, read_grid
from alttp_bot.transitions import Entrances
from alttp_bot.verify_memory import format_checks, verify_memory
from alttp_bot.world import Blocked, GraphError, load_graph, need_text


class UsageError(Exception):
    """A command-line argument does not make sense."""


def _layers(text: str | None) -> frozenset[str]:
    try:
        return parse_layers(text) if text else frozenset()
    except ValueError as exc:
        raise UsageError(str(exc)) from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="alttp-bot",
        description="A bot that plays The Legend of Zelda: A Link to the Past.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--config", type=Path, metavar="PATH", help="config file (default: ./config.toml)"
    )
    parser.add_argument(
        "--rom",
        type=Path,
        metavar="PATH",
        help="play this ROM, such as a randomizer seed, in place of the config file's",
    )
    commands = parser.add_subparsers(dest="command", metavar="<command>")

    verify = commands.add_parser(
        "verify-rom", help="check that a ROM is the revision the bot needs"
    )
    verify.add_argument(
        "path", type=Path, nargs="?", help="ROM file (default: the ROM named in the config file)"
    )

    start = commands.add_parser(
        "launch", help="start BizHawk with the ROM and the Lua bridge, if not already running"
    )
    start.add_argument(
        "--timeout", type=float, default=120.0, help="seconds to wait for BizHawk to start"
    )
    start.add_argument("--skip-verify", action="store_true", help="do not check the ROM first")

    bench = commands.add_parser("benchmark", help="measure how fast the emulator can be stepped")
    bench.add_argument("--frames", type=int, default=600, help="frames per measurement")

    state = commands.add_parser("state", help="manage the library of named savestates")
    state_commands = state.add_subparsers(dest="action", metavar="<action>", required=True)
    state_commands.add_parser("list", help="show the savestates in the library")
    save = state_commands.add_parser("save", help="save BizHawk's current state under a name")
    save.add_argument("name")
    save.add_argument("--description", default="", help="what this state is, for the manifest")
    show = state_commands.add_parser(
        "show", help="print what the bot reads from the game, now or in a named state"
    )
    show.add_argument(
        "name", nargs="?", help="a savestate to load first; default: the game as it is"
    )
    show.add_argument(
        "--tiles", action="store_true", help="also print the tiles in the picture as text"
    )
    show.add_argument(
        "--room", action="store_true", help="also list the room's doors, chests and pots"
    )
    build = state_commands.add_parser(
        "build", help="make the fixture savestates by replaying the recorded routes"
    )
    build.add_argument("--force", action="store_true", help="make them all again")
    load = state_commands.add_parser("load", help="put BizHawk into a named state")
    load.add_argument("name")
    state_commands.add_parser(
        "new-game", help=f"play a new game to the first controllable frame; save as {LINKS_HOUSE}"
    )

    memory = commands.add_parser("memory", help="show or check the map of game memory")
    memory_commands = memory.add_subparsers(dest="action", metavar="<action>", required=True)
    listing = memory_commands.add_parser("list", help="show every address the bot knows")
    listing.add_argument("--markdown", action="store_true", help="print the table used in the docs")
    memory_commands.add_parser(
        "verify", help="check the map against the real game, from the links_house savestate"
    )

    scenario = commands.add_parser("scenario", help="run a behaviour against a savestate")
    scenario_commands = scenario.add_subparsers(dest="action", metavar="<action>", required=True)
    scenario_commands.add_parser("list", help="show the scenarios")
    run = scenario_commands.add_parser("run", help="run a scenario and report its success rate")
    run.add_argument("name")
    run.add_argument("--repeat", type=int, default=1, help="number of attempts (default: 1)")
    run.add_argument(
        "--save-all", action="store_true", help="save a replay of every attempt, not just failures"
    )
    _add_viewing_options(run)

    opening = commands.add_parser(
        "opening",
        help="play from power-on to the first sword, in a new file",
        description="Reset the console, make a new file in the first empty one, sit through "
        "the opening and look for a sword. No file is erased: with all three in use it stops.",
    )
    opening.add_argument(
        "--speed", type=int, default=6400, metavar="PERCENT", help="100 is real time"
    )

    whole = commands.add_parser(
        "run",
        help="play a whole run from power-on, with no savestate",
        description="Reset the console and play from power-on, in a new file in the first "
        "empty one. Before each run the save data is put back as it was found, and after the "
        "last it is left as it was found: the files the runs made are not kept.",
    )
    whole.add_argument("name", help=f"the run: {', '.join(RUNS)}")
    whole.add_argument("--repeat", type=int, default=1, help="number of runs (default: 1)")
    whole.add_argument(
        "--save-all", action="store_true", help="save a replay of every run, not just failures"
    )
    _add_viewing_options(whole)

    gather = commands.add_parser(
        "collect",
        help="play a seed with the collect loop, keeping what it learns to go on after a crash",
        description="Play from power-on with the collect loop: the sword, then every check "
        "the item logic and the world graph allow, until none is left. What each check "
        "showed is kept in the runs folder, under progress/, after every check, with the "
        "file the run plays in. Run it again and it goes on in that file; the game's own "
        "save data says what Link still has. Unlike `run`, the save data is kept.",
    )
    gather.add_argument(
        "--fresh", action="store_true", help="forget what was kept and start in a new file"
    )
    _add_viewing_options(gather)

    graph = commands.add_parser("graph", help="show, plan across or check the world graph")
    graph.add_argument(
        "--file", type=Path, metavar="PATH", help="a graph file other than the bot's"
    )
    graph_commands = graph.add_subparsers(dest="action", metavar="<action>", required=True)
    graph_commands.add_parser("list", help="show the regions and the edges between them")
    route = graph_commands.add_parser("route", help="plan a route from one region to another")
    route.add_argument("start", metavar="FROM")
    route.add_argument("goal", metavar="TO")
    route.add_argument(
        "--have", default="", metavar="NAMES", help="what Link has, as names with commas between"
    )
    route.add_argument(
        "--vanilla",
        action="store_true",
        help="count on what the unrandomized game gives Link on the way",
    )
    check = graph_commands.add_parser(
        "validate", help="walk every edge in the game from the savestates and flag broken ones"
    )
    check.add_argument("--only", metavar="TEXT", help="only edges whose description contains this")

    replay = commands.add_parser("replay", help="play a saved replay and check it reproduces")
    replay.add_argument("file", type=Path)
    replay.add_argument(
        "--dump", type=Path, metavar="PATH", help="also record memory to a file for FakeEmulator"
    )
    replay.add_argument(
        "--dump-frames", type=int, default=600, help="frames to record with --dump (default: 600)"
    )
    stop = replay.add_mutually_exclusive_group()
    stop.add_argument(
        "--to-line", type=int, metavar="N", help="stop at the moment of line N of the run's log"
    )
    stop.add_argument(
        "--to-frame", type=int, metavar="I", help="stop after I frames of the replay (a log's `i`)"
    )
    replay.add_argument("--gif", type=Path, metavar="PATH", help="save the run as an animated GIF")
    replay.add_argument(
        "--gif-every", type=int, default=4, metavar="N", help="GIF: one picture per N frames (4)"
    )
    _add_viewing_options(replay)

    log = commands.add_parser("log", help="print a run's log as a readable timeline")
    log.add_argument("file", type=Path, help="a .log.jsonl file, or the replay it belongs to")
    log.add_argument("--all", action="store_true", help="show every line, not just the changes")
    return parser


def _add_viewing_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--overlay",
        nargs="?",
        const="all",
        metavar="LAYERS",
        help="draw what the bot is thinking on the game picture; optionally a comma-separated "
        "list of layers: goals, path, target, hitboxes, collision (default: all)",
    )
    command.add_argument(
        "--speed",
        type=int,
        default=6400,
        metavar="PERCENT",
        help="100 is real time (default: 6400)",
    )


def _config(args: argparse.Namespace) -> Config:
    """The config file's settings, with the ROM given by --rom if there is one."""
    config = load_config(args.config)
    if args.rom is not None:
        config = dataclasses.replace(config, rom_path=args.rom.resolve())
    return config


def _library(config: Config) -> StateLibrary:
    """The savestates for the configured ROM. A savestate belongs to the ROM it was made
    on, so a randomizer seed keeps its own under `seeds/` in the states folder."""
    info = inspect_rom(config.rom_path)
    if info.is_randomizer:
        return StateLibrary(config.states_dir / "seeds" / info.sha1[:12])
    return StateLibrary(config.states_dir)


def _verify_rom(args: argparse.Namespace) -> int:
    path = args.path or _config(args).rom_path
    info = verify_rom(path)
    print(f"OK: {info.path.name} is {info.kind}.")
    if info.has_copier_header:
        print("Note: the file has a 512-byte copier header, which was ignored for the check.")
    return 0


def _launch(args: argparse.Namespace) -> int:
    config = _config(args)
    if not args.skip_verify:
        verify_rom(config.rom_path)
    with connect(config, launch_timeout=args.timeout) as bridge:
        fields = bridge.hello.fields
    print(f"BizHawk is running and the bridge connected on {config.host}:{config.port}.")
    for key, value in fields.items():
        print(f"  {key}: {value}")
    print("It is paused, waiting for a bot to connect.")
    core = fields.get("core")
    if core != SNES_CORE:
        print(
            f"warning: BizHawk reports SNES core {core!r}; expected {SNES_CORE!r}.", file=sys.stderr
        )
    return 0


def _benchmark(args: argparse.Namespace) -> int:
    with BizHawkEmulator.open(_config(args)) as emulator:
        print(format_results(run_benchmark(emulator, frames=args.frames)))
    return 0


def _fast_emulator(config: Config, speed: int = 6400) -> BizHawkEmulator:
    emulator = BizHawkEmulator.open(config)
    emulator.set_speed(speed)
    return emulator


def _opening(args: argparse.Namespace) -> int:
    config = _config(args)
    rom = config.rom_path
    graph = load_graph(rules=read_rules(rom))
    kit = Kit(TileReader(OverworldTables.load(rom)), graph, Entrances.load(rom))
    with _fast_emulator(config, args.speed) as emulator:
        try:
            print("Playing from power-on...")
            played = play_opening(emulator, kit)
        finally:
            emulator.set_speed(100)
    for frame, kind, text in played.executor.log:
        print(f"{frame:>7}  {kind:<12} {text}")
    for found in played.finds.made:
        print(f"Found  {found}")
    if played.problem is not None:
        print(f"Failed: {played.problem}", file=sys.stderr)
        return 1
    slot = played.boot.slot
    assert slot is not None
    print(f"Done in {played.executor.frames} frames, in file {slot + 1}.")
    return 0


def _overlay(emulator: BizHawkEmulator, layers: frozenset[str]) -> Overlay:
    return Overlay(emulator.bridge, layers) if layers else Overlay()


def _tile_reader(config: Config, layers: frozenset[str]) -> TileReader | None:
    """A reader of the ground, if the tiles or the room's objects are going to be drawn."""
    if not layers & {"collision", "hitboxes"}:
        return None
    return TileReader(OverworldTables.load(config.rom_path))


def _tile_picture(emulator: BizHawkEmulator, config: Config, state: GameState) -> str:
    if not state.in_play:
        return "tiles    none: the game is not showing a room or the overworld"
    grid = read_grid(emulator, state, OverworldTables.load(config.rom_path))
    view = (*state.camera, SCREEN_WIDTH, SCREEN_HEIGHT)
    layer = LOWER if state.is_indoors and state.link.layer else UPPER
    name = "lower" if layer == LOWER else "upper"
    title = f"tiles    the {name} layer" if state.is_indoors else "tiles"
    return f"{title}, 8 pixels a character:\n{grid.render(layer, view)}"


def _room_listing(emulator: BizHawkEmulator, state: GameState) -> str:
    if not (state.in_play and state.is_indoors):
        return "room     none: Link is not in an indoor room"
    room = read_room(emulator, state, read_grid(emulator, state))
    lines = [room.describe()]
    if state.location.dungeon is not None:
        held = read_dungeon_items(emulator, state.location.dungeon)
        owned = [
            name
            for name, has in (
                ("big key", held.big_key),
                ("map", held.map),
                ("compass", held.compass),
            )
            if has
        ]
        lines.append(
            f"dungeon  {held.small_keys} small keys, " + (", ".join(owned) or "nothing else")
        )
    return "\n".join(lines)


def _state(args: argparse.Namespace) -> int:
    config = _config(args)
    library = StateLibrary(config.states_dir)
    if args.action == "list":
        entries = library.entries()
        if not entries:
            print(
                f"No savestates in {library.root}. Make the first with `alttp-bot state new-game`."
            )
        for entry in entries:
            print(f"{entry.name:<24} frame {entry.frame:<8} {entry.description}")
        return 0
    if args.action == "load" or (args.action == "show" and args.name):
        library.path(args.name)  # fail before starting BizHawk if the state is missing
    with _fast_emulator(config) as emulator:
        try:
            if args.action == "show":
                if args.name:
                    library.load(emulator, args.name)
                shown = GameState.read(emulator)
                print(shown.describe())
                if args.tiles:
                    print(_tile_picture(emulator, config, shown))
                if args.room:
                    print(_room_listing(emulator, shown))
                return 0
            if args.action == "build":
                made = build_fixtures(emulator, library, args.force)
                print(f"Made {', '.join(made)}." if made else "Every fixture is already there.")
                return 0
            if args.action == "load":
                entry = library.load(emulator, args.name)
                print(f"Loaded {entry.name} (frame {entry.frame}).")
                return 0
            if args.action == "new-game":
                print("Playing from power-on to Link's house...")
                start_new_game(emulator)
                entry = library.save(emulator, LINKS_HOUSE, LINKS_HOUSE_DESCRIPTION)
            else:
                entry = library.save(emulator, args.name, args.description)
        finally:
            emulator.set_speed(100)
    print(f"Saved {entry.name} (frame {entry.frame}) to {library.root / entry.file}")
    return 0


def _memory(args: argparse.Namespace) -> int:
    if args.action == "list":
        if args.markdown:
            print(markdown_table())
            return 0
        for entry in sorted(ENTRIES.values(), key=lambda e: (e.address, -e.count)):
            size = f"{entry.count}x{entry.size}" if entry.count > 1 else str(entry.size)
            mark = "verified" if entry.verified else "-"
            print(f"${entry.address:06X} {size:>5}  {entry.name:<18} {mark:<9} {entry.meaning}")
        return 0
    config = _config(args)
    library = _library(config)
    with _fast_emulator(config) as emulator:
        # A new game makes a file, and a savestate carries the save data it was made
        # with. The save data is left as it was found.
        found = emulator.read_save()
        try:
            if LINKS_HOUSE not in library:
                print(
                    f"Savestate {LINKS_HOUSE} does not exist yet for this ROM; "
                    "playing a new game..."
                )
                start_new_game(emulator)
                library.save(emulator, LINKS_HOUSE, LINKS_HOUSE_DESCRIPTION)
            seed = inspect_rom(config.rom_path).is_randomizer
            checks = verify_memory(emulator, library, vanilla=not seed)
        finally:
            emulator.write_save(found)
    print(format_checks(checks))
    if seed:
        print(
            "On a randomizer seed only the checks from Link's house are run: the rest start "
            "from checkpoints whose routes were recorded on the unrandomized game."
        )
    return 0 if all(check.ok for check in checks) else 1


def _print_result(result: RunResult) -> None:
    outcome = "ok  " if result.success else "FAIL"
    note = f"  {result.replay.note}" if result.replay.note else ""
    print(f"  {result.index + 1:>3}  {outcome}  {result.frames:>6} frames{note}", flush=True)


def _scenario(args: argparse.Namespace) -> int:
    if args.action == "list":
        for scenario in SCENARIOS.values():
            print(f"{scenario.name:<24} from {scenario.state:<20} {scenario.description}")
        return 0
    if args.name not in SCENARIOS:
        known = ", ".join(sorted(SCENARIOS))
        print(f"error: no scenario named '{args.name}' (have: {known})", file=sys.stderr)
        return 1
    if args.repeat < 1:
        print("error: --repeat must be at least 1", file=sys.stderr)
        return 1
    scenario = SCENARIOS[args.name]
    config = _config(args)
    library = StateLibrary(config.states_dir)
    if scenario.state != LINKS_HOUSE:
        library.path(scenario.state)  # fail before starting BizHawk if the state is missing
    layers = _layers(args.overlay)
    with _fast_emulator(config, args.speed) as emulator:
        try:
            if scenario.state not in library:
                print(
                    f"Savestate {LINKS_HOUSE} does not exist yet; playing a new game to make it..."
                )
                start_new_game(emulator)
                library.save(emulator, LINKS_HOUSE, LINKS_HOUSE_DESCRIPTION)
            overlay = _overlay(emulator, layers)
            report = run_scenario(
                emulator,
                library,
                scenario,
                args.repeat,
                _print_result,
                overlay,
                _tile_reader(config, overlay.layers),
            )
        finally:
            emulator.set_speed(100)
    print(report.summary())
    folder = config.runs_dir / f"{scenario.name}-{datetime.now():%Y%m%d-%H%M%S}"
    saved = report.save_replays(folder, failures_only=not args.save_all)
    if saved:
        print(f"Saved {len(saved)} replay(s), each with its log, to {folder}")
        print(f"Read a log with: alttp-bot log {saved[0]}")
    return 0


def _run(args: argparse.Namespace) -> int:
    if args.name not in RUNS:
        print(f"error: no run named '{args.name}' (have: {', '.join(RUNS)})", file=sys.stderr)
        return 1
    if args.repeat < 1:
        print("error: --repeat must be at least 1", file=sys.stderr)
        return 1
    run = RUNS[args.name]
    config = _config(args)
    rom = config.rom_path
    graph = load_graph(rules=read_rules(rom))
    kit = Kit(TileReader(OverworldTables.load(rom)), graph, Entrances.load(rom))
    folder = config.runs_dir / f"{run.name}-{datetime.now():%Y%m%d-%H%M%S}"
    report = Report(run)
    # A seed with its spoiler log beside it: each run's checks are set beside the log.
    spoiler = read_spoiler(spoiler_for(rom)) if spoiler_for(rom).is_file() else None
    locations = load_locations()
    saved: list[Path] = []
    with _fast_emulator(config, args.speed) as emulator:
        found = emulator.read_save()
        overlay = _overlay(emulator, _layers(args.overlay))
        try:
            for index in range(args.repeat):
                emulator.write_save(found)
                outcome = play(emulator, kit, run, index, overlay)
                report.outcomes.append(outcome)
                print(outcome.line(), flush=True)
                if spoiler is not None:
                    for compared in against_spoiler(outcome.finds, locations, graph, spoiler):
                        print(f"       {compared}", flush=True)
                if args.save_all or not outcome.success:
                    word = "ok" if outcome.success else "fail"
                    path = folder / f"{run.name}-{index:03d}-{word}.replay.json"
                    outcome.replay.save(path)
                    write_log(log_path_for(path), outcome.log)
                    saved.append(path)
        finally:
            emulator.write_save(found)
            emulator.set_speed(100)
    summary = report.summary()
    print(summary)
    folder.mkdir(parents=True, exist_ok=True)
    lines = [outcome.line() for outcome in report.outcomes]
    (folder / "summary.txt").write_text("\n".join([*lines, summary, ""]), encoding="utf-8")
    print(f"Wrote the summary to {folder / 'summary.txt'}")
    if saved:
        print(f"Saved {len(saved)} replay(s), each with its log, to {folder}")
        print(f"Read a log with: alttp-bot log {saved[0]}")
    return 0 if all(outcome.success for outcome in report.outcomes) else 1


def progress_path(config: Config, rom: Path) -> tuple[Path, str]:
    """Where the collect loop keeps what it knows of a ROM, and the ROM's name for it."""
    seed = inspect_rom(rom).sha1[:12]
    return config.runs_dir / "progress" / f"{seed}.json", seed


def _collect(args: argparse.Namespace) -> int:
    config = _config(args)
    rom = config.rom_path
    graph = load_graph(rules=read_rules(rom))
    kit = Kit(TileReader(OverworldTables.load(rom)), graph, Entrances.load(rom))
    store, seed = progress_path(config, rom)
    run = collecting(store, seed, fresh=args.fresh)
    spoiler = read_spoiler(spoiler_for(rom)) if spoiler_for(rom).is_file() else None
    with _fast_emulator(config, args.speed) as emulator:
        overlay = _overlay(emulator, _layers(args.overlay))
        try:
            outcome = play(emulator, kit, run, 0, overlay)
        finally:
            emulator.set_speed(100)
    print(outcome.line())
    if spoiler is not None:
        for compared in against_spoiler(outcome.finds, load_locations(), graph, spoiler):
            print(f"       {compared}")
    progress = Progress.load(store, seed)
    where = "no file yet" if progress.slot is None else f"file {progress.slot + 1}"
    print(f"Kept what {len(progress.seen)} places hold, and {where}, in {store}")
    path = config.runs_dir / f"collect-{datetime.now():%Y%m%d-%H%M%S}" / "collect.replay.json"
    outcome.replay.save(path)
    write_log(log_path_for(path), outcome.log)
    print(f"Read the log with: alttp-bot log {path}")
    return 0 if outcome.success else 1


def _play(emulator: BizHawkEmulator, inputs: Sequence[Button]) -> None:
    for buttons, group in itertools.groupby(inputs):
        emulator.step(buttons, len(list(group)))


def _describe(entry: Entry) -> str:
    state = entry["state"]
    plan = " > ".join(entry["goals"])
    if entry["decision"]:
        plan = f"{plan} | {entry['decision']}" if plan else entry["decision"]
    return f"{state['place']} at ({state['x']},{state['y']}), health {state['health']}: {plan}"


def _replay(args: argparse.Namespace) -> int:
    replay = Replay.load(args.file)
    log_path = log_path_for(args.file)
    entries = read_log(log_path) if log_path.is_file() else []
    inputs = list(replay.per_frame())

    stop = len(inputs)
    if args.to_line is not None:
        if not entries:
            raise LogError(f"--to-line needs the run's log, and {log_path} does not exist")
        if not 1 <= args.to_line <= len(entries):
            raise LogError(f"{log_path} has lines 1 to {len(entries)}, not {args.to_line}")
        stop = entries[args.to_line - 1]["i"]
    elif args.to_frame is not None:
        stop = max(0, min(args.to_frame, len(inputs)))
    if args.gif and args.gif_every < 1:
        print("error: --gif-every must be at least 1", file=sys.stderr)
        return 1
    layers = _layers(args.overlay)

    config = _config(args)
    library = StateLibrary(config.states_dir)
    pictures: list[bytes] = []
    with _fast_emulator(config, args.speed) as emulator:
        overlay = _overlay(emulator, layers)
        tiles = _tile_reader(config, overlay.layers)

        def show(position: int) -> None:
            if not overlay.active:
                return
            entry = entry_at(entries, position)
            if entry:
                overlay.hud(entry["goals"], entry["decision"], entry["buttons"])
            now = GameState.read(emulator)
            draw_surroundings(overlay, emulator, now, tiles)
            draw_world(overlay, now)
            overlay.flush()

        def picture() -> None:
            if args.gif:
                pictures.append(emulator.screenshot(overlay=overlay.active))

        # A replay from power-on puts back the save data it started with, and the
        # game writes its file as it plays. The save data is left as it was found.
        found = emulator.read_save() if replay.state == POWER_ON else None
        try:
            start_replay(emulator, library, replay)
            position = 0
            if args.dump:
                position = max(0, min(args.dump_frames, stop))
                args.dump.parent.mkdir(parents=True, exist_ok=True)
                Recording.capture(emulator, inputs[:position]).save(args.dump)
                print(f"Recorded memory for the first {position} frames to {args.dump}")
            # Stop wherever there is something to draw or a picture to take.
            stops = {stop}
            if overlay.active:
                stops |= {entry["i"] for entry in entries}
            if args.gif:
                stops |= set(range(0, stop, args.gif_every))
            show(position)
            picture()
            for target in sorted(point for point in stops if position < point <= stop):
                _play(emulator, inputs[position:target])
                position = target
                show(position)
                if position % args.gif_every == 0 or position == stop:
                    picture()
            matches = wram_sha256(emulator) == replay.final_wram_sha256
        finally:
            if found is not None:
                emulator.write_save(found)
            emulator.set_speed(100)

    if args.gif:
        save_gif(pictures, args.gif, args.gif_every)
        print(f"Saved {len(pictures)} pictures to {args.gif}")
    what = f"{replay.scenario or 'replay'} from {replay.state}"
    if stop < len(inputs):
        print(f"{what}: stopped after {stop} of {len(inputs)} frames. BizHawk is left there.")
        entry = entry_at(entries, stop)
        if entry:
            print(f"  {_describe(entry)}")
        return 0
    if not matches:
        print(
            f"error: {what}, {len(inputs)} frames: ended in a different state from the original",
            file=sys.stderr,
        )
        return 1
    print(
        f"{what}, {len(inputs)} frames: reproduced exactly. BizHawk is left at the end of the run."
    )
    return 0


def _log(args: argparse.Namespace) -> int:
    is_replay = args.file.name.endswith(".replay.json")
    path = log_path_for(args.file) if is_replay else args.file
    entries = read_log(path)
    print(format_log(entries, everything=args.all))
    replay = path.with_name(path.name.removesuffix(".log.jsonl") + ".replay.json")
    if replay.is_file():
        print("\nThe first column is the log line. To see one in the game:")
        print(f"  alttp-bot replay {replay} --to-line <line>")
    return 0


def _graph(args: argparse.Namespace) -> int:
    graph = load_graph(args.file)
    if args.action == "list":
        for region in graph.regions.values():
            print(f"{region.key:<20} {region.place:<13} {region.name}")
            for edge in graph.out_of(region.key):
                needs = [need_text(need) for need in edge.needs]
                mark = "ok" if edge.checked else "  "
                how = str(edge).split(" by ")[1]
                wants = f"  needs {', '.join(needs)}" if needs else ""
                print(f"    {mark} -> {edge.target:<20} by {how}{wants}")
        checked = sum(edge.checked for edge in graph.edges)
        print(f"{len(graph.regions)} regions, {len(graph.edges)} edges, {checked} of them checked")
        for problem in graph.problems():
            print(f"problem: {problem}")
        return 0
    if args.action == "route":
        have = [name.strip() for name in args.have.split(",") if name.strip()]
        plan = graph.route(args.start, args.goal, have, vanilla=args.vanilla)
        if isinstance(plan, Blocked):
            print(plan)
            return 1
        print(plan.describe(graph))
        return 0
    config = _config(args)
    library = StateLibrary(config.states_dir)
    only = None if args.only is None else (lambda edge: args.only in str(edge))

    def show(check: EdgeCheck) -> None:
        print(check, flush=True)

    with _fast_emulator(config) as emulator:
        tiles = TileReader(OverworldTables.load(config.rom_path))
        entrances = Entrances.load(config.rom_path)
        checks, wrong = validate(emulator, library, graph, tiles, entrances, only=only, report=show)
    counts = {verdict: sum(check.verdict is verdict for check in checks) for verdict in Verdict}
    print(
        f"{counts[Verdict.OK]} ok, {counts[Verdict.BROKEN]} broken, "
        f"{counts[Verdict.NOT_TRIED]} not tried"
    )
    for problem in wrong:
        print(f"problem: {problem}")
    stale = [
        check.edge
        for check in checks
        if (check.verdict is Verdict.OK) != check.edge.checked
        and check.verdict is not Verdict.BROKEN
    ]
    for edge in stale:
        claim = "is marked checked but was not tried" if edge.checked else "passed: mark it checked"
        print(f"note: {edge} {claim}")
    return 1 if counts[Verdict.BROKEN] or wrong else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "verify-rom":
            return _verify_rom(args)
        if args.command == "launch":
            return _launch(args)
        if args.command == "benchmark":
            return _benchmark(args)
        if args.command == "state":
            return _state(args)
        if args.command == "memory":
            return _memory(args)
        if args.command == "scenario":
            return _scenario(args)
        if args.command == "opening":
            return _opening(args)
        if args.command == "run":
            return _run(args)
        if args.command == "collect":
            return _collect(args)
        if args.command == "graph":
            return _graph(args)
        if args.command == "replay":
            return _replay(args)
        if args.command == "log":
            return _log(args)
    except (
        ConfigError,
        RomError,
        LaunchError,
        BridgeError,
        EmulatorError,
        StateError,
        FixtureError,
        ReplayError,
        LogError,
        GraphError,
        UsageError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    parser.print_help()
    return 0
