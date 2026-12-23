"""The things on a map that change during a game, as the messages describe them.

Every thing has an entity number: 0-31 are the players, then follow the things in the order of
the map's files (``map_objects``). The roster tells a joining client the state of each; the reset
after a round fills the guns again. Layout: docs/reference/map-objects.md.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from enum import IntEnum
from struct import pack, unpack

from hd2server.net.bits import BitWriter

FIRST_ENTITY = 32  # Smaller numbers are the players' slots.
_SCRIPT_MESSAGE, _ENTITY_MESSAGE, _END_OF_MESSAGES = 4, 13, 19
_FUNCTION_BITS = 9
_END_OF_ITEMS = 0xFFFF
_END_OF_FALLEN = 0xFFFF
_WIRE = 35  # The kind of a wire that can be cut, among the things that change.
_WHOLE = 100.0  # The condition of a car.
_FUEL_SCALE = 65535 / 5000
_NO_GROUPS = -32  # The end of the list of groups, less one for each group on the map.
_CLOSED, _OPEN = 1, 0
_GUN_READY = 1
_ITEMS_PART = 0
_CAR_ITEMS_PART = 7


class _Function(IntEnum):
    """What a script of the map called, by the numbers in the messages; names as in the scripts."""

    FRM_SET_ON = 95
    WEATHER_SET_ON = 184
    WEATHER_SET_COUNT = 185
    WEATHER_SET_SPEED = 186
    WEATHER_SET_SIZE = 189
    WEATHER_SET_COLOR_IN = 190
    WEATHER_SET_COLOR_OUT = 191


@dataclass(frozen=True, slots=True)
class Door:
    entity: int
    locked: bool = False
    is_open: bool = False  # When the map begins.

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        """Write the state. A door that was used stays open, a locked one stays shut.

        [CONFIRMED: experiment] That was so after one to four uses of the doors of Africa1.
        """
        is_open = self.is_open or (self.entity in used and not self.locked)
        writer.add(int(self.locked), 1)
        writer.add(_OPEN if is_open else _CLOSED, 3)


@dataclass(frozen=True, slots=True)
class Gun:
    """A machine gun or cannon that stands on the map."""

    entity: int
    item: int  # What its magazines are.
    magazines: tuple[int, ...]  # Their object numbers.

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        writer.add(_GUN_READY, 2)
        self.write_items(writer)

    def write_items(self, writer: BitWriter) -> None:
        for number in self.magazines:
            writer.add(number, 16)
            writer.add(self.item, 8)
        writer.add(_END_OF_ITEMS, 16)


@dataclass(frozen=True, slots=True)
class Animation:
    """Something with a script, such as a fuel tank that explodes."""

    entity: int

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        writer.add(int(self.entity in used), 1)  # Destroyed [CONFIRMED: experiment].


@dataclass(frozen=True, slots=True)
class Switch:
    entity: int
    state: int

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        writer.add(self.state, 8)


@dataclass(frozen=True, slots=True)
class CarModel:
    """What the roster says about every car of a model."""

    parts: int  # How many can break off.
    fuel: int


@dataclass(frozen=True, slots=True)
class Car:
    entity: int
    model: CarModel
    position: tuple[float, float, float]
    axis: tuple[float, float, float]
    angle: float  # Radians, around the axis.
    items: tuple[tuple[int, int], ...] = ()  # Object and item numbers of its magazines.

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        for value in (*self.position, *self.axis, self.angle):
            _write_float(writer, value)
        self.write_items(writer)
        _write_float(writer, _WHOLE)
        writer.add(0, 1)  # Not destroyed.
        writer.add(0, self.model.parts)  # Nothing is broken off.
        writer.add(int(self.model.fuel * _FUEL_SCALE), 16)

    def write_items(self, writer: BitWriter) -> None:
        for number, item in self.items:
            writer.add(number, 16)
            writer.add(item, 8)
        writer.add(_END_OF_ITEMS, 16)


@dataclass(frozen=True, slots=True)
class Weather:
    """Rain or snow. The names of the fields follow the calls in the game's scripts."""

    settings: tuple[int, int]  # Numbers 1 and 2 of the weather. [UNKNOWN] what they do.
    inner_color: tuple[int, int, int, int]
    outer_color: tuple[int, int, int, int]
    speed: float
    size: tuple[float, float]
    space: tuple[float, float]
    count: int
    direction: tuple[float, float, float]
    snow: bool = False

    def write(self, writer: BitWriter) -> None:
        for number in self.settings:
            writer.add(number, 32)
        for color in (self.inner_color, self.outer_color):
            for part in color:
                writer.add(part, 8)
        for value in (self.speed, *self.size, *self.space):
            _write_float(writer, value)
        writer.add(self.count, 32)
        for value in self.direction:
            _write_float(writer, value)
        writer.add(int(self.snow), 1)

    def write_calls(self, writer: BitWriter) -> None:
        """Write the calls of the script that let it rain."""
        _write_call(writer, _Function.WEATHER_SET_COUNT)
        writer.add(self.count, 32)
        for function, color in (
            (_Function.WEATHER_SET_COLOR_OUT, self.outer_color),
            (_Function.WEATHER_SET_COLOR_IN, self.inner_color),
        ):
            _write_call(writer, function)
            for part in color:
                writer.add(part, 8)
        _write_call(writer, _Function.WEATHER_SET_SPEED)
        _write_float(writer, round(self.speed, 3))  # As in the script, unlike in the roster.
        _write_call(writer, _Function.WEATHER_SET_SIZE)
        for value in self.size:
            _write_float(writer, value)
        _write_call(writer, _Function.WEATHER_SET_ON)
        writer.add(1, 1)


def _write_call(writer: BitWriter, function: _Function) -> None:
    writer.add(_SCRIPT_MESSAGE, 5)
    writer.add(function, _FUNCTION_BITS)


def _write_name(writer: BitWriter, name: str) -> None:
    for byte in name.encode("ascii") + b"\0":
        writer.add(byte, 8)


def _write_float(writer: BitWriter, value: float) -> None:
    writer.add(int(unpack("<I", pack("<f", value))[0]), 32)


type Thing = Door | Gun | Animation | Switch | Car


@dataclass(frozen=True, slots=True)
class World:
    things: tuple[Thing, ...]  # By entity number; only those that have a state.
    first_start: int  # The entity of the map's first start position.
    groups: int = 0  # Objects with parts that can be exchanged.
    can_fall: bool = False  # Whether the map has objects that fall over.
    wires: int = 0  # Wires that can be cut; their numbers begin at 0.
    weather: Weather | None = None
    sounds: tuple[str, ...] = ()  # Names of the sounds that a script starts.

    @property
    def doors(self) -> frozenset[int]:
        return frozenset(thing.entity for thing in self.things if isinstance(thing, Door))

    @property
    def object_count(self) -> int:
        """Number of objects that lie on the map before anybody plays."""
        guns = sum(len(thing.magazines) for thing in self.things if isinstance(thing, Gun))
        return guns + sum(len(thing.items) for thing in self.things if isinstance(thing, Car))

    def write(self, writer: BitWriter, soldiers: int, used: Collection[int] = ()) -> None:
        """Write the end of the roster; ``used`` are opened doors and destroyed tanks."""
        if self.can_fall:
            writer.add(_END_OF_FALLEN, 16)  # Nothing has fallen.
        writer.add(int(self.weather is not None), 1)
        if self.weather is not None:
            self.weather.write(writer)
        writer.add(len(self.sounds), 16)
        for sound in self.sounds:
            _write_name(writer, sound)
            writer.add(0, 1)  # Silent.
        writer.add(_NO_GROUPS - self.groups & 0xFFFF, 16)
        # What lies on the map: the number of the next thing, then each with its kind.
        writer.add(self.wires, 16)
        for number in range(self.wires):
            writer.add(_WIRE, 6)
            writer.add(number, 16)
            writer.add(0, 1)  # Not cut.
        writer.add(0, 6)  # The end of the things that change.
        writer.add(0, soldiers)  # On foot, one bit each.
        for thing in self.things:
            thing.write(writer, used)
        writer.add(_END_OF_MESSAGES, 5)

    def reset(self) -> bytes:
        """Build the message that fills guns and cars when a round begins again."""
        writer = BitWriter()
        for thing in self.things:
            if isinstance(thing, Gun):
                writer.add(_ENTITY_MESSAGE, 5)
                writer.add(thing.entity, 10)
                writer.add(_ITEMS_PART, 2)
                thing.write_items(writer)
            elif isinstance(thing, Car):
                writer.add(_ENTITY_MESSAGE, 5)
                writer.add(thing.entity, 10)
                writer.add(_CAR_ITEMS_PART, 4)
                thing.write_items(writer)
        return _finish(writer)

    def open_doors(self) -> bytes | None:
        """Build the message about the doors that stand open when the map begins again."""
        writer = BitWriter()
        self._write_open_doors(writer)
        return _finish(writer) if writer.width else None

    def _write_open_doors(self, writer: BitWriter) -> None:
        for thing in self.things:
            if isinstance(thing, Door) and thing.is_open:
                writer.add(_ENTITY_MESSAGE, 5)
                writer.add(thing.entity, 10)
                writer.add(_OPEN, 3)

    def script_state(self, *, new_map: bool) -> bytes | None:
        """Build the message about what the scripts did first; on a new map with the open doors."""
        writer = BitWriter()
        if new_map:
            self._write_open_doors(writer)
        for sound in reversed(self.sounds):  # The order of the scripts.
            _write_call(writer, _Function.FRM_SET_ON)
            _write_name(writer, sound)
            writer.add(0, 1)
        return _finish(writer) if writer.width else None

    def weather_state(self) -> bytes | None:
        """Build the message at which it begins to rain."""
        if self.weather is None:
            return None
        writer = BitWriter()
        self.weather.write_calls(writer)
        return _finish(writer)


def _finish(writer: BitWriter) -> bytes:
    writer.add(_END_OF_MESSAGES, 5)
    return writer.to_bytes()
