"""The commands with which the administrator changes the rules while others play.

Names, limits and order are those of the original server [CONFIRMED: static, 0x7A23E0;
experiment]. See docs/reference/message-fields.md, "Commands for the rules".
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace

from hd2server.session.settings import SessionSettings

_INT_MIN, _INT_MAX = -(1 << 31), (1 << 31) - 1
_NUMBER = re.compile(rb"-?[0-9]+")


@dataclass(frozen=True, slots=True)
class _Rule:
    field: str  # Of the settings.
    low: int = _INT_MIN
    high: int = _INT_MAX
    is_told: bool = True  # To everybody, at once.


# What this server or the clients act on. The original has more, which would change nothing here:
# allowrespawn, floodprotect, allowvehicles, autorestart, spawnonstart and maxfreq.
_RULES: Mapping[bytes, _Rule] = {
    b"maxclients": _Rule("max_clients", high=32),
    b"pointlimit": _Rule("point_limit"),
    b"roundlimit": _Rule("round_limit", 1, 99),
    b"roundcount": _Rule("round_count"),
    b"warmup": _Rule("warmup", 1, 5940),
    b"respawntime": _Rule("respawn_time", 3, 5940),
    b"friendlyfire": _Rule("friendly_fire"),
    b"autoteambalance": _Rule("auto_team_balance"),
    b"3rdpersonview": _Rule("third_person_view"),  # The clients follow this one,
    b"spawnprotection": _Rule("spawn_protection", high=15),
    b"inversedamage": _Rule("inverse_damage"),
    b"fallingdmg": _Rule("falling_damage"),  # this one
    b"coopdifficulty": _Rule("coop_difficulty", 1, 4),  # Other styles do not look at it.
    b"cooplives": _Rule("coop_lives", high=99),
    b"teamlives": _Rule("team_lives"),
    b"allowcrosshair": _Rule("allow_crosshair"),  # and this one.
    b"maxping": _Rule("max_ping", is_told=False),
    b"maxinactivity": _Rule("max_inactivity", is_told=False),
}


def is_rule(command: bytes) -> bool:
    return command.lower() in _RULES


def changed(
    settings: SessionSettings, command: bytes, argument: bytes
) -> tuple[SessionSettings, bool] | None:
    """Return the settings with another value, and whether the players are told of it.

    None without a number: the original then only prints the present value for itself. It reads as
    much of a number as there is, and takes the nearest value that it allows.
    """
    rule = _RULES[command.lower()]
    if not argument[:1].isdigit() and argument[:1] != b"-":
        return None
    number = _NUMBER.match(argument)
    value = 0 if number is None else int(number[0])
    value = min(max(value, rule.low), rule.high)
    return replace(settings, **{rule.field: value}), rule.is_told
