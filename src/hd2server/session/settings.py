"""Game-session record 0: session settings and the map's equipment rules.

Decoded from the original server's record 0 by aligning it with the configuration dump and
``mpmaplist.txt`` of the same installation, and from the program that writes it; see
``docs/reference/session-transport-31568.md`` ("Record 0 layout"). The body is a bit stream:
five leading bits, then byte-sized fields.
"""

from __future__ import annotations

from dataclasses import astuple, dataclass, replace
from enum import IntEnum
from struct import Struct
from struct import error as StructError

from hd2server.bits import BitWriter
from hd2server.gamefiles.maplist import VIP, Item, Map, Objective

_START = Struct("<3I2B")  # Subtype 0, the seed, zero, zero and the style of the game.
_SUBTYPE = 0
_SETTINGS = Struct("<18Hh6H")
# Who can call planes, the percent of players per side, a mode and a limit.
_LIMITS = Struct("<4BBh")
_NO_LIMIT, _NO_UNIFORM = 0xFF, 0xFFFF
_ANYTHING, _LIFE = 0xFF, 1  # What an objective is about: the life of a VIP or something else.
_RULES_AT = _START.size
_STYLE_AT = _RULES_AT - 2  # With the byte before it.
MAP_PART = _RULES_AT + _SETTINGS.size  # Where the map begins in the settings.
RULES_BITS = 8 * (MAP_PART - _STYLE_AT)
_CHANGED_RULES = Struct(f"<{_SETTINGS.size // 2}H")
_ITEM = Struct("<HBB")
_NO_AMMO = 0xFF


class Style(IntEnum):
    """What the players fight for, by the numbers in the settings."""

    DEATHMATCH = 0
    OCCUPATION = 1
    OBJECTIVES = 2
    COOPERATIVE = 3

    @property
    def map_type(self) -> str:
        """The name of its maps in ``mpmaplist.txt``."""
        return _MAP_TYPES[self]

    @property
    def needs_its_maps(self) -> bool:
        """Whether a map is no use without what the files say, not even while nobody plays."""
        return self in (Style.OBJECTIVES, Style.COOPERATIVE)


_MAP_TYPES = {
    Style.DEATHMATCH: "deathmatch",
    Style.OCCUPATION: "teamplay",
    Style.OBJECTIVES: "hd2multiplayer",
    Style.COOPERATIVE: "cooperative",
}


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
# [CONFIRMED: experiment] The same for the objectives.
OBJECTIVES_SETTINGS = SessionSettings(
    point_limit=0,
    round_limit=5,
    respawn_time=0,
    allow_respawn=0,
    friendly_fire=1,
    auto_team_balance=1,
)
# [CONFIRMED: experiment] The same for the missions; with -1 as ``cooplives`` there is no limit.
COOPERATIVE_SETTINGS = SessionSettings(max_clients=6, point_limit=0, friendly_fire=1, coop_lives=30)
USUAL_SETTINGS = {
    Style.DEATHMATCH: SessionSettings(),
    Style.OCCUPATION: OCCUPATION_SETTINGS,
    Style.OBJECTIVES: OBJECTIVES_SETTINGS,
    Style.COOPERATIVE: COOPERATIVE_SETTINGS,
}


@dataclass(frozen=True, slots=True)
class MapSettings:
    """The settings as they are sent: a number of bits, which need not fill the last byte."""

    value: int = 0
    width: int = 0

    def to_bytes(self) -> bytes:
        return self.value.to_bytes((self.width + 7) // 8, "little")

    @property
    def rules(self) -> int:
        """The part with the style and the rules, as in the message about new rules."""
        return (self.value & (1 << 8 * MAP_PART) - 1) >> 8 * _STYLE_AT

    def with_rules(self, rules: SessionSettings) -> MapSettings:
        """Return the same settings with other rules, each cut to 16 bits as on the original."""
        packed = _CHANGED_RULES.pack(*(value & 0xFFFF for value in astuple(rules)))
        at, mask = 8 * _RULES_AT, (1 << 8 * len(packed)) - 1
        value = self.value & ~(mask << at) | int.from_bytes(packed, "little") << at
        return replace(self, value=value)


def _text(value: str) -> bytes:
    raw = value.encode("latin-1")
    if not raw or b"\0" in raw:
        raise ValueError(f"invalid text field {value!r}")
    return raw + b"\0"


def _item(item: Item) -> bytes:
    ammo = _NO_AMMO if item.ammo_num is None else item.ammo_num
    return _ITEM.pack(item.item_id, item.item_num, ammo)


def _add_objective(writer: BitWriter, objective: Objective) -> None:
    """[CONFIRMED: experiment] With and without a VIP."""
    if objective.type not in (None, VIP):
        raise ValueError(f"objectives of the type {objective.type} are not known")
    uniform = objective.vip_uniform_id
    for value, width in (
        (objective.allied_text, 16),
        (objective.axis_text, 16),
        (objective.value, 16),
        (_ANYTHING if objective.type is None else _LIFE, 8),
        (objective.side, 2),
        (_NO_UNIFORM if uniform is None else uniform, 16),
    ):
        writer.add(value, width)


def build_settings(
    game_map: Map,
    settings: SessionSettings | None = None,
    seed: int = 0,
    style: Style = Style.DEATHMATCH,
) -> MapSettings:
    """Build the part of record 0 before the list of players.

    The original server draws the seed when it starts. Raises ``ValueError`` when the map entry
    cannot be represented.
    """
    items = game_map.allowed_items.items if game_map.allowed_items is not None else ()
    if len(items) > 0xFF:
        raise ValueError(f"map {game_map.name!r} has too many items")
    # [CONFIRMED: experiment] The Axis come first here; Burma2 and Africa1 with objectives differ.
    planes, shares = (
        (_NO_LIMIT, _NO_LIMIT) if pair is None else (pair[1], pair[0])
        for pair in (game_map.aircraft_attack, game_map.balanced)
    )
    try:
        fixed = b"".join(
            (
                _START.pack(_SUBTYPE, seed, 0, 0, style),
                _SETTINGS.pack(*astuple(settings or SessionSettings())),
                _text(game_map.name),
                _text(game_map.directory),
                _LIMITS.pack(*planes, *shares, game_map.front_line, -1),
                _text(" ".join(f'"{preset}"' for preset in game_map.allowed_presets)),
                bytes((len(game_map.objectives),)),
            )
        )
        writer = BitWriter()
        writer.add(int.from_bytes(fixed, "little"), 8 * len(fixed))
        for objective in game_map.objectives:
            _add_objective(writer, objective)
        listed = b"".join((bytes((len(items),)), *(_item(item) for item in items)))
        writer.add(int.from_bytes(listed, "little"), 8 * len(listed))
        return MapSettings(writer.value, writer.width)
    except (StructError, OverflowError) as error:
        raise ValueError(f"map {game_map.name!r} has out-of-range values: {error}") from error
