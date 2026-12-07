from pathlib import Path

import pytest

import alttp_bot
from alttp_bot.cli import main
from alttp_bot.emulator import Button, Recording
from alttp_bot.harness import Scenario
from alttp_bot.scenarios import SCENARIOS
from toy import ToyEmulator, toy_x


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert alttp_bot.__version__ in capsys.readouterr().out


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage: alttp-bot" in capsys.readouterr().out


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


class ToyBizHawk(ToyEmulator):
    """The toy game with the extras the commands expect of a BizHawk connection."""

    def __enter__(self) -> "ToyBizHawk":
        return self

    def __exit__(self, *exc: object) -> None:
        pass

    def set_speed(self, percent: int) -> None:
        pass


@pytest.fixture
def toy_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Command-line arguments selecting a scratch config, with the toy game as the emulator."""
    path = tmp_path / "config.toml"
    path.write_text('[bizhawk]\npath = "e"\n[rom]\npath = "r"\n')
    monkeypatch.setattr("alttp_bot.cli._fast_emulator", lambda config, speed=6400: ToyBizHawk())
    walk = Scenario(
        name="walk",
        description="walk right",
        state="start",
        behaviour=lambda trace: lambda emulator: Button.RIGHT,
        success=lambda emulator: toy_x(emulator) >= 12,
        frame_budget=14,  # enough from some starting frames and not from others
    )
    monkeypatch.setitem(SCENARIOS, "walk", walk)
    return ["--config", str(path)]


def test_state_commands(
    toy_config: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*toy_config, "state", "list"]) == 0
    assert "No savestates" in capsys.readouterr().out

    assert main([*toy_config, "state", "save", "start", "--description", "the beginning"]) == 0
    assert (tmp_path / "states" / "start.State").is_file()
    capsys.readouterr()
    assert main([*toy_config, "state", "list"]) == 0
    assert "the beginning" in capsys.readouterr().out
    assert main([*toy_config, "state", "load", "start"]) == 0

    assert main([*toy_config, "state", "load", "nowhere"]) == 1
    assert "no savestate named 'nowhere'" in capsys.readouterr().err


def test_scenario_list(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["scenario", "list"]) == 0
    assert "leave_house" in capsys.readouterr().out


def test_scenario_run_reports_a_rate_and_saves_failures(
    toy_config: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main([*toy_config, "state", "save", "start"])
    capsys.readouterr()
    assert main([*toy_config, "scenario", "run", "walk", "--repeat", "10"]) == 0
    out = capsys.readouterr().out
    assert "/10 succeeded" in out
    assert "FAIL" in out
    replays = sorted((tmp_path / "runs").glob("walk-*/*.replay.json"))
    assert replays
    assert all(path.name.endswith("-fail.replay.json") for path in replays)
    assert f"Saved {len(replays)} replay(s)" in out

    assert main([*toy_config, "replay", str(replays[0])]) == 0
    assert "reproduced exactly" in capsys.readouterr().out

    dump = tmp_path / "walk.rec"
    assert main([*toy_config, "replay", str(replays[0]), "--dump", str(dump)]) == 0
    assert Recording.load(dump).inputs[-1] == Button.RIGHT


def test_scenario_run_errors(toy_config: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main([*toy_config, "scenario", "run", "nope"]) == 1
    assert "no scenario named 'nope'" in capsys.readouterr().err
    assert main([*toy_config, "scenario", "run", "walk"]) == 1
    assert "no savestate named 'start'" in capsys.readouterr().err


def test_log_and_jumping_to_a_log_line(
    toy_config: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main([*toy_config, "state", "save", "start"])
    main([*toy_config, "scenario", "run", "walk", "--repeat", "10"])
    replay = sorted((tmp_path / "runs").glob("walk-*/*.replay.json"))[0]
    capsys.readouterr()

    assert main([*toy_config, "log", str(replay)]) == 0
    out = capsys.readouterr().out
    assert "** result(success=False, note=not done within 14 frames)" in out
    assert "--to-line <line>" in out
    assert main([*toy_config, "log", str(replay.with_name("absent.log.jsonl"))]) == 1
    assert "could not read" in capsys.readouterr().err

    assert main([*toy_config, "replay", str(replay), "--to-line", "2"]) == 0
    assert "stopped after 7 of 21 frames" in capsys.readouterr().out
    assert main([*toy_config, "replay", str(replay), "--to-frame", "12"]) == 0
    assert "stopped after 12 of 21 frames" in capsys.readouterr().out
    assert main([*toy_config, "replay", str(replay), "--to-line", "99"]) == 1
    assert "has lines 1 to" in capsys.readouterr().err


def test_bad_overlay_layer(toy_config: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    main([*toy_config, "state", "save", "start"])
    assert main([*toy_config, "scenario", "run", "walk", "--overlay", "sparkles"]) == 1
    assert "unknown overlay layer" in capsys.readouterr().err


def test_state_show_command(toy_config: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main([*toy_config, "state", "show"]) == 0
    out = capsys.readouterr().out
    assert "place    overworld 00" in out
    assert "health   0 of 0 hearts" in out
    assert main([*toy_config, "state", "show", "nowhere"]) == 1
    assert "no savestate named 'nowhere'" in capsys.readouterr().err
