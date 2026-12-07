"""The memory map: its entries, and the rule that nothing else holds an address."""

import re
from pathlib import Path

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.cli import main
from alttp_bot.emulator import WRAM_END, WRAM_START
from alttp_bot.verify_memory import Check, checked_entries, format_checks
from toy import ToyEmulator

ROOT = Path(__file__).parent.parent
SOURCE = ROOT / "src" / "alttp_bot"


def test_entries_are_complete_and_inside_work_ram() -> None:
    assert len(mm.ENTRIES) > 60
    for name, entry in mm.ENTRIES.items():
        assert entry.name == name
        assert entry.size in (1, 2)
        assert entry.count >= 1
        address, length = entry.range
        assert address >= WRAM_START and address + length <= WRAM_END, name
        assert entry.meaning and entry.symbol, name
        in_save_data = address >= mm.SAVE_DATA[0]
        assert entry.file == (mm.SAVE_SYMBOLS if in_save_data else mm.WRAM_SYMBOLS), name
    assert mm.MODE.source == "symbols_wram.asm: MODE"
    assert mm.HEALTH.source == "symbols_sram.asm: CURHP"


def test_single_values_do_not_overlap() -> None:
    owner: dict[int, str] = {}
    for entry in mm.ENTRIES.values():
        if entry.count > 1:
            continue  # a table and its named values share addresses on purpose
        for address in range(entry.address, entry.address + entry.size):
            assert address not in owner, f"{entry.name} overlaps {owner.get(address)}"
            owner[address] = entry.name


def test_addresses_the_issue_names() -> None:
    expected = {
        "mode": 0x7E0010,
        "submode": 0x7E0011,
        "indoors": 0x7E001B,
        "link_y": 0x7E0020,
        "link_x": 0x7E0022,
        "facing": 0x7E002F,
        "link_state": 0x7E005D,
        "overworld_screen": 0x7E008A,
        "room": 0x7E00A0,
        "link_layer": 0x7E00EE,
        "inventory": 0x7EF340,
        "rupees": 0x7EF360,
        "max_health": 0x7EF36C,
        "health": 0x7EF36D,
        "keys": 0x7EF36F,
        "pendants": 0x7EF374,
        "crystals": 0x7EF37A,
        "room_flags": 0x7EF000,
    }
    assert {name: mm.ENTRIES[name].address for name in expected} == expected


def test_decoding() -> None:
    assert mm.LINK_X.decode(b"\x7f\x09") == 0x097F
    assert mm.HEALTH.decode(b"\x18") == 24
    with pytest.raises(ValueError, match="not a single"):
        mm.LINK_X.decode(b"\x7f")
    with pytest.raises(ValueError, match="not a single"):
        mm.INVENTORY.decode(bytes(28))

    words = mm.ROOM_FLAGS.decode_all(bytes([0x12, 0x00]) * mm.ROOM_FLAGS.count)
    assert len(words) == 0x128 and set(words) == {0x0012}
    with pytest.raises(ValueError, match="needs 592 bytes"):
        mm.ROOM_FLAGS.decode_all(b"\x00")


def test_tables() -> None:
    house = mm.ROOM_FLAGS.at(0x104)
    assert (house.name, house.address, house.range) == (
        "room_flags[0x104]",
        0x7EF208,
        (0x7EF208, 2),
    )
    assert mm.DUNGEON_KEYS.at(mm.DUNGEON_EASTERN_PALACE // 2).address == 0x7EF37E
    with pytest.raises(IndexError):
        mm.ROOM_FLAGS.at(0x128)

    assert len(mm.ITEMS) == mm.INVENTORY.count == len(mm.ITEM_NAMES)
    assert [item.address for item in mm.ITEMS] == [
        mm.INVENTORY.address + slot for slot in range(mm.INVENTORY.count)
    ]
    assert (mm.LAMP.address, mm.SWORD.address) == (0x7EF34A, 0x7EF359)
    assert mm.INVENTORY.at(mm.ITEM_NAMES.index("lamp")).address == mm.LAMP.address


def test_bit_helpers() -> None:
    assert mm.chest_bit(0) == 0x0010
    assert mm.chest_bit(5) == 0x0200
    with pytest.raises(ValueError):
        mm.chest_bit(6)
    assert mm.dungeon_bit(mm.DUNGEON_SEWERS) == 0x8000
    assert mm.dungeon_bit(mm.DUNGEON_HYRULE_CASTLE) == 0x4000
    assert mm.dungeon_bit(mm.DUNGEON_EASTERN_PALACE) == 0x2000


def test_reading_from_an_emulator() -> None:
    toy = ToyEmulator()
    toy.x = 0x0123
    toy.step()
    assert mm.LINK_X.read(toy) == 0x0123
    assert mm.read_values(toy, mm.LINK_X, mm.MODE) == [0x0123, 0]
    assert mm.INVENTORY.read_all(toy) == (0,) * 28


def test_no_other_module_holds_a_game_address() -> None:
    """The issue's rule: every address the bot uses comes from the memory map."""
    address = re.compile(r"0x7[EF][0-9A-Fa-f]{4}")
    allowed = {("emulator.py", "WRAM_START = 0x7E0000")}
    found = []
    for path in sorted(SOURCE.rglob("*")):
        if path.suffix not in (".py", ".lua") or path.name == "memory_map.py":
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if address.search(line) and (path.name, line.strip()) not in allowed:
                found.append(f"{path.name}: {line.strip()}")
    assert found == []


def test_documented_table_matches_the_map() -> None:
    doc = (ROOT / "docs" / "memory-map.md").read_text(encoding="utf-8")
    assert mm.markdown_table() in doc.replace("\r\n", "\n"), (
        "docs/memory-map.md is out of date: paste in `alttp-bot memory list --markdown`"
    )


def test_memory_list_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["memory", "list"]) == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) == len(mm.ENTRIES)
    assert re.search(r"\$7EF36D +1 +health +verified", out)
    assert main(["memory", "list", "--markdown"]) == 0
    assert capsys.readouterr().out.strip() == mm.markdown_table()


def test_check_report() -> None:
    checks = [
        Check("health", "at the start", "18", 0x18, True),
        Check("room_flags[0x104]", "at the start", "chest 0 opened", 0x02, False),
        Check("health", "later", "10", 0x10, True),
    ]
    assert checked_entries(checks) == {"health", "room_flags"}
    lines = format_checks(checks).splitlines()
    assert lines[0] == "at the start:"
    assert lines[2].split()[:2] == ["FAIL", "room_flags[0x104]"]
    assert lines[-1] == "2 of 3 checks passed, covering 2 map entries"
