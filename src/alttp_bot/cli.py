"""Command line entry point. Subcommands are added as the bot grows."""

import argparse
import itertools
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from alttp_bot import __version__
from alttp_bot.benchmark import format_results, run_benchmark
from alttp_bot.bridge import BridgeError
from alttp_bot.config import Config, ConfigError, load_config
from alttp_bot.emulator import BizHawkEmulator, EmulatorError, Recording
from alttp_bot.harness import RunResult, run_scenario
from alttp_bot.launcher import SNES_CORE, LaunchError, connect
from alttp_bot.newgame import LINKS_HOUSE, LINKS_HOUSE_DESCRIPTION, start_new_game
from alttp_bot.replay import Replay, ReplayError, start_replay, wram_sha256
from alttp_bot.rom import TARGET_NAME, RomError, verify_rom
from alttp_bot.scenarios import SCENARIOS
from alttp_bot.states import StateError, StateLibrary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="alttp-bot",
        description="A bot that plays The Legend of Zelda: A Link to the Past.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--config", type=Path, metavar="PATH", help="config file (default: ./config.toml)"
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
    load = state_commands.add_parser("load", help="put BizHawk into a named state")
    load.add_argument("name")
    state_commands.add_parser(
        "new-game", help=f"play a new game to the first controllable frame; save as {LINKS_HOUSE}"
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

    replay = commands.add_parser("replay", help="play a saved replay and check it reproduces")
    replay.add_argument("file", type=Path)
    replay.add_argument(
        "--dump", type=Path, metavar="PATH", help="also record memory to a file for FakeEmulator"
    )
    replay.add_argument(
        "--dump-frames", type=int, default=600, help="frames to record with --dump (default: 600)"
    )
    return parser


def _verify_rom(args: argparse.Namespace) -> int:
    path = args.path or load_config(args.config).rom_path
    info = verify_rom(path)
    print(f"OK: {info.path.name} is {TARGET_NAME}.")
    if info.has_copier_header:
        print("Note: the file has a 512-byte copier header, which was ignored for the check.")
    return 0


def _launch(args: argparse.Namespace) -> int:
    config = load_config(args.config)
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
    with BizHawkEmulator.open(load_config(args.config)) as emulator:
        print(format_results(run_benchmark(emulator, frames=args.frames)))
    return 0


def _fast_emulator(config: Config) -> BizHawkEmulator:
    emulator = BizHawkEmulator.open(config)
    emulator.set_speed(6400)
    return emulator


def _state(args: argparse.Namespace) -> int:
    config = load_config(args.config)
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
    if args.action == "load":
        library.path(args.name)  # fail before starting BizHawk if the state is missing
    with _fast_emulator(config) as emulator:
        try:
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
    config = load_config(args.config)
    library = StateLibrary(config.states_dir)
    if scenario.state != LINKS_HOUSE:
        library.path(scenario.state)  # fail before starting BizHawk if the state is missing
    with _fast_emulator(config) as emulator:
        try:
            if scenario.state not in library:
                print(
                    f"Savestate {LINKS_HOUSE} does not exist yet; playing a new game to make it..."
                )
                start_new_game(emulator)
                library.save(emulator, LINKS_HOUSE, LINKS_HOUSE_DESCRIPTION)
            report = run_scenario(emulator, library, scenario, args.repeat, _print_result)
        finally:
            emulator.set_speed(100)
    print(report.summary())
    folder = config.runs_dir / f"{scenario.name}-{datetime.now():%Y%m%d-%H%M%S}"
    saved = report.save_replays(folder, failures_only=not args.save_all)
    if saved:
        print(f"Saved {len(saved)} replay(s) to {folder}")
    return 0


def _replay(args: argparse.Namespace) -> int:
    replay = Replay.load(args.file)
    config = load_config(args.config)
    library = StateLibrary(config.states_dir)
    inputs = list(replay.per_frame())
    with _fast_emulator(config) as emulator:
        try:
            start_replay(emulator, library, replay)
            dumped = 0
            if args.dump:
                dumped = max(0, min(args.dump_frames, len(inputs)))
                args.dump.parent.mkdir(parents=True, exist_ok=True)
                Recording.capture(emulator, inputs[:dumped]).save(args.dump)
                print(f"Recorded memory for the first {dumped} frames to {args.dump}")
            for buttons, group in itertools.groupby(inputs[dumped:]):
                emulator.step(buttons, len(list(group)))
            matches = wram_sha256(emulator) == replay.final_wram_sha256
        finally:
            emulator.set_speed(100)
    what = f"{replay.scenario or 'replay'} from {replay.state}, {replay.frames} frames"
    if not matches:
        print(f"error: {what}: ended in a different state from the original run", file=sys.stderr)
        return 1
    print(f"{what}: reproduced exactly. BizHawk is left at the end of the run.")
    return 0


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
        if args.command == "scenario":
            return _scenario(args)
        if args.command == "replay":
            return _replay(args)
    except (
        ConfigError,
        RomError,
        LaunchError,
        BridgeError,
        EmulatorError,
        StateError,
        ReplayError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    parser.print_help()
    return 0
