"""The planner's report (issue 60), made without the game, as markdown on stdout.

It makes placements the randomizer's way (`seeds`), compares them with the
spoiler logs on disk, plays every way of choosing on them (`strategy`), and says
which skill of #36 to build next (`skills`). docs/planner.md has its output.

Run it as .venv/Scripts/python scripts/planner_report.py [count] [seed]: by
default 50 placements from seed 0. With config.toml and its seeds' spoiler
logs, the real seeds are compared too.
"""

import statistics
import sys
from pathlib import Path

from alttp_bot.config import load_config
from alttp_bot.itemlogic import load_logic, read_seed, spheres
from alttp_bot.locations import load_locations, spoiler_for
from alttp_bot.seeds import START, make_placements
from alttp_bot.skills import BY_ISSUE, SKILLS, built_places, needed, order
from alttp_bot.strategy import RULES, Rule, compare, play


def real_placements() -> list[dict[str, str]]:
    if not Path("config.toml").exists():
        return []
    logic = load_logic()
    found = []
    for rom in sorted(load_config().seeds_dir.glob("*.sfc")):
        if spoiler_for(rom).is_file():
            found.append(read_seed(spoiler_for(rom), logic).placement)
    return found


def main() -> None:
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    logic = load_logic()
    made = make_placements(logic, count, seed)
    real = real_placements()

    print(f"## Seeds\n\n{count} made from seed {seed}; {len(real)} real with spoiler logs.\n")
    print("| seeds | rounds of the playthrough | places had at go-mode, choosing each place |")
    print("| --- | --- | --- |")
    for name, placements in (("made", made), ("real", real)):
        if not placements:
            continue
        rounds = [
            len(set(spheres(logic, placement, START, logic.places).values()))
            for placement in placements
        ]
        at = [play(logic, placement, Rule("each place")).go_mode_at for placement in placements]
        print(
            f"| {name} | median {statistics.median(rounds)}, {min(rounds)} to {max(rounds)} "
            f"| median {statistics.median(a for a in at if a is not None)} |"
        )

    print("\n## Ways of choosing\n")
    print("| rule | won | go-mode, median minutes | worst | places at go-mode | end, median |")
    print("| --- | --- | --- | --- | --- | --- |")
    for summary in compare(logic, made, RULES):
        print(
            f"| {summary.rule} | {summary.won}/{summary.seeds} | {summary.go_mode_minutes} "
            f"| {summary.worst_go_mode_minutes} | {summary.go_mode_places} "
            f"| {summary.end_minutes} |"
        )

    built = built_places(logic, load_locations())
    now = f"The bot can make a check at {len(built)} of {len(logic.places)} places now."
    print(f"\n## Skills\n\n{now}\n")
    print("| step | issues built | places a seed, mean | seeds won |")
    print("| --- | --- | --- | --- |")
    for number, step in enumerate(order(logic, made, built)):
        added = ", ".join(f"#{issue} {BY_ISSUE[issue].name}" for issue in step.added) or "now"
        print(f"| {number} | {added} | {step.places:.1f} | {step.won}/{count} |")
    print("\n| issue | seeds that cannot be won without it |")
    print("| --- | --- |")
    lost = needed(logic, made, built)
    for skill in SKILLS:
        print(f"| #{skill.issue} {skill.name} | {lost[skill.issue]}/{count} |")


if __name__ == "__main__":
    main()
