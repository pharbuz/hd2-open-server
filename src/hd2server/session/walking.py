"""How a soldier of the map walks along the points of ``check2.bin``.

It goes from one point of its way to the next with the speed that belongs to how it walks, cuts the
corners as far as the radius of each point allows, turns before it begins, and goes round comrades.
Evidence: docs/reference/cooperative.md, "Walking".

[UNKNOWN] and left out: how soldiers make way for players.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import IntEnum
from math import atan2, cos, degrees, dist, hypot, inf, pi, sin

from hd2server.gamefiles.figures import CROUCHING, LYING, STANDING
from hd2server.gamefiles.scene import Vector

_STEP = 0.05  # Metres after which it looks where to go again; local policy.
_NEAR = 0.05  # Metres before its last point a soldier stops [CONFIRMED: static, 0x564AC0].


class Gait(IntEnum):
    """How somebody goes, as in the messages about soldiers [CONFIRMED: experiment on Libya1]."""

    SILENT = 0
    WALK = 1
    GUARD = 2
    RUN = 3
    SPRINT = 4  # Of soldiers who attack or search far away, always upright.


# Metres a second by gait, silent first. [CONFIRMED: experiment on Libya1 with scripts of our own; the
# sprint on Burgundy3] Nobody sprints crouched or lying: there it is the number of running.
_SPEEDS = {
    STANDING: (0.867, 1.8, 0.63, 3.87, 5.67),
    CROUCHING: (0.442, 0.896, 0.896, 2.757, 2.757),
    LYING: (0.274, 0.656, 0.656, 1.1, 1.1),
}
# Seconds of half a turn. [CONFIRMED: experiment] The rest of ``_turning_time`` is a fit to some
# seventy recorded turns from 60 degrees on; how long smaller ones take is [UNKNOWN],
# and so are those of the sprint: here as running.
_HALF_TURNS = {STANDING: (0.5, 0.5, 1.15, 0.4, 0.4), CROUCHING: (0.8,) * 5, LYING: (0.5,) * 5}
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


# [CONFIRMED: experiment on Burgundy3, 2026-12-28, four times at two doors] Metres a second back from a
# leaf that opens.
BACKWARDS = 1.16
# [CONFIRMED: experiment on Burgundy3, 2026-12-28] Metres at which somebody passes another one, and from
# which he turns aside for him; how far he stands from who was there before him (0.55 to 0.85).
ASIDE, _SEES, _BESIDE = 0.55, 1.6, 0.8
_PAST = 0.15  # How far past him he aims, so that he does not stop beside him; local policy.
_TOUCHES = 0.2  # Who stands in the same place already just goes; local policy,
_FLOOR = 1.5  # and so are the metres between two floors.


@dataclass(frozen=True, slots=True)
class Doorway:
    """A closed door on the way."""

    entity: int
    back: Vector | None = None  # Where to stand while it opens, if it opens to this side.


# A place on the way with how far from it a corner is cut, and the door that somebody stops at there.
# The same place can be on another way that does not lead through that door.
type Stretch = tuple[Vector, float] | tuple[Vector, float, Doorway]


@dataclass(slots=True)
class Walk:
    """Somebody on the way."""

    route: list[Stretch]  # What is still ahead.
    waits: float  # Seconds until the turn is over, or what it does at a door.
    door: Doorway | None = None  # The one that it stands at.
    opens: bool = False  # Its hand is on that.
    back: Vector | None = None  # Where it steps back to.
    aside: Vector | None = None  # Where it passes somebody.

    @classmethod
    def begin(
        cls,
        position: Vector,
        yaw: float,
        route: list[Stretch],
        gait: Gait,
        stance: int,
    ) -> Walk:
        walk = cls(route, 0.0)
        walk.waits = _turning_time(angle_between(walk.heading(position, yaw), yaw), gait, stance)
        return walk

    def keep_door(self, before: Walk) -> None:
        """Go on with the door that somebody is opening, if the new way leads through it at once."""
        for at, stretch in enumerate(self.route[:2]):
            if len(stretch) == 3 and stretch[2] == before.door:
                del self.route[: at + 1]
                self.door, self.opens, self.back = before.door, before.opens, before.back
                self.waits = before.waits

    def heading(self, position: Vector, yaw: float) -> float:
        """Return where it goes from here; where somebody looks who is there."""
        end = self.aside or self.route[self._aim(position)][0]
        x, z = end[0] - position[0], end[2] - position[2]
        return atan2(z, x) if x or z else yaw

    def make_way(
        self,
        position: Vector,
        others: list[Vector],
        is_open: Callable[[Vector], bool],
        walkers: Sequence[Vector] = (),
    ) -> None:
        """Go round those who are in the way, or end beside whoever stands where it leads.

        A point on the way that is taken is left out if the next one can be reached from here.

        [CONFIRMED: experiment on Burgundy3, 2026-12-28, two recordings]
        """
        standing, others = others, sorted(
            (*others, *walkers), key=lambda one: _apart(one, position)
        )
        while others:
            aim = self._aim(position)
            end = self.route[aim][0]
            if len(self.route[aim]) == 3:
                return  # At a door everybody stands at the same place; [UNKNOWN] there.
            there = next((one for one in standing if _apart(one, end) < ASIDE), None)
            if there is None:
                break
            away, following = _apart(there, position), self.route[aim + 1 : aim + 2]
            goes_past = following and away <= _SEES and is_open(following[0][0])
            if not goes_past and (following or away > _BESIDE):
                return
            del self.route[: aim + 1]
            if not self.route:
                return
        for other in others:
            if sides := _round(position, end, other):
                self.aside = next(filter(is_open, sides), None)
                return

    def velocity(self, position: Vector, yaw: float, metres_a_second: float) -> tuple[float, float]:
        """Return how it moves now, along x and z."""
        if self.waits > 0 or (self.door is not None and self.back is None):
            return 0.0, 0.0
        way = self.heading(position, yaw)
        if self.back is not None:
            way = atan2(self.back[2] - position[2], self.back[0] - position[0])
            metres_a_second = BACKWARDS
        return cos(way) * metres_a_second, sin(way) * metres_a_second

    def go(self, position: Vector, metres_a_second: float, seconds: float) -> Vector:
        """Return where somebody is after some seconds; the route is empty at the end.

        It ends at a door, which somebody else has to look after.
        """
        turning = min(self.waits, seconds)
        self.waits -= turning
        if self.door is not None:
            if self.back is None or not (left := BACKWARDS * (seconds - turning)):
                return position
            whole = dist(position, self.back)
            if whole <= left:
                position, self.back = self.back, None
                return position
            x, y, z = (a + (b - a) * left / whole for a, b in zip(position, self.back, strict=True))
            return x, y, z
        left = metres_a_second * (seconds - turning)
        if self.aside is not None and self.route:
            whole = _apart(self.aside, position)
            part = min(left / whole, 1.0) if whole else 1.0
            x, y, z = (a + (b - a) * part for a, b in zip(position, self.aside, strict=True))
            return x, y, z
        while self.route and left > 0:
            aim = self._aim(position)
            stretch, is_last = self.route[aim], aim == len(self.route) - 1
            end = stretch[0]
            whole = hypot(end[0] - position[0], end[2] - position[2])
            way = max(whole - _NEAR, 0.0) if is_last else whole
            part = min(left, way, _STEP)
            left -= part
            if part:
                x, y, z = (a + (b - a) * part / whole for a, b in zip(position, end, strict=True))
                position = (x, y, z)
            if part == way:
                del self.route[: aim + 1]
                if len(stretch) == 3:
                    self.door = stretch[2]
                    break
            elif aim and _is_behind(self.route[0][0], position, end):
                del self.route[0]
        return position

    def _aim(self, position: Vector) -> int:
        """Return which of the next two points it goes to.

        [CONFIRMED: experiment] To the second one as soon as the straight line there passes the
        first one within its radius.
        """
        if len(self.route) == 1 or len(self.route[0]) == 3:
            return 0
        first, radius = self.route[0][:2]
        second = self.route[1][0]
        return int(_beside(first, position, second) <= radius)


def _apart(a: Vector, b: Vector) -> float:
    """Return how far two places are from each other from above; on two floors they never meet."""
    return hypot(a[0] - b[0], a[2] - b[2]) if abs(a[1] - b[1]) < _FLOOR else inf


def _round(position: Vector, end: Vector, other: Vector) -> list[Vector]:
    """Return where to pass somebody who is in the way, the shorter side first; or nothing."""
    x, z = end[0] - position[0], end[2] - position[2]
    whole, away = hypot(x, z), _apart(position, other)
    if not whole or away > _SEES or away < _TOUCHES:
        return []
    x, z = x / whole, z / whole
    a, b = other[0] - position[0], other[2] - position[2]
    ahead, beside = a * x + b * z, b * x - a * z
    if not 0 < ahead < whole or abs(beside) >= ASIDE:
        return []
    first = -ASIDE if beside >= 0 else ASIDE
    x_past, z_past = other[0] + x * _PAST, other[2] + z * _PAST
    return [(x_past - z * far, position[1], z_past + x * far) for far in (first, -first)]


def _is_behind(point: Vector, position: Vector, end: Vector) -> bool:
    """Tell whether somebody who goes to the end has passed a point."""
    x, z = end[0] - position[0], end[2] - position[2]
    return (point[0] - position[0]) * x + (point[2] - position[2]) * z <= 0


def _beside(point: Vector, position: Vector, end: Vector) -> float:
    """Return how near the straight line between two places comes to a point, from above."""
    x, z = end[0] - position[0], end[2] - position[2]
    a, b = point[0] - position[0], point[2] - position[2]
    whole = x * x + z * z
    part = min(max((a * x + b * z) / whole, 0.0), 1.0) if whole else 0.0
    return hypot(a - x * part, b - z * part)
