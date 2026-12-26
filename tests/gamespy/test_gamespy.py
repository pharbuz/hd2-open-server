"""Tests for the GameSpy query responder."""

from __future__ import annotations

from hd2server.gamespy.master import build_heartbeat
from hd2server.gamespy.query import (
    QUERY_PACKET,
    PlayerInfo,
    ServerInfo,
    Status,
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


def test_players_and_teams_follow_their_field_names() -> None:
    """The layout of the original's program; no answer with players was recorded."""
    players = [
        PlayerInfo(b"Anna", 12, 3, 45, 1),
        PlayerInfo(b"Zo\xeb", -11, 1),
        PlayerInfo(b"C\0D"),
    ]
    info = ServerInfo(status=lambda: Status(players, (250, 40)))
    answer = build_response(QUERY_PACKET, info)
    assert answer is not None and answer.endswith(
        b"expansion\x001\0\0"
        b"\0\3player_\0score_\0deaths_\0ping_\0team_\0\0"
        b"Anna\x0012\x003\x0045\x001\0"
        b"Zo\xeb\0-11\x001\x000\x002\0"
        b"C?D\x000\x000\x000\x002\0"
        b"\0\2team_t\0score_t\0\0axis\x00250\0allied\x0040\0"
    )


def test_a_long_answer_is_cut() -> None:
    players = [PlayerInfo(b"x" * 60)] * 40
    answer = build_response(QUERY_PACKET, ServerInfo(status=lambda: Status(players)))
    assert answer is not None and len(answer) == 0x800 and answer[-1] == 0


def test_answer_of_a_cooperative_server_matches_the_recording() -> None:
    """The add-on's server on 2026-12-26; its heartbeat had the same behind its own fields."""
    recorded = bytes.fromhex(
        "00434f5259686f73746e616d65006f726967696e616c0067616d6576657200312e313200686f7374706f"
        "7274003331353637006d61706e616d65004c6962796131006e756d706c61796572730030006d6178706c"
        "617965727300360067616d656d6f646500300067616d657479706500436f6f7065726174697665006973"
        "64656469636174656400310070617373776f7264003000766f69636563686174003000657870616e7369"
        "6f6e003200000000706c617965725f0073636f72655f006465617468735f0070696e675f007465616d5f"
        "000000027465616d5f740073636f72655f74000061786973003000616c6c696564003000"
    )
    info = ServerInfo(
        hostname="original",
        mapname="Libya1",
        gametype="Cooperative",
        maxplayers=6,
        host_port=31567,
        expansion=2,
        status=lambda: Status(team_scores=(0, 0)),
    )
    assert build_response(QUERY_PACKET, info) == recorded
    heartbeat = build_heartbeat(b"abcd", info, (), statechanged=3)
    assert heartbeat.endswith(b"\0gamename\0hd2\0" + recorded[5:])
