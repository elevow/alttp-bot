import json
import socket
from pathlib import Path

import pytest

from alttp_bot.config import Config, load_config
from alttp_bot.launcher import (
    BIZHAWK_CONFIG_NAME,
    BIZHAWK_VERSION,
    SNES_CORE,
    LaunchError,
    bridge_script_path,
    emuhawk_command,
    ensure_bizhawk_config,
    launch,
    parse_hello,
    read_message,
)
from alttp_bot.rom import TARGET_NAME, verify_rom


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


def test_parse_hello() -> None:
    hello = parse_hello("hello alttp-bot-bridge 0\tsystem=SNES\trom_name=A = B")
    assert hello.protocol == 0
    assert hello.fields == {"system": "SNES", "rom_name": "A = B"}


def test_parse_hello_rejects_other_messages() -> None:
    with pytest.raises(LaunchError):
        parse_hello("something else")


def test_read_message_handles_split_packets() -> None:
    a, b = socket.socketpair()
    with a, b:
        a.sendall(b"1")
        a.sendall(b"1 hello")
        a.sendall(b" world extra")
        assert read_message(b) == "hello world"


def test_read_message_reports_early_close() -> None:
    a, b = socket.socketpair()
    with b:
        a.sendall(b"20 short")
        a.close()
        with pytest.raises(LaunchError):
            read_message(b)


def test_bizhawk_config_is_created(tmp_path: Path) -> None:
    settings = json.loads(ensure_bizhawk_config(tmp_path).read_text())
    assert settings["PreferredCores"]["SNES"] == SNES_CORE
    assert settings["LastWrittenFrom"] == BIZHAWK_VERSION


def test_bizhawk_config_keeps_other_settings(tmp_path: Path) -> None:
    existing = {"PreferredCores": {"SNES": "Snes9x", "NES": "NesHawk"}, "SoundVolume": 40}
    # BizHawk writes its config with a byte order mark.
    (tmp_path / BIZHAWK_CONFIG_NAME).write_text(json.dumps(existing), encoding="utf-8-sig")
    settings = json.loads(ensure_bizhawk_config(tmp_path).read_text())
    assert settings["PreferredCores"] == {"SNES": SNES_CORE, "NES": "NesHawk"}
    assert settings["SoundVolume"] == 40


def test_launch_reports_missing_bizhawk(tmp_path: Path) -> None:
    config = Config(bizhawk_path=tmp_path / "EmuHawk.exe", rom_path=tmp_path / "game.sfc")
    with pytest.raises(LaunchError, match="BizHawk not found"):
        launch(config)


@pytest.mark.needs_emulator
def test_launch_real_bizhawk() -> None:
    config = load_config()
    verify_rom(config.rom_path)
    launched = launch(config)
    try:
        assert launched.hello.fields["system"] == "SNES"
        assert launched.hello.fields["core"] == SNES_CORE
        assert "Zelda no Densetsu" in launched.hello.fields["rom_name"]
        assert TARGET_NAME.startswith("Zelda no Densetsu")
    finally:
        launched.process.kill()
        launched.process.wait(timeout=10)
