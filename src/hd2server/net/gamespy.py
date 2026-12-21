"""GameSpy query protocol — server-side responder (HD2).

Confirmed against the ORIGINAL dedicated server (captured 2026-12-11):

* Client→server query packet (from a community C# query sample, not redistributed):
  ``FE FD 00 43 4F 52 59 FF FF FF`` (0xFE 0xFD header, 0x00, ``"CORY"``, 0xFFFFFF).
* Query port = game session port + 2 (server on 11001 → query on 11003); equivalently
  base port + 3. The dedicated server binds base+1..base+3.
* Response is a NULL-separated key/value stream (NOT the classic ``\\key\\value\\``
  GameSpy text form): ``\\x00`` + ``"CORY"`` echo, then ``key\\x00value\\x00`` pairs.

Captured response for an empty server (``-port 11007 -mapname Africa1 -sessionname
testgame -style deathmatch -dedicated 1``), 238 bytes, decoded field order:

    \\x00 CORY
    hostname testgame
    gamever 1.12
    hostport 11007
    mapname Africa1
    numplayers 0
    maxplayers 32
    gamemode 0
    gametype Deathmatch
    isdedicated 1
    password 0
    voicechat 0
    expansion 1
    \\x00\\x00\\x00
    player_ score_ deaths_ ping_ team_        (field names; empty for 0 players)
    \\x00\\x00
    \\x01 team_t score_t                         (team fields; 0x01 = team marker)
    \\x00
    axis 0
    \\x00

The per-player / per-team populated encodings are NOT yet captured — reproduce the
empty-server form byte-for-byte and revisit once a populated capture is available.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass

QUERY_PACKET = bytes((0xFE, 0xFD, 0x00, 0x43, 0x4F, 0x52, 0x59, 0xFF, 0xFF, 0xFF))

GAME_VERSION = "1.12"  # captured from the original server response


@dataclass
class ServerInfo:
    """Server state exposed to the GameSpy query (display names, not raw config)."""

    hostname: str = "HD2 Server"
    mapname: str = ""
    gametype: str = "Deathmatch"  # display name, e.g. "Deathmatch", "Occupation"
    numplayers: int = 0
    maxplayers: int = 32
    host_port: int = 11007  # base port reported in ``hostport``
    dedicated: bool = True
    password: bool = False
    voicechat: bool = False
    expansion: int = 1  # Sabre Squadron installed


def _encode_response(info: ServerInfo, token: bytes) -> bytes:
    out = bytearray(b"\x00" + token)

    def field(key: bytes, value: bytes) -> None:
        out.extend(key)
        out.extend(b"\x00")
        out.extend(value)
        out.extend(b"\x00")

    field(b"hostname", info.hostname.replace("\0", "?").encode("latin-1", errors="replace"))
    field(b"gamever", GAME_VERSION.encode("ascii"))
    field(b"hostport", str(info.host_port).encode("ascii"))
    field(b"mapname", info.mapname.encode("latin-1"))
    field(b"numplayers", str(info.numplayers).encode("ascii"))
    field(b"maxplayers", str(info.maxplayers).encode("ascii"))
    field(b"gamemode", b"0")
    field(b"gametype", info.gametype.encode("latin-1"))
    field(b"isdedicated", b"1" if info.dedicated else b"0")
    field(b"password", b"1" if info.password else b"0")
    field(b"voicechat", b"1" if info.voicechat else b"0")
    field(b"expansion", str(info.expansion).encode("ascii"))

    out += b"\x00\x00\x00"
    out += b"player_\x00score_\x00deaths_\x00ping_\x00team_\x00"
    out += b"\x00\x00"
    out += b"\x01"
    out += b"team_t\x00score_t\x00"
    out += b"\x00"
    field(b"axis", b"0")
    return bytes(out)


def build_response(request: bytes, info: ServerInfo) -> bytes | None:
    """Answer a full QR2 query, echoing its four-byte transaction token."""
    if len(request) != len(QUERY_PACKET) or request[:3] != QUERY_PACKET[:3]:
        return None
    if request[7:] != QUERY_PACKET[7:]:
        return None
    return _encode_response(info, request[3:7])


class GameSpyResponder:
    """UDP responder for the GameSpy query port (game session port + 2)."""

    def __init__(self, info: ServerInfo, query_port: int) -> None:
        self._info = info
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind(("0.0.0.0", query_port))
        self._sock.settimeout(0.5)

    def serve_once(self) -> tuple[bytes, bytes] | None:
        """Block up to 0.5 s for one query; return ``(request, response)`` or ``None``."""
        try:
            request, addr = self._sock.recvfrom(2048)
        except OSError:
            return None
        response = build_response(request, self._info)
        if response is not None:
            self._sock.sendto(response, addr)
        return request, response if response is not None else b""

    def close(self) -> None:
        self._sock.close()
