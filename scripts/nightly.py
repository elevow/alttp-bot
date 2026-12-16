"""The nightly run of the long live tests, for Windows Task Scheduler.

It runs everything the gate before each commit leaves out: every journey on
every seed, and the reference tests, with the everyday tier as well. Before
them it keeps each seed's save data, and afterwards puts back any that a test
left changed, so a run cut short does not spoil the next. What it found goes in
runs/nightly/<date>/: the tests' output, the 40 slowest tests, and report.txt,
which says first of all whether everything passed.

Run it as .venv/Scripts/python scripts/nightly.py; with pytest arguments after
it, it runs only those, to try it out. It is started each night by a Windows
scheduled task, "alttp-bot nightly tests", registered in PowerShell with:

    $repo = "<the repository>"
    $action = New-ScheduledTaskAction -Execute "$repo\\.venv\\Scripts\\python.exe" `
        -Argument "`"$repo\\scripts\\nightly.py`"" -WorkingDirectory $repo
    $trigger = New-ScheduledTaskTrigger -Daily -At 2:00AM
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
        -ExecutionTimeLimit (New-TimeSpan -Hours 5) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName "alttp-bot nightly tests" -Action $action `
        -Trigger $trigger -Settings $settings

It runs only while you are logged on: BizHawk needs the desktop.
"""

import dataclasses
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator

ROOT = Path(__file__).resolve().parent.parent
TESTS = ["--emulator", "--journeys", "--reference", "--durations=40", "-q", "-rfE"]


def read_saves(seeds: list[Path]) -> dict[Path, bytes]:
    """Each seed's save data, as BizHawk holds it, then the configured ROM back."""
    base = load_config()
    saves = {}
    for seed in seeds:
        with BizHawkEmulator.open(dataclasses.replace(base, rom_path=seed.resolve())) as emulator:
            saves[seed] = emulator.read_save()
            emulator.bridge.open_rom(base.rom_path)
    return saves


def put_back(seed: Path, save: bytes) -> None:
    base = load_config()
    with BizHawkEmulator.open(dataclasses.replace(base, rom_path=seed.resolve())) as emulator:
        emulator.write_save(save)
        emulator.bridge.open_rom(base.rom_path)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def main(args: list[str]) -> int:
    """Run the tests, or with `args` only those pytest arguments: to try the script out."""
    os.chdir(ROOT)  # the config file's paths, and the tests', are from the repository
    folder = ROOT / "runs" / "nightly" / datetime.now().strftime("%Y-%m-%d")
    folder.mkdir(parents=True, exist_ok=True)
    seeds = sorted(load_config().seeds_dir.glob("*.sfc"))
    kept = read_saves(seeds)
    for seed, save in kept.items():
        (folder / f"{seed.stem.rsplit('_', 1)[-1]}.srm").write_bytes(save)

    started = datetime.now()
    output = folder / "pytest.txt"
    with output.open("w", encoding="utf-8") as out:
        tests = subprocess.run(
            [sys.executable, "-m", "pytest", *(args or TESTS)],
            cwd=ROOT,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
    took = datetime.now() - started

    restored = []
    for seed, save in read_saves(seeds).items():
        if save != kept[seed]:
            put_back(seed, kept[seed])
            restored.append(seed.stem.rsplit("_", 1)[-1])
    unchanged = all(read_saves(seeds)[seed] == kept[seed] for seed in seeds)

    saves = f"put back: {', '.join(restored)}" if restored else "unchanged"
    if not unchanged:
        saves += "; STILL CHANGED after putting back"
    lines = output.read_text(encoding="utf-8").splitlines()
    counted = [line for line in lines if re.search(r"\d+ (passed|failed)", line)]
    summary = counted[-1] if counted else "no tests counted"
    failures = [line for line in lines if line.startswith(("FAILED", "ERROR"))]
    slowest = [line for line in lines if line.split(" ", 1)[0].endswith("s") and "::" in line]
    report = [
        f"{'PASSED' if tests.returncode == 0 else 'FAILED'}  {summary.strip('= ')}",
        f"commit   {git('log', '-1', '--format=%h %s')}",
        f"changes  {git('status', '--short') or 'none'}",
        f"took     {str(took).split('.')[0]}",
        f"seeds    {len(seeds)}; saves {saves}",
        "",
        *failures,
        "",
        "slowest:",
        *slowest,
    ]
    (folder / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    (ROOT / "runs" / "nightly" / "latest.txt").write_text(folder.name + "\n", encoding="utf-8")
    return tests.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
