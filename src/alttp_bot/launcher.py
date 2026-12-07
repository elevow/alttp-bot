"""Start BizHawk with the ROM and the Lua bridge, and confirm the bridge connects back."""

import json
import socket
import subprocess
import sys
from dataclasses import dataclass
from importlib.resources import as_file, files
from pathlib import Path

from alttp_bot.config import Config

BRIDGE_GREETING = "hello alttp-bot-bridge"
BIZHAWK_VERSION = "2.11.1"
SNES_CORE = "BSNESv115+"
BIZHAWK_CONFIG_NAME = "alttp-bot.ini"


class LaunchError(Exception):
    """BizHawk could not be started, or its bridge never connected."""


@dataclass(frozen=True)
class BridgeHello:
    """What the Lua bridge reports about itself when it connects."""

    protocol: int
    fields: dict[str, str]


@dataclass(frozen=True)
class Launched:
    process: subprocess.Popen[bytes]
    hello: BridgeHello


def ensure_bizhawk_config(bizhawk_dir: Path) -> Path:
    """Create or update the bot's own BizHawk config so SNES games use the BSNES core.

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
    cores = settings.get("PreferredCores")
    if not isinstance(cores, dict):
        cores = settings["PreferredCores"] = {}
    if cores.get("SNES") != SNES_CORE or not path.exists():
        cores["SNES"] = SNES_CORE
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


def parse_hello(message: str) -> BridgeHello:
    if not message.startswith(BRIDGE_GREETING + " "):
        raise LaunchError(f"Unexpected first message from BizHawk: {message!r}")
    protocol, *pairs = message[len(BRIDGE_GREETING) + 1 :].split("\t")
    fields = dict(pair.split("=", 1) for pair in pairs if "=" in pair)
    return BridgeHello(protocol=int(protocol), fields=fields)


def read_message(conn: socket.socket) -> str:
    """Read one message in BizHawk's framing: decimal length, a space, then the payload."""
    buffer = b""
    while b" " not in buffer:
        chunk = conn.recv(4096)
        if not chunk:
            raise LaunchError("BizHawk closed the connection before sending a message")
        buffer += chunk
    prefix, _, payload = buffer.partition(b" ")
    length = int(prefix)
    while len(payload) < length:
        chunk = conn.recv(4096)
        if not chunk:
            raise LaunchError("BizHawk closed the connection mid-message")
        payload += chunk
    return payload[:length].decode("utf-8")


def launch(config: Config, timeout: float = 120.0) -> Launched:
    """Start BizHawk and wait for the bridge script to say hello.

    BizHawk is left running when this returns.
    """
    if not config.bizhawk_path.is_file():
        raise LaunchError(
            f"BizHawk not found at {config.bizhawk_path}\nSee docs/setup.md for how to install it."
        )
    ensure_bizhawk_config(config.bizhawk_path.parent)

    # BizHawk connects out to us as soon as it starts, so listen before launching it.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        try:
            server.bind((config.host, config.port))
        except OSError as exc:
            raise LaunchError(
                f"Could not listen on {config.host}:{config.port} ({exc.strerror}). "
                "Is another bot or BizHawk already running?"
            ) from None
        server.listen(1)
        server.settimeout(timeout)

        flags = 0
        if sys.platform == "win32":
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        process = subprocess.Popen(
            emuhawk_command(config),
            cwd=config.bizhawk_path.parent,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )

        try:
            conn, _ = server.accept()
            with conn:
                conn.settimeout(timeout)
                return Launched(process, parse_hello(read_message(conn)))
        except TimeoutError:
            if process.poll() is not None:
                reason = f"BizHawk exited with code {process.returncode} before connecting."
            else:
                reason = (
                    f"BizHawk started but the bridge did not connect within {timeout:.0f}s. "
                    "Check the Lua Console window for errors."
                )
            raise LaunchError(reason) from None
