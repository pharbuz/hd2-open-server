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
    \\x00                                       (end of the fields)
    \\x00\\x00 player_ score_ deaths_ ping_ team_ \\x00   (number of players, field names, end)
    \\x00\\x01 team_t score_t \\x00                      (number of teams, field names, end)
    axis 0

With players the values follow the field names, player after player, each as text with a NUL
[CONFIRMED: static, HD2DS.exe 0x795AD0, 0x77A770, 0x77A8F0, 0x77AAA0]. The numbers are
big-endian. Deathmatch has one team, the other styles have "axis" and "allied"; the empty answers
of the other styles were recorded too. No answer with players was recorded (docs/protocol.md).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

QUERY_PACKET = bytes((0xFE, 0xFD, 0x00, 0x43, 0x4F, 0x52, 0x59, 0xFF, 0xFF, 0xFF))

GAME_VERSION = "1.12"  # captured from the original server response

NO_SIDE = 2  # Of a player who has not appeared on the map yet; the Axis are 0, the Allies 1.
_TEAM_NAMES = (b"axis", b"allied")
_MAX_RESPONSE = 0x800  # The original's buffer; it leaves out what does not fit.


@dataclass(frozen=True, slots=True)
class PlayerInfo:
    """One line in the server browser's list of players."""

    name: bytes
    score: int = 0
    deaths: int = 0
    ping: int = 0  # Milliseconds.
    team: int = NO_SIDE


@dataclass(frozen=True, slots=True)
class Status:
    """What changes during the game."""

    players: Sequence[PlayerInfo] = ()
    team_scores: Sequence[int] = (0,)  # The Axis first; deathmatch has only one.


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
    expansion: int = 1  # 2 for a server of Sabre Squadron, which also has its maps.
    status: Callable[[], Status] = field(default=Status)  # Asked for every answer.


def with_status(start: bytes, info: ServerInfo) -> bytes:
    """Put the fields, the players and the teams behind the start of a message."""
    out = bytearray(start)

    def add(key: bytes, value: bytes) -> None:
        out.extend(key)
        out.extend(b"\x00")
        out.extend(value)
        out.extend(b"\x00")

    add(b"hostname", info.hostname.replace("\0", "?").encode("latin-1", errors="replace"))
    add(b"gamever", GAME_VERSION.encode("ascii"))
    add(b"hostport", str(info.host_port).encode("ascii"))
    add(b"mapname", info.mapname.encode("latin-1"))
    add(b"numplayers", str(info.numplayers).encode("ascii"))
    add(b"maxplayers", str(info.maxplayers).encode("ascii"))
    add(b"gamemode", b"0")
    add(b"gametype", info.gametype.encode("latin-1"))
    add(b"isdedicated", b"1" if info.dedicated else b"0")
    add(b"password", b"1" if info.password else b"0")
    add(b"voicechat", b"1" if info.voicechat else b"0")
    add(b"expansion", str(info.expansion).encode("ascii"))

    out += b"\x00"
    status = info.status()
    out += len(status.players).to_bytes(2, "big")
    out += b"player_\x00score_\x00deaths_\x00ping_\x00team_\x00\x00"
    for player in status.players:
        add(player.name.replace(b"\0", b"?"), str(player.score).encode("ascii"))
        add(str(player.deaths).encode("ascii"), str(player.ping).encode("ascii"))
        out += b"%d\x00" % player.team
    out += len(status.team_scores).to_bytes(2, "big")
    out += b"team_t\x00score_t\x00\x00"
    for name, score in zip(_TEAM_NAMES, status.team_scores, strict=False):
        add(name, str(score).encode("ascii"))
    if len(out) > _MAX_RESPONSE:
        out[_MAX_RESPONSE - 1 :] = b"\x00"
    return bytes(out)


def is_query(request: bytes) -> bool:
    """Tell a full QR2 query, which has any four-byte transaction token."""
    return (
        len(request) == len(QUERY_PACKET)
        and request[:3] == QUERY_PACKET[:3]
        and request[7:] == QUERY_PACKET[7:]
    )


def build_response(request: bytes, info: ServerInfo) -> bytes | None:
    """Answer a full QR2 query, echoing its token."""
    return with_status(b"\x00" + request[3:7], info) if is_query(request) else None
