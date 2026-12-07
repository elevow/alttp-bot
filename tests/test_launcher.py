import json
from pathlib import Path

import pytest

from alttp_bot.config import Config
from alttp_bot.launcher import (
    BIZHAWK_CONFIG_NAME,
    BIZHAWK_VERSION,
    SNES_CORE,
    LaunchError,
    bridge_script_path,
    connect,
    emuhawk_command,
    ensure_bizhawk_config,
)


def test_bridge_script_is_packaged() -> None:
    assert bridge_script_path().is_file()


def test_command_puts_rom_last(tmp_path: Path) -> None:
    config = Config(
        bizhawk_path=tmp_path / "EmuHawk.exe", rom_path=tmp_path / "game.sfc", port=1234
    )
    command = emuhawk_command(config)
    assert command[0] == str(config.bizhawk_path)
    assert command[-1] == str(config.rom_path)
    assert command[command.index("--socket_port") + 1] == "1234"
    assert command[command.index("--config") + 1] == str(tmp_path / BIZHAWK_CONFIG_NAME)


def test_bizhawk_config_is_created(tmp_path: Path) -> None:
    settings = json.loads(ensure_bizhawk_config(tmp_path).read_text())
    assert settings["PreferredCores"]["SNES"] == SNES_CORE
    assert settings["Rewind"]["Enabled"] is False
    assert settings["LastWrittenFrom"] == BIZHAWK_VERSION


def test_bizhawk_config_keeps_other_settings(tmp_path: Path) -> None:
    existing = {
        "PreferredCores": {"SNES": "Snes9x", "NES": "NesHawk"},
        "Rewind": {"Enabled": True, "BufferSize": 512},
        "SoundVolume": 40,
    }
    # BizHawk writes its config with a byte order mark.
    (tmp_path / BIZHAWK_CONFIG_NAME).write_text(json.dumps(existing), encoding="utf-8-sig")
    settings = json.loads(ensure_bizhawk_config(tmp_path).read_text())
    assert settings["PreferredCores"] == {"SNES": SNES_CORE, "NES": "NesHawk"}
    assert settings["Rewind"] == {"Enabled": False, "BufferSize": 512}
    assert settings["SoundVolume"] == 40


def test_connect_reports_missing_bizhawk(tmp_path: Path) -> None:
    config = Config(
        bizhawk_path=tmp_path / "EmuHawk.exe", rom_path=tmp_path / "game.sfc", port=43999
    )
    with pytest.raises(LaunchError, match="BizHawk not found"):
        connect(config, attach_timeout=0)
