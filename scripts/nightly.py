"""The nightly run of the long live tests, for Windows Task Scheduler.

It runs everything the gate before each commit leaves out: every journey on
every seed, and the reference tests, with the everyday tier as well. Before
them it keeps each seed's save data, and afterwards puts back any that a test
left changed, so a run cut short does not spoil the next. It stops after three
new failures; those listed in tests/known_failures.txt do not count.

It cannot always run every test in a night, so each night starts at the test the
last one did not reach, goes on to the end, and then runs those from the beginning
up to where it started. runs/nightly/left.txt lists the tests still to run; delete
it to start from the first test again.

What it found goes in runs/nightly/<date>/: the tests' output, failures.txt, with each
failure's reason written as it happens, and report.txt, which says first of all
whether everything passed, and has the failures and the 40 slowest tests.

Run it as .venv/Scripts/python scripts/nightly.py; with pytest arguments after
it, it runs only those, to try it out, and leaves left.txt alone. It is started
each night by a Windows scheduled task, "alttp-bot nightly tests", registered in
PowerShell with:

    $repo = "<the repository>"
    $action = New-ScheduledTaskAction -Execute "$repo\\.venv\\Scripts\\python.exe" `
        -Argument "`"$repo\\scripts\\nightly.py`"" -WorkingDirectory $repo
    $trigger = New-ScheduledTaskTrigger -Daily -At 2:00AM
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
        -ExecutionTimeLimit (New-TimeSpan -Hours 11) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName "alttp-bot nightly tests" -Action $action `
        -Trigger $trigger -Settings $settings

It runs only while you are logged on: BizHawk needs the desktop.
"""

import dataclasses
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator

ROOT = Path(__file__).resolve().parent.parent
# Each test on a line of its own, so a run cut short shows how far it got.
TESTS = ["--emulator", "--journeys", "--reference", "--durations=40", "-v", "-rfE"]
# Enough to tell separate bugs apart, without playing on all night on a broken build.
NEW_FAILURES = 3
# The tests are stopped after this, so the saves are still put back and the
# report written: the scheduled task's own limit is an hour longer.
LIMIT = timedelta(hours=10)
LEFT = ROOT / "runs" / "nightly" / "left.txt"
# A test's line in the output, once it has finished.
FINISHED = re.compile(r" (PASSED|FAILED|SKIPPED|ERROR)\b")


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


def describe(
    lines: list[str], failures: list[str], returncode: int, cut_short: bool
) -> tuple[str, list[str]]:
    """The report's first line and its failures, from pytest's output and failures.txt."""
    # The reasons are indented below each failure: the report names only the tests.
    noted = [line for line in failures if line and not line.startswith(" ")]
    ran = [line for line in lines if FINISHED.search(line)]
    counted = [line for line in lines if re.search(r"\d+ (passed|failed|error)", line)]
    if cut_short or not counted:
        why = f"after {LIMIT}" if cut_short else f"by pytest ending with code {returncode}"
        last = f"last: {ran[-1]}" if ran else "no test finished"
        return f"CUT SHORT {why}, {len(ran)} tests run  {last}", noted
    if returncode == 0:
        verdict = "PASSED"
    elif any(line.startswith("STOPPED") for line in noted):
        verdict = f"STOPPED EARLY after {NEW_FAILURES} new failures"
    elif returncode == 1 and not any(line.startswith("NEW") for line in noted):
        verdict = "FAILED, known failures only"
    else:
        verdict = "FAILED"
    return f"{verdict}  {counted[-1].strip('= ')}", noted


def move_on(path: Path, lines: list[str], cut_short: bool) -> str:
    """Where the run started and where the next one will, for the report.

    A test that took the whole night by itself is put last, or every night after
    would be spent on it too.
    """
    left = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    if cut_short and left and not any(FINISHED.search(line) for line in lines):
        left = left[1:] + left[:1]
        path.write_text("".join(f"{test}\n" for test in left), encoding="utf-8")
    started = next((line for line in lines if line.startswith("starting at ")), "did not start")
    if not left:
        return f"{started}; every test was run, so the next starts at the first"
    return f"{started}; {len(left)} tests not reached, the next starts at {left[0]}"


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
    failed = folder / "failures.txt"
    failed.unlink(missing_ok=True)
    stop = [f"--stop-after-new={NEW_FAILURES}", f"--failures-to={failed}"]
    with output.open("w", encoding="utf-8") as out:
        tests = subprocess.Popen(
            [sys.executable, "-m", "pytest", *(args or [*TESTS, f"--pick-up-from={LEFT}"]), *stop],
            cwd=ROOT,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        try:
            returncode = tests.wait(timeout=LIMIT.total_seconds())
            cut_short = False
        except subprocess.TimeoutExpired:
            # Stop pytest and the BizHawk it started, then go on to put the saves back.
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(tests.pid)], capture_output=True)
            returncode = tests.wait()
            cut_short = True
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
    noted = failed.read_text(encoding="utf-8").splitlines() if failed.exists() else []
    verdict, failures = describe(lines, noted, returncode, cut_short)
    order = "only the tests asked for" if args else move_on(LEFT, lines, cut_short)
    slowest = [line for line in lines if re.match(r"\d+\.\d+s ", line) and "::" in line]
    report = [
        verdict,
        f"commit   {git('log', '-1', '--format=%h %s')}",
        f"changes  {git('status', '--short') or 'none'}",
        f"took     {str(took).split('.')[0]}",
        f"order    {order}",
        f"seeds    {len(seeds)}; saves {saves}",
        "",
        *failures,
        "",
        "slowest:",
        *slowest,
    ]
    (folder / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    (ROOT / "runs" / "nightly" / "latest.txt").write_text(folder.name + "\n", encoding="utf-8")
    return returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
