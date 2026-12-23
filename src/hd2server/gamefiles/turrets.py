"""The parts of a car that turn with a gun.

A gun hangs on two nodes: ``HORT<nn>`` turns sideways, ``VERT<nn>`` below it up and down; nn is
the seat of the gunner. ``BARREL<nn>_00`` has the limits in degrees (``up``, ``down``, ``left``,
``right``) and the speeds in degrees a second (``hs`` sideways, ``vs`` up and down)
[CONFIRMED: static]. The gun follows the eyes of its gunner: docs/reference/session-transport-31568.md,
"Damage to cars".
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from math import asin, atan2, cos, hypot, inf, isfinite, pi, radians, sin

from hd2server.gamefiles.game_map import Model, Node, Place, Vector

type Turns = Mapping[int, tuple[float, float]]  # Sideways and upwards in radians, by gun.

_JOINT = re.compile(r"(hort|vert)(\d\d)$", re.IGNORECASE)
_BARREL = re.compile(r"barrel(\d\d)_00$", re.IGNORECASE)
_LIMIT = re.compile(r"(?<![a-z])(up|down|left|right|hs|vs)(\d+)", re.IGNORECASE)
_SPEED = 45.0  # Degrees a second, where the file names none.
_STEEPEST = 1.5676548  # [CONFIRMED: static] Radians.
_EXACT = 1e-3  # Local choice: Radians; a gun that is nearer to where its gunner looks stays.
_FORWARD: Vector = (0.0, 0.0, 1.0)


@dataclass(frozen=True, slots=True)
class Step:
    """The step from a node's coordinates to its parent's, which may turn."""

    place: Place
    gun: int | None = None
    is_sideways: bool = False

    def at(self, turns: Turns) -> Place:
        if self.gun is None or self.gun not in turns:
            return self.place
        sideways, upwards = turns[self.gun]
        half = -(sideways if self.is_sideways else upwards) / 2
        turn = (
            (0.0, sin(half), 0.0, cos(half))
            if self.is_sideways
            else (sin(half), 0.0, 0.0, cos(half))
        )
        return Place(self.place.position, turn, self.place.scale)


@dataclass(frozen=True, slots=True)
class Joint:
    """The steps from something that turns to the car; none for what is fixed to the car."""

    steps: tuple[Step, ...] = ()

    def locate(self, point: Vector, turns: Turns) -> Vector:
        for step in self.steps:
            point = step.at(turns).apply(point)
        return point

    def undo(self, point: Vector, turns: Turns) -> Vector:
        for step in reversed(self.steps):
            point = step.at(turns).undo(point)
        return point

    def undo_ray(self, origin: Vector, direction: Vector, turns: Turns) -> tuple[Vector, Vector]:
        """Return a ray in the coordinates of what turns; distances along it stay the same."""
        if not self.steps:
            return origin, direction
        x, y, z = (a + b for a, b in zip(origin, direction, strict=True))
        start, end = self.undo(origin, turns), self.undo((x, y, z), turns)
        return start, (end[0] - start[0], end[1] - start[1], end[2] - start[2])


@dataclass(frozen=True, slots=True)
class Turret:
    barrel: Joint
    rest: tuple[float, float]  # How the file turns it.
    # Radians, and radians a second.
    up: float
    down: float
    left: float
    right: float
    sideways_speed: float
    upwards_speed: float

    def follow(
        self,
        turn: tuple[float, float],
        gun: int,
        car: Place,
        eyes: tuple[float, float],
        time: float,
    ) -> tuple[float, float]:
        """Return how the gun stands after it followed its gunner's eyes for some seconds.

        ``eyes`` are the angles of a player's state: 0 is along x, and a quarter turn along z.
        """
        turns = {gun: turn}
        start = car.apply(self.barrel.locate((0.0, 0.0, 0.0), turns))
        end = car.apply(self.barrel.locate(_FORWARD, turns))
        x, y, z = (b - a for a, b in zip(start, end, strict=True))
        way = (atan2(-cos(eyes[0]), sin(eyes[0])) - atan2(-x, z)) % (2 * pi)
        sideways, upwards = turn
        if way > pi:
            way -= 2 * pi
        if abs(way) > _EXACT:
            step = self.sideways_speed * time
            sideways += max(-step, min(step, way))
            if self.left < pi or self.right < pi:
                sideways = max(-self.left, min(self.right, sideways))
        way = eyes[1] - atan2(y, hypot(x, z))
        if abs(way) > _EXACT:
            step = self.upwards_speed * time
            upwards += max(-step, min(step, way))
            upwards = max(-self.down, -_STEEPEST, min(self.up, _STEEPEST, upwards))
        return (sideways + pi) % (2 * pi) - pi, upwards


def joint_of(model: Model, node: Node) -> tuple[list[Place], Joint]:
    """Return the fixed steps up from a node, and the rest from the first one that turns."""
    fixed: list[Place] = []
    turning: list[Step] = []
    while True:
        step = step_of(node)
        if turning or step.gun is not None:
            turning.append(step)
        else:
            fixed.append(node.place)
        if not node.parent:
            return fixed, Joint(tuple(turning))
        node = model.nodes[node.parent - 1]


def step_of(node: Node) -> Step:
    if not all(isfinite(part) and part for part in node.place.scale):
        raise ValueError(f"{node.name} has no size")  # No way back into its coordinates.
    found = _JOINT.match(node.name)
    if found is None:
        return Step(node.place)
    return Step(node.place, int(found[2]), found[1].lower() == "hort")


def read_turrets(model: Model) -> dict[int, Turret]:
    """Return the guns of a car that turn, by the seats of their gunners."""
    joints = {
        (step.gun or 0, step.is_sideways): node
        for node in model.nodes
        if (step := step_of(node)).gun is not None
    }
    turrets = {}
    for node in model.nodes:
        found = _BARREL.match(node.name)
        if found is None:
            continue
        gun = int(found[1])
        level, steep = joints.get((gun, True)), joints.get((gun, False))
        if level is None or steep is None:
            continue
        limits = {name.lower(): float(value) for name, value in _LIMIT.findall(node.properties)}
        x, _, z = Place((0.0, 0.0, 0.0), level.place.rotation, (1.0, 1.0, 1.0)).apply(_FORWARD)
        _, y, _ = Place((0.0, 0.0, 0.0), steep.place.rotation, (1.0, 1.0, 1.0)).apply(_FORWARD)
        turrets[gun] = Turret(
            joint_of(model, steep)[1],
            (atan2(-x, z), asin(max(-1.0, min(1.0, y)))),
            *(radians(limits.get(name, inf)) for name in ("up", "down", "left", "right")),
            *(radians(limits.get(name, _SPEED)) for name in ("hs", "vs")),
        )
    return turrets
