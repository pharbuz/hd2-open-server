"""The exchange before a client of the internet list connects."""

from __future__ import annotations

import asyncio
import socket

import pytest

from hd2server.gamespy import admission
from hd2server.gamespy.admission import Admission, decode, encode

# The original server on 2026-12-26, to a greeting.
_RECORDED = bytes.fromhex("c39accd8c2cdc9cdcdd3a066fdffff")


def test_recorded_challenge() -> None:
    assert decode(_RECORDED) == b"c:lxbmimms\0"
    assert encode(b"c:lxbmimms\0") == _RECORDED
    # Some bytes are positive on the wire, and those count twice.
    assert decode(encode(b"c:\xc1\xe9\xff")) == b"c:\xc1\xe9\xff"
    assert encode(b"\xe1")[1:] == (0x410041).to_bytes(4, "little")


@pytest.mark.parametrize(
    "datagram", [b"", _RECORDED[-4:], _RECORDED[:-1], b"x" + _RECORDED[1:], encode(b"c" * 300)]
)
def test_other_datagrams_are_refused(datagram: bytes) -> None:
    assert decode(datagram) is None


class _Client:
    def __init__(self, server: Admission) -> None:
        assert server._transport is not None
        self.server: tuple[str, int] = server._transport.get_extra_info("sockname")
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", 0))
        self.socket.setblocking(False)

    async def say(self, text: bytes) -> None:
        await asyncio.get_running_loop().sock_sendto(self.socket, encode(text), self.server)

    async def hear(self) -> bytes | None:
        loop = asyncio.get_running_loop()
        async with asyncio.timeout(3):
            return decode(await loop.sock_recv(self.socket, 600))


def test_client_is_let_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(admission, "_REPEAT", 0.01)

    async def exchange() -> None:
        server = Admission("127.0.0.1", 0)
        await server.start()
        client = _Client(server)
        try:
            await client.say(b"r:early:An:na")  # Without a greeting it means nothing.
            await client.say(b"c:An:na\0")
            challenge = await client.hear()
            assert challenge is not None and len(challenge) == 11
            assert challenge[:2] == b"c:" and challenge[2:10].islower() and challenge[10] == 0
            assert await client.hear() == challenge  # Again until there is an answer.
            await client.say(b"r:0123abc:Bert")
            await client.say(b"c:An:na\0")
            assert await client.hear() == challenge
            await client.say(b"r:0123abc:An:na")
            while (heard := await client.hear()) == challenge:
                pass
            assert heard == b"m" == await client.hear()

            await client.say(b"c:Anna\0")  # The same client with another name begins again.
            while (heard := await client.hear()) == b"m":
                pass
            assert heard is not None and heard[:2] == b"c:" and heard != challenge
        finally:
            client.socket.close()
            server.close()

    asyncio.run(exchange())


def test_two_servers_do_not_talk_for_ever(monkeypatch: pytest.MonkeyPatch) -> None:
    """The challenge of one is a greeting to the other; a forged greeting began that."""
    monkeypatch.setattr(admission, "_REPEAT", 0.01)
    monkeypatch.setattr(admission, "_PATIENCE", 0.2)

    async def exchange() -> None:
        servers = Admission("127.0.0.1", 0), Admission("127.0.0.1", 0)
        for server in servers:
            await server.start()
        first, second = servers
        assert first._transport is not None and second._transport is not None
        for sender in (first, second):  # The first gets one that seems to come from itself, too.
            assert sender._transport is not None
            address = sender._transport.get_extra_info("sockname")
            first.datagram_received(encode(b"c:x"), address)
        async with asyncio.timeout(3):
            while first._guests or second._guests:
                await asyncio.sleep(0.02)
        assert first._timer is None and second._timer is None
        for server in servers:
            server.error_received(OSError("gone"))
            server.close()

    asyncio.run(exchange())


def test_challenges_become_rare(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(admission, "_PATIENCE", 100.0)
    guest = admission._Guest(b"Anna", b"c:abc", until=15.0)
    assert sum(guest.wants(n * 0.2) for n in range(100)) == 5 + 14
    guest.answer, guest.until = b"m", 30.0
    assert all(guest.wants(20 + n * 0.2) for n in range(40))


def test_number_of_guests_is_limited() -> None:
    async def exchange() -> None:
        server = Admission("127.0.0.1", 0)
        for number in range(20):
            server.datagram_received(encode(b"c:Anna"), ("10.0.0.1", 1000 + number))
        assert len(server._guests) == 8
        server.datagram_received(encode(b"r:0:Anna"), ("10.0.0.1", 1000))
        for number in range(200):
            server.datagram_received(encode(b"c:Anna"), (f"10.0.1.{number}", 1000))
        assert len(server._guests) == 100
        # Who has answered keeps the place; of the others the newest are there.
        assert [ip for ip, _ in server._guests][:2] == ["10.0.0.1", "10.0.1.101"]
        server.close()

    asyncio.run(exchange())
