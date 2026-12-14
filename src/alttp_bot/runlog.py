"""The structured log of a run: what the bot saw, wanted and did, frame by frame.

A log is a JSON-lines file that sits beside a replay. Its `i` field is a position
in that replay, so any line can be turned back into the exact moment in the game.

A line is written when something changes (buttons, goals, decision, an event) and
every `HEARTBEAT` frames otherwise, so a log stays small without losing detail.
"""

import json
import traceback
from pathlib import Path
from typing import Any

from alttp_bot.emulator import Button
from alttp_bot.gamestate import GameState
from alttp_bot.overlay import Overlay
from alttp_bot.watch import Watcher

HEARTBEAT = 30

type Entry = dict[str, Any]


class LogError(Exception):
    """A run log is missing or unreadable."""


def button_names(buttons: Button) -> str:
    return "+".join(str(button.name).capitalize() for button in buttons) or "-"


def describe_error(exc: Exception) -> str:
    """An error for a run's note, with where in the code it was raised: a bare assert
    says nothing by itself."""
    frames = traceback.extract_tb(exc.__traceback__)
    where = f" (at {Path(frames[-1].filename).name}:{frames[-1].lineno})" if frames else ""
    return f"{type(exc).__name__}: {exc}{where}"


class Trace:
    """How a behaviour says what it is doing. The runner logs and draws it."""

    def __init__(self, overlay: Overlay | None = None) -> None:
        self.overlay = overlay or Overlay()
        self.goals: tuple[str, ...] = ()
        self.decision = ""
        self._events: list[Entry] = []

    def set_goals(self, *goals: str) -> None:
        """The goal stack, outermost first."""
        self.goals = goals

    def decide(self, decision: str) -> None:
        """Why the bot is pressing what it is pressing right now."""
        self.decision = decision

    def event(self, kind: str, **details: Any) -> None:
        """Something worth finding in the log later."""
        self._events.append({"kind": kind, **details})

    def take_events(self) -> list[Entry]:
        events, self._events = self._events, []
        return events


class RunLog:
    """Collects the entries of one run."""

    def __init__(self) -> None:
        self.entries: list[Entry] = []
        self._watcher: Watcher | None = None
        self._last_key: tuple[Any, ...] | None = None

    def record(
        self,
        index: int,
        frame: int,
        buttons: Button,
        trace: Trace,
        state: GameState,
        extra_events: list[Entry] | None = None,
        force: bool = False,
    ) -> None:
        """Note the state after replay frame `index`, reached by holding `buttons`."""
        if self._watcher is None:
            self._watcher = Watcher(state)
            events: list[Entry] = []
        else:
            events = self._watcher.update(state)
        events += trace.take_events() + (extra_events or [])
        key = (buttons, trace.goals, trace.decision)
        if self.entries and self.entries[-1]["i"] == index:
            if events:  # no frame has run since the last entry, so add to it
                self.entries[-1].setdefault("events", []).extend(events)
            return
        if not (force or events or key != self._last_key or index % HEARTBEAT == 0):
            return
        self._last_key = key
        entry: Entry = {
            "i": index,
            "frame": frame,
            "buttons": button_names(buttons),
            "goals": list(trace.goals),
            "decision": trace.decision,
            "state": state.summary(),
        }
        if events:
            entry["events"] = events
        self.entries.append(entry)


def log_path_for(replay_path: Path) -> Path:
    """Where the log of a replay file lives: beside it, with a different ending."""
    name = replay_path.name
    stem = name.removesuffix(".replay.json") if name.endswith(".replay.json") else replay_path.stem
    return replay_path.with_name(stem + ".log.jsonl")


def write_log(path: Path, entries: list[Entry]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry) + "\n")


def read_log(path: Path) -> list[Entry]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        entries = [json.loads(line) for line in lines if line.strip()]
        if not all(isinstance(entry, dict) and "i" in entry for entry in entries):
            raise ValueError
        return entries
    except OSError as exc:
        raise LogError(f"could not read {path}: {exc.strerror}") from None
    except ValueError:
        raise LogError(f"{path} is not a run log") from None


def entry_at(entries: list[Entry], index: int) -> Entry | None:
    """The entry in effect at a replay frame: the last one at or before it."""
    current = None
    for entry in entries:
        if entry["i"] > index:
            break
        current = entry
    return current


def _format_event(event: Entry) -> str:
    details = ", ".join(f"{key}={value}" for key, value in event.items() if key != "kind")
    return f"{event['kind']}({details})" if details else str(event["kind"])


def format_log(entries: list[Entry], everything: bool = False) -> str:
    """A readable timeline: one row per change of plan or event, numbered by log line."""
    rows = []
    previous: tuple[Any, ...] | None = None
    for line, entry in enumerate(entries, start=1):
        plan = (tuple(entry["goals"]), entry["decision"])
        events = entry.get("events", [])
        if not (everything or events or plan != previous or line == len(entries)):
            continue
        state = entry["state"]
        row = (
            f"{line:>5}  i={entry['i']:<6} {state['place']:<14} "
            f"({state['x']},{state['y']}) hp {state['health']:<3} {entry['buttons']:<10}"
        )
        if plan != previous or everything:
            goals = " > ".join(entry["goals"])
            row += "  " + " | ".join(part for part in (goals, entry["decision"]) if part)
        if events:
            row += "  ** " + ", ".join(_format_event(event) for event in events)
        rows.append(row.rstrip())
        previous = plan
    return "\n".join(rows)
