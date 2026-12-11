"""Start BizHawk with the ROM and the Lua bridge, or attach to one that is already running."""

import hashlib
import json
import subprocess
import sys
from importlib.resources import as_file, files
from pathlib import Path

from alttp_bot.bridge import Bridge, BridgeListener
from alttp_bot.config import Config
from alttp_bot.rom import read_rom

BIZHAWK_VERSION = "2.11.1"
SNES_CORE = "BSNESv115+"
BIZHAWK_CONFIG_NAME = "alttp-bot.ini"

# A BizHawk that is already open and waiting reconnects within a second or two.
ATTACH_TIMEOUT = 4.0


class LaunchError(Exception):
    """BizHawk could not be started, or its bridge never connected."""


def ensure_bizhawk_config(bizhawk_dir: Path) -> Path:
    """Create or update the bot's own BizHawk config.

    It makes SNES games use the BSNES core, and turns off rewind, which the bot
    never uses and which slows emulation by several percent.

    This is a separate file from BizHawk's default config.ini, so the bot never
    changes settings used when BizHawk is started by hand.
    """
    path = bizhawk_dir / BIZHAWK_CONFIG_NAME
    # Without a version stamp BizHawk stops at a "mismatched version" dialog on startup.
    fresh: dict[str, object] = {"LastWrittenFrom": BIZHAWK_VERSION}
    settings = dict(fresh)
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError:
            loaded = None
        if isinstance(loaded, dict):
            settings = fresh | loaded
    changed = not path.exists()
    for section, key, value in (
        ("PreferredCores", "SNES", SNES_CORE),
        ("Rewind", "Enabled", False),
    ):
        table = settings.get(section)
        if not isinstance(table, dict):
            table = settings[section] = {}
        if table.get(key) != value:
            table[key] = value
            changed = True
    if changed:
        path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    return path


def bridge_script_path() -> Path:
    with as_file(files("alttp_bot") / "lua" / "bridge.lua") as path:
        return path


def emuhawk_command(config: Config) -> list[str]:
    return [
        str(config.bizhawk_path),
        "--config",
        str(config.bizhawk_path.parent / BIZHAWK_CONFIG_NAME),
        "--lua",
        str(bridge_script_path()),
        "--socket_ip",
        config.host,
        "--socket_port",
        str(config.port),
        str(config.rom_path),  # BizHawk wants the ROM last
    ]


def _start_bizhawk(config: Config) -> subprocess.Popen[bytes]:
    if not config.bizhawk_path.is_file():
        raise LaunchError(
            f"BizHawk not found at {config.bizhawk_path}\nSee docs/setup.md for how to install it."
        )
    ensure_bizhawk_config(config.bizhawk_path.parent)
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen(
        emuhawk_command(config),
        cwd=config.bizhawk_path.parent,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )


def _with_rom(bridge: Bridge, rom: Path) -> Bridge:
    """The bridge, with BizHawk running the ROM asked for.

    A BizHawk left waiting may have another ROM loaded, such as a randomizer
    seed from an earlier run. Then it loads this one, from power-on.
    """
    wanted = hashlib.sha1(read_rom(rom)).hexdigest()
    if bridge.info().get("rom_hash", "").lower() != wanted:
        try:
            loaded = bridge.open_rom(rom)
        except Exception:
            bridge.close()
            raise
        if loaded.get("rom_hash", "").lower() != wanted:
            bridge.close()
            raise LaunchError(f"BizHawk did not load {rom}")
    return bridge


def connect(
    config: Config,
    launch_timeout: float = 120.0,
    attach_timeout: float = ATTACH_TIMEOUT,
) -> Bridge:
    """Return a connection to BizHawk, starting it if one is not already waiting.

    BizHawk is left running when the connection is closed, ready for the next bot.
    """
    # BizHawk connects out to us, so listen before starting it.
    with BridgeListener(config.host, config.port) as listener:
        bridge = listener.accept(attach_timeout) if attach_timeout > 0 else None
        if bridge is not None:
            return _with_rom(bridge, config.rom_path)
        process = _start_bizhawk(config)
        bridge = listener.accept(launch_timeout)
        if bridge is not None:
            return _with_rom(bridge, config.rom_path)
    if process.poll() is not None:
        raise LaunchError(f"BizHawk exited with code {process.returncode} before connecting.")
    raise LaunchError(
        f"BizHawk started but the bridge did not connect within {launch_timeout:.0f}s. "
        "Look for a dialog box in BizHawk, or an error in its Lua Console window."
    )
