"""Command line entry point. Subcommands are added as the bot grows."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from alttp_bot import __version__
from alttp_bot.benchmark import format_results, run_benchmark
from alttp_bot.bridge import BridgeError
from alttp_bot.config import ConfigError, load_config
from alttp_bot.emulator import BizHawkEmulator, EmulatorError
from alttp_bot.launcher import SNES_CORE, LaunchError, connect
from alttp_bot.rom import TARGET_NAME, RomError, verify_rom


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
    except (ConfigError, RomError, LaunchError, BridgeError, EmulatorError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    parser.print_help()
    return 0
