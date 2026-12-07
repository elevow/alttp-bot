import json
from pathlib import Path

import pytest

from alttp_bot.states import MANIFEST_NAME, StateError, StateLibrary
from toy import ToyEmulator


def test_save_then_load_by_name(tmp_path: Path) -> None:
    library = StateLibrary(tmp_path / "states")
    toy = ToyEmulator()
    toy.step(frames=12)
    entry = library.save(toy, "start", "twelve frames in")
    assert (entry.frame, entry.description, entry.file) == (12, "twelve frames in", "start.State")
    assert "start" in library
    assert "other" not in library

    toy.step(frames=30)
    assert library.load(toy, "start") == entry
    assert toy.frame == 12


def test_manifest_describes_every_state(tmp_path: Path) -> None:
    library = StateLibrary(tmp_path)
    toy = ToyEmulator()
    library.save(toy, "b_state", "second")
    library.save(toy, "a_state", "first")
    assert [entry.name for entry in library.entries()] == ["a_state", "b_state"]
    manifest = json.loads((tmp_path / MANIFEST_NAME).read_text())
    assert manifest["a_state"]["description"] == "first"
    assert len(manifest["a_state"]["sha256"]) == 64


def test_saving_again_replaces_the_state(tmp_path: Path) -> None:
    library = StateLibrary(tmp_path)
    toy = ToyEmulator()
    library.save(toy, "here")
    toy.step(frames=5)
    library.save(toy, "here")
    assert len(library.entries()) == 1
    assert library.get("here").frame == 5


def test_remove(tmp_path: Path) -> None:
    library = StateLibrary(tmp_path)
    library.save(ToyEmulator(), "here")
    library.remove("here")
    assert library.entries() == []
    assert not (tmp_path / "here.State").exists()


def test_errors(tmp_path: Path) -> None:
    library = StateLibrary(tmp_path)
    assert library.entries() == []
    with pytest.raises(StateError, match="no savestate named 'missing'"):
        library.path("missing")
    with pytest.raises(StateError, match="bad state name"):
        library.save(ToyEmulator(), "../escape")

    library.save(ToyEmulator(), "here")
    (tmp_path / "here.State").unlink()
    with pytest.raises(StateError, match="is missing"):
        library.path("here")

    (tmp_path / MANIFEST_NAME).write_text("not json")
    with pytest.raises(StateError, match="damaged"):
        library.entries()
