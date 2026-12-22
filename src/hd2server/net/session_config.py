"""Game-session record 0: session settings and the map's equipment rules.

Decoded from the original server's record 0 (``replay_records.RECORD_ZERO``) by aligning it
with the configuration dump and ``mpmaplist.txt`` of the same installation; see
``docs/reference/session-transport-31568.md`` ("Record 0 layout"). The body is a bit stream:
five leading bits, then byte-sized fields.
"""

from __future__ import annotations

from dataclasses import astuple, dataclass
from struct import Struct
from struct import error as StructError

from hd2server.config.maplist import Item, Map
from hd2server.net.gamesession import decode, parse_records
from hd2server.net.replay_records import RECORD_ZERO

_BIT_SHIFT = 5
_PLAYER_LIST_SIZE = 9  # b"\x01", b"Test\0" and closing bits; net/messages.py builds the list.
_CAPTURED_BODY = parse_records(decode(RECORD_ZERO))[0].body
_CAPTURED_FIELDS = (int.from_bytes(_CAPTURED_BODY, "little") >> _BIT_SHIFT).to_bytes(
    len(_CAPTURED_BODY), "little"
)[:-_PLAYER_LIST_SIZE]

_PREFIX = _CAPTURED_FIELDS[:14]  # [UNKNOWN]
_SETTINGS = Struct("<18Hh6H")
_AFTER_DIRECTORY = bytes.fromhex("ffffffff00ffff")  # [UNKNOWN]
_AFTER_PRESETS = b"\0"  # [UNKNOWN]
_ITEM = Struct("<HBB")
_NO_AMMO = 0xFF


@dataclass(frozen=True, slots=True)
class SessionSettings:
    """The 16-bit settings in wire order; defaults are the captured values.

    Names follow the original configuration dump. Values that are unique in the capture are
    confirmed; neighbouring 0/1 flags are placed by the order of the dump only.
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
    unknown_40: int = 1
    unknown_42: int = 1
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


def _text(value: str) -> bytes:
    raw = value.encode("latin-1")
    if not raw or b"\0" in raw:
        raise ValueError(f"invalid text field {value!r}")
    return raw + b"\0"


def _item(item: Item) -> bytes:
    ammo = _NO_AMMO if item.ammo_num is None else item.ammo_num
    return _ITEM.pack(item.item_id, item.item_num, ammo)


def _pack(settings: SessionSettings | None) -> bytes:
    return _SETTINGS.pack(*astuple(settings or SessionSettings()))


def captured_settings(settings: SessionSettings | None = None) -> bytes:
    """Return the captured Africa1 deathmatch settings with the given numbers."""
    end = len(_PREFIX) + _SETTINGS.size
    return _PREFIX + _pack(settings) + _CAPTURED_FIELDS[end:]


def build_settings(game_map: Map, settings: SessionSettings | None = None) -> bytes:
    """Build the part of record 0 before the list of players, for a deathmatch map.

    Raises ``ValueError`` when the map entry cannot be represented.
    """
    items = game_map.allowed_items.items if game_map.allowed_items is not None else ()
    if len(items) > 0xFF:
        raise ValueError(f"map {game_map.name!r} has too many items")
    try:
        return b"".join(
            (
                _PREFIX,
                _pack(settings),
                _text(game_map.name),
                _text(game_map.directory),
                _AFTER_DIRECTORY,
                _text(" ".join(f'"{preset}"' for preset in game_map.allowed_presets)),
                _AFTER_PRESETS,
                bytes((len(items),)),
                *(_item(item) for item in items),
            )
        )
    except StructError as error:
        raise ValueError(f"map {game_map.name!r} has out-of-range values: {error}") from error
