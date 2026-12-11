"""GameSpy query protocol — server-side responder (HD2).

Confirmed facts (see ``docs/protocol.md`` §3 / ``docs/reverse-engineering.md`` §3.4):

* Client→server query packet (from the community ``querying-C#.txt``):
  ``FE FD 00 43 4F 52 59 FF FF FF`` (0xFE 0xFD header, 0x00, ``"CORY"``, 0xFFFFFF).
* Query port = game session port + 2 (server on 11001 → query on 11003).
* Response is ASCII in the standard GameSpy ``\\key\\value\\...\\final\\`` format;
  the query-id trailer is ``final\\queryid\\1.1``.
* Keys the game understands (from HD2.exe strings): ``gamename``, ``gamever``,
  ``hostname``, ``mapname``, ``gametype``/``gamemode``, ``numplayers``, ``maxplayers``,
  ``timelimit``, ``fraglimit``, ``teamfraglimit``, ``roundtime``, ``timeelapsed``,
  ``roundelapsed``, ``numteams``, ``gamevariant``, ``groupid``, ``localport``,
  ``localip%d``, plus per-player ``player_``/``score_``/``ping_``/``team_``/``deaths_``/
  ``skill_``/``pid_`` (and ``_t`` team-suffixed variants).
"""

from __future__ import annotations

import socket
from dataclasses import dataclass, field

QUERY_PACKET = bytes((0xFE, 0xFD, 0x00, 0x43, 0x4F, 0x52, 0x59, 0xFF, 0xFF, 0xFF))

GAME_NAME = "hd2"  # inferred from hd2.master.gamespy.com — confirm against a live query
GAME_VERSION = "1.12"  # patch level of the shipped build — confirm


@dataclass(frozen=True)
class Player:
    """A single player slot reported in a ``\\status\\`` response."""

    name: str
    score: int = 0
    ping: int = 0
    team: int = 0
    deaths: int = 0
    skill: int = 0
    player_id: int = 0


@dataclass
class ServerInfo:
    """Server state exposed to the GameSpy query."""

    hostname: str = "HD2 Server"
    mapname: str = ""
    gametype: str = "deathmatch"
    numplayers: int = 0
    maxplayers: int = 32
    password: int = 0
    timelimit: int = 20
    fraglimit: int = 20
    roundtime: int = 10
    timeelapsed: int = 0
    roundelapsed: int = 0
    numteams: int = 2
    gamevariant: str = "openplaying"
    players: list[Player] = field(default_factory=list)


def _basic_response(info: ServerInfo) -> str:
    """The ``\\basic\\info\\`` response body (no player list)."""
    keys = (
        ("gamename", GAME_NAME),
        ("gamever", GAME_VERSION),
        ("hostname", info.hostname),
        ("mapname", info.mapname),
        ("gametype", info.gametype),
        ("numplayers", str(info.numplayers)),
        ("maxplayers", str(info.maxplayers)),
        ("gamemode", info.gamevariant),
        ("password", str(info.password)),
        ("timelimit", str(info.timelimit)),
        ("fraglimit", str(info.fraglimit)),
        ("roundtime", str(info.roundtime)),
        ("timeelapsed", str(info.timeelapsed)),
        ("numteams", str(info.numteams)),
    )
    return "".join(f"\\{k}\\{v}" for k, v in keys)


def _status_response(info: ServerInfo) -> str:
    """The ``\\status\\`` response body (adds per-player fields)."""
    body = _basic_response(info)
    for i, player in enumerate(info.players):
        n = str(i)
        body += (
            f"\\player_{n}\\{player.name}"
            f"\\score_{n}\\{player.score}"
            f"\\ping_{n}\\{player.ping}"
            f"\\team_{n}\\{player.team}"
            f"\\deaths_{n}\\{player.deaths}"
            f"\\skill_{n}\\{player.skill}"
            f"\\pid_{n}\\{player.player_id}"
        )
    return body


def build_response(request: bytes, info: ServerInfo) -> bytes | None:
    """Return the response for a GameSpy query packet, or ``None`` if not a query."""
    if request != QUERY_PACKET:
        return None
    body = _status_response(info) if b"status" in request else _basic_response(info)
    return (body + "\\queryid\\1.1\\final\\").encode("ascii")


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
