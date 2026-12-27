"""Show the packets of a recorded game session as named fields.

The tables below are the protocol as docs/reference/message-fields.md describes it. A
message that they do not cover to its last bit is marked, never guessed. One limit: a client that
connects again from the same port and gets the same settings looks like a repetition.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from math import floor, log2
from pathlib import Path
from struct import error as StructError
from struct import unpack, unpack_from

from hd2server.bits import BitReader
from hd2server.gamefiles.cars import CarModel
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_objects import ActorType, load_objects
from hd2server.session import datagram as codec
from hd2server.session.map_soldiers import MapSoldier
from hd2server.session.maps import AFRICA1, SpawnPoints, playable
from hd2server.session.settings import Style
from hd2server.session.snapshot import Geometry
from hd2server.session.world import (
    DELIVERED,
    FIRST_ENTITY,
    Animation,
    Barrier,
    Blast,
    Car,
    Charge,
    ChargeState,
    Delivery,
    Deposit,
    Door,
    Gun,
    Photo,
    SupplyBox,
    Switch,
    Thing,
    World,
    Zone,
    ZoneNews,
)

_SLOTS = 32  # Entities below are players, the others are things on the map.
_NOBODY = 0xFFFFFFFF
_END, _PARTS_END, _NO_ITEM, _NO_OBJECT = 19, 24, 0xFFFF, 511
_NO_MORE_PIECES = 0xFFFF
_CAR_GLASS, _CAR_PIECE, _CAR_WHEEL_OFF, _CAR_TYRE, _CAR_WRECKED, _CAR_BURNS, _CAR_GONE = range(7)
_CAR_MAGAZINES, _CAR_LOST, _CAR_HURTS, _CAR_FUEL, _CAR_PUSHED = 7, 8, 9, 10, 11
_CAR_PARTS = {
    _CAR_GLASS: "glass",
    _CAR_PIECE: "piece",
    _CAR_WHEEL_OFF: "wheel off",
    _CAR_TYRE: "tyre",
    _CAR_WRECKED: "wrecked",
    _CAR_HURTS: "hurts",
    _CAR_BURNS: "burns",
    _CAR_GONE: "gone",
    _CAR_MAGAZINES: "magazines",
    _CAR_FUEL: "fuel",
    _CAR_PUSHED: "pushed",
    _CAR_LOST: "lost on deadly ground",
}
_BLOCK = 256  # Bits after the equipment that the server only copies.
_SESSION_PORT = 31568
_GAME_TYPES = {0: "deathmatch", 1: "occupation", 2: "objectives", 3: "cooperative"}
_TEAMS = {0: "axis", 1: "allies", 2: "automatic"}
_OWNERS = {0: "axis", 1: "allies", 2: "nobody"}
_ZONE_NEWS = {what.value: what.name.lower() for what in ZoneNews}
_KINDS = {0: "fall", 1: "bullet", 2: "explosion", 3: "knife", 4: "explosion of the map"}
_BODY = {0: "trunk", 1: "neck", 11: "head"}
_PLACES = dict(enumerate("head holsters shoulder hands uniform back backpack anywhere".split()))
_FIXED = ("head", "uniform", "back", "shoulder", "hands")
_STANCES = {0: "standing", 1: "lying", 2: "crouching"}
_THINGS = {0: "end", 2: "mine", 11: "item", 35: "wire"}
_VOICES = {115: "short death", 116: "long death", 117: "injury"}
_REASONS = {0: "by the admin", 1: "team kills", 2: "high ping", 3: "inactivity"}
_ABILITIES = (
    "stamina strength reactions shooting morale stealth first_aid lock_picking "
    "constant_1 constant_2 constant_3"
).split()
_SETTINGS = (
    "maxclients pointlimit roundlimit roundcount warmup respawntime allowrespawn friendlyfire "
    "autoteambalance 3rdpersonview spawnprotection inversedamage fallingdmg floodprotect unnamed "
    "allowvehicles autorestart coopdifficulty cooplives allowcrosshair spawnonstart teamlives "
    "maxfreq maxping maxinactivity"
).split()
_AIMED_BY_CLIENT = frozenset({*range(2, 10), 16})
_AIMED_BY_SERVER = frozenset({4, 6, 7, 16})


class NotUnderstoodError(ValueError):
    """A field has a value for which the layout of the rest is not known."""


type _Known = tuple[SpawnPoints, frozenset[int]]
_AFRICA1_BIRDS = frozenset({52})
_BUILT_IN: dict[str, _Known] = {"africa1_mp": (AFRICA1, _AFRICA1_BIRDS)}


@dataclass(slots=True)
class Session:
    """What the messages before tell about the present one."""

    game_dir: Path | None = None
    sabre: bool = False  # The recorded programs were those of Sabre Squadron.
    map_name: str = ""
    points: SpawnPoints | None = AFRICA1  # None: the map is not known.
    style: int = 0
    has_team_lives: bool = True  # The players of a cooperative game share their lives.
    objectives: int = 0  # Of the map.
    mines: set[int] = field(default_factory=set)  # Their numbers among the things on the map.
    wires: set[int] = field(default_factory=set)
    birds: frozenset[int] = _AFRICA1_BIRDS  # Entities whose message has no fields.
    _known: dict[str, _Known] = field(default_factory=lambda: dict(_BUILT_IN))

    def enter(self, directory: str) -> None:
        """Take the size and the things of the map that a message names."""
        key = directory.lower()
        self.map_name, self.points, self.birds = directory, None, frozenset()
        if key not in self._known:
            if self.game_dir is None:
                raise NotUnderstoodError(f"map {directory} needs the game's files (--game-dir)")
            try:
                with GameFiles(self.game_dir, sabre=self.sabre) as files:
                    objects = load_objects(MapModels(files, directory))
                points = playable(objects, directory)
            except (OSError, ValueError) as error:
                raise NotUnderstoodError(f"map {directory}: {error}") from error
            actors = enumerate(objects.actors, FIRST_ENTITY)
            birds = frozenset(entity for entity, a in actors if a.kind == ActorType.BIRDS)
            self._known[key] = points, birds
        self.points, self.birds = self._known[key]


class _Fields:
    """Read fields and note them as ``name=value``."""

    def __init__(self, body: bytes, session: Session, *, from_client: bool) -> None:
        self.reader = BitReader(body)
        self.session = session
        self.from_client = from_client
        self.notes: list[str] = []

    @property
    def points(self) -> SpawnPoints:
        if self.session.points is None:
            raise NotUnderstoodError(f"map {self.session.map_name} is not known")
        return self.session.points

    @property
    def geometry(self) -> Geometry:
        return self.points.geometry

    @property
    def world(self) -> World:
        return self.points.world

    def note(self, name: str, value: object) -> None:
        self.notes.append(f"{name}={value}")

    def number(self, name: str, width: int, names: dict[int, str] | None = None) -> int:
        value = self.reader.take(width)
        self.note(name, names.get(value, value) if names else value)
        return value

    def signed(self, name: str, width: int) -> int:
        value = self.reader.take(width)
        value -= (value >> width - 1) << width
        self.note(name, value)
        return value

    def constant(self, name: str, width: int, expected: int) -> None:
        if self.number(name, width) != expected:
            raise NotUnderstoodError(name)

    def flag(self, name: str) -> bool:
        return bool(self.number(name, 1))

    def real(self, name: str) -> float:
        value = float(unpack("<f", self.reader.take(32).to_bytes(4, "little"))[0])
        self.note(name, f"{value:g}")
        return value

    def text(self, name: str) -> str:
        raw = bytearray()
        while byte := self.reader.take(8):
            raw.append(byte)
        value = raw.decode("cp1250", "replace")
        self.note(name, repr(value))
        return value

    def vector(self, widths: tuple[int, int, int]) -> tuple[int, int | None, int]:
        x = self.reader.take(widths[0])
        y = self.reader.take(widths[1]) if self.reader.take(1) else None
        return x, y, self.reader.take(widths[2])

    def position(self, name: str) -> None:
        place = self.geometry.position(*self.vector(self.geometry.widths))
        self.note(name, "({:.2f} {:.2f} {:.2f})".format(*place))

    def direction(self, name: str) -> None:
        yaw = self.reader.take(8)
        pitch = self.reader.take(8) if self.reader.take(1) else None
        self.note(name, "/".join(_degrees(v / 127.5 - 1) for v in (yaw, pitch) if v is not None))

    def turned(self, name: str) -> None:
        """Read the direction of something that lies on the ground."""
        yaw = self.reader.take(8)
        pitch = self.reader.take(8) if self.reader.take(1) else None
        self.note(name, f"({yaw} {pitch} {self.reader.take(8)})")


def _degrees(half_turns: float) -> str:
    return f"{half_turns * 180:.0f}°"


# --- Shared structures ---------------------------------------------------------------------------


def _score(f: _Fields) -> None:
    f.signed("points", 11)
    f.number("kills", 10)
    f.number("deaths", 10)
    f.number("ping", 10)
    f.number("rank", 5)


def _entries(f: _Fields, name: str) -> None:
    for _ in range(f.number(name, 8)):
        entry = [f.reader.take(width) for width in (16, 16, 8)]
        f.note("object", "{}:item{}x{}".format(*entry))


def _things(f: _Fields) -> None:
    for place in _FIXED:
        number, item, count = (f.reader.take(width) for width in (16, 16, 8))
        f.note(place, "none" if item == _NO_ITEM else f"{number}:item{item}x{count}")
    _entries(f, "holsters")
    _entries(f, "backpack")


def _soldier(f: _Fields) -> int:
    """Read what a soldier is and has; return the health."""
    f.text("soldier_name")
    f.number("side", 1, _TEAMS)
    f.number("soldier", 8, {0xFF: "none"})
    f.number("zone", 10, {0x3FF: "none"})
    f.flag("zone_flag")
    f.flag("vip")
    health = f.number("health", 10)
    _things(f)
    f.reader.take(_BLOCK)
    f.note("copied_block", f"{_BLOCK}bits")
    return health


def _abilities(f: _Fields) -> None:
    f.number("health", 10)
    for name in _ABILITIES:
        f.number(name, 7)


def _map(f: _Fields) -> None:
    f.text("map")
    directory = f.text("directory")
    for name in ("axis_planes", "allies_planes", "axis_share", "allies_share"):
        f.number(name, 8, {0xFF: "none"})
    f.number("mode", 8)
    f.signed("limit", 16)
    f.text("presets")
    f.session.objectives = f.number("objectives", 8)
    for _ in range(f.session.objectives):
        for name, width in (
            ("allied_text", 16),
            ("axis_text", 16),
            ("value", 16),
            ("vip", 8),
            ("side", 2),
            ("vip_uniform", 16),
        ):
            f.number(f"objective_{name}", width)
    items = f.number("items", 8)
    for _ in range(items):
        item, count, ammo = (f.reader.take(width) for width in (16, 8, 8))
        f.note("item", f"{item}x{count}" + ("" if ammo == 0xFF else f"+{ammo}"))
    f.session.enter(directory)


def _temporary(f: _Fields) -> None:
    f.session.mines.clear()
    f.session.wires.clear()
    f.signed("next_number", 16)
    while kind := f.number("kind", 6, _THINGS):
        number = f.signed("number", 16)
        if kind == 2:
            f.session.mines.add(number)
        if kind == 35:
            f.session.wires.add(number)
            if f.flag("cut"):
                f.number("direction", 8)
        elif kind in (2, 11):
            # A mine names its owner, a dropped thing is an object.
            f.signed("owner" if kind == 2 else "item", 16)
            f.signed("item" if kind == 2 else "object", 16)
            f.position("position")
            f.direction("normal")
        else:
            raise NotUnderstoodError("kind")


def _magazines(f: _Fields) -> None:
    count = 0
    while f.reader.take(16) != _NO_ITEM:
        f.reader.take(8)
        count += 1
    f.note("magazines", count)


def _world(f: _Fields, soldiers: int) -> None:
    world = f.world
    if world.falling:
        while f.number("fallen", 16, {0xFFFF: "end"}) != 0xFFFF:
            f.number("direction", 8)
    if f.flag("weather"):
        f.number("mode_1", 32)
        f.number("mode_2", 32)
        f.number("color_in", 32)
        f.number("color_out", 32)
        for name in ("speed", "size_1", "size_2", "space_1", "space_2"):
            f.real(name)
        f.number("count", 32)
        for axis in "xyz":
            f.real(f"direction_{axis}")
        f.flag("snow")
    for _ in range(f.number("sounds", 16)):
        f.text("sound")
        f.flag("on")
    _versions(f)
    _temporary(f)
    for _ in range(soldiers):
        _seat(f)
    for thing in world.things:
        if isinstance(thing, Delivery | Photo):
            continue  # The roster does not tell their state.
        f.note("thing", f"{type(thing).__name__.lower()}{thing.entity}")
        if isinstance(thing, Door):
            f.flag("locked")
            f.number("state", 3, {0: "open", 1: "closed"})
        elif isinstance(thing, Gun):
            f.number("gun_state", 2, _GUNS)
            _magazines(f)
        elif isinstance(thing, Animation):
            f.flag("destroyed")
        elif isinstance(thing, Blast):
            f.flag("on")
        elif isinstance(thing, Switch):
            f.number("state", 8)
        elif isinstance(thing, Zone):
            f.number("owner", 2, _OWNERS)
        elif isinstance(thing, Charge):
            f.number("charge", 2, _CHARGES)
        elif isinstance(thing, Barrier | Deposit):
            f.number("state", 2)
        elif isinstance(thing, SupplyBox):
            _box(f)
        elif isinstance(thing, MapSoldier):
            _map_soldier(f)
        else:
            _car(f, thing.model)


def _seat(f: _Fields) -> None:
    if f.flag("in_vehicle"):
        f.number("vehicle", 10)
        f.number("seat", 5)


def _map_soldier(f: _Fields) -> None:
    _seat(f)
    if not _soldier(f):
        f.position("lies_at")
    f.flag("hidden")
    if f.flag("own_face"):
        f.text("face")
    if f.flag("animated"):
        f.text("animation")
        f.signed("animation_time", 16)
    f.number("posture", 3)


def _box(f: _Fields) -> None:
    for name, width in (("flags", 6), ("supplies", 32), ("condition", 32), ("zero", 65)):
        f.number(name, width)
    f.number("stands", 8)
    f.signed("time", 32)
    f.position("position")
    f.position("other_position")
    f.number("moved", 32)


def _car(f: _Fields, model: CarModel) -> None:
    for name in ("x", "y", "z", "axis_x", "axis_y", "axis_z", "angle"):
        f.real(name)
    _magazines(f)
    f.real("condition")
    f.flag("destroyed")
    f.number("broken_wheels", model.wheels)
    f.number("fuel", 16)


# --- Session messages (type 20) ------------------------------------------------------------------


def _settings(f: _Fields) -> None:
    f.number("seed", 32)
    f.number("start_value", 32)
    _rules(f)
    _map(f)
    for _ in range(f.number("players", 8)):
        f.text("name")
        f.number("side", 2, _TEAMS)
        f.number("rank", 5)


def _rules(f: _Fields) -> None:
    f.number("flags", 8)
    f.session.style = f.number("style", 8, _GAME_TYPES)
    for name in _SETTINGS:
        value = f.signed(name, 16)
        if name == "teamlives":
            f.session.has_team_lives = value != 0


def _clock(f: _Fields) -> None:
    while f.number("slot", 6, {33: "end"}) != 33:
        _score(f)
    f.number("round_ms", 32)
    f.number("map_ms", 32)
    if f.session.style == Style.COOPERATIVE:
        if f.session.has_team_lives:
            f.signed("lives_used", 16)
        else:
            for slot in range(6):
                f.number(f"lives_used_{slot}", 7)
    for team in ("total", "second_total"):
        f.note("score", team)
        _score(f)
    for name, width in (("points", 10), ("rounds_won", 8)):
        for side in ("axis", "allies"):
            f.number(f"{side}_{name}", width)


def _team_list(f: _Fields) -> None:
    while f.number("slot", 6, {33: "end"}) != 33:
        f.number("team", 2, _TEAMS)


def _roster(f: _Fields) -> None:
    f.constant("same_things_as_client", 1, 1)
    soldiers = 0
    for _ in range(f.number("players", 8)):
        f.number("dpnid", 32)
        f.text("name")
        in_game = f.number("slot", 32, {_NOBODY: "none"}) != _NOBODY
        _score(f)
        if in_game:
            soldiers += 1
            for name in ("x", "y", "z", "direction_x", "direction_y", "direction_z"):
                f.real(name)
            _soldier(f)
    _world(f, soldiers)
    for _ in range(f.session.objectives):
        f.number("objective", 4)


def _respawn(f: _Fields) -> None:
    f.number("slot", 32)
    f.position("position")
    f.direction("direction")
    _soldier(f)
    _abilities(f)


def _chat(f: _Fields) -> None:
    f.number("slot", 32, {_NOBODY: "ADMIN"})
    f.number("unused", 32)
    f.flag("to_team")
    f.text("text")


def _request(f: _Fields) -> None:
    f.number("slot", 32)
    _soldier(f)


def _numbers(*fields: tuple[str, int, dict[int, str] | None]) -> Callable[[_Fields], None]:
    """Read numbers of these widths; a negative width is a signed number."""

    def read(f: _Fields) -> None:
        for name, width, names in fields:
            if width < 0:
                f.signed(name, -width)
            else:
                f.number(name, width, names)

    return read


def _name(f: _Fields) -> None:
    f.text("name")


def _slot_and_text(f: _Fields) -> None:
    f.number("slot", 5)
    f.text("text")


def _command(f: _Fields) -> None:
    f.text("command")


type _Layout = tuple[str, Callable[[_Fields], None]]

_FROM_SERVER: dict[int, _Layout] = {
    0: ("settings", _settings),
    1: ("mission finished", _numbers()),
    2: ("player left", _numbers(("dpnid", 32, None))),
    3: ("respawn", _respawn),
    4: ("chat", _chat),
    6: ("next map", _map),
    7: ("round restart", _temporary),
    8: ("clock", _clock),
    9: ("player joined", _name),
    10: ("objective", _numbers(("objective", 5, None), ("status", 4, None))),
    11: ("round started", _numbers()),
    12: ("teams", _team_list),
    13: ("round over", _numbers(("winner", 2, _TEAMS))),
    14: ("team assigned", _numbers(("slot", 5, None), ("team", 2, _TEAMS))),
    15: ("no start", _numbers(("slot", 5, None), ("first", 1, None))),
    16: ("wave", _numbers()),
    17: ("disconnected", _numbers(("reason", 32, _REASONS), ("slot", 32, None))),
    18: ("new rules", _rules),
    19: ("admin password answer", _numbers(("accepted", 32, None))),
    20: ("things on the map", _temporary),
    21: ("roster", _roster),
    22: ("vote started", _numbers(("subject", 7, None), ("value", 10, None))),
    23: ("vote ended", _numbers(("accepted", 1, None))),
}
_FROM_CLIENT: dict[int, _Layout] = {
    0: ("spawn request", _request),
    1: ("respawn request", _request),
    3: ("chat", _chat),
    4: ("suicide", _numbers(("slot", 32, None))),
    5: ("team choice", _numbers(("slot", 32, None), ("team", 32, _TEAMS))),
    6: ("text of player", _slot_and_text),
    7: ("admin password", _slot_and_text),
    8: ("admin command", _command),
    9: ("map loaded", _numbers(("slot", 5, None), ("things", 16, None))),
    10: ("vote call", _numbers(("subject", 7, None), ("value", 10, None))),
    11: ("vote yes", _numbers()),
}


# --- Entity messages (type 13) -------------------------------------------------------------------


def _hit(f: _Fields) -> None:
    f.number("health", 10)
    f.number("cause", 4, _KINDS)
    f.number("body_part", 4, _BODY)
    f.signed("by", 16)
    if f.flag("place"):
        x, y, z = f.vector((7, 7, 7))
        f.note("offset", f"({x} {y} {z})")
        f.number("yaw", 5)
        if f.flag("has_pitch"):
            f.number("pitch", 5)
        f.number("length", 8)


def _move(f: _Fields) -> None:
    f.signed("object", 16)
    f.number("from", 3, _PLACES)
    f.number("to", 3, _PLACES)
    f.number("index", 4)
    if f.flag("has_other_entity"):
        f.number("other_entity", 10)


def _exchange(f: _Fields) -> None:
    f.signed("object", 16)
    f.signed("for_object", 16)
    f.number("from", 3, _PLACES)
    f.number("to", 3, _PLACES)
    if f.flag("has_other_entity"):
        f.number("other_entity", 10)


def _take_from_box(f: _Fields) -> None:
    f.number("box", 10)
    f.number("index", 4)
    if f.flag("has_new_object"):
        f.number("new_object", 16)
        f.number("to", 3, _PLACES)


def _dropped(f: _Fields) -> None:
    f.signed("object", 16)
    f.direction("direction")
    f.number("force", 4)
    if f.flag("has_number"):
        f.number("number", 16)


def _equipment_check(f: _Fields) -> None:
    while f.number("place", 3, {**_PLACES, 7: "end"}) != 7:
        f.number("object", 32)
        f.number("item", 32)


def _placed(f: _Fields) -> None:
    f.position("position")
    f.position("second_position")
    f.direction("direction")
    f.number("item", 9)


def _new_equipment(f: _Fields) -> None:
    """Of a soldier of the map, when the map begins again; whether players get it is not known."""
    f.number("soldier", 16)
    _things(f)


def _animation(f: _Fields) -> None:
    f.text("name")
    f.signed("a", 16)
    f.signed("b", 16)
    f.flag("c")


_SOLDIER_PARTS: dict[int, _Layout] = {
    0: ("appears", _numbers()),
    1: ("hit", _hit),
    2: ("uniform", _numbers(("object", 16, None))),
    3: ("action", _numbers(("action", 6, None), ("target", -16, None), ("parameter", 8, None))),
    4: ("placed", _placed),
    6: ("other entity", _numbers(("entity", 10, None))),
    7: ("move item", _move),
    8: ("exchange items", _exchange),
    9: ("pick up", _numbers(("number", -16, None), ("to", 3, _PLACES))),
    10: ("item dropped", _dropped),
    11: ("take from box", _take_from_box),
    13: ("equipment check", _equipment_check),
    14: (
        "heal",
        _numbers(
            ("patient", 10, None), ("kit", -16, None), ("health", 10, None), ("empty", 1, None)
        ),
    ),
    15: ("animation number", _numbers(("number", 4, None))),
    16: ("rank", _numbers(("rank", 4, None))),
    17: (
        "damage report",
        _numbers(
            ("damage", 10, None), ("cause", 4, _KINDS), ("body_part", 4, _BODY), ("by", 10, None)
        ),
    ),
    18: ("animation", _animation),
    19: ("voice", _numbers(("line", 8, _VOICES), ("always", 1, None))),
    20: ("new equipment", _new_equipment),
    21: ("number", _numbers(("value", 16, None))),
    22: ("hidden", _numbers(("on", 1, None))),
    23: ("posture", _numbers(("on", 1, None))),
}


def _car_part(f: _Fields) -> None:
    part = f.number("car_part", 4, _CAR_PARTS)
    if part == _CAR_GLASS:
        f.number("number", 10)
        f.number("health", 10)
        f.direction("direction")
    elif part == _CAR_PIECE:
        f.number("number", 10)
        if not f.number("health", 10):  # How it flies off, in the map's scale.
            f.position("from")
            f.position("push")
    elif part == _CAR_WHEEL_OFF:
        f.number("wheel", 8)
        if not f.number("health", 10):
            f.position("push")
    elif part == _CAR_TYRE:
        f.number("wheel", 8)
    elif part == _CAR_BURNS:
        f.number("zone", 4)
    elif part == _CAR_MAGAZINES:
        _magazines(f)
    elif part == _CAR_HURTS:  # From the client of the driver.
        f.number("victim", 16)
        f.number("damage", 16)
        for name in ("push_x", "push_y", "push_z", "x", "y", "z"):
            f.real(name)
    elif part == _CAR_FUEL:
        f.note("litres", f"{f.reader.take(16) * 5000 / 65535:.1f}")
    elif part == _CAR_PUSHED:
        f.position("at")
        f.number("by", 10)
    elif part not in (_CAR_WRECKED, _CAR_LOST, _CAR_GONE):
        raise NotUnderstoodError(f"car part {part}")


_DOORS = {
    0: "open",
    1: "closed",
    2: "stays",
    3: "unlocked",
    4: "locked",
    5: "wrong key",
    6: "finished",
}


_GUNS = {1: "whole", 2: "destroyed"}
_CHARGES = {state.value: state.name.lower() for state in ChargeState}


def _entity(f: _Fields) -> None:
    entity = f.number("entity", 10)
    thing = next((thing for thing in f.world.things if thing.entity == entity), None)
    if entity < _SLOTS or isinstance(thing, MapSoldier):
        while (part := f.reader.take(5)) != _PARTS_END:
            if part not in _SOLDIER_PARTS:
                raise NotUnderstoodError(f"part {part}")
            name, read = _SOLDIER_PARTS[part]
            f.notes.append(f"[{name}]")
            read(f)
        return
    if entity == f.world.first_start:
        f.constant("appears", 2, 0)
        f.number("slot", 8)
        f.number("actor", 8)
        f.position("position")
        f.direction("direction")
        f.number("place_number", 8)
        f.text("name")
        f.number("dpnid", 32)
        _soldier(f)
        _abilities(f)
    elif isinstance(thing, Door):
        f.number("door", 3, _DOORS)
    elif isinstance(thing, Barrier):
        # What a script does with it; the answer to a player's use has 3 bits, like that of a door.
        f.number("barrier", 2, {0: "up", 1: "down"})
    elif isinstance(thing, Animation):
        f.number("destroyed", 1, {0: "yes"})
    elif isinstance(thing, Gun):
        if f.number("gun_part", 2):
            f.number("state", 2, _GUNS)
        else:
            _magazines(f)
    elif isinstance(thing, Zone):
        if f.number("zone", 2, _ZONE_NEWS) == ZoneNews.OWNER:
            f.number("owner", 2, _OWNERS)
    elif isinstance(thing, Charge):
        news = f.number("charge", 2, {0: "explodes", 1: "taken away", 2: "laid", 3: "state"})
        if news == 2:
            f.number("slot", 10)
            f.signed("object", 16)
        elif news == 3:
            f.number("state", 2, _CHARGES)
    elif isinstance(thing, Delivery):
        f.number("state", 2, {DELIVERED: "delivered"})
    elif isinstance(thing, Deposit):
        f.number("slot", 10)
        f.signed("object", 16)
    elif isinstance(thing, Car):
        _car_part(f)
    elif isinstance(thing, Blast):
        f.notes.append("goes off")
    elif entity in f.session.birds:
        f.notes.append("birds fly up")
    else:
        raise NotUnderstoodError("not a thing with messages")


# --- The other types -----------------------------------------------------------------------------


def _thing(f: _Fields) -> None:
    what = f.number("what", 2, {0: "change", 1: "new"})
    if what > 1:
        raise NotUnderstoodError(f"thing {what}")
    if what:
        f.constant("kind", 2, 0)
        f.session.mines.add(f.signed("number", 16))
        f.signed("owner", 16)
        f.signed("item", 16)
        f.position("position")
        f.direction("normal")
    else:
        number = f.number("number", 10)
        # The class of the thing reads what changed.
        if number in f.session.wires:
            if f.number("change", 2, {1: "taken away", 3: "cut"}) == 3:
                f.number("direction_high", 6)
            return
        width = 2 if number in f.session.mines else 3
        if width == 2:
            if (change := f.number("change", 2, {0: "goes off", 1: "taken away"})) > 1:
                raise NotUnderstoodError(f"mine {change}")
            return
        change = f.number("change", width, {0: "gone", 1: "lies", 3: "moved"})
        if change == 1:
            f.position("position")
            f.turned("direction")
        elif change == 3:
            f.text("place")
        elif change:
            raise NotUnderstoodError("change")


def _colour(f: _Fields) -> None:
    f.note("rgba", " ".join(str(f.reader.take(8)) for _ in range(4)))


def _sound(f: _Fields) -> None:
    f.text("sound")
    f.flag("on")


def _speech(f: _Fields) -> None:
    f.text("speaker")
    f.number("line", 32)
    f.number("a", 8)
    f.number("b", 8)


def _light_map(f: _Fields) -> None:
    f.text("thing")
    f.number("number", 8)


def _particle(f: _Fields) -> None:
    f.number("number", 8)
    f.text("thing")


def _reals(*names: str) -> Callable[[_Fields], None]:
    def read(f: _Fields) -> None:
        for name in names:
            f.real(name)

    return read


_CALLS: dict[int, _Layout] = {
    95: ("FRM_SetOn", _sound),
    108: ("FRM_MorphSpeech", _speech),
    115: ("FRM_MorphSpeechDelayed", _speech),
    126: ("FRM_SetLightMap", _light_map),
    127: ("FRM_CreateParticle", _particle),
    131: ("FRM_SetGroupLightMap", _light_map),
    184: ("WEATHER_SetOn", _numbers(("on", 1, None))),
    185: ("WEATHER_SetCount", _numbers(("count", 32, None))),
    186: ("WEATHER_SetSpeed", _reals("speed")),
    188: ("THUNDERSTORM_MP", _numbers(("ms", 16, None))),
    189: ("WEATHER_SetSize", _reals("size_1", "size_2")),
    190: ("WEATHER_SetColorIn", _colour),
    191: ("WEATHER_SetColorOut", _colour),
    193: ("WEATHER_SetMode", _numbers(("snow", 1, None))),
    194: ("WEATHER_SetSpace", _reals("space_1", "space_2")),
    195: ("WEATHER_SetDir", _reals("x", "y", "z")),
    250: ("SUBTITLES_SetOn", _numbers(("on", 1, None))),
    251: ("SUBTITLES_SetText", _numbers(("text", 32, None))),
}


def _call(f: _Fields) -> None:
    function = f.reader.take(9)
    if function not in _CALLS:
        raise NotUnderstoodError(f"function {function}")
    name, read = _CALLS[function]
    f.notes.append(f"[{name}]")
    read(f)


def _version(f: _Fields) -> None:
    f.number("group", 16)
    f.number("piece", 8)
    f.number("version", 8)


def _versions(f: _Fields) -> None:
    """Read what is broken of the scenery: a negative number is a group that is gone, or the end."""
    while (group := f.signed("group", 16)) > -_SLOTS:
        while group >= 0 and f.number("piece", 16) != _NO_MORE_PIECES:
            f.number("version", 8)


_TYPES: dict[int, _Layout] = {
    4: ("script", _call),
    7: ("version", _version),
    12: ("thing", _thing),
    13: ("entity", _entity),
}


def _messages(f: _Fields) -> str:
    """Read the messages of a reliable record; return the name of the first."""
    first = ""
    while (kind := f.reader.take(5)) != _END:
        if kind == 20:
            subtype = f.reader.take(32)
            table = _FROM_CLIENT if f.from_client else _FROM_SERVER
            if subtype not in table:
                raise NotUnderstoodError(f"session message {subtype}")
            name, read = table[subtype]
        elif kind in _TYPES:
            name, read = _TYPES[kind]
        else:
            raise NotUnderstoodError(f"message type {kind}")
        if first:
            f.notes.append(f"<{name}>")
        first = first or name
        read(f)
    return first


# --- Player states -------------------------------------------------------------------------------


def _states(f: _Fields) -> None:
    f.constant("from_client", 1, int(f.from_client))
    while (number := f.reader.take(9)) != _NO_OBJECT:
        f.note("object", number)
        thing = next((thing for thing in f.world.things if thing.entity == number), None)
        if number < _SLOTS or isinstance(thing, MapSoldier):
            _state(f)
        else:
            _thing_state(f, number, thing)


def _thing_state(f: _Fields, entity: int, thing: Thing | None) -> None:
    if isinstance(thing, Car):
        speed = thing.model.top_speed
        _motion(f, _car_step(speed), (8, 7, 8), about_axis=True)
        _thing_events(f)
        _car_state(f, thing.model)
    elif isinstance(thing, Gun):
        if f.reader.take(1):
            raise NotUnderstoodError("a gun that moves")
        _thing_events(f)
    else:
        raise NotUnderstoodError(f"state of object {entity}")


def _car_step(speed: float) -> tuple[int, int, int]:
    """Return the widths of the way since the last state; they follow the top speed."""
    level = floor(log2(0.1 * speed / 0.01)) + 1
    return level, floor(log2(0.05 * speed / 0.013)) + 1, level


def _thing_events(f: _Fields) -> None:
    """Read what happened to a gun or car."""
    if not f.reader.take(1):
        return
    while (kind := f.reader.take(3)) != 4:
        if kind == 0:
            f.notes.append("shot")
            f.number("barrel", 3)
            f.number("shot_kind", 2)
            if f.from_client:
                for axis in "xyz":
                    f.real(f"aim_{axis}")
                f.position("muzzle")
        elif kind == 1:
            f.number("stops", 3)
        elif kind == 2:
            f.number("event_2", 3)
            f.number("value", 10)
        elif kind == 3:
            f.signed("magazine", 16)
            f.number("rounds", 8)
        else:
            raise NotUnderstoodError(f"event {kind} of a thing")


def _car_state(f: _Fields, model: CarModel) -> None:
    if not f.reader.take(1) or not f.reader.take(1):
        return
    width = model.wheels.bit_length()
    for name in ("wheels_1", "wheels_2"):  # [UNKNOWN] what the two marks of a wheel mean.
        wheels = []
        while (wheel := f.reader.take(width)) != model.wheels:
            if wheel > model.wheels:
                raise NotUnderstoodError(f"wheel {wheel}")
            wheels.append(wheel)
        f.note(name, wheels)
    f.note("gear", f.reader.take(4) - 1)
    f.note("steering", f"{f.reader.take(6) / 63 * 2 - 1:.2f}")
    f.number("engine", 8)  # 255 is the maximum.


def _motion(
    f: _Fields,
    step: tuple[int, int, int],
    speed: tuple[int, int, int],
    *,
    about_axis: bool = False,
) -> None:
    if f.reader.take(1):
        if f.reader.take(1):
            if f.reader.take(1):
                x, y, z = f.vector(step)
                f.note("step", f"({x} {y} {z})")
            else:
                f.position("position")
        if f.reader.take(1):
            x, y, z = f.vector(speed)
            f.note("velocity", f"({x} {y} {z})")
        if f.reader.take(1):
            if f.reader.take(1):
                x, y, z = f.vector((5, 5, 5))
                f.note("turn", f"({x} {y} {z})")
            elif about_axis:
                # [CONFIRMED: experiment] Where the axis points, how steep, and the turn around it.
                around, up, turn = (511 if n is None else n for n in f.vector((10, 10, 10)))
                angles = ", ".join(_degrees(n / 511.5 - 1) for n in (around, up, turn))
                f.note("axis_and_turn", f"({angles})")
            else:
                f.note("yaw", _degrees(f.vector((10, 10, 10))[0] / 511.5 - 1))
        f.number("mode", 2)


def _state(f: _Fields) -> None:
    _motion(f, (7, 7, 7), (8, 8, 8))
    if f.reader.take(1):
        while (kind := f.reader.take(2)) != 3:
            if kind == 1:
                f.notes.append("event")
            elif kind == 2:
                f.flag("event_flag")
            else:
                _action(f)
    if f.reader.take(1):
        item = f.reader.take(9)
        f.note("holds", item >> 2)
        f.note("stance", _STANCES.get(item & 3, item & 3))


def _action(f: _Fields) -> None:
    action = f.number("action", 5)
    if action == 5:
        f.number("value_1", 16)
        f.number("value_2", 8)
    if action in (_AIMED_BY_CLIENT if f.from_client else _AIMED_BY_SERVER):
        for axis in "xyz":
            f.real(f"aim_{axis}")
        f.position("muzzle")
        f.number("tenths_since_last", 8)
        if f.reader.take(1):
            f.number("strength", 4)


# --- Datagrams and files -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Datagram:
    time: float
    who: str
    from_client: bool
    wire: bytes


@dataclass(frozen=True, slots=True)
class Line:
    time: float
    who: str
    from_client: bool
    name: str
    text: str
    understood: bool


@dataclass(slots=True)
class _Way:
    """One direction of a client's connection."""

    parts: dict[int, dict[int, bytes]] = field(default_factory=dict)
    seen: dict[int, bytes] = field(default_factory=dict)  # Reliable records.


def describe(
    body: bytes, session: Session, *, from_client: bool, state: bool
) -> tuple[str, str, bool]:
    """Return the name of a record's body, its fields, and whether all of it was understood."""
    f = _Fields(body, session, from_client=from_client)
    name = "state" if state else ""
    try:
        if state:
            _states(f)
        else:
            name = _messages(f)
        problem = f"{f.reader.left // 8} more bytes" if f.reader.left >= 8 else ""
    except EOFError:
        problem = "too short"
    except (NotUnderstoodError, StructError, OverflowError) as error:
        problem = str(error) or "bad number"
    if problem:
        f.notes.append(f"?? {problem}: {body.hex()}")
    return name or "unknown", " ".join(f.notes), not problem


def _whole(wire: bytes, way: _Way) -> bytes | None:
    """Undo the mask and put the pieces of a split datagram together."""
    decoded = codec.decode(wire)
    if not decoded[3] & 0x80:
        return decoded
    packet = int.from_bytes(decoded[4:8], "little")
    pieces = way.parts.setdefault(packet & 0x7FFFFFFF, {})
    pieces[decoded[3] & 0x7F] = decoded[8:]
    if packet >> 31:
        pieces[-1] = bytes([decoded[3] & 0x7F])
    if -1 not in pieces or not pieces.keys() >= set(range(pieces[-1][0] + 1)):
        return None
    del way.parts[packet & 0x7FFFFFFF]
    return bytes(3) + b"".join(pieces[index] for index in range(pieces[-1][0] + 1))


def decode(
    datagrams: Iterator[Datagram], game_dir: Path | None = None, *, sabre: bool = False
) -> Iterator[Line]:
    """Yield one line per record; a repeated reliable record only once."""
    ways: dict[tuple[str, bool], _Way] = {}
    sessions: dict[str, Session] = {}
    known = dict(_BUILT_IN)
    for datagram in datagrams:
        way = ways.setdefault((datagram.who, datagram.from_client), _Way())
        session = sessions.setdefault(datagram.who, Session(game_dir, sabre, _known=known))

        def line(
            name: str, text: str, *, understood: bool = True, now: Datagram = datagram
        ) -> Line:
            return Line(now.time, now.who, now.from_client, name, text, understood)

        try:
            decoded = _whole(datagram.wire, way)
            if decoded is None:
                continue
            if decoded[3] == 2:
                probe = codec.decode_probe(datagram.wire)
                yield line(
                    "probe", f"number={probe.probe_id} tick={probe.tick} state={probe.state}"
                )
                continue
            ack = codec.extract_ack(decoded)
            records = codec.parse_records(decoded)
        except codec.DecodeError as error:
            yield line("datagram", f"?? {error}: {datagram.wire.hex()}", understood=False)
            continue
        if not records:
            yield line("acknowledgement", f"last_received={ack}")
        for record in records:
            if record.tag == 2:
                before = way.seen.get(record.sequence)
                if before == record.body:
                    continue
                if before is not None and record.sequence == 0 and not datagram.from_client:
                    # Other settings with number 0: a new connection from the same port.
                    ways[datagram.who, True] = _Way()
                    way = ways[datagram.who, False] = _Way()
                way.seen[record.sequence] = record.body
            state = record.tag == 0 or record.record_class == 4
            name, text, understood = describe(
                record.body, session, from_client=datagram.from_client, state=state
            )
            number = f"#{record.sequence} " if record.tag == 2 else ""
            yield line(name, number + text, understood=understood)


def read_log(path: Path) -> Iterator[Datagram]:
    """Read a text log: time, client, direction (``>`` from the client) and hexadecimal bytes."""
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            fields = line.split()
            if len(fields) == 4 and fields[2] in ("<", ">"):
                time, who, way, raw = fields
                try:
                    yield Datagram(float(time), who, way == ">", bytes.fromhex(raw))
                except ValueError:
                    continue  # The recording was stopped in the middle of a line.


_ETHERNET, _LINK_HEADERS = 1, {0: 4, 1: 14, 101: 0, 12: 0}


def read_pcapng(path: Path, port: int = _SESSION_PORT) -> Iterator[Datagram]:
    """Read the UDP datagrams (IPv4) of a port out of a pcapng recording."""
    data = path.read_bytes()
    offset, link, start = 0, _ETHERNET, None
    seen: set[tuple[bytes, float]] = set()
    while offset + 12 <= len(data):
        kind, size = unpack_from("<II", data, offset)
        if size < 12 or offset + size > len(data):  # Stopped in the middle of a block.
            break
        if kind == 1:
            (link,) = unpack_from("<H", data, offset + 8)
        elif kind == 6:
            high, low, captured = unpack_from("<III", data, offset + 12)
            packet = data[offset + 28 : offset + 28 + captured][_LINK_HEADERS.get(link, 0) :]
            header = 4 * (packet[0] & 15) if packet else 0
            if (
                header >= 20
                and len(packet) >= header + 8
                and packet[0] >> 4 == 4
                and packet[9] == 17
            ):
                source, target, length = unpack_from(">HHH", packet, header)
                time = (high << 32 | low) / 1e6
                start = time if start is None else start
                wire = packet[header + 8 : header + length]
                if port in (source, target) and (wire, time) not in seen:
                    from_client = target == port
                    address = packet[12:16] if from_client else packet[16:20]
                    who = f"{'.'.join(map(str, address))}:{source if from_client else target}"
                    yield Datagram(time - start, who, from_client, wire)
        offset += size


def read(path: Path) -> Iterator[Datagram]:
    return read_pcapng(path) if path.suffix == ".pcapng" else read_log(path)


_QUIET = frozenset({"probe", "acknowledgement", "state"})


def show(
    paths: list[Path],
    game_dir: Path | None,
    *,
    everything: bool,
    summary: bool,
    sabre: bool = False,
) -> int:
    """Print the recordings; return how many records were not understood."""
    good: Counter[tuple[str, str]] = Counter()
    bad: Counter[tuple[str, str]] = Counter()
    for path in paths:
        for line in decode(read(path), game_dir, sabre=sabre):
            way = ">" if line.from_client else "<"
            (good if line.understood else bad)[way, line.name] += 1
            if not summary and (everything or not line.understood or line.name not in _QUIET):
                print(f"{line.time:10.3f} {line.who} {way} {line.name}: {line.text}")
    if summary:
        for way, name in sorted({*good, *bad}):
            print(f"{way} {name:24} {good[way, name]:8} understood {bad[way, name]:6} not")
    return bad.total()


__all__ = ["Datagram", "Line", "Session", "decode", "describe", "read", "show"]
