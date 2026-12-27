"""The bot's end of the socket to the Lua bridge running inside BizHawk.

The bot listens and BizHawk connects to it. Each request is one or more commands;
BizHawk runs them in order and answers once. See docs/bridge-protocol.md.
"""

import contextlib
import socket
import struct
import sys
import tempfile
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Self

PROTOCOL_VERSION = 4
GREETING = "hello alttp-bot-bridge"
BUTTONS = frozenset(
    {"Up", "Down", "Left", "Right", "Select", "Start", "Y", "B", "X", "A", "L", "R"}
)

# Extra seconds allowed per frame when a request advances the emulator, so a
# long advance at real-time speed does not time out.
_SECONDS_PER_FRAME = 1 / 20

type Command = Sequence[str | int]


class BridgeError(Exception):
    """The connection to BizHawk failed or broke the protocol."""


class CommandError(BridgeError):
    """BizHawk rejected a command. Earlier commands in the same request did run."""

    def __init__(self, index: int, command: str, message: str) -> None:
        super().__init__(f"{command}: {message}")
        self.index = index
        self.command = command
        self.message = message


@dataclass(frozen=True)
class BridgeHello:
    """What the Lua bridge reports about itself when it connects."""

    protocol: int
    fields: dict[str, str]


def parse_hello(message: str) -> BridgeHello:
    if not message.startswith(GREETING + " "):
        raise BridgeError(f"Unexpected first message from BizHawk: {message!r}")
    protocol, *pairs = message[len(GREETING) + 1 :].split("\t")
    fields = dict(pair.split("=", 1) for pair in pairs if "=" in pair)
    return BridgeHello(protocol=int(protocol), fields=fields)


def listening_marker(port: int) -> Path:
    """A file that exists while a bot is listening, so BizHawk knows when to reconnect."""
    return Path(tempfile.gettempdir()) / f"alttp-bot-{port}.listening"


def _encode(command: Command) -> str:
    parts = [str(part) for part in command]
    if not parts or not parts[0]:
        raise ValueError("empty command")
    for part in parts:
        if "\t" in part or "\n" in part or "\r" in part:
            raise ValueError(f"command arguments cannot contain tabs or line breaks: {part!r}")
    return "\t".join(parts)


def _colour(value: int | None) -> str:
    return "" if value is None else f"{value:08X}"


class Bridge:
    """An open connection to the Lua bridge."""

    def __init__(self, conn: socket.socket, timeout: float = 30.0) -> None:
        self._conn = conn
        self._buffer = b""
        self.timeout = timeout
        self.hello = parse_hello(self._receive(timeout))
        if self.hello.protocol != PROTOCOL_VERSION:
            raise BridgeError(
                f"BizHawk's bridge script speaks protocol {self.hello.protocol}, "
                f"but this bot speaks {PROTOCOL_VERSION}. Restart BizHawk with `alttp-bot launch`."
            )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Tell BizHawk we are leaving. It pauses and waits for the next bot."""
        if self._conn.fileno() == -1:
            return
        with contextlib.suppress(BridgeError, OSError):
            self.request([["bye"]], timeout=2.0)
        self._conn.close()

    # --- wire format: decimal byte length, a space, then the payload ---

    def _send(self, text: str) -> None:
        payload = text.encode("utf-8")
        try:
            # The zero in front is there to be lost. BizHawk waits for the first byte with
            # a time limit, and once in many hours that byte is lost, it seems when it comes
            # just as a wait ends: 275 was then read as 75, and the request cut off there.
            self._conn.sendall(b"0" + str(len(payload)).encode("ascii") + b" " + payload)
        except OSError as exc:
            raise BridgeError(f"Lost the connection to BizHawk: {exc}") from None

    def _fill(self, deadline: float) -> None:
        # The time left, not the whole of it: BizHawk's checks that we are alive come
        # for as long as it waits, and must not put off giving up on a lost answer.
        left = deadline - time.monotonic()
        if left <= 0:
            raise BridgeError("BizHawk did not answer in time")
        self._conn.settimeout(left)
        try:
            chunk = self._conn.recv(65536)
        except TimeoutError:
            raise BridgeError("BizHawk did not answer in time") from None
        except OSError as exc:
            raise BridgeError(f"Lost the connection to BizHawk: {exc}") from None
        if not chunk:
            raise BridgeError("BizHawk closed the connection")
        self._buffer += chunk

    def _receive(self, timeout: float) -> str:
        """Return the next non-empty message. Empty ones are BizHawk checking we are alive."""
        deadline = time.monotonic() + timeout
        while True:
            while b" " not in self._buffer:
                self._fill(deadline)
            prefix, _, rest = self._buffer.partition(b" ")
            try:
                length = int(prefix)
            except ValueError:
                raise BridgeError(f"Malformed message from BizHawk: {prefix[:20]!r}") from None
            while len(rest) < length:
                self._fill(deadline)
                rest = self._buffer.partition(b" ")[2]
            self._buffer = rest[length:]
            if length:
                return rest[:length].decode("utf-8")

    # --- requests ---

    def request(self, commands: Iterable[Command], timeout: float | None = None) -> list[str]:
        """Run commands in order inside BizHawk and return each one's result.

        If a command fails, the ones after it are not run and CommandError is raised.
        """
        lines = [_encode(command) for command in commands]
        if not lines:
            return []
        self._send("\n".join(lines))
        results: list[str] = []
        response = self._receive(self.timeout if timeout is None else timeout)
        for index, line in enumerate(response.split("\n")):
            status, _, payload = line.partition("\t")
            if status == "ok":
                results.append(payload)
            elif status == "err":
                raise CommandError(index, lines[index].split("\t")[0], payload)
            else:
                raise BridgeError(f"Malformed response from BizHawk: {line[:80]!r}")
        if len(results) != len(lines):
            raise BridgeError(f"Sent {len(lines)} commands but got {len(results)} results")
        return results

    def _one(self, *command: str | int, timeout: float | None = None) -> str:
        return self.request([command], timeout=timeout)[0]

    def ping(self) -> None:
        self._one("ping")

    def info(self) -> dict[str, str]:
        return dict(pair.split("=", 1) for pair in self._one("info").split("\t"))

    def framecount(self) -> int:
        return int(self._one("framecount"))

    def domains(self) -> dict[str, int]:
        """Memory domains the core exposes, with their sizes in bytes."""
        pairs = (pair.rsplit("=", 1) for pair in self._one("domains").split("\t"))
        return {name: int(size) for name, size in pairs}

    def read(self, domain: str, address: int, length: int) -> bytes:
        return bytes.fromhex(self._one("read", domain, address, length))

    def read_many(self, ranges: Iterable[tuple[str, int, int]]) -> list[bytes]:
        """Read several (domain, address, length) ranges in one round trip."""
        results = self.request(("read", *r) for r in ranges)
        return [bytes.fromhex(result) for result in results]

    def write(self, domain: str, address: int, data: bytes) -> None:
        """Change memory. For setting up tests; the bot never does this while playing."""
        self._one("write", domain, address, data.hex())

    def advance(self, frames: int = 1, buttons: Iterable[str] = ()) -> int:
        """Run frames with the given buttons held. Returns the emulator's frame count."""
        command = advance_command(frames, buttons)
        return int(self._one(*command, timeout=self.advance_timeout(frames)))

    def advance_timeout(self, frames: int) -> float:
        """How long to wait for a request that advances this many frames."""
        return self.timeout + frames * _SECONDS_PER_FRAME

    def save_slot(self, slot: int) -> None:
        self._one("save_slot", slot)

    def load_slot(self, slot: int) -> int:
        """Returns the frame count of the loaded state."""
        return int(self._one("load_slot", slot))

    def save_file(self, path: Path) -> None:
        self._one("save_file", str(path.resolve()))

    def load_file(self, path: Path) -> int:
        """Returns the frame count of the loaded state."""
        return int(self._one("load_file", str(path.resolve())))

    def screenshot(self, path: Path, overlay: bool = False) -> None:
        """Write a PNG. With `overlay`, it is BizHawk's window picture, drawings included."""
        self._one("screenshot", str(path.resolve()), "overlay" if overlay else "")

    def reset(self) -> int:
        """Power-cycle the console. Returns the frame count, which restarts from 0."""
        return int(self._one("reset"))

    def open_rom(self, path: Path) -> dict[str, str]:
        """Load another ROM from power-on. Returns `info` for it."""
        reply = self._one("open_rom", str(path.resolve()))
        return dict(pair.split("=", 1) for pair in reply.split("\t"))

    def set_speed(self, percent: int) -> None:
        """100 is real time. BizHawk allows up to 6400."""
        self._one("speed", percent)

    def draw_clear(self) -> None:
        self._one("draw_clear")

    def draw_text(
        self, x: int, y: int, text: str, colour: int = 0xFFFFFFFF, background: int | None = None
    ) -> None:
        """Colours are 0xAARRGGBB. Coordinates are game-screen pixels."""
        self._one("draw_text", x, y, _colour(colour), _colour(background), text)

    def draw_line(self, x1: int, y1: int, x2: int, y2: int, colour: int = 0xFFFFFFFF) -> None:
        self._one("draw_line", x1, y1, x2, y2, _colour(colour))

    def draw_box(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        colour: int = 0xFFFFFFFF,
        fill: int | None = None,
    ) -> None:
        self._one("draw_box", x1, y1, x2, y2, _colour(colour), _colour(fill))


def advance_command(frames: int = 1, buttons: Iterable[str] = ()) -> Command:
    """The command for Bridge.request that advances frames with buttons held."""
    held = sorted(set(buttons))
    unknown = [name for name in held if name not in BUTTONS]
    if unknown:
        raise ValueError(f"unknown button(s): {', '.join(unknown)}")
    return ("advance", frames, ",".join(held))


class BridgeListener:
    """Listens for BizHawk to connect. Use as a context manager."""

    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self._server.bind((host, port))
        except OSError as exc:
            self._server.close()
            raise BridgeError(
                f"Could not listen on {host}:{port} ({exc.strerror}). "
                "Is another bot already running?"
            ) from None
        self._server.listen(1)
        self._marker = listening_marker(port)
        self._marker.write_text(f"{host}:{port}\n")

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._marker.unlink(missing_ok=True)
        self._server.close()

    def accept(self, timeout: float) -> Bridge | None:
        """Wait for BizHawk to connect. Returns None if it does not within the timeout."""
        self._server.settimeout(timeout)
        try:
            conn, _ = self._server.accept()
        except TimeoutError:
            return None
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        # Close with a reset, never a graceful shutdown, even if this process is killed.
        # BizHawk's receive call spins forever on a graceful close but fails cleanly on a
        # reset, which lets the bridge script notice and wait for the next bot.
        # The linger option is two 16-bit fields on Windows and two ints elsewhere.
        linger = struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0)
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
        try:
            return Bridge(conn)
        except BaseException:
            conn.close()
            raise
