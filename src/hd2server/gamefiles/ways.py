"""Where the soldiers of a map can walk: the points of ``check2.bin`` and the links between them.

Layout: docs/reference/cooperative.md, "Ways".
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from heapq import heappop, heappush
from itertools import count
from math import dist, inf, isfinite
from struct import Struct, error

from hd2server.gamefiles.scene import Vector

_MARK = 0x7ED00109
# Mark, length, then how many points, links, names, names of frames and names of actors there are.
_HEADER = Struct("<7I")
_POINT = Struct("<3f7xBHB3B6x")
_RADIUS = 1 / 16  # Metres in one of a radius [CONFIRMED: static, 0x5692C0].
_LINK = Struct("<2H")
_METRE = 256.0  # What the program takes a metre for; the links have about 224 for one.
_AT_A_GUN = 11  # The kind of a point behind a mounted weapon [CONFIRMED: static, 0x54AED0; all nine missions].
_LINKS = 0x3F  # The bits of a point's flags that count its links.
_NAME_LENGTH = 16
_NAME = Struct(f"<H{_NAME_LENGTH}s")
_AT_A_DOOR = 1  # The kind of the two points on both sides of a door [CONFIRMED: game files].
_THING = Struct("<H")  # The point; behind it the name of the thing, up to a zero.


@dataclass(frozen=True, slots=True)
class Ways:
    """The points of a map; a link leads to another point and has a cost, about 224 for a metre."""

    points: tuple[Vector, ...] = ()
    links: tuple[tuple[tuple[int, int], ...], ...] = ()
    names: Mapping[str, int] = field(default_factory=dict)  # In lower case; the scripts use them.
    radii: tuple[float, ...] = ()  # Metres around each point that are as good as the point.
    covered: frozenset[int] = frozenset()  # Points with cover on some side, if only for who lies.
    at_guns: frozenset[int] = frozenset()  # Points behind mounted weapons.
    # The doors, in lower case, between two points that are linked, in both directions.
    doors: Mapping[tuple[int, int], str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if len(self.radii) != len(self.points):
            raise ValueError("points of the ways without a radius")

    def named(self, name: str) -> int | None:
        """Return the point that a script means [CONFIRMED: static, 0x507F60]."""
        return self.names.get(name[:_NAME_LENGTH].lower())

    def nearest(self, position: Vector, metres: float = inf) -> int | None:
        """Return the point nearest to a position, if it is that near."""
        near, point = min(
            ((dist(place, position), i) for i, place in enumerate(self.points)), default=(inf, 0)
        )
        return point if near < metres else None

    def within(self, start: int, metres: float) -> tuple[int, ...]:
        """Return the points that are not farther to walk [CONFIRMED: static, 0x50CD30; experiment]."""
        found = {start: 0.0}
        waiting = [start]
        for point in waiting:
            for other, cost in self.links[point]:
                way = found[point] + cost / _METRE
                if way <= metres and other not in found:
                    found[other] = way
                    waiting.append(other)
        return tuple(found)

    def by_cost(self, start: int) -> Iterator[int]:
        """Yield all points that one can reach, the cheapest way first."""
        costs, waiting, done = {start: 0}, [(0, start)], set[int]()
        while waiting:
            cost, point = heappop(waiting)
            if point in done:
                continue
            done.add(point)
            yield point
            for other, more in self.links[point]:
                if other not in costs or cost + more < costs[other]:
                    costs[other] = cost + more
                    heappush(waiting, (cost + more, other))

    def between(self, start: int, end: int) -> tuple[int, ...]:
        """Return the points of a way with both its ends; nothing when none leads there.

        [CONFIRMED: static, 0x50E950] Like the original it is not always the cheapest one: the search
        ends when it first sees the last point, and guesses what is left with ``_guess``.
        """
        if start == end:
            return (start,)
        costs, before, done = {start: 0}, dict[int, int](), set[int]()
        # Of two that seem equal the one that was found last comes first.
        order = count(0, -1)
        waiting = [(self._guess(start, end), next(order), start)]
        while waiting:
            _, _, point = heappop(waiting)
            if point in done:
                continue
            done.add(point)
            for other, more in reversed(self.links[point]):
                cost = costs[point] + more
                if other not in costs or (cost < costs[other] and other not in done):
                    costs[other], before[other] = cost, point
                    heappush(waiting, (cost + self._guess(other, end), next(order), other))
                if other == end:
                    way = [end]
                    while way[-1] != start:
                        way.append(before[way[-1]])
                    return tuple(reversed(way))
        return ()

    def _guess(self, point: int, end: int) -> int:
        a, b = self.points[point], self.points[end]
        return int(sum(abs(p - q) for p, q in zip(a, b, strict=True)) * _METRE)


def read_roads(data: bytes) -> Ways:
    """Read the roads for vehicles, a second net of the same kind behind the ways of ``check2.bin``."""
    try:
        _, length, *_ = _HEADER.unpack_from(data)
    except error:
        raise ValueError("invalid file of ways") from None
    return read_ways(data[length:]) if length < len(data) else Ways()


def read_ways(data: bytes) -> Ways:
    """Read ``check2.bin`` without the roads."""
    try:
        mark, length, points, _, names, *things = _HEADER.unpack_from(data)
        if mark != _MARK or length > len(data):
            raise ValueError("invalid file of ways")
        at, places, links, radii, covered = _HEADER.size, [], [], [], set()
        at_guns, at_doors = set(), set()
        for number in range(points):
            x, y, z, radius, flags, kind, *cover = _POINT.unpack_from(data, at)
            at += _POINT.size
            ends_here = flags & _LINKS
            ends = [_LINK.unpack_from(data, at + _LINK.size * i) for i in range(ends_here)]
            if not all(map(isfinite, (x, y, z))):
                raise ValueError("a point of the ways is nowhere")
            if any(end >= points for end, _ in ends):
                raise ValueError("a way leads to no point")
            places.append((x, y, z))
            radii.append(radius * _RADIUS)
            if kind == _AT_A_GUN:
                at_guns.add(number)
            if kind == _AT_A_DOOR:
                at_doors.add(number)
            if any(cover):
                covered.add(number)
            links.append(tuple(ends))
            at += _LINK.size * ends_here
        named = {}
        for _ in range(names):
            point, name = _NAME.unpack_from(data, at)
            at += _NAME.size
            if point >= points:
                raise ValueError("a name of no point")
            named[name.split(b"\0")[0].decode("cp1250", "replace").lower()] = point
        beside = _read_things(data[:length], at, sum(things))
    except error:
        raise ValueError("invalid file of ways") from None
    doors = {
        (a, b): name
        for name, ends in beside.items()
        for a in ends
        for b in ends
        if {a, b} <= at_doors and any(end == b for end, _ in links[a])
    }
    return Ways(
        tuple(places),
        tuple(links),
        named,
        tuple(radii),
        frozenset(covered),
        frozenset(at_guns),
        doors,
    )


def _read_things(data: bytes, at: int, number: int) -> dict[str, list[int]]:
    """Return the points at doors, ladders and mounted guns by the names of those."""
    found: dict[str, list[int]] = {}
    for _ in range(number):
        (point,) = _THING.unpack_from(data, at)
        end = data.find(b"\0", at + _THING.size)
        if end < 0:
            raise ValueError("a name of the ways has no end")
        name = data[at + _THING.size : end].decode("cp1250", "replace").lower()
        found.setdefault(name, []).append(point)
        at = end + 1
    return found
