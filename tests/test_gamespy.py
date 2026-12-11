"""Tests for the GameSpy query responder."""

from __future__ import annotations

import socket

from hd2server.net.gamespy import (
    QUERY_PACKET,
    GameSpyResponder,
    ServerInfo,
    build_response,
)

# Byte-exact response captured from the ORIGINAL dedicated server
# (hd2ds.exe -port 11007 -sessionname testgame -mapname Africa1 -style deathmatch
#  -dedicated 1), 238 bytes.
CAPTURED_RESPONSE = bytes.fromhex(
    "00434f5259686f73746e616d65007465737467616d650067616d6576657200312e3132"
    "00686f7374706f7274003131303037006d61706e616d650041667269636131006e756d"
    "706c61796572730030006d6178706c61796572730033320067616d656d6f6465003000"
    "67616d65747970650044656174686d6174636800697364656469636174656400310070"
    "617373776f7264003000766f69636563686174003000657870616e73696f6e00310000"
    "0000706c617965725f0073636f72655f006465617468735f0070696e675f007465616d"
    "5f000000017465616d5f740073636f72655f74000061786973003000"
)


def test_query_packet_bytes() -> None:
    assert QUERY_PACKET == bytes((0xFE, 0xFD, 0x00, 0x43, 0x4F, 0x52, 0x59, 0xFF, 0xFF, 0xFF))


def test_matches_original_server_byte_for_byte() -> None:
    info = ServerInfo(
        hostname="testgame",
        mapname="Africa1",
        gametype="Deathmatch",
        numplayers=0,
        maxplayers=32,
        host_port=11007,
        dedicated=True,
        password=False,
        voicechat=False,
        expansion=1,
    )
    assert build_response(QUERY_PACKET, info) == CAPTURED_RESPONSE


def test_non_query_ignored() -> None:
    assert build_response(b"not a query", ServerInfo()) is None


def test_responder_roundtrip() -> None:
    info = ServerInfo(hostname="HD2 Test", mapname="Normandy", host_port=11007)
    responder = GameSpyResponder(info, query_port=0)  # ephemeral port
    port = responder._sock.getsockname()[1]

    client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    client.settimeout(2)
    client.sendto(QUERY_PACKET, ("127.0.0.1", port))

    result = responder.serve_once()
    assert result is not None
    request, response = result
    assert request == QUERY_PACKET

    data, _ = client.recvfrom(4096)
    assert data.startswith(b"\x00CORYhostname\x00HD2 Test\x00")

    client.close()
    responder.close()
