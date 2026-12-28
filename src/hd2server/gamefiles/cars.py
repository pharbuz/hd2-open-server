"""What the files of the game say about a car: its engine in the map, wheels and seats in the model.

A car's data in ``actors.bin`` are its definition, packed: ``u32`` 3, ``u32`` size, then ``COMP``,
the ``u32`` sizes unpacked and packed, a mark and bytes, of which ``mark, value, count`` is a run.
Places in the definition: docs/reference/map-objects.md, "Cars".
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import product
from math import tau
from struct import unpack_from

from hd2server.gamefiles.armour import Armour
from hd2server.gamefiles.bodywork import PartKind
from hd2server.gamefiles.scene import Node, Vector

_VERSION, _HEADER, _PACKED = 3, 8, b"COMP"
_MASS, _POWER, _MAXIMUM_RPM, _FUEL = 0x0, 0x4, 0x10, 0x154
_GEAR_COUNT, _REVERSE_GEAR, _FIRST_GEAR = 0x4C, 0x50, 0x5C
_MOST_GEARS = 14  # More have no number in the messages.
_GEAR_SIZE = 12  # The ratio and when to change up and down.
# How many percent of a hit each kind of part does not feel.
_RESISTANCES = {
    PartKind.BODY: 0x776,
    PartKind.BUMPER: 0x792,
    PartKind.GLASS: 0x7AE,
    PartKind.MIRROR: 0x82A,
    PartKind.LIGHT: 0x7F2,
    PartKind.WING: 0x846,
    PartKind.SPZ: 0x80E,
    PartKind.DOOR: 0x862,
    PartKind.ROOF: 0x87E,
    PartKind.STEPNEY: 0x89A,
}
_SEAT = re.compile(r"seat(\d\d)$", re.IGNORECASE)
_BARREL = re.compile(r"barrel(\d\d)_\d\d$", re.IGNORECASE)  # The number of the seat.
_HULL = re.compile(r"bodycolb\d*$", re.IGNORECASE)  # The boxes that things run into.
_WAY_OUT = re.compile(r"seat(\d+)", re.IGNORECASE)  # In the properties of a seat: its marks.
_WEAPON = re.compile(r"itemid(\d+)", re.IGNORECASE)  # In the properties of a barrel.
# [CONFIRMED: experiment, 2026-12-28, 27 cars of ten models] Who gets out stands beside his seat, or at a
# corner of the tail if the seat has the mark 9. How far off is fitted to nine of them, from half of the
# width: within 0.12 m, but 0.5 m too far for one Kübelwagen. The width does not decide it alone: three models
# as wide as each other had 1.41, 1.75 and 1.89 m. The rule of the original is [UNKNOWN].
_BESIDE = 1.564, 0.414
_TAIL_MARK = "9"
_BEHIND = 0.59, 0.63  # Metres beside and behind the hull; only seen with the Opel truck.
_WHEELS = ("dwhl", "dwhr")  # Starts of the names of the nodes around the left and right wheels.


@dataclass(frozen=True, slots=True)
class Gear:
    ratio: float
    up: float  # The share of the engine's top speed at which the next one follows, 0 for none,
    down: float  # and the one before.


@dataclass(frozen=True, slots=True)
class CarModel:
    wheels: int  # Also the number of parts that can break off.
    fuel: float
    top_speed: float  # Metres per second; the steps of its position in the messages follow it.
    seats: tuple[tuple[int, Vector], ...] = ()  # Numbers and places, in the car's coordinates.
    barrels: frozenset[int] = frozenset()  # Seats with a gun.
    armour: Armour | None = field(default=None, compare=False)  # Without it nothing hurts the car.
    resistances: Mapping[PartKind, float] = field(default_factory=dict, compare=False)
    # What fires from the seats, by number: the items of the weapons.
    weapons: Mapping[int, int] = field(default_factory=dict, compare=False)
    mass: float = 0.0  # Kilograms.
    power: float = 0.0  # 110 for a truck, 550 for the Tiger [UNKNOWN in what].
    gears: tuple[Gear, ...] = ()
    reverse: float = 0.0  # The ratio.
    # Where who leaves a seat stands: to the right and to the front, in the car's coordinates.
    exits: Mapping[int, tuple[float, float]] = field(default_factory=dict, compare=False)

    def engine(self, speed: float, gear: int) -> float:
        """Return the share of its top speed at which the engine turns; gear -1 is backwards."""
        if not self.gears or not self.top_speed:
            return 0.0  # Nothing of it is known.
        ratio = self.reverse if gear < 0 else self.gears[gear - 1].ratio
        return abs(speed) / self.top_speed * ratio / self.gears[-1].ratio

    def gear(self, speed: float, before: int) -> int:
        """Return the gear for a speed, from 1; -1 is backwards."""
        if speed < 0:
            return -1
        gear = max(before, 1)
        while gear < len(self.gears) and self.engine(speed, gear) > self.gears[gear - 1].up:
            gear += 1
        while gear > 1 and self.engine(speed, gear) < self.gears[gear - 1].down:
            gear -= 1
        return gear


def read_car(data: bytes, nodes: Sequence[Node], armour: Armour | None = None) -> CarModel:
    """Read a car from its data in ``actors.bin`` and the nodes of its model."""
    definition = unpack(data)
    rpm = _real(definition, _MAXIMUM_RPM)
    gears = tuple(
        Gear(ratio, up / 100, down / 100)
        for i in range(min(int(_real(definition, _GEAR_COUNT)), _MOST_GEARS))
        for ratio, up, down in (unpack_from("<3f", definition, _FIRST_GEAR + _GEAR_SIZE * i),)
    )
    ratio = gears[-1].ratio if gears else 0.0
    hubs = {n for n, node in enumerate(nodes, 1) if node.name.lower().startswith(_WHEELS)}
    heights = [
        max(ys) - min(ys)
        for node in nodes
        if node.parent in hubs and (ys := [y for _, y, _ in node.vertices])
    ]
    if not heights or ratio <= 0 or rpm <= 0:
        raise ValueError("a car without wheels or an engine")
    around = tau * max(heights) / 2
    return CarModel(
        len(hubs),
        _real(definition, _FUEL),
        around * rpm / 60 / ratio,
        read_seats(nodes),
        frozenset(int(found[1]) for node in nodes if (found := _BARREL.match(node.name))),
        armour,
        {kind: _percent(definition, place) for kind, place in _RESISTANCES.items()},
        read_weapons(nodes),
        _real(definition, _MASS),
        _real(definition, _POWER),
        gears,
        _real(definition, _REVERSE_GEAR),
        read_exits(nodes),
    )


def read_weapons(nodes: Sequence[Node]) -> dict[int, int]:
    """Return which item the weapon of each seat of a car or mounted gun is."""
    return {
        int(barrel[1]): int(weapon[1])
        for node in nodes
        if (barrel := _BARREL.match(node.name)) and (weapon := _WEAPON.search(node.properties))
    }


def read_exits(nodes: Sequence[Node]) -> dict[int, tuple[float, float]]:
    """Return where who leaves each seat of a car stands, if the model tells its size."""
    hull = [
        _in_car(nodes, node, place)
        for node in nodes
        if _HULL.match(node.name)
        for place in (*node.vertices, *(product(*zip(*node.box, strict=True)) if node.box else ()))
    ]
    if not hull:
        return {}
    half = (max(x for x, _, _ in hull) - min(x for x, _, _ in hull)) / 2
    tail = min(z for _, _, z in hull)
    marks = {
        int(found[1]): said[1]
        for node in nodes
        if (found := _SEAT.match(node.name)) and (said := _WAY_OUT.match(node.properties))
    }
    exits = {}
    for seat, (x, _, z) in read_seats(nodes):
        side = -1 if x < 0 else 1  # From the middle to the right.
        if _TAIL_MARK in marks.get(seat, ""):
            exits[seat] = side * (half + _BEHIND[0]), tail - _BEHIND[1]
        else:
            exits[seat] = side * (_BESIDE[0] * half + _BESIDE[1]), z
    return exits


def _in_car(nodes: Sequence[Node], node: Node, place: Vector) -> Vector:
    """Turn a place in a node into the car's coordinates."""
    place, parent = node.place.apply(place), node.parent
    for _ in nodes:  # A damaged model could go round in circles.
        if not parent:
            break
        place = nodes[parent - 1].place.apply(place)
        parent = nodes[parent - 1].parent
    return place


def read_seats(nodes: Sequence[Node]) -> tuple[tuple[int, Vector], ...]:
    """Return the seats of a car or mounted gun and where they are, in the model's coordinates.

    [CONFIRMED: experiment] The original server places who sits there a few millimetres from it.
    """
    seats = {}
    for node in nodes:
        if found := _SEAT.match(node.name):
            seats[int(found[1])] = _in_car(nodes, node, (0.0, 0.0, 0.0))
    return tuple(sorted(seats.items()))


def unpack(data: bytes) -> bytes:
    """Return the unpacked definition."""
    version, size = unpack_from("<II", data)
    packed = data[_HEADER:]
    if version != _VERSION or size != len(packed) or packed[:4] != _PACKED:
        raise ValueError("not the definition of a car")
    (length,) = unpack_from("<I", packed, 4)
    mark, at = packed[12], 13
    result = bytearray()
    while len(result) < length and at < len(packed):
        if packed[at] == mark:
            result += packed[at + 1 : at + 2] * packed[at + 2]
            at += 3
        else:
            result.append(packed[at])
            at += 1
    if len(result) != length:
        raise ValueError("the definition of a car is damaged")
    return bytes(result)


def _percent(definition: bytes, at: int) -> float:
    value = _real(definition, at)
    if not 0 <= value <= 100:
        raise ValueError(f"{value} is not a percentage")
    return value


def _real(definition: bytes, at: int) -> float:
    return float(unpack_from("<f", definition, at)[0])
