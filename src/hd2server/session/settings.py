"""Game-session record 0: session settings and the map's equipment rules.

Decoded from the original server's record 0 by aligning it with the configuration dump and
``mpmaplist.txt`` of the same installation, and from the program that writes it; see
``docs/reference/session-transport-31568.md`` ("Record 0 layout"). The body is a bit stream:
five leading bits, then byte-sized fields.
"""

from __future__ import annotations

from dataclasses import astuple, dataclass
from enum import IntEnum
from struct import Struct
from struct import error as StructError

from hd2server.gamefiles.maplist import Item, Map

_START = Struct("<3I2B")  # Subtype 0, the seed, zero, zero and the style of the game.
_SUBTYPE = 0
_SETTINGS = Struct("<18Hh6H")
_LIMITS = Struct("<4BBh")  # Two unused, the percent of players per side, a mode and a limit.
_NO_LIMIT = 0xFF
MAP_PART = _START.size + _SETTINGS.size  # Where the map begins in the settings.
_ITEM = Struct("<HBB")
_NO_AMMO = 0xFF


class Style(IntEnum):
    """What the players fight for, by the numbers in the settings."""

    DEATHMATCH = 0
    OCCUPATION = 1

    @property
    def map_type(self) -> str:
        """The name of its maps in ``mpmaplist.txt``."""
        return "teamplay" if self is Style.OCCUPATION else "deathmatch"


@dataclass(frozen=True, slots=True)
class SessionSettings:
    """The 16-bit settings in wire order; defaults are the captured values.

    Names and order are those of the original server's commands [CONFIRMED: static].
    """

    max_clients: int = 32
    point_limit: int = 20
    round_limit: int = 0
    round_count: int = 3
    warmup: int = 10
    respawn_time: int = 5
    allow_respawn: int = 1
    friendly_fire: int = 0
    auto_team_balance: int = 0
    third_person_view: int = 0
    spawn_protection: int = 5
    inverse_damage: int = 100
    falling_damage: int = 1
    flood_protect: int = 1
    unnamed: int = 1  # The program has a command with an empty name here.
    allow_vehicles: int = 1
    auto_restart: int = 0
    coop_difficulty: int = 3
    coop_lives: int = -1
    allow_crosshair: int = 1
    spawn_on_start: int = 0
    team_lives: int = 1
    max_frequency: int = 50
    max_ping: int = 0
    max_inactivity: int = 300


# [CONFIRMED: experiment] What the original server uses for occupation without other commands.
OCCUPATION_SETTINGS = SessionSettings(
    point_limit=0, round_limit=30, respawn_time=30, friendly_fire=1, auto_team_balance=1
)


def _text(value: str) -> bytes:
    raw = value.encode("latin-1")
    if not raw or b"\0" in raw:
        raise ValueError(f"invalid text field {value!r}")
    return raw + b"\0"


def _item(item: Item) -> bytes:
    ammo = _NO_AMMO if item.ammo_num is None else item.ammo_num
    return _ITEM.pack(item.item_id, item.item_num, ammo)


def build_settings(
    game_map: Map,
    settings: SessionSettings | None = None,
    seed: int = 0,
    style: Style = Style.DEATHMATCH,
) -> bytes:
    """Build the part of record 0 before the list of players.

    The original server draws the seed when it starts. Raises ``ValueError`` when the map entry
    cannot be represented.
    """
    items = game_map.allowed_items.items if game_map.allowed_items is not None else ()
    if len(items) > 0xFF:
        raise ValueError(f"map {game_map.name!r} has too many items")
    shares = (_NO_LIMIT, _NO_LIMIT)
    if game_map.balanced is not None:
        # [UNKNOWN] which side comes first: they are equal on all maps of this style.
        shares = game_map.balanced
    try:
        return b"".join(
            (
                _START.pack(_SUBTYPE, seed, 0, 0, style),
                _SETTINGS.pack(*astuple(settings or SessionSettings())),
                _text(game_map.name),
                _text(game_map.directory),
                _LIMITS.pack(_NO_LIMIT, _NO_LIMIT, *shares, game_map.front_line, -1),
                _text(" ".join(f'"{preset}"' for preset in game_map.allowed_presets)),
                bytes((0,)),  # Number of objectives.
                bytes((len(items),)),
                *(_item(item) for item in items),
            )
        )
    except StructError as error:
        raise ValueError(f"map {game_map.name!r} has out-of-range values: {error}") from error
