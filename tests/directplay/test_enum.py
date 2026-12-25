"""Loopback UDP tests for DirectPlay 8 LAN enumeration."""

from __future__ import annotations

import asyncio
import socket
from struct import unpack_from
from uuid import UUID

import pytest

from hd2server.directplay import host as host_module
from hd2server.directplay.host import DP8Host
from hd2server.directplay.reliable import CFrame, ExOpCode, ReliableConnection

# Frames 41 and 42 in captures/hd2_v4_loopback.pcapng, UDP payloads only.
_QUERY = bytes.fromhex("0002210d0182b0e52aa0cfd4119e1d0050fc213de600000000")
_RESPONSE = bytes.fromhex(
    "0003210d6a00000010000000500000000100000000000000010000005800000012000000"
    "000000000000000000000000000000000000000000000000a9cfbc113d17c141a9916cd3"
    "ddc9c26e82b0e52aa0cfd4119e1d0050fc213de67400650073007400670061006d006500"
    "00000499c9a58d85c5003004200878da1300"
)


def test_enum_matches_capture_and_shares_handshake_socket() -> None:
    asyncio.run(asyncio.wait_for(_enum_then_connect(), timeout=2))


async def _enum_then_connect() -> None:
    host = DP8Host("127.0.0.1", 0, session_name="testgame")
    host.map_name = "Africa1"
    await host.start()
    try:
        loop = asyncio.get_running_loop()
        with (
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as browser,
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as player,
        ):
            browser.bind(("127.0.0.1", 0))
            browser.setblocking(False)
            player.connect(host.address)
            player.setblocking(False)
            assert browser.getsockname()[1] != player.getsockname()[1]
            assert not host.is_established(browser.getsockname())

            await loop.sock_sendto(browser, _QUERY, host.address)
            packet, sender = await loop.sock_recvfrom(browser, 4096)
            assert sender == ("127.0.0.1", host.address[1])
            assert not host.is_established(browser.getsockname())
            assert int.from_bytes(packet[:2], "big") == 0x0003
            assert packet[2:4] == _QUERY[2:4]
            name_offset, name_size = unpack_from("<II", packet, 28)
            name_start = 4 + name_offset
            assert packet[name_start : name_start + name_size].decode("utf-16le") == "testgame\0"
            assert UUID(bytes_le=packet[60:76]).version == 4
            assert packet[:60] + _RESPONSE[60:76] + packet[76:] == _RESPONSE

            client = ReliableConnection(session_id=0xD184C158, msg_id=7)
            await loop.sock_sendall(player, client.connect(timestamp=123))
            connected = CFrame.decode(await loop.sock_recv(player, 4096))
            assert connected.opcode == ExOpCode.CONNECTED
            assert connected.session_id == client.session_id
    finally:
        host.close()


def test_enum_validates_query_type_and_application() -> None:
    asyncio.run(asyncio.wait_for(_filter_queries(), timeout=2))


async def _filter_queries() -> None:
    name = "LAN Żółw 🎮"
    host = DP8Host("127.0.0.1", 0, session_name=name)
    await host.start()
    try:
        loop = asyncio.get_running_loop()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as browser:
            browser.connect(host.address)
            browser.setblocking(False)
            for invalid in (_QUERY[:4], _QUERY[:20], _QUERY[:5] + bytes(16), _QUERY[:4] + b"\x03"):
                await loop.sock_sendall(browser, invalid)
            # The next, unfiltered query uses a distinct token; preceding queries get no reply.
            await loop.sock_sendall(browser, bytes.fromhex("0002563402"))
            packet = await loop.sock_recv(browser, 4096)
            assert packet[:4] == bytes.fromhex("00035634")
            reply_offset, reply_size = unpack_from("<II", packet, 4)
            name_offset, name_size = unpack_from("<II", packet, 28)
            assert name_offset + name_size == reply_offset
            assert packet[4 + name_offset : 4 + reply_offset].decode("utf-16le") == name + "\0"
            assert len(packet) == 4 + reply_offset + reply_size
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(loop.sock_recv(browser, 4096), timeout=0.1)
    finally:
        host.close()


def test_lan_list_shows_players_and_capacity() -> None:
    # The original server with -maxclients 9 and 8, and with 1 to 17 of 32 players
    # (original-eighteen-clients-2026-12-22.log and its console output).
    for players, capacity, numbers in (
        (0, 9, "60 02 78"),
        (0, 8, "20 02 78"),
        (0, 15, "e0 03 78"),
        (0, 16, "e0 03 78"),  # Not the original's "20 04 78": the client cannot join that.
        (3, 16, "20 34 78"),
        (1, 32, "20 18 78"),
        (15, 32, "20 f8 78"),
        (16, 32, "20 08 79"),
        (17, 32, "20 18 79"),
    ):
        data = host_module._listing("Africa1", players, capacity)
        assert data[:10].hex() == "0499c9a58d85c5003004"
        assert data[10:13].hex(" ") == numbers
        assert data[13:].hex() == "da1300"


def test_lan_list_shows_the_map() -> None:
    # Answers of the original server without players, 2026-12-22.
    for name, answer in (
        ("Africa1", "0499c9a58d85c5003004200878da1300"),
        ("Normandy", "38bdc9b585b991e5013004200878da1300"),
        ("Burma1", "08d5c9b585c5003004200878da1300"),
    ):
        assert host_module._listing(name, 0, 32).hex() == answer


def test_lan_list_tells_the_edition() -> None:
    base, sabre = (
        int.from_bytes(host_module._listing("Libya1", 0, 32, edition=edition), "little")
        for edition in (host_module.BASE_GAME, host_module.SABRE_SQUADRON)
    )
    assert (base ^ sabre).bit_count() == 2  # 1 and 2.
