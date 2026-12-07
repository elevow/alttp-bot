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
