"""ROM identification. The bot targets one exact revision so memory addresses stay valid."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

TARGET_NAME = "Zelda no Densetsu: Kamigami no Triforce (Japan, v1.0)"
TARGET_SHA256 = "794e040b02c7591b59ad8843b51e7c619b88f87cddc6083a8e7a4027b96a2271"
TARGET_MD5 = "03a63945398191337e896e5771f77173"
TARGET_SIZE = 0x100000

RANDOMIZER_SIZE = 0x200000
RANDOMIZER_TITLE = "VT "
"""A seed from the item randomizer (alttpr.com) is built on the target ROM, doubled in
size, and its internal title is "VT " and the seed's hash."""

# Some dumping tools prepend a 512-byte "copier header" that is not part of the game.
COPIER_HEADER_SIZE = 512
_TITLE_OFFSET = 0x7FC0
_TITLE_LENGTH = 21


class RomError(Exception):
    """The ROM is missing or is not the revision the bot targets."""


@dataclass(frozen=True)
class RomInfo:
    path: Path
    size: int
    has_copier_header: bool
    sha256: str
    md5: str
    title: str
    sha1: str = ""
    """What BizHawk reports as the ROM's hash."""

    @property
    def is_target(self) -> bool:
        return self.sha256 == TARGET_SHA256

    @property
    def is_randomizer(self) -> bool:
        return self.size == RANDOMIZER_SIZE and self.title.startswith(RANDOMIZER_TITLE)

    @property
    def kind(self) -> str:
        if self.is_target:
            return TARGET_NAME
        if self.is_randomizer:
            return f"an item randomizer seed, {self.title[len(RANDOMIZER_TITLE) :]}"
        return f"an unknown ROM titled {self.title!r}"


def _read(path: Path) -> tuple[bytes, bool]:
    """The game itself, and whether the file had a copier header in front of it."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise RomError(f"ROM file not found: {path}") from None
    except OSError as exc:
        raise RomError(f"Could not read ROM file {path}: {exc.strerror}") from None
    has_header = len(data) % 1024 == COPIER_HEADER_SIZE
    return (data[COPIER_HEADER_SIZE:] if has_header else data), has_header


def read_rom(path: Path) -> bytes:
    """The bytes of a ROM file, without any copier header."""
    return _read(path)[0]


def inspect_rom(path: Path) -> RomInfo:
    """Read a ROM file and describe it. Hashes exclude any copier header."""
    data, has_header = _read(path)
    title_bytes = data[_TITLE_OFFSET : _TITLE_OFFSET + _TITLE_LENGTH]
    return RomInfo(
        path=path,
        size=len(data),
        has_copier_header=has_header,
        sha256=hashlib.sha256(data).hexdigest(),
        md5=hashlib.md5(data).hexdigest(),
        sha1=hashlib.sha1(data).hexdigest(),
        title=title_bytes.decode("ascii", errors="replace").strip(),
    )


def verify_rom(path: Path) -> RomInfo:
    """Return the ROM's details, or raise RomError explaining why it is not the target.

    A seed from the item randomizer passes too: it is the target ROM, changed.
    """
    info = inspect_rom(path)
    if info.is_target or info.is_randomizer:
        return info

    problem = f"{path.name} is not the expected ROM ({TARGET_NAME})."
    if info.size != TARGET_SIZE:
        detail = f"It is {info.size:,} bytes; the expected ROM is {TARGET_SIZE:,} bytes."
    elif info.title.startswith("THE LEGEND OF ZELDA"):
        detail = "It looks like a US or European release. The bot needs the Japanese v1.0 release."
    elif info.title.startswith("ZELDANODENSETSU"):
        detail = "It is a Japanese release, but a different revision or a modified copy."
    else:
        detail = f"Its internal title is {info.title!r}."
    raise RomError(
        f"{problem}\n{detail}\n"
        f"  expected SHA-256: {TARGET_SHA256}\n"
        f"  found SHA-256:    {info.sha256}"
    )
