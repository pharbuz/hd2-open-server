"""Server command-line parsing, mirroring the original ``hd2ds.exe`` interface.

Parameters confirmed against the shipped README (section 6, multiplayer):

* ``-cmd`` / ``-c`` — open the dedicated server console (flag).
* ``-server`` — run as a server (flag).
* ``-restart`` — restart (flag).
* ``-sessionname <name>``
* ``-style <deathmatch|occupation|objectives|cooperative|teamplay|hd2multiplayer>``
* ``-mapname <dir>`` — add a map to the active list (repeatable).
* ``-dedicated <0|1>``
* ``-join <ip>``
* ``-port <n>`` — UDP port; the game also uses port ``n + 1``.
* ``-password <pw>``
* ``-friendlyfire <0|1>``
* ``-voicechat <0|1>``
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

VALID_STYLES = (
    "deathmatch",
    "occupation",
    "objectives",
    "cooperative",
    "teamplay",
    "hd2multiplayer",
)

_FLAGS = {"-cmd", "-c", "-server", "-restart"}
_VALUE_KEYS = {
    "-sessionname",
    "-style",
    "-mapname",
    "-dedicated",
    "-join",
    "-port",
    "-password",
    "-friendlyfire",
    "-voicechat",
}


@dataclass
class ServerConfig:
    """Parsed server command line."""

    console: bool = False
    server_mode: bool = False
    restart: bool = False
    session_name: str | None = None
    style: str | None = None
    maps: list[str] = field(default_factory=list)
    dedicated: bool | None = None
    join_address: str | None = None
    port: int | None = None
    password: str | None = None
    friendly_fire: bool | None = None
    voice_chat: bool | None = None


def _parse_bool(value: str) -> bool:
    if value == "1":
        return True
    if value == "0":
        return False
    raise ValueError(f"expected 0 or 1, got {value!r}")


def _parse_port(value: str) -> int:
    port = int(value) if value.isascii() and value.isdigit() else 0
    # The server also binds port + 1 (game session) and port + 3 (GameSpy query).
    if not 1 <= port <= 65532:
        raise ValueError(f"-port must be 1-65532, got {value!r}")
    return port


def parse_args(argv: Sequence[str]) -> ServerConfig:
    """Parse ``hd2ds.exe``-style command-line arguments."""
    cfg = ServerConfig()
    tokens = list(argv)
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token in _FLAGS:
            if token in ("-cmd", "-c"):
                cfg.console = True
            elif token == "-server":
                cfg.server_mode = True
            elif token == "-restart":
                cfg.restart = True
            i += 1
            continue
        if token in _VALUE_KEYS:
            if i + 1 >= len(tokens):
                raise ValueError(f"missing value for {token}")
            value = tokens[i + 1]
            if token == "-sessionname":
                cfg.session_name = value
            elif token == "-style":
                if value not in VALID_STYLES:
                    raise ValueError(f"unknown style {value!r} (valid: {', '.join(VALID_STYLES)})")
                cfg.style = value
            elif token == "-mapname":
                cfg.maps.append(value)
            elif token == "-dedicated":
                cfg.dedicated = _parse_bool(value)
            elif token == "-join":
                cfg.join_address = value
            elif token == "-port":
                cfg.port = _parse_port(value)
            elif token == "-password":
                cfg.password = value
            elif token == "-friendlyfire":
                cfg.friendly_fire = _parse_bool(value)
            elif token == "-voicechat":
                cfg.voice_chat = _parse_bool(value)
            i += 2
            continue
        raise ValueError(f"unknown argument {token!r}")
    return cfg
