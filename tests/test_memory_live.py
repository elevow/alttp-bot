"""The memory map checked against the real game. Run with `pytest --emulator`."""

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.emulator import BizHawkEmulator
from alttp_bot.states import StateLibrary
from alttp_bot.verify_memory import checked_entries, verify_memory

pytestmark = [pytest.mark.needs_emulator, pytest.mark.reference]


def test_memory_map_holds_on_the_real_game(
    emulator: BizHawkEmulator, library: StateLibrary
) -> None:
    checks = verify_memory(emulator, library)
    assert [check for check in checks if not check.ok] == []

    # "Verified" in the map means exactly: this run checked it.
    marked = {entry.name for entry in mm.ENTRIES.values() if entry.verified}
    assert checked_entries(checks) == marked
