"""Tests for the GameSpy query responder."""

from __future__ import annotations

import socket

from hd2server.net.gamespy import (
    QUERY_PACKET,
    GameSpyResponder,
    Player,
    ServerInfo,
    build_response,
)


def test_query_packet_bytes() -> None:
    assert QUERY_PACKET == bytes((0xFE, 0xFD, 0x00, 0x43, 0x4F, 0x52, 0x59, 0xFF, 0xFF, 0xFF))


def test_build_response_shape() -> None:
    info = ServerInfo(
        hostname="Test Server",
        mapname="Africa1",
        gametype="deathmatch",
        numplayers=1,
        maxplayers=32,
    )
    response = build_response(QUERY_PACKET, info)
    assert response is not None
    text = response.decode("ascii")
    assert text.startswith("\\gamename\\hd2\\")
    assert "\\hostname\\Test Server\\" in text
    assert "\\mapname\\Africa1\\" in text
    assert "\\numplayers\\1\\" in text
    assert text.endswith("\\queryid\\1.1\\final\\")


def test_non_query_ignored() -> None:
    assert build_response(b"not a query", ServerInfo()) is None


def test_responder_roundtrip() -> None:
    info = ServerInfo(
        hostname="HD2 Test",
        mapname="Normandy",
        gametype="occupation",
        numplayers=2,
        maxplayers=16,
        players=[
            Player(name="Alice", score=10, ping=40, team=0),
            Player(name="Bob", score=8, ping=55, team=1),
        ],
    )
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
    text = data.decode("ascii")
    assert "\\hostname\\HD2 Test\\" in text
    assert text.endswith("\\final\\")

    client.close()
    responder.close()
