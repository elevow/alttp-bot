from pathlib import Path

import pytest

import alttp_bot
from alttp_bot.cli import main


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert alttp_bot.__version__ in capsys.readouterr().out


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage: alttp-bot" in capsys.readouterr().out


@pytest.mark.needs_emulator
def test_emulator_tests_are_skipped_by_default() -> None:
    pytest.fail("ran without --emulator")


def test_verify_rom_reports_bad_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "game.sfc"
    path.write_bytes(b"\x00" * 1024)
    assert main(["verify-rom", str(path)]) == 1
    assert "is not the expected ROM" in capsys.readouterr().err


def test_launch_without_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["launch"]) == 1
    assert "Config file not found" in capsys.readouterr().err
