"""Bridge tests against a scripted stand-in for BizHawk, so no emulator is needed."""

import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from alttp_bot.bridge import (
    Bridge,
    BridgeError,
    BridgeListener,
    CommandError,
    advance_command,
    listening_marker,
    parse_hello,
)

HELLO = "hello alttp-bot-bridge 4\tsystem=SNES\tcore=BSNESv115+"


def frame(text: str) -> bytes:
    payload = text.encode()
    return str(len(payload)).encode() + b" " + payload


class FakeBizHawk:
    """Sends a greeting, then answers each request using `respond`."""

    def __init__(self, respond: Callable[[str], bytes], hello: str = HELLO) -> None:
        self.requests: list[str] = []
        self.peer, self._sock = socket.socketpair()
        self._respond = respond
        self._hello = hello
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        self._sock.sendall(frame(self._hello))
        buffer = b""
        while True:
            try:
                chunk = self._sock.recv(65536)
            except OSError:
                return
            if not chunk:
                return
            buffer += chunk
            while b" " in buffer:
                prefix, _, rest = buffer.partition(b" ")
                if len(rest) < int(prefix):
                    break
                request = rest[: int(prefix)].decode()
                buffer = rest[int(prefix) :]
                self.requests.append(request)
                try:
                    self._sock.sendall(self._respond(request))
                except OSError:
                    return

    def close(self) -> None:
        self._sock.close()
        self._thread.join(timeout=2)


def all_ok(request: str) -> bytes:
    return frame("\n".join("ok\t" for _ in request.split("\n")))


@pytest.fixture
def fake(request: pytest.FixtureRequest) -> Iterator[FakeBizHawk]:
    respond = getattr(request, "param", all_ok)
    peer = FakeBizHawk(respond)
    yield peer
    peer.close()


def responding(respond: Callable[[str], bytes]) -> pytest.MarkDecorator:
    return pytest.mark.parametrize("fake", [respond], indirect=True)


def test_parse_hello() -> None:
    hello = parse_hello("hello alttp-bot-bridge 1\tsystem=SNES\trom_name=A = B")
    assert hello.protocol == 1
    assert hello.fields == {"system": "SNES", "rom_name": "A = B"}


def test_parse_hello_rejects_other_messages() -> None:
    with pytest.raises(BridgeError):
        parse_hello("something else")


def test_connecting_reads_the_greeting(fake: FakeBizHawk) -> None:
    bridge = Bridge(fake.peer)
    assert bridge.hello.fields["core"] == "BSNESv115+"


def test_protocol_mismatch_is_rejected() -> None:
    peer = FakeBizHawk(all_ok, hello="hello alttp-bot-bridge 99\tsystem=SNES")
    with pytest.raises(BridgeError, match="protocol 99"):
        Bridge(peer.peer)
    peer.close()


def test_commands_are_batched_into_one_request(fake: FakeBizHawk) -> None:
    bridge = Bridge(fake.peer)
    assert bridge.request([("advance", 1, "Right"), ("read", "WRAM", 0x22, 2)]) == ["", ""]
    assert fake.requests == ["advance\t1\tRight\nread\tWRAM\t34\t2"]


@responding(lambda _: frame("ok\t0a0b") + frame("") + frame("ok\tff"))
def test_keepalive_probes_and_coalesced_messages(fake: FakeBizHawk) -> None:
    bridge = Bridge(fake.peer)
    assert bridge.read("WRAM", 0, 2) == b"\x0a\x0b"
    # The second answer already arrived with the first; nothing more is sent for it.
    fake._respond = lambda _: b""
    assert bridge.read("WRAM", 0, 1) == b"\xff"


@responding(lambda _: frame("ok\t\nerr\tunknown memory domain 'NOPE'"))
def test_command_error_names_the_failed_command(fake: FakeBizHawk) -> None:
    bridge = Bridge(fake.peer)
    with pytest.raises(CommandError, match="unknown memory domain") as exc:
        bridge.request([("ping",), ("read", "NOPE", 0, 1), ("ping",)])
    assert exc.value.index == 1
    assert exc.value.command == "read"


@responding(lambda _: frame("ok\t"))
def test_missing_results_are_an_error(fake: FakeBizHawk) -> None:
    bridge = Bridge(fake.peer)
    with pytest.raises(BridgeError, match="2 commands but got 1"):
        bridge.request([("ping",), ("ping",)])


@responding(lambda _: frame("ok\tWRAM=131072\tSystem Bus=16777216"))
def test_domains(fake: FakeBizHawk) -> None:
    assert Bridge(fake.peer).domains() == {"WRAM": 131072, "System Bus": 16777216}


@responding(lambda _: frame("ok\t"))
def test_write_sends_hex(fake: FakeBizHawk) -> None:
    Bridge(fake.peer).write("WRAM", 0x373, bytes([8, 0xFF]))
    assert fake.requests == ["write\tWRAM\t883\t08ff"]


@responding(lambda _: frame("ok\t121"))
def test_advance_sends_sorted_buttons(fake: FakeBizHawk) -> None:
    assert Bridge(fake.peer).advance(60, ["Right", "B"]) == 121
    assert fake.requests == ["advance\t60\tB,Right"]


def test_draw_commands_encode_colours(fake: FakeBizHawk) -> None:
    bridge = Bridge(fake.peer)
    bridge.draw_box(1, 2, 3, 4, 0xFFFF0000)
    bridge.draw_text(5, 6, "hi there", background=0x80000000)
    assert fake.requests == [
        "draw_box\t1\t2\t3\t4\tFFFF0000\t",
        "draw_text\t5\t6\tFFFFFFFF\t80000000\thi there",
    ]


def test_unknown_button_is_rejected_before_sending() -> None:
    with pytest.raises(ValueError, match="Turbo"):
        advance_command(1, ["Turbo"])


def test_arguments_cannot_break_the_framing(fake: FakeBizHawk) -> None:
    bridge = Bridge(fake.peer)
    with pytest.raises(ValueError, match="tabs or line breaks"):
        bridge.draw_text(0, 0, "two\nlines")
    assert fake.requests == []


def test_no_answer_times_out(fake: FakeBizHawk) -> None:
    bridge = Bridge(fake.peer)
    fake._respond = lambda _: b""
    with pytest.raises(BridgeError, match="did not answer"):
        bridge.request([("ping",)], timeout=0.1)


def test_a_lost_answer_times_out_though_bizhawk_goes_on_checking_we_are_alive(
    fake: FakeBizHawk,
) -> None:
    """A real run on seed Rv2lBbp2Gl stood still for eight hours: an answer was lost,
    and each check from BizHawk began the wait again."""
    bridge = Bridge(fake.peer)

    def only_checks(_request: str) -> bytes:
        for _check in range(20):
            fake._sock.sendall(frame(""))
            time.sleep(0.05)
        return frame("ok\t")

    fake._respond = only_checks
    with pytest.raises(BridgeError, match="did not answer"):
        bridge.request([("ping",)], timeout=0.2)


def test_a_request_is_whole_though_its_first_byte_is_lost() -> None:
    """Two nightly tests failed on a request BizHawk had cut short, its length read
    without the first digit."""
    ours, theirs = socket.socketpair()
    with ours, theirs:
        theirs.sendall(frame(HELLO))
        bridge = Bridge(ours)
        with pytest.raises(BridgeError, match="did not answer"):
            bridge.request([("read", "WRAM", 16, 149)] * 20, timeout=0.05)
        sent = theirs.recv(65536)
    for arrived in (sent, sent[1:]):
        length, _, payload = arrived.partition(b" ")
        assert int(length) == len(payload)


def test_closed_connection_is_reported(fake: FakeBizHawk) -> None:
    bridge = Bridge(fake.peer)
    fake.close()
    with pytest.raises(BridgeError):
        bridge.ping()


def test_close_says_goodbye(fake: FakeBizHawk) -> None:
    with Bridge(fake.peer):
        pass
    assert fake.requests == ["bye"]


def test_listener_accepts_and_marks_itself(tmp_path: Path) -> None:
    with BridgeListener("127.0.0.1", 0) as probe:
        port = probe._server.getsockname()[1]
    with BridgeListener("127.0.0.1", port) as listener:
        assert listening_marker(port).exists()
        assert listener.accept(timeout=0.05) is None
        client = socket.create_connection(("127.0.0.1", port))
        client.sendall(frame(HELLO))
        bridge = listener.accept(timeout=2)
        assert bridge is not None
        assert bridge.hello.protocol == 4
        client.close()
    assert not listening_marker(port).exists()


def test_listener_reports_port_in_use() -> None:
    with BridgeListener("127.0.0.1", 0) as first:
        port = first._server.getsockname()[1]
        with pytest.raises(BridgeError, match="Could not listen"):
            BridgeListener("127.0.0.1", port)
