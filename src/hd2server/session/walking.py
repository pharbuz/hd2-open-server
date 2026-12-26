"""How a soldier of the map walks along the points of ``check2.bin``.

It goes straight from one point of its way to the next with the speed that belongs to how it walks,
and turns before it begins. Evidence: docs/reference/cooperative.md, "Walking".

[UNKNOWN] and left out: how soldiers make way for each other and for players, and the way itself in
the first metres, which the original cuts a little.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from math import atan2, degrees, hypot, pi

from hd2server.gamefiles.figures import CROUCHING, LYING, STANDING
from hd2server.gamefiles.scene import Vector

_NEAR = 0.05  # Metres before its last point a soldier stops [CONFIRMED: static, 0x564AC0].


class Gait(IntEnum):
    """How somebody goes, as in the messages about soldiers [CONFIRMED: experiment on Libya1]."""

    SILENT = 0
    WALK = 1
    GUARD = 2
    RUN = 3


# Metres a second by gait, silent first. [CONFIRMED: experiment on Libya1 with scripts of our own]
_SPEEDS = {
    STANDING: (0.867, 1.8, 0.63, 3.87),
    CROUCHING: (0.442, 0.896, 0.896, 2.757),
    LYING: (0.274, 0.656, 0.656, 1.1),
}
# Seconds of half a turn. [CONFIRMED: experiment] The rest of ``_turning_time`` is a fit to some
# seventy recorded turns from 60 degrees on; how long smaller ones take is [UNKNOWN].
_HALF_TURNS = {STANDING: (0.5, 0.5, 1.15, 0.4), CROUCHING: (0.8,) * 4, LYING: (0.5,) * 4}
_TURNS_OF_GUARDS = ((160, 1.15), (120, 0.65), (75, 0.45), (55, 0.2), (0, 0.0))


def angle_between(a: float, b: float) -> float:
    """Return the angle between two directions, in degrees."""
    return abs(degrees((a - b + pi) % (2 * pi) - pi))


def _turning_time(angle: float, gait: Gait, stance: int) -> float:
    if gait == Gait.GUARD and stance == STANDING:
        return next(seconds for least, seconds in _TURNS_OF_GUARDS if angle >= least)
    return _HALF_TURNS[stance][gait] * angle / 180


def speed(gait: Gait, stance: int) -> float:
    """Return metres a second; ``stance`` is that of the messages."""
    return _SPEEDS[stance][gait]


@dataclass(slots=True)
class Walk:
    """Somebody on the way."""

    route: list[Vector]  # The points that are still ahead.
    waits: float  # Seconds until the turn is over.

    @classmethod
    def begin(
        cls, position: Vector, yaw: float, route: list[Vector], gait: Gait, stance: int
    ) -> Walk:
        walk = cls(route, 0.0)
        walk.waits = _turning_time(angle_between(walk.heading(position, yaw), yaw), gait, stance)
        return walk

    def heading(self, position: Vector, yaw: float) -> float:
        """Return where the next point is; where somebody looks who is there."""
        x, z = self.route[0][0] - position[0], self.route[0][2] - position[2]
        return atan2(z, x) if x or z else yaw

    def go(self, position: Vector, metres_a_second: float, seconds: float) -> Vector:
        """Return where somebody is after some seconds; the route is empty at the end."""
        turning = min(self.waits, seconds)
        self.waits -= turning
        left = metres_a_second * (seconds - turning)
        while self.route and left > 0:
            end, is_last = self.route[0], len(self.route) == 1
            whole = hypot(end[0] - position[0], end[2] - position[2])
            way = max(whole - _NEAR, 0.0) if is_last else whole
            if left >= way:
                self.route.pop(0)
            part = min(left, way) / whole if whole else 1.0
            left -= min(left, way)
            x, y, z = (a + (b - a) * part for a, b in zip(position, end, strict=True))
            position = (x, y, z)
        return position
