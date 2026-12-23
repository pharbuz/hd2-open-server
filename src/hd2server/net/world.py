"""The things on a map that change during a game, as the messages describe them.

Every thing has an entity number: 0-31 are the players, then follow the things in the order of
the map's files (``map_objects``). The roster tells a joining client the state of each; the reset
after a round fills the guns again. Layout: docs/reference/map-objects.md.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from struct import pack, unpack

from hd2server.net.bits import BitWriter

FIRST_ENTITY = 32  # Smaller numbers are the players' slots.
_ENTITY_MESSAGE, _END_OF_MESSAGES = 13, 19
_END_OF_ITEMS = 0xFFFF
_END_OF_FALLEN = 0xFFFF
_WIRE = 35  # The kind of a wire that can be cut, among the things that change.
_WHOLE = 100.0  # The condition of a car.
_FUEL_SCALE = 65535 / 5000
_NO_GROUPS = -32  # The end of the list of groups, less one for each group on the map.
_CLOSED, _OPEN = 1, 0
_GUN_READY = 1
_ITEMS_PART = 0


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
        for number, item in self.items:
            writer.add(number, 16)
            writer.add(item, 8)
        writer.add(_END_OF_ITEMS, 16)
        _write_float(writer, _WHOLE)
        writer.add(0, 1)  # Not destroyed.
        writer.add(0, self.model.parts)  # Nothing is broken off.
        writer.add(int(self.model.fuel * _FUEL_SCALE), 16)


@dataclass(frozen=True, slots=True)
class Weather:
    """Rain or snow. The names of the fields follow the calls in the game's scripts."""

    settings: tuple[int, int]  # [UNKNOWN]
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
            for byte in sound.encode("ascii") + b"\0":
                writer.add(byte, 8)
            writer.add(0, 1)  # Silent.
        writer.add(_NO_GROUPS - self.groups & 0xFFFF, 16)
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
        """Build the message that fills the guns when a round begins again."""
        writer = BitWriter()
        for thing in self.things:
            if isinstance(thing, Gun):
                writer.add(_ENTITY_MESSAGE, 5)
                writer.add(thing.entity, 10)
                writer.add(_ITEMS_PART, 2)
                thing.write_items(writer)
        writer.add(_END_OF_MESSAGES, 5)
        return writer.to_bytes()
