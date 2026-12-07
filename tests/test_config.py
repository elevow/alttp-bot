from pathlib import Path

import pytest

from alttp_bot.config import DEFAULT_PORT, ConfigError, load_config


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text)
    return path


def test_paths_are_relative_to_the_config_file(tmp_path: Path) -> None:
    path = write(tmp_path, '[bizhawk]\npath = "BizHawk/EmuHawk.exe"\n[rom]\npath = "game.sfc"\n')
    config = load_config(path)
    assert config.bizhawk_path == (tmp_path / "BizHawk" / "EmuHawk.exe").resolve()
    assert config.rom_path == (tmp_path / "game.sfc").resolve()
    assert config.port == DEFAULT_PORT


def test_bridge_settings(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        '[bizhawk]\npath = "e"\n[rom]\npath = "r"\n[bridge]\nhost = "localhost"\nport = 5000\n',
    )
    config = load_config(path)
    assert (config.host, config.port) == ("localhost", 5000)


def test_data_folders(tmp_path: Path) -> None:
    base = '[bizhawk]\npath = "e"\n[rom]\npath = "r"\n'
    config = load_config(write(tmp_path, base))
    assert config.states_dir == (tmp_path / "states").resolve()
    assert config.runs_dir == (tmp_path / "runs").resolve()

    config = load_config(write(tmp_path, base + '[data]\nstates = "s"\nruns = "out/runs"\n'))
    assert config.states_dir == (tmp_path / "s").resolve()
    assert config.runs_dir == (tmp_path / "out" / "runs").resolve()

    with pytest.raises(ConfigError, match="folder paths"):
        load_config(write(tmp_path, base + "[data]\nstates = 3\n"))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('[rom]\npath = "r"\n', r"\[bizhawk\] path"),
        ('[bizhawk]\npath = "e"\n', r"\[rom\] path"),
        ('[bizhawk]\npath = "e"\n[rom]\npath = "r"\n[bridge]\nport = 70000\n', "port"),
        ("not toml", "config.toml"),
    ],
)
def test_invalid_config(tmp_path: Path, text: str, expected: str) -> None:
    with pytest.raises(ConfigError, match=expected):
        load_config(write(tmp_path, text))


def test_missing_config(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"config\.example\.toml"):
        load_config(tmp_path / "config.toml")
