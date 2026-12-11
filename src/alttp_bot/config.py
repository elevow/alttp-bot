"""Local configuration, read from a git-ignored config.toml."""

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_NAME = "config.toml"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 43884


class ConfigError(Exception):
    """The config file is missing or invalid."""


@dataclass(frozen=True)
class Config:
    bizhawk_path: Path
    rom_path: Path
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    states_dir: Path = Path("states")
    runs_dir: Path = Path("runs")
    seeds_dir: Path = Path("rom")
    """Randomizer seeds to test against, as .sfc files. Kept out of the repository."""


def _table(data: dict[str, Any], name: str, source: Path) -> dict[str, Any]:
    value = data.get(name, {})
    if not isinstance(value, dict):
        raise ConfigError(f"{source}: [{name}] must be a table")
    return value


def _path(table: dict[str, Any], section: str, source: Path) -> Path:
    value = table.get("path")
    if not isinstance(value, str) or not value:
        raise ConfigError(f'{source}: missing [{section}] path = "..."')
    # Relative paths are relative to the config file, not the current directory.
    return (source.parent / Path(value).expanduser()).resolve()


def load_config(path: Path | None = None) -> Config:
    source = (path or Path(DEFAULT_CONFIG_NAME)).resolve()
    try:
        with source.open("rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        raise ConfigError(
            f"Config file not found: {source}\n"
            "Copy config.example.toml to config.toml and set the paths."
        ) from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{source}: {exc}") from None

    bridge = _table(data, "bridge", source)
    host = bridge.get("host", DEFAULT_HOST)
    port = bridge.get("port", DEFAULT_PORT)
    if not isinstance(host, str):
        raise ConfigError(f"{source}: [bridge] host must be a string")
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise ConfigError(f"{source}: [bridge] port must be a number from 1 to 65535")

    folders = _table(data, "data", source)
    states = folders.get("states", "states")
    runs = folders.get("runs", "runs")
    seeds = _table(data, "rom", source).get("seeds", "rom")
    if not isinstance(states, str) or not isinstance(runs, str):
        raise ConfigError(f"{source}: [data] states and runs must be folder paths")
    if not isinstance(seeds, str):
        raise ConfigError(f"{source}: [rom] seeds must be a folder path")

    return Config(
        bizhawk_path=_path(_table(data, "bizhawk", source), "bizhawk", source),
        rom_path=_path(_table(data, "rom", source), "rom", source),
        host=host,
        port=port,
        states_dir=(source.parent / Path(states).expanduser()).resolve(),
        runs_dir=(source.parent / Path(runs).expanduser()).resolve(),
        seeds_dir=(source.parent / Path(seeds).expanduser()).resolve(),
    )
