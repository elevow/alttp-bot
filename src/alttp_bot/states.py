"""A library of named savestates: the starting points for scenarios and tests.

The states live in a folder outside git (they contain game data), next to a
`manifest.json` that says what each one is.
"""

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from alttp_bot.emulator import Emulator

MANIFEST_NAME = "manifest.json"
_NAME = re.compile(r"[a-z0-9][a-z0-9_]*")


class StateError(Exception):
    """A named savestate is missing, damaged, or cannot be saved."""


@dataclass(frozen=True)
class StateEntry:
    name: str
    file: str
    description: str
    frame: int
    sha256: str
    created: str


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class StateLibrary:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _read(self) -> dict[str, StateEntry]:
        manifest = self.root / MANIFEST_NAME
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            return {name: StateEntry(name=name, **fields) for name, fields in data.items()}
        except FileNotFoundError:
            return {}
        except (ValueError, TypeError, AttributeError):
            raise StateError(f"{manifest} is damaged") from None

    def _write(self, entries: dict[str, StateEntry]) -> None:
        data = {}
        for name in sorted(entries):
            fields = asdict(entries[name])
            del fields["name"]
            data[name] = fields
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / MANIFEST_NAME).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def entries(self) -> list[StateEntry]:
        """Every state in the library, by name."""
        return sorted(self._read().values(), key=lambda entry: entry.name)

    def __contains__(self, name: str) -> bool:
        return name in self._read()

    def get(self, name: str) -> StateEntry:
        entries = self._read()
        if name not in entries:
            known = ", ".join(sorted(entries)) or "none"
            raise StateError(f"no savestate named '{name}' in {self.root} (have: {known})")
        return entries[name]

    def path(self, name: str) -> Path:
        """The savestate file for a name, checked to exist."""
        path = self.root / self.get(name).file
        if not path.is_file():
            raise StateError(f"savestate file {path} is missing")
        return path

    def save(self, emulator: Emulator, name: str, description: str = "") -> StateEntry:
        """Save the emulator's current state under a name, replacing any state of that name."""
        if not _NAME.fullmatch(name):
            raise StateError(
                f"bad state name '{name}': use lower-case letters, digits and underscores"
            )
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / f"{name}.State"
        emulator.save_state(path)
        entry = StateEntry(
            name=name,
            file=path.name,
            description=description,
            frame=emulator.frame,
            sha256=file_sha256(path),
            created=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        entries = self._read()
        entries[name] = entry
        self._write(entries)
        return entry

    def load(self, emulator: Emulator, name: str) -> StateEntry:
        """Put the emulator into a named state."""
        emulator.load_state(self.path(name))
        return self.get(name)

    def remove(self, name: str) -> None:
        entries = self._read()
        entry = self.get(name)
        (self.root / entry.file).unlink(missing_ok=True)
        del entries[name]
        self._write(entries)
