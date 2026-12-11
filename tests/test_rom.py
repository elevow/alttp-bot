import hashlib
from pathlib import Path

import pytest

from alttp_bot import rom
from alttp_bot.rom import RomError, inspect_rom, verify_rom


def fake_rom(title: bytes = b"ZELDANODENSETSU      ", size: int = rom.TARGET_SIZE) -> bytes:
    data = bytearray(size)
    data[0x7FC0 : 0x7FC0 + len(title)] = title
    return bytes(data)


def test_inspect_reads_title_and_hashes(tmp_path: Path) -> None:
    data = fake_rom()
    path = tmp_path / "game.sfc"
    path.write_bytes(data)
    info = inspect_rom(path)
    assert info.title == "ZELDANODENSETSU"
    assert info.size == rom.TARGET_SIZE
    assert not info.has_copier_header
    assert info.sha256 == hashlib.sha256(data).hexdigest()


def test_copier_header_is_ignored(tmp_path: Path) -> None:
    data = fake_rom()
    path = tmp_path / "game.smc"
    path.write_bytes(b"\x00" * 512 + data)
    info = inspect_rom(path)
    assert info.has_copier_header
    assert info.size == rom.TARGET_SIZE
    assert info.sha256 == hashlib.sha256(data).hexdigest()


def test_verify_accepts_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = fake_rom()
    monkeypatch.setattr(rom, "TARGET_SHA256", hashlib.sha256(data).hexdigest())
    path = tmp_path / "game.sfc"
    path.write_bytes(data)
    assert verify_rom(path).is_target


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (fake_rom(), "different revision"),
        (fake_rom(title=b"THE LEGEND OF ZELDA  "), "US or European"),
        (fake_rom(title=b"SOME OTHER GAME      "), "SOME OTHER GAME"),
        (fake_rom(size=0x80000), "524,288 bytes"),
    ],
)
def test_verify_explains_mismatch(tmp_path: Path, data: bytes, expected: str) -> None:
    path = tmp_path / "game.sfc"
    path.write_bytes(data)
    with pytest.raises(RomError, match=expected):
        verify_rom(path)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(RomError, match="not found"):
        verify_rom(tmp_path / "nope.sfc")


def test_a_randomizer_seed_is_accepted_and_named(tmp_path: Path) -> None:
    path = tmp_path / "seed.sfc"
    path.write_bytes(fake_rom(b"VT DvW0e82Ayd        ", rom.RANDOMIZER_SIZE))
    info = verify_rom(path)
    assert info.is_randomizer and not info.is_target
    assert info.kind == "an item randomizer seed, DvW0e82Ayd"
    assert info.sha1 == hashlib.sha1(path.read_bytes()).hexdigest()


def test_a_seeds_title_on_a_rom_of_the_wrong_size_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "odd.sfc"
    path.write_bytes(fake_rom(b"VT DvW0e82Ayd        "))
    with pytest.raises(RomError):
        verify_rom(path)
