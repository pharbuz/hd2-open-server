"""Loopback UDP integration tests for the DirectPlay 8 host."""

from __future__ import annotations

import asyncio
import socket
from struct import pack
from time import monotonic
from uuid import UUID

import pytest

from hd2server.directplay import host as host_module
from hd2server.directplay.core import ACK_CONNECT_INFO, ConnectInfo, SendConnectInfo
from hd2server.directplay.host import DP8Host
from hd2server.directplay.reliable import (
    PROTOCOL_VERSION,
    CFrame,
    ControlFlag,
    DataFrame,
    ExOpCode,
    ReliableConnection,
    SackFrame,
)


@pytest.mark.parametrize("initial_keepalive", [True, False], ids=["captured", "core-direct"])
def test_host_completes_udp_handshake(initial_keepalive: bool) -> None:
    asyncio.run(asyncio.wait_for(_handshake(initial_keepalive), timeout=5))


async def _handshake(initial_keepalive: bool) -> None:
    host = DP8Host("127.0.0.1", 0, session_name="Loopback", keepalive_interval=0.02)
    await host.start()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(host.address)
            sock.setblocking(False)
            client_addr = sock.getsockname()
            loop = asyncio.get_running_loop()

            async def send(data: bytes) -> None:
                await loop.sock_sendall(sock, data)

            async def receive() -> bytes:
                return await loop.sock_recv(sock, 4096)

            client = ReliableConnection(session_id=0xD184C158, msg_id=7)
            connect = client.connect(timestamp=123)
            await send(connect)
            reply = await receive()
            connected = CFrame.decode(reply)
            assert connected.opcode == ExOpCode.CONNECTED
            assert connected.poll
            assert connected.version == PROTOCOL_VERSION
            assert connected.response_id == 7
            assert connected.session_id == client.session_id
            assert not host.is_established(client_addr)

            if initial_keepalive:
                confirm = client.handle(reply, timestamp=124)
                assert confirm is not None
                await send(confirm)
                # Captured client and server each send a seq=0, nrcv=0 KeepAlive.
                first_keepalive = DataFrame(
                    command=0x3F, control=0x02, seq=0, next_receive=0, session_id=client.session_id
                )
                await send(first_keepalive.encode())
                assert await receive() == first_keepalive.encode()

            # A SACK must not overwrite the DFRAME sequence counters.
            await send(SackFrame(ExOpCode.SACK, 1, 0, 100, 200, 125).encode())
            info = ConnectInfo(name="Test Żółw")
            await send(
                DataFrame(command=0x7F, seq=1, next_receive=1, payload=info.encode()).encode()
            )
            response = await receive()
            assert response[:4] == b"\x7f\x00\x01\x02"
            payload = DataFrame.decode(response).payload
            core = SendConnectInfo.decode(payload)
            assert core.encode() == payload
            assert core.guid_application == bytes.fromhex("82b0e52aa0cfd4119e1d0050fc213de6")
            assert UUID(bytes_le=core.guid_instance).version == 4
            assert core.session_name == "Loopback"
            server, player = core.entries
            assert server.flags == 0x402
            assert player.flags == 0x200
            assert player.name == "Test Żółw"
            assert player.dpnid == core.dpnid != server.dpnid
            assert not host.is_established(client_addr)

            await send(
                DataFrame(command=0x7F, seq=2, next_receive=2, payload=ACK_CONNECT_INFO).encode()
            )
            ack = SackFrame.decode(await receive())
            assert (ack.nseq, ack.nrcv) == (2, 3)
            assert host.is_established(client_addr)

            for seq in (2, 3):
                keepalive = await receive()
                assert (
                    keepalive
                    == DataFrame(
                        command=0x3F,
                        control=0x02,
                        seq=seq,
                        next_receive=3,
                        session_id=client.session_id,
                    ).encode()
                )

            await send(CFrame(ExOpCode.HARD_DISCONNECT, 0, 0, client.session_id, 126).encode())
            await send(connect)
            # KeepAlives may already be queued. A new CONNECTED proves the disconnect was processed.
            while (reply := await receive())[0] == 0x3F:
                pass
            assert CFrame.decode(reply).opcode == ExOpCode.CONNECTED
            assert not host.is_established(client_addr)
    finally:
        host.close()


def test_leaving_client_gets_the_original_answer() -> None:
    # Client "Anna" of original-leave-2026-12-22.log; a real client sends the same frame.
    async def exchange() -> None:
        host = DP8Host("127.0.0.1", 0, keepalive_interval=60)
        released: list[int] = []
        host.release = released.append
        await host.start()
        loop = asyncio.get_running_loop()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect(host.address)
                sock.setblocking(False)
                connection = ReliableConnection(5, next_receive=3, next_send=4)
                connection.state = "established"
                host._clients[sock.getsockname()] = host_module._Client(connection, 77, monotonic())

                async def ask(frame: str) -> list[bytes]:
                    await loop.sock_sendall(sock, bytes.fromhex(frame))
                    async with asyncio.timeout(2):
                        return [await loop.sock_recv(sock, 4096) for _ in range(2)]

                await loop.sock_sendall(sock, bytes.fromhex("3f080404"))  # Out of order.
                ack, end = await ask("3f080304")
                assert ack[:8].hex() == "8006010004040000"
                assert end.hex() == "3f080404"
                assert released == [77]
                assert not host.is_established(sock.getsockname())
                ack, end = await ask("3f090304")  # Our answer was lost.
                assert ack[:8].hex() == "8006010004040000"
                assert end.hex() == "3f090404"
                await loop.sock_sendall(sock, bytes.fromhex("8006010004050000c6a27a39"))
                async with asyncio.timeout(2):
                    while host._clients:
                        await asyncio.sleep(0.005)
                assert released == [77]
        finally:
            host.close()

    asyncio.run(exchange())


@pytest.mark.parametrize("state", ["connected", "awaiting_ack", "established"])
def test_leaving_at_any_time_releases_the_player_once(state: str) -> None:
    host = DP8Host()
    released: list[int] = []
    sent: list[bytes] = []
    host.release = released.append
    host._send = lambda data, addr: sent.append(data)  # type: ignore[method-assign]
    addr = ("127.0.0.1", 2302)
    connection = ReliableConnection(5, state=state, next_receive=255, next_send=255)
    host._clients[addr] = host_module._Client(connection, 77, monotonic())
    host._handle_data(bytes.fromhex("3f08ffff"), addr)
    assert [data[:4].hex() for data in sent] == ["80060100", "3f08ff00"]
    assert sent[0][4:6].hex() == "ff00"
    if state == "connected":  # The last answer is lost, and the client goes silent.
        host._clients[addr].last_seen -= 1000
        host._drop_silent_clients()
    elif state == "awaiting_ack":  # It starts again.
        host._forget(addr)
    else:
        host._handle_command(bytes.fromhex("800601000000000000000000"), addr)
    assert not host._clients
    assert released == [77]


def test_silent_clients_are_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(host_module, "_CLIENT_IDLE_TIMEOUT", 0.3)

    async def exchange() -> None:
        host = DP8Host("127.0.0.1", 0, keepalive_interval=0.02)
        await host.start()
        try:
            with (
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as silent,
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as live,
            ):
                loop = asyncio.get_running_loop()
                info = ConnectInfo(name="Test").encode()
                for sock, session_id in ((silent, 1), (live, 2)):
                    sock.connect(host.address)
                    sock.setblocking(False)
                    await loop.sock_sendall(sock, ReliableConnection(session_id).connect(0))
                    for seq, payload in ((1, info), (2, ACK_CONNECT_INFO)):
                        frame = DataFrame(command=0x7F, seq=seq, next_receive=seq, payload=payload)
                        await loop.sock_sendall(sock, frame.encode())
                    while not host.is_established(sock.getsockname()):
                        await asyncio.sleep(0.005)
                # Only one client keeps acknowledging, for twice the time limit.
                deadline = loop.time() + 0.6
                while loop.time() < deadline:
                    await loop.sock_sendall(live, SackFrame(ExOpCode.SACK, 1, 0, 2, 3, 0).encode())
                    await asyncio.sleep(0.02)
                assert host.is_established(live.getsockname())
                assert not host.is_established(silent.getsockname())
                assert len(host._clients) == 1
        finally:
            host.close()

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_lost_connect_info_reply_is_repeated() -> None:
    async def exchange() -> None:
        host = DP8Host("127.0.0.1", 0)
        await host.start()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect(host.address)
                sock.setblocking(False)
                loop = asyncio.get_running_loop()

                async def request(seq: int, payload: bytes, control: int = 0) -> bytes:
                    frame = DataFrame(
                        command=0x7F, control=control, seq=seq, next_receive=seq, payload=payload
                    )
                    await loop.sock_sendall(sock, frame.encode())
                    async with asyncio.timeout(1):
                        return await loop.sock_recv(sock, 4096)

                await loop.sock_sendall(sock, ReliableConnection(1).connect(0))
                await loop.sock_recv(sock, 4096)
                info = ConnectInfo(name="Test").encode()
                lost = DataFrame.decode(await request(1, info))
                for _ in range(2):
                    repeated = DataFrame.decode(await request(1, info, ControlFlag.RETRY))
                    assert repeated.control == ControlFlag.RETRY
                    # The same message, with the same player ID, in the same place.
                    assert (repeated.seq, repeated.next_receive) == (lost.seq, lost.next_receive)
                    assert repeated.payload == lost.payload
                assert not host.is_established(sock.getsockname())
                ack = SackFrame.decode(await request(2, ACK_CONNECT_INFO))
                assert (ack.nseq, ack.nrcv) == (2, 3)
                assert host.is_established(sock.getsockname())
        finally:
            host.close()

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_connection_number_comes_from_the_game_session() -> None:
    admitted: list[tuple[str, int, str]] = []
    released: list[int] = []

    def admit(name: str, dpnid: int, ip: str) -> int | None:
        admitted.append((name, dpnid, ip))
        return 7 if len(admitted) == 1 else None

    async def exchange() -> None:
        host = DP8Host("127.0.0.1", 0)
        host.admit = admit
        host.release = released.append
        await host.start()
        try:
            with (
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as first,
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as second,
            ):
                loop = asyncio.get_running_loop()
                info = DataFrame(
                    command=0x7F, seq=1, next_receive=1, payload=ConnectInfo(name="Test").encode()
                ).encode()
                for sock in (first, second):
                    sock.connect(host.address)
                    sock.setblocking(False)
                    await loop.sock_sendall(sock, ReliableConnection(5).connect(0))
                    await loop.sock_recv(sock, 4096)
                    await loop.sock_sendall(sock, info)
                reply = DataFrame.decode(await loop.sock_recv(first, 4096))
                core = SendConnectInfo.decode(reply.payload)
                assert core.reply == b"\x07"
                assert admitted[0] == ("Test", core.dpnid, "127.0.0.1")
                while len(admitted) < 2:
                    await asyncio.sleep(0.005)
                # A full session refuses the second client, which then leaves.
                refusal = DataFrame.decode(await loop.sock_recv(second, 4096))
                assert (
                    refusal.payload
                    == bytes.fromhex("c500000060821580") + pack("<2I", 12, 1) + b"\3"
                )
                await loop.sock_sendall(second, info)
                again = DataFrame.decode(await loop.sock_recv(second, 4096))
                assert again.payload == refusal.payload and again.control == ControlFlag.RETRY
                assert len(admitted) == 2
                frame = DataFrame(seq=2, next_receive=2, command=0x7F, payload=ACK_CONNECT_INFO)
                await loop.sock_sendall(second, frame.encode())
                await loop.sock_sendall(second, bytes.fromhex("3f080202"))
                SackFrame.decode(await loop.sock_recv(second, 4096))
                assert await loop.sock_recv(second, 4096) == bytes.fromhex("3f080203")
                assert released == []  # That player was never let in.
                await loop.sock_sendall(second, ReliableConnection(8).connect(0))
                await loop.sock_recv(second, 4096)
                await loop.sock_sendall(
                    second, CFrame(ExOpCode.HARD_DISCONNECT, 0, 0, 8, 1).encode()
                )
                while len(host._clients) > 1:
                    await asyncio.sleep(0.005)
                assert list(host._clients) == [first.getsockname()]
                host.drop(core.dpnid + 1)
                assert len(host._clients) == 1
                released.clear()
                # The same client starts again without a disconnect: the old player goes.
                await loop.sock_sendall(first, ReliableConnection(6).connect(0))
                await loop.sock_recv(first, 4096)
                assert released == [core.dpnid]
                host.release = lambda dpnid: released.append(-dpnid)
                bye = CFrame(ExOpCode.HARD_DISCONNECT, 0, 0, 6, 1).encode()
                await loop.sock_sendall(first, bye)
                while host._clients:
                    await asyncio.sleep(0.005)
                assert len(released) == 2
                # The game session removes a client on its own.
                await loop.sock_sendall(first, ReliableConnection(7).connect(0))
                await loop.sock_recv(first, 4096)
                (client,) = host._clients.values()
                host.drop(client.player_id)
                assert not host._clients
        finally:
            host.close()

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


@pytest.mark.parametrize(
    ("version", "server", "refused"),
    [
        ((1, 12, 1), 1, False),
        ((1, 11, 1), 1, True),
        ((0, 12, 1), 1, True),
        # Editions, as the two original servers did on 2026-12-25.
        ((1, 12, 2), 1, False),
        ((1, 12, 1), 2, True),
        ((1, 12, 2), 2, False),
    ],
)
def test_other_versions_are_refused(
    version: tuple[int, int, int], server: int, refused: bool
) -> None:
    # hd2_v4_loopback.pcapng: a real client of version 1.12 sends 84 bytes that begin like this.
    data = (bytes(20) + pack("<3I", *version)).ljust(84, b"\0")

    async def exchange(data: bytes, refused: bool) -> None:
        host = DP8Host("127.0.0.1", 0)
        host.edition = server
        released: list[int] = []
        host.release = released.append
        await host.start()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect(host.address)
                sock.setblocking(False)
                loop = asyncio.get_running_loop()
                await loop.sock_sendall(sock, ReliableConnection(5).connect(0))
                await loop.sock_recv(sock, 4096)
                payload = ConnectInfo(name="Test", connect_data=data).encode()
                info = DataFrame(command=0x7F, seq=1, next_receive=1, payload=payload)
                await loop.sock_sendall(sock, info.encode())
                reply = DataFrame.decode(await loop.sock_recv(sock, 4096)).payload
                assert (reply[:4] == b"\xc5\0\0\0" and reply[16:] == b"\7") == refused
                (client,) = host._clients.values()
                host.drop(client.player_id)
                assert len(released) == (not refused)
        finally:
            host.close()

    asyncio.run(asyncio.wait_for(exchange(data, refused), timeout=5))
    asyncio.run(asyncio.wait_for(exchange(data[:-1], True), timeout=5))
