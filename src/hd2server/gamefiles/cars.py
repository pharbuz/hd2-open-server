"""What the files of the game say about a car: its engine in the map, wheels and seats in the model.

A car's data in ``actors.bin`` are its definition, packed: ``u32`` 3, ``u32`` size, then ``COMP``,
the ``u32`` sizes unpacked and packed, a mark and bytes, of which ``mark, value, count`` is a run.
Places in the definition: docs/reference/map-objects.md, "Cars".
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import tau
from struct import unpack_from

from hd2server.gamefiles.armour import Armour
from hd2server.gamefiles.bodywork import PartKind
from hd2server.gamefiles.scene import Node, Vector

_VERSION, _HEADER, _PACKED = 3, 8, b"COMP"
_MAXIMUM_RPM, _GEAR_COUNT, _FIRST_GEAR, _FUEL = 0x10, 0x4C, 0x5C, 0x154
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
_WEAPON = re.compile(r"itemid(\d+)", re.IGNORECASE)  # In the properties of a barrel.
_WHEELS = ("dwhl", "dwhr")  # Starts of the names of the nodes around the left and right wheels.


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


def read_car(data: bytes, nodes: Sequence[Node], armour: Armour | None = None) -> CarModel:
    """Read a car from its data in ``actors.bin`` and the nodes of its model."""
    definition = unpack(data)
    rpm = _real(definition, _MAXIMUM_RPM)
    last_gear = int(_real(definition, _GEAR_COUNT)) - 1
    ratio = _real(definition, _FIRST_GEAR + _GEAR_SIZE * last_gear) if last_gear >= 0 else 0.0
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
    )


def read_weapons(nodes: Sequence[Node]) -> dict[int, int]:
    """Return which item the weapon of each seat of a car or mounted gun is."""
    return {
        int(barrel[1]): int(weapon[1])
        for node in nodes
        if (barrel := _BARREL.match(node.name)) and (weapon := _WEAPON.search(node.properties))
    }


def read_seats(nodes: Sequence[Node]) -> tuple[tuple[int, Vector], ...]:
    """Return the seats of a car or mounted gun and where they are, in the model's coordinates.

    [CONFIRMED: experiment] The original server places who sits there a few millimetres from it.
    """
    seats = {}
    for node in nodes:
        if found := _SEAT.match(node.name):
            place = node.place.position
            parent = node.parent
            for _ in nodes:  # A damaged model could go round in circles.
                if not parent:
                    break
                place = nodes[parent - 1].place.apply(place)
                parent = nodes[parent - 1].parent
            seats[int(found[1])] = place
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
