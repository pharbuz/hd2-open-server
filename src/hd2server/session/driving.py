"""How a soldier of the map drives: along a curve through the roads of ``check2.bin``.

[CONFIRMED: static, 0x55C0B0, 0x57BCC0, 0x57D090] what he aims at, how fast he wants to go and when he
is there. The original then works out springs, tyres and gears; here a car speeds up and turns by a
few numbers of its kind that were fitted to recordings. Evidence: docs/reference/cooperative.md, "Driving".
"""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, hypot, inf, pi, sin

from hd2server.gamefiles.scene import Vector

KILOMETRE_AN_HOUR = 0.28  # What the program multiplies the numbers of the scripts with.
_THERE = 2.0  # Metres.
_SLOWS_DOWN = 4.0  # Metres before the end.
_AHEAD = 1.3  # He aims at a point of the curve this much farther along the piece.
_FROM_BEHIND = 0.1  # The share of a piece that counts for who is not at its start yet.
_STRAIGHT_TO_IT = 3.0  # Metres; nearer to the curve he looks more and more along it.
_SLOWEST_BEND = 0.3  # The share of the speed that is left when he steers as far as he can.
_PIECES = 3  # So many pieces of the curve he looks for the nearest.
_LEAST_PEDAL = 0.05
_GRAVITY = 9.81
_STANDS = 0.05  # Metres a second.
_BACKS_OUT_AFTER = 3.0  # Seconds without a move; then he goes backwards for as long.
_NEXT_PIECE_AFTER = 5.0  # Seconds without coming nearer to the end of a piece.


@dataclass(frozen=True, slots=True)
class Handling:
    """What a kind of car does with the pedals and the wheel; fitted to recordings."""

    push: float  # Metres a second squared at full throttle.
    drag: float  # Of the speed that it loses in a second by itself.
    scrub: float  # As much more at the full lock.
    brakes: float  # Metres a second squared.
    bend: float  # 1/m, how much its way bends at the full lock.
    lock_time: float  # Seconds from straight on to the full lock.


@dataclass(frozen=True, slots=True)
class Pose:
    """Where a car is and how it goes."""

    position: Vector
    heading: float  # Radians: to where its front looks, as the yaw of soldiers.
    speed: float = 0.0  # Metres a second, backwards below 0.
    steering: float = 0.0  # From -1 to 1.
    climb: float = 0.0  # Metres up for each metre that it goes to the front.

    @property
    def front(self) -> tuple[float, float]:
        return cos(self.heading), sin(self.heading)


class Curve:
    """The way through some points: between two of them a cubic, with half the way from the point
    before to the point behind as its direction at each."""

    def __init__(self, points: list[Vector]) -> None:
        self.points = points
        last = len(points) - 1
        self._ways = [
            _scaled(_less(points[min(i + 1, last)], points[max(i - 1, 0)]), 0.5)
            for i in range(last + 1)
        ]

    @property
    def pieces(self) -> int:
        return len(self.points) - 1

    def at(self, piece: int, share: float) -> tuple[Vector, Vector]:
        """Return a place on the curve and where it leads from there."""
        a, b = self.points[piece], self.points[piece + 1]
        out, into = self._ways[piece], self._ways[piece + 1]
        place, way = [], []
        for p, q, u, v in zip(a, b, out, into, strict=True):
            three, two = 2 * (p - q) + u + v, 3 * (q - p) - 2 * u - v
            place.append(((three * share + two) * share + u) * share + p)
            way.append((3 * three * share + 2 * two) * share + u)
        return (place[0], place[1], place[2]), (way[0], way[1], way[2])

    def nearest(self, position: Vector, first: int) -> tuple[int, float]:
        """Return which of the next pieces is nearest, and how far along it that is."""
        best = inf, first, 0.0
        for piece in range(first, min(first + _PIECES, self.pieces)):
            start, end = self.points[piece], self.points[piece + 1]
            along, here = _less(end, start), _less(position, start)
            whole = _dot(along, along)
            share = _dot(along, here) / whole if whole else 1.0
            if share > 1 and piece < self.pieces - 1:
                continue  # He is past it.
            off = _less(here, _scaled(along, min(max(share, 0.0), 1.0)))
            best = min(best, (_dot(off, off), piece, share))
        return best[1], best[2]


class Drive:
    """An order to go somewhere."""

    def __init__(self, curve: Curve, speed: float) -> None:
        self.curve = curve
        self.speed = abs(speed)  # Metres a second.
        self.is_backwards = speed < 0
        self.is_over = curve.pieces < 1
        self._piece = 0
        self._share = 0.0
        self._stood = 0.0  # Seconds.
        self._backs_out = False
        self._nearest = inf  # To the end of the piece so far.
        self._no_nearer = 0.0  # Seconds.

    def go(self, pose: Pose, handling: Handling, seconds: float) -> Pose:
        """Return where the car is some moments later."""
        if not self.is_over:
            self._think(pose, seconds)
        if self.is_over:
            return stop(pose, handling, seconds)
        end = self.curve.points[self._piece + 1]
        is_last = self._piece == self.curve.pieces - 1
        backwards = self.is_backwards != self._backs_out
        if self._backs_out:
            aim, way = end, self.curve.at(self._piece, 1.0)[1]
        else:
            aim, way = self.curve.at(self._piece, self._share)
        steering = _steer(pose, aim, way, backwards=backwards)
        wanted = self.speed * (1 - (1 - _SLOWEST_BEND) * abs(steering))
        away = hypot(*_less(pose.position, end))
        if is_last or self._backs_out:
            wanted *= min((away / _SLOWS_DOWN) ** 2, 1.0)
        return _move(pose, handling, seconds, -wanted if backwards else wanted, steering)

    def _think(self, pose: Pose, seconds: float) -> None:
        piece, share = self.curve.nearest(pose.position, self._piece)
        ahead = min((share if share >= 0 else _FROM_BEHIND) * _AHEAD, 1.0)
        if piece == self._piece:
            self._share = max(self._share, ahead)
        else:
            self._piece, self._share = piece, ahead
            self._nearest, self._no_nearer = inf, 0.0
        away = hypot(*_less(pose.position, self.curve.points[self._piece + 1]))
        if self._piece == self.curve.pieces - 1 and (away < _THERE or share >= 1):
            self.is_over = True
        if abs(pose.speed) > _STANDS:
            self._stood = 0.0
        else:
            self._stood += seconds
            if self._stood > _BACKS_OUT_AFTER:
                self._backs_out, self._stood = not self._backs_out, 0.0
        if away < self._nearest:
            self._nearest, self._no_nearer = away, 0.0
        else:
            self._no_nearer += seconds
            if self._no_nearer > _NEXT_PIECE_AFTER:
                self._piece, self._share = self._piece + 1, 0.0
                self._nearest, self._no_nearer = inf, 0.0
                self.is_over = self._piece >= self.curve.pieces


def stop(pose: Pose, handling: Handling, seconds: float) -> Pose:
    """Return where the car is when he brakes as hard as he can."""
    return _move(pose, handling, seconds, 0.0, pose.steering)


def roll(pose: Pose, brakes: float, seconds: float) -> Pose:
    """Return where a car is that nobody drives any more: it goes straight on and slows down evenly."""
    direction = 1.0 if pose.speed > 0 else -1.0
    left = max(abs(pose.speed) - brakes * seconds, 0.0)
    way = direction * (abs(pose.speed) + left) / 2 * min(seconds, abs(pose.speed) / brakes)
    (ahead, side), (x, y, z) = pose.front, pose.position
    place = x + ahead * way, y + pose.climb * way, z + side * way
    return Pose(place, pose.heading, direction * left, climb=pose.climb)


def through(points: list[tuple[Vector, float]], start: Vector, end: Vector) -> Curve:
    """Return the way from here over some points of the roads, cut at the bends by their radii.

    A bend of less than a right angle is cut: the point moves inwards as far as its radius lets it.
    """
    route = [start]
    for i, (point, radius) in enumerate(points):
        after = points[i + 1][0] if i + 1 < len(points) else end
        into, out = _less(route[-1], point), _less(after, point)
        x, z = out[0] - into[0], out[2] - into[2]
        if x * into[0] + z * into[2] < 0 <= x * out[0] + z * out[2]:
            length = hypot(x, z)
            x, z = z / length, -x / length
            inwards = min(max(into[0] * x + into[2] * z, -radius), radius)
            point = point[0] + x * inwards, point[1], point[2] + z * inwards
        if point != route[-1]:
            route.append(point)
    if end != route[-1]:
        route.append(end)
    return Curve(route)


def _steer(pose: Pose, aim: Vector, way: Vector, *, backwards: bool) -> float:
    """Return how far he wants to turn the wheel, 1 for a right angle or more."""
    x, z = aim[0] - pose.position[0], aim[2] - pose.position[2]
    away = hypot(x, z)
    along = max(1 - away / _STRAIGHT_TO_IT, 0.0)
    level = hypot(way[0], way[2]) or 1.0
    x = along * way[0] / level + (1 - along) * (x / away if away else 0.0)
    z = along * way[2] / level + (1 - along) * (z / away if away else 0.0)
    heading = pose.heading + (pi if backwards else 0.0)
    angle = (atan2(z, x) - heading + pi) % (2 * pi) - pi if x or z else 0.0
    return min(max(angle / (pi / 2), -1.0), 1.0) * (-1 if backwards else 1)


def _move(pose: Pose, handling: Handling, seconds: float, wanted: float, steering: float) -> Pose:
    speed, wheel = pose.speed, pose.steering
    most = seconds / handling.lock_time
    wheel += min(max(steering - wheel, -most), most)
    direction = -1.0 if wanted < 0 or (not wanted and speed < 0) else 1.0
    now, goal = speed * direction, abs(wanted)
    push = brake = 0.0
    if goal > now:
        push = _pedal((goal - now) / goal)
    else:
        # Who wants to stand keeps his foot there, also on a slope.
        brake = _pedal((now - goal) / now) if now and goal else float(not goal)
    now += (
        push * handling.push
        - (handling.drag + handling.scrub * abs(wheel)) * now
        - brake * handling.brakes
    ) * seconds
    now -= _GRAVITY * pose.climb / hypot(1, pose.climb) * direction * seconds
    if goal <= speed * direction:
        now = max(now, 0.0)
    speed = now * direction
    heading = pose.heading + speed * wheel * handling.bend * seconds
    x, y, z = pose.position
    middle = (pose.heading + heading) / 2
    place = (x + cos(middle) * speed * seconds, y, z + sin(middle) * speed * seconds)
    return Pose(place, heading, speed, wheel, pose.climb)


def _pedal(value: float) -> float:
    return 0.0 if value < _LEAST_PEDAL else min(value, 1.0)


def _less(a: Vector, b: Vector) -> Vector:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _dot(a: Vector, b: Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _scaled(a: Vector, by: float) -> Vector:
    return a[0] * by, a[1] * by, a[2] * by
