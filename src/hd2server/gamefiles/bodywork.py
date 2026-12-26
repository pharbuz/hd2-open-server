"""What is seen of a car: the parts that break, the tyres and the box around everything.

A node of the car's model whose settings contain ``[DEFORM <kind>]`` is a part that can break. How
much each kind bears is in the definition of the car in the map's files (``cars``). The rules are
the original server's [CONFIRMED: static, experiment]: docs/reference/session-transport-31568.md,
"Damage to cars".
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from enum import IntEnum
from math import dist, inf

from hd2server.gamefiles.game_map import crossing
from hd2server.gamefiles.scene import Model, Place, Vector
from hd2server.gamefiles.turrets import Joint, Step, Turns, joint_of, step_of

type Face = tuple[Vector, Vector, Vector]
type Box = tuple[Vector, Vector]

_PART = re.compile(r"\[\+?DEFORM (\w+)")
_WHEEL = re.compile(r"dwh([lr])(\d\d)$", re.IGNORECASE)
_SEAT = re.compile(r"seat(\d\d)$", re.IGNORECASE)
# The share of the radius beyond which a hit on a wheel is one on its tyre. The original measures from
# where the shot comes into a box around the car, so from the side about every hit is one.
_TYRE = 0.7
_MARGIN = 1e-4  # Metres.
# [CONFIRMED: experiment] What belongs to somebody in a seat makes the car's box larger: up to about
# 2.42 m above the seat and 2.07 m behind it. The rest was hidden by the car. [UNKNOWN] what it is.
_RIDER: Box = ((0.0, 0.0, -2.07), (0.0, 2.42, 0.0))


class PartKind(IntEnum):
    """The numbers of the program."""

    BODY = 1
    BUMPER = 2
    GLASS = 3
    MIRROR = 4
    LIGHT = 5
    WING = 6
    SPZ = 7  # A number plate.
    DOOR = 8
    ROOF = 9
    STEPNEY = 10  # The spare wheel.


@dataclass(frozen=True, slots=True)
class Part:
    kind: PartKind
    joint: Joint
    origin: Vector  # Of its node, in the coordinates of the joint.


@dataclass(frozen=True, slots=True)
class Rim:
    """A wheel as shots see it."""

    number: int
    hub: Vector
    radius: float

    def is_tyre(self, place: Vector) -> bool:
        return dist(self.hub, place) > _TYRE * self.radius


@dataclass(frozen=True, slots=True)
class _Panel:
    """The triangles of one node in the coordinates of its joint."""

    faces: tuple[Face, ...]
    bounds: Box
    joint: Joint
    part: int | None
    wheel: Rim | None


@dataclass(frozen=True, slots=True)
class Seen:
    """The first thing of a car that a shot hits, of what can be seen."""

    distance: float
    part: int | None  # The number of the part, if it can break.
    tyre: int | None  # The number of the wheel, if its tyre is hit.


@dataclass(frozen=True, slots=True)
class Branch:
    """A node with its own shape, for the box around the car."""

    parent: int  # Counted from 1; 0 is the car.
    step: Step
    bounds: Box | None
    seat: int | None


@dataclass(frozen=True, slots=True)
class Bodywork:
    parts: tuple[Part, ...]  # In the order of the program.
    panels: tuple[_Panel, ...]
    branches: tuple[Branch, ...]
    outside: Box  # Around the whole car as it is in the file.

    def hit(self, place: Vector, direction: Vector, turns: Turns) -> Seen | None:
        """Return what a shot hits, both in the car's coordinates."""
        nearest, found = inf, None
        if not any(direction):
            return None
        rays: dict[Joint, tuple[Vector, Vector]] = {}
        for panel in self.panels:
            if panel.joint not in rays:
                rays[panel.joint] = panel.joint.undo_ray(place, direction, turns)
        ways = [(_way_in(panel.bounds, *rays[panel.joint]), panel) for panel in self.panels]
        for start, panel in sorted(ways, key=lambda way: way[0]):
            if start >= nearest:
                break  # Everything else begins behind it.
            distance = min(crossing(face, *rays[panel.joint]) for face in panel.faces)
            if distance < nearest:
                nearest, found = distance, panel
        if found is None:
            return None
        # A gun that is turned can stand outside of the box at rest.
        entry = min(nearest, _way_in(self.outside, place, direction))
        x, y, z = (a + b * entry for a, b in zip(place, direction, strict=True))
        wheel = found.wheel
        tyre = wheel.number if wheel is not None and wheel.is_tyre((x, y, z)) else None
        return Seen(nearest, found.part, tyre)

    def box(self, turns: Turns, riders: Collection[int] = ()) -> Box:
        """Return the box around the car as its guns and riders stand."""
        return box_around(self.branches, turns, riders)


def box_around(branches: Sequence[Branch], turns: Turns, riders: Collection[int] = ()) -> Box:
    """Return the box around some nodes and riders.

    [CONFIRMED: experiment] It is made of boxes around boxes, each turned with its node, and
    therefore larger than the car.
    """
    inside: list[list[Vector]] = [[] for _ in range(len(branches) + 1)]
    for number in range(len(branches), 0, -1):  # Children come after their parents.
        branch = branches[number - 1]
        corners = inside[number]
        if branch.bounds is not None:
            corners += _corners(branch.bounds)
        place = branch.step.at(turns)
        if branch.seat in riders:
            seat = Place(place.position, place.rotation, (1.0, 1.0, 1.0))
            inside[branch.parent] += map(seat.apply, _corners(_RIDER))
        if corners:
            inside[branch.parent] += map(place.apply, _corners(_around(corners)))
    return _around(inside[0])


def read_bodywork(car: Model) -> Bodywork:
    """Read a model that has its faces."""
    numbers = _part_numbers(car)
    parts = []
    for number in numbers:
        node = car.nodes[number - 1]
        fixed, joint = joint_of(car, node)
        found = _PART.search(node.properties)
        assert found is not None
        parts.append(Part(PartKind[found[1]], joint, _through(fixed, (0.0, 0.0, 0.0))))
    branches = tuple(
        Branch(
            node.parent,
            step_of(node),
            node.bounds,
            int(found[1]) if (found := _SEAT.match(node.name)) else None,
        )
        for node in car.nodes
    )
    return Bodywork(
        tuple(parts),
        tuple(_panels(car, {number: at for at, number in enumerate(numbers)})),
        branches,
        box_around(branches, {}),
    )


def _part_numbers(car: Model) -> list[int]:
    """Return the nodes that are parts, counted from 1, in the order of the program.

    [CONFIRMED: static, experiment] It takes the last child first, each before its own children, and then
    puts the bumpers to the end, each in exchange for the last part that has not been one.
    """
    children: dict[int, list[int]] = {}
    for number, node in enumerate(car.nodes, 1):
        children.setdefault(node.parent, []).append(number)
    order, waiting = [], children.get(0, [])[:]
    while waiting:
        number = waiting.pop()
        order.append(number)
        waiting += children.get(number, [])
    kinds = {n: it[1] for n in order if (it := _PART.search(car.nodes[n - 1].properties))}
    parts = [n for n in order if kinds.get(n) in PartKind.__members__]
    end = len(parts) - 1
    for at in range(end, -1, -1):
        if kinds[parts[at]] == PartKind.BUMPER.name:
            parts[at], parts[end] = parts[end], parts[at]
            end -= 1
    return parts


def _panels(car: Model, parts: dict[int, int]) -> Iterator[_Panel]:
    for number, node in enumerate(car.nodes, 1):
        if not node.faces:
            continue
        fixed, joint = joint_of(car, node)
        points = [_through(fixed, point) for point in node.vertices]
        low, high = _around(points)
        # A little wider, because most are flat.
        (a, b, c), (d, e, f) = ((v - _MARGIN for v in low), (v + _MARGIN for v in high))
        yield _Panel(
            tuple((points[k], points[m], points[n]) for k, m, n in node.faces),
            ((a, b, c), (d, e, f)),
            joint,
            parts.get(number),
            _rim(car, number),
        )


def _rim(car: Model, number: int) -> Rim | None:
    """Return the wheel to which a node belongs: ``DWHL01`` is the third one, ``DWHR01`` the fourth."""
    parent = car.nodes[number - 1].parent
    for hub in (number, parent):
        if hub and (found := _WHEEL.match(car.nodes[hub - 1].name)):
            heights = [
                y for child in car.nodes if child.parent == hub for _, y, _ in child.vertices
            ]
            if not heights:
                return None
            place = _through(car.places(car.nodes[hub - 1]), (0.0, 0.0, 0.0))
            side = found[1].lower() == "r"
            return Rim(2 * int(found[2]) + side, place, (max(heights) - min(heights)) / 2)
    return None


def _way_in(box: Box, origin: Vector, direction: Vector) -> float:
    """Return how far a ray goes until it comes into a box: 0 if it starts there, ``inf``: never."""
    first, last = 0.0, inf
    for least, most, at, way in zip(*box, origin, direction, strict=True):
        if way:
            one, other = (least - at) / way, (most - at) / way
            first, last = max(first, min(one, other)), min(last, max(one, other))
        elif not least <= at <= most:
            return inf
    return first if first <= last else inf


def _through(places: Sequence[Place], point: Vector) -> Vector:
    for place in places:
        point = place.apply(point)
    return point


def _corners(box: Box) -> list[Vector]:
    (a, b, c), (d, e, f) = box
    return [(x, y, z) for x in (a, d) for y in (b, e) for z in (c, f)]


def _around(points: Sequence[Vector]) -> Box:
    if not points:
        return (inf, inf, inf), (-inf, -inf, -inf)
    xs, ys, zs = zip(*points, strict=True)
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))
