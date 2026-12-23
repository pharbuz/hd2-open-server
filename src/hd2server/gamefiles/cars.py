"""What the files of the game say about a car: its engine in the map, its wheels in the model.

A car's data in ``actors.bin`` are its definition, packed: ``u32`` 3, ``u32`` size, then ``COMP``,
the ``u32`` sizes unpacked and packed, a mark and bytes, of which ``mark, value, count`` is a run.
Places in the definition: docs/reference/map-objects.md, "Cars".
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import tau
from struct import unpack_from

from hd2server.gamefiles.game_map import Node

_VERSION, _HEADER, _PACKED = 3, 8, b"COMP"
_MAXIMUM_RPM, _GEAR_COUNT, _FIRST_GEAR, _FUEL = 0x10, 0x4C, 0x5C, 0x154
_GEAR_SIZE = 12  # The ratio and when to change up and down.
_WHEELS = ("dwhl", "dwhr")  # Starts of the names of the nodes around the left and right wheels.


@dataclass(frozen=True, slots=True)
class CarModel:
    wheels: int  # Also the number of parts that can break off.
    fuel: float
    top_speed: float  # Metres per second; the steps of its position in the messages follow it.


def read_car(data: bytes, nodes: Sequence[Node]) -> CarModel:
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
    return CarModel(len(hubs), _real(definition, _FUEL), around * rpm / 60 / ratio)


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


def _real(definition: bytes, at: int) -> float:
    return float(unpack_from("<f", definition, at)[0])
