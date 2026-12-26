"""What protects a car, read from its damage model in the operator's own copy of the game.

``models\\dm<model>.4ds`` holds shapes that nobody sees:

* ``D_ZONE<n>``: a plate, with ``HP<health>,matid<material>``. ``hdmaterials.def`` tells how much
  power the material takes from everything that hits it;
* ``EXPL_D<n>``: fuel or ammunition, with ``EXPL<seconds until it explodes>``;
* ``SEAT<nn>``: who sits there.

What hangs on a node ``HORT<nn>`` turns with the gun (``turrets``) [CONFIRMED: static].

How the original server uses them: docs/reference/session-transport-31568.md, "Damage to cars".
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from math import inf
from struct import unpack_from

from hd2server.gamefiles.bodywork import Bodywork, read_bodywork
from hd2server.gamefiles.game_map import MATERIAL_SIZE, MapModels, crossing
from hd2server.gamefiles.scene import Model, Node, Vector
from hd2server.gamefiles.turrets import Joint, Turns, Turret, joint_of, read_turrets

type Face = tuple[Vector, Vector, Vector]

_MATERIAL_THRESHOLD = 0x28
_PLATE, _CHARGE, _BODY = "d_zone", "expl_d", "bodycolb"  # Starts of the names of nodes.
_SEAT = re.compile(r"seat(\d\d)$", re.IGNORECASE)
_HEALTH, _MATERIAL, _DELAY = (
    re.compile(name + r"(\d+)", re.IGNORECASE) for name in ("HP", "matid", "EXPL")
)
_WHEELS = ("dwhl", "dwhr")


@dataclass(frozen=True, slots=True)
class Shape:
    """Triangles in the coordinates of a joint, or of the car."""

    faces: tuple[Face, ...]
    joint: Joint = Joint()

    def distance(self, origin: Vector, direction: Vector, turns: Turns) -> float | None:
        """Return how far a ray goes in the car's coordinates until it meets the shape."""
        origin, direction = self.joint.undo_ray(origin, direction, turns)
        nearest = min((crossing(face, origin, direction) for face in self.faces), default=inf)
        return None if nearest == inf else nearest


@dataclass(frozen=True, slots=True)
class Plate:
    shape: Shape
    origin: Vector  # Of the node, in the coordinates of the shape.
    health: int
    threshold: int  # What the material takes from every hit.

    def middle(self, turns: Turns) -> Vector:
        """Return the place on the car by which an explosion chooses its plate."""
        return self.shape.joint.locate(self.origin, turns)


@dataclass(frozen=True, slots=True)
class Charge:
    """Fuel or ammunition."""

    shape: Shape
    delay: float  # Seconds from the hit until it explodes.


@dataclass(frozen=True, slots=True)
class Wheel:
    hub: Vector
    radius: float


@dataclass(frozen=True, slots=True)
class Armour:
    # Both in the order of the program, which is the reverse of the file's.
    plates: tuple[Plate, ...]
    charges: tuple[Charge, ...]
    seats: dict[int, Shape]
    bodywork: Bodywork
    turrets: dict[int, Turret]  # By the seat of the gunner.
    bodies: tuple[Vector, ...]  # Explosions find a car by these places.
    wheels: tuple[Wheel, ...]


def read_armour(models: MapModels, name: str) -> Armour | None:
    """Return what protects the car with this model, or None if the game has no data for it."""
    car = models.with_faces(name)
    hidden = models.with_faces(f"dm{name}")
    if car is None or hidden is None:
        return None
    thresholds = read_thresholds(models.files.read("tables\\hdmaterials.def"))
    if not any(node.bounds for node in car.nodes):
        return None
    bodywork = read_bodywork(car)
    found = [(node, _shape(hidden, node)) for node in reversed(hidden.nodes)]
    if not any(node.name.lower().startswith(_PLATE) for node, _ in found):
        return None
    return Armour(
        tuple(
            Plate(
                shape,
                _origin(hidden, node),
                _setting(_HEALTH, node),
                thresholds[_setting(_MATERIAL, node)],
            )
            for node, shape in found
            # [CONFIRMED: game files] One plate of the motorcycle la_bmwr75 has no settings at all.
            # The program then takes -1 for both [CONFIRMED: static 0x4D14C0] and so a threshold from
            # outside its table: what a hit there does is [UNKNOWN], and the plate is left out.
            if node.name.lower().startswith(_PLATE) and node.properties.strip()
        ),
        tuple(
            # The Sherman has one without a time.
            Charge(shape, float(_setting(_DELAY, node, 0)))
            for node, shape in found
            if node.name.lower().startswith(_CHARGE)
        ),
        {
            int(it[1]): shape
            for node, shape in found
            if shape.faces and (it := _SEAT.match(node.name))
        },
        bodywork,
        read_turrets(car),
        tuple(_bodies(car)),
        tuple(_wheels(car)),
    )


def read_thresholds(data: bytes) -> tuple[int, ...]:
    """Return what each material of ``hdmaterials.def`` takes from a hit, by its number."""
    return tuple(
        unpack_from("<I", data, at + _MATERIAL_THRESHOLD)[0]
        for at in range(0, len(data) - MATERIAL_SIZE + 1, MATERIAL_SIZE)
    )


def _setting(name: re.Pattern[str], node: Node, default: int | None = None) -> int:
    found = name.search(node.properties)
    if found is not None:
        return int(found[1])
    if default is None:
        raise ValueError(f"{node.name} has no {name.pattern}")
    return default


def _on_car(model: Model, node: Node, point: Vector) -> Vector:
    for place in model.places(node):
        point = place.apply(point)
    return point


def _origin(model: Model, node: Node) -> Vector:
    """Return where a node is, in the coordinates of its joint."""
    point: Vector = (0.0, 0.0, 0.0)
    for place in joint_of(model, node)[0]:
        point = place.apply(point)
    return point


def _shape(model: Model, node: Node) -> Shape:
    fixed, joint = joint_of(model, node)
    points = list(node.vertices)
    for place in fixed:
        points = [place.apply(point) for point in points]
    return Shape(tuple((points[a], points[b], points[c]) for a, b, c in node.faces), joint)


def _bodies(car: Model) -> Iterator[Vector]:
    for node in car.nodes:
        if node.box and node.name.lower().startswith(_BODY):
            low, high = node.box
            x, y, z = ((a + b) / 2 for a, b in zip(low, high, strict=True))
            yield _on_car(car, node, (x, y, z))


def _wheels(car: Model) -> Iterator[Wheel]:
    for number, node in enumerate(car.nodes, 1):
        if node.name.lower().startswith(_WHEELS):
            heights: Sequence[float] = [
                y for child in car.nodes if child.parent == number for _, y, _ in child.vertices
            ]
            if heights:
                radius = (max(heights) - min(heights)) / 2
                yield Wheel(_on_car(car, node, (0.0, 0.0, 0.0)), radius)
