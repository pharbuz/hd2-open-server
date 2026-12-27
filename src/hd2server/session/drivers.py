"""The cars that soldiers of the map drive, or nobody any more: orders, the ground and the messages.

How somebody drives is in ``driving``. [UNKNOWN] and left out: what a car that a soldier drives does to
people and things in its way; here it drives through them.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from math import atan2, cos, dist, hypot, inf, pi, sin, sqrt
from typing import TYPE_CHECKING

from hd2server.gamefiles.cars import CarModel
from hd2server.gamefiles.scene import Vector, rotate
from hd2server.session import driving
from hd2server.session.driving import Drive, Handling, Pose
from hd2server.session.snapshot import Engine, car_under_way
from hd2server.session.troops import MapBody
from hd2server.session.world import Car

if TYPE_CHECKING:
    from hd2server.session.fight import Fight
    from hd2server.session.peer import Peer

_DRIVER = 0  # The seat.
_TICK = 0.05  # Seconds from one step to the next; local policy.
_LONGEST = 1.0  # Seconds that are made up for; local policy.
_STATE_INTERVAL = 0.1  # Seconds [CONFIRMED: experiment].
_NEAR = 10.0  # Metres to the point of the roads where he begins [CONFIRMED: static, 0x55C0B0].
_NEAR_PLAYER = 20.0  # Metres.
_STANDS = 0.05  # Metres a second.
# Local policy: where the ground is felt, in metres from the middle, and how far up and down.
_FELT = ((1.5, 0.0), (-1.5, 0.0), (0.0, 0.8), (0.0, -0.8))
_ABOVE, _BELOW = 1.5, 4.0
# Metres of the middle of a parked car above the ground [CONFIRMED: experiment, 27 cars of seven maps: 0.08 to
# 0.27, no rule found for the difference].
_PARKED = 0.13
_NOT_ITS_GROUND = (
    1.0  # Metres to the ground from which on a car stays as high as in the file; local policy.
)

# [CONFIRMED: experiment] The bend is measured; the rest is fitted to 18 drives of 90 to 480 m on six maps.
# Tanks are then on the average 2 to 7 m from where they were at each time, cars 3 to 30 m: on the roads of
# Burgundy they go faster than here, in the sand of Libya more slowly.
_CARS = Handling(push=3.9, drag=0.16, scrub=1.2, brakes=5.0, bend=0.29, lock_time=0.2)
_TANKS = Handling(push=4.5, drag=0.6, scrub=1.2, brakes=5.0, bend=0.35, lock_time=0.4)
# [CONFIRMED: experiment] A car whose driver gets out brakes. Fitted to 26 cases with four cars on flat ground
# (2026-12-27): metres a second squared for cars and tanks, and the speeds below which it is only the last number.
# Why slow cars brake less is [UNKNOWN].
_CAR_BRAKES, _TANK_BRAKES, _SLOW_BRAKES = 11.5, 18.0, 3.0
_SLOW_CAR, _SLOW_TANK = 5.5, 4.0
# Local policy: how high walls are felt, and how far before the middle of a car of unknown size.
_BUMPER, _BUMPER_HEIGHT = 2.0, 0.7
_TANK = 15000  # Kilograms; half-tracks have 7000 and drive like cars.
_USUAL_POWER = 110 / 4000  # Of a truck, for each of its kilograms.
_POWER_COUNTS = 0.5  # The exponent.


@dataclass(slots=True)
class _Trip:
    """A car under way."""

    pose: Pose
    handling: Handling
    driver: Peer | MapBody  # Who drives, or did.
    drive: Drive | None = None
    gear: int = 1
    told_at: float = 0.0
    brakes: float | None = None  # Once nobody drives.
    height: float = 0.0  # Of its middle above the ground while it stands on it.
    lift: float = 0.0  # Metres that it is still in the air,
    fall: float = 0.0  # and how fast it comes down.


class Drivers:
    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._trips: dict[int, _Trip] = {}  # By car, and so are
        self._heights: dict[int, float] = {}  # those of their middles above the ground.
        self._went_at: float | None = None

    def clear(self) -> None:
        self._trips.clear()
        self._heights.clear()

    @property
    def under_way(self) -> frozenset[int]:
        """The cars of which this server says where they are."""
        return frozenset(self._trips)

    def order(self, body: MapBody, point: str, kilometres_an_hour: float) -> Drive | None:
        """[CONFIRMED: static, 0x57ABF0] Send a driver to a point; without a name he stops.

        Return the order; ``None`` if there is nothing to wait for.
        """
        car, points = self._driven_by(body), self._fight.points
        if car is None or points is None:
            return None
        if (end := points.roads.named(point)) is None:
            if car.entity in self._trips:
                self._trips[car.entity].drive = None
            return None
        return self._send(car, body, end, kilometres_an_hour)

    def order_near(
        self, body: MapBody, players: list[Vector], kilometres_an_hour: float
    ) -> Drive | None:
        """[CONFIRMED: static, 0x444B6E] Send a driver to some point of the roads near the nearest player."""
        car, points = self._driven_by(body), self._fight.points
        if car is None or points is None or not players:
            return None
        player = min(players, key=lambda place: dist(place, body.position))
        start = points.roads.nearest(player, _NEAR_PLAYER)
        if start is None:
            return None
        end = self._fight.random.choice(points.roads.within(start, _NEAR_PLAYER))
        return self._send(car, body, end, kilometres_an_hour)

    def _driven_by(self, body: MapBody) -> Car | None:
        car = None if body.seat is None else self._fight.vehicles.car(body.seat[0])
        if car is None or car.is_wrecked or body.seat != (car.entity, _DRIVER) or not body.health:
            return None
        return car

    def _send(self, car: Car, body: MapBody, end: int, kilometres_an_hour: float) -> Drive:
        assert self._fight.points is not None
        roads, trip = self._fight.points.roads, self._trips.get(car.entity)
        start = roads.nearest(car.position, _NEAR)
        way = () if start is None else roads.between(start, end)
        route = [(roads.points[n], roads.radii[n]) for n in way]
        curve = driving.through(route, car.position, roads.points[end])
        if trip is None or trip.driver is not body:
            trip = self._trips[car.entity] = self._begin(car, body)
        trip.drive = Drive(curve, kilometres_an_hour * driving.KILOMETRE_AN_HOUR)
        return trip.drive

    def _begin(self, car: Car, body: MapBody) -> _Trip:
        pose = Pose(car.position, car.heading)
        if car.entity not in self._heights and (ground := self._feel(pose)) is not None:
            self._heights[car.entity] = car.position[1] - ground[0]
        return _Trip(pose, handling(car.model), body, height=self._heights.get(car.entity, _PARKED))

    def _abandon(self, car: Car, peer: Peer, speed: float) -> None:
        """Let a car go on that a player has just left, perhaps in the middle of a jump."""
        # [UNKNOWN] what one does that slides on its side or its roof; here it stays.
        if abs(speed) < _STANDS or rotate(car.place.rotation, (0.0, 1.0, 0.0))[1] <= 0:
            return
        trip = _Trip(Pose(car.position, car.heading, speed), handling(car.model), peer)
        trip.height = _PARKED
        if (ground := self._feel(trip.pose)) is not None:
            trip.pose = replace(trip.pose, climb=_climb(trip.pose, ground[1]))
            trip.lift = max(car.position[1] - ground[0] - _PARKED, 0.0)
        self._trips[car.entity] = trip

    def lay(self, car: Car) -> Car:
        """Let a car settle on the ground, as it does when a map begins.

        [CONFIRMED: experiment] The files have most cars level, also on slopes. On the original they lean as
        the ground does, and so a tank on a hill may not get its cannon low enough.
        """
        ground = self._feel(Pose(car.position, car.heading))
        if ground is None:
            return car
        x, y, z = car.position
        if abs(ground[0] - y) < _NOT_ITS_GROUND:
            y = ground[0] + _PARKED
        axis, angle = _lying(car.heading, ground[1])
        return replace(car, position=(x, y, z), axis=axis, angle=angle)

    # --- Under way ---------------------------------------------------------

    def go(self, now: float) -> list[tuple[str, Drive]]:
        """Let all cars go on; return who has carried out an order, and which."""
        seconds = 0.0 if self._went_at is None else min(now - self._went_at, _LONGEST)
        if self._went_at is not None and seconds < _TICK:
            return []
        self._went_at = now
        for empty, peer, speed in self._fight.vehicles.abandoned():
            self._abandon(empty, peer, speed)
        done = []
        for entity, trip in list(self._trips.items()):
            car = self._fight.vehicles.car(entity)
            others = [body for seat, body in self._fight.vehicles.riders(entity) if not seat]
            is_taken = bool(others) and (
                others[0] is not trip.driver or not isinstance(trip.driver, MapBody)
            )
            if car is None or car.is_wrecked or is_taken:
                del self._trips[entity]  # Now the client of the new driver says where it is.
                continue
            left = seconds
            while left > 0 and not car.is_wrecked:
                step = min(left, _TICK)
                left -= step
                car = self._step(car, trip, step, is_driven=bool(others))
            if trip.drive is not None and trip.drive.is_over and isinstance(trip.driver, MapBody):
                done.append((trip.driver.post.name, trip.drive))
                trip.drive = None
            stands = abs(trip.pose.speed) < _STANDS and not trip.lift
            if (trip.drive is None or not others) and stands:
                del self._trips[entity]  # Like every car that stands it is told of once a second.
        return done

    def _step(self, car: Car, trip: _Trip, seconds: float, *, is_driven: bool) -> Car:
        if not is_driven:
            if trip.brakes is None:
                trip.brakes = _brakes(car.model, abs(trip.pose.speed))
            trip.pose = driving.roll(trip.pose, trip.brakes, seconds)
        elif trip.drive is not None:
            trip.pose = trip.drive.go(trip.pose, trip.handling, seconds)
        else:
            trip.pose = driving.stop(trip.pose, trip.handling, seconds)
        if self._is_blocked(car, trip.pose):
            self._fight.wrecks.stop_hard(car, trip.pose.speed)
            trip.pose = replace(trip.pose, position=car.position, speed=0.0)
        if trip.lift:
            trip.fall += driving.GRAVITY * seconds
            trip.lift = max(trip.lift - trip.fall * seconds, 0.0)
        elif trip.pose.position == car.position:
            return car
        ground = self._feel(trip.pose)
        if ground is not None:
            level, up = ground
            x, _, z = trip.pose.position
            place = x, level + trip.height + trip.lift, z
            trip.pose = replace(trip.pose, position=place, climb=_climb(trip.pose, up))
        else:
            trip.pose, trip.lift = replace(trip.pose, climb=0.0), 0.0
        axis, angle = _lying(trip.pose.heading, (0.0, 1.0, 0.0) if ground is None else ground[1])
        car = replace(car, position=trip.pose.position, axis=axis, angle=angle)
        self._fight.vehicles.move(car)
        self._fight.mines.drive_over(trip.driver, car)
        self._fight.wrecks.run_over(car, trip.pose.speed)
        return self._fight.vehicles.car(car.entity) or car

    def _is_blocked(self, car: Car, pose: Pose) -> bool:
        """Return whether a wall or a barrier is before a car that no player drives."""
        walls, back = self._fight.walls, -1.0 if pose.speed < 0 else 1.0
        x, y, z = pose.position
        level = back / hypot(1, pose.climb)
        way = pose.front[0] * level, pose.climb * level, pose.front[1] * level
        start = x, y + _BUMPER_HEIGHT, z
        length = _BUMPER
        if car.model.armour is not None:
            # [CONFIRMED: experiment on Burgundy1] The bumper stops at a wall and at a barrier;
            # [HYPOTHESIS] so does the rear when a car goes backwards.
            low, high = car.model.armour.bodywork.outside
            length = -low[2] if back < 0 else high[2]
        if walls is not None and walls.first_surface(start, way, length) is not None:
            return True
        return self._fight.doors.bars(start, way, length)

    def _feel(self, pose: Pose) -> tuple[float, Vector] | None:
        """Return how high the ground is under a car, and what is up for it."""
        x, y, z = pose.position
        ahead, side = pose.front
        found = [
            self._ground((x + a * ahead - b * side, y, z + a * side + b * ahead)) for a, b in _FELT
        ]
        if None in found:
            level = self._ground(pose.position)
            return None if level is None else (level, (0.0, 1.0, 0.0))
        front, back, left, right = (height or 0.0 for height in found)
        rise = (front - back) / (_FELT[0][0] - _FELT[1][0])
        lean = (left - right) / (_FELT[2][1] - _FELT[3][1])
        up = -rise * ahead + lean * side, 1.0, -rise * side - lean * ahead
        size = sqrt(up[0] ** 2 + 1 + up[2] ** 2)
        return (front + back + left + right) / 4, (up[0] / size, 1 / size, up[2] / size)

    def _ground(self, place: Vector) -> float | None:
        walls = self._fight.walls
        if walls is None:
            return None
        top = place[1] + _ABOVE
        found = walls.first_surface((place[0], top, place[2]), (0.0, -1.0, 0.0), _ABOVE + _BELOW)
        return None if found is None else top - found.distance

    # --- Messages ----------------------------------------------------------

    def states(self, now: float) -> Iterator[bytes]:
        """Say where the cars are that go."""
        points = self._fight.points
        for entity, trip in self._trips.items():
            car = self._fight.vehicles.car(entity)
            if car is None or points is None or now - trip.told_at < _STATE_INTERVAL:
                continue
            trip.told_at = now
            speed, top = trip.pose.speed, car.model.top_speed or inf
            is_driven = any(not seat for seat, _ in self._fight.vehicles.riders(entity))
            ahead, side = trip.pose.front
            trip.gear = car.model.gear(speed, trip.gear)
            engine = Engine(
                car.model.wheels, trip.gear, trip.pose.steering, car.model.engine(speed, trip.gear)
            )
            yield car_under_way(
                entity,
                (car.position, car.axis, (car.angle + pi) % (2 * pi) - pi),
                (ahead * speed / top, side * speed / top),
                engine if is_driven else None,
                points.geometry,
            )


def handling(model: CarModel) -> Handling:
    """Return how a car behaves."""
    if model.mass >= _TANK:
        return _TANKS
    share = max(model.power, 0.0) / model.mass / _USUAL_POWER if model.mass > 0 else 1.0
    return replace(_CARS, push=_CARS.push * share**_POWER_COUNTS)


def _climb(pose: Pose, up: Vector) -> float:
    """Return how many metres the ground rises for each metre to the front."""
    ahead, side = pose.front
    return -(up[0] * ahead + up[2] * side) / up[1]


def _brakes(model: CarModel, speed: float) -> float:
    """Return how hard a car brakes that its driver has left at this speed."""
    brakes, slow = (_TANK_BRAKES, _SLOW_TANK) if model.mass >= _TANK else (_CAR_BRAKES, _SLOW_CAR)
    return _SLOW_BRAKES if speed < slow else brakes


def _lying(heading: float, up: Vector) -> tuple[Vector, float]:
    """Return the axis and the angle of the turn of a car that stands on a slope, as ``Car`` has them."""
    x, z = cos(heading), sin(heading)
    level = x * up[0] + z * up[2]
    ahead = x - level * up[0], -level * up[1], z - level * up[2]
    size = sqrt(sum(part * part for part in ahead))
    fx, fy, fz = (part / size for part in ahead)
    ux, uy, uz = up
    rx, ry, rz = uy * fz - uz * fy, uz * fx - ux * fz, ux * fy - uy * fx
    # As a quaternion; with the car on its wheels one of these two is never small.
    if (whole := 1 + rx + uy + fz) > (size := 1 - rx + uy - fz):
        half, turn = whole, (uz - fy, fx - rz, ry - ux)
    else:
        half, turn = fx - rz, (ux + ry, size, uz + fy)
    length = hypot(*turn)
    if length < 1e-9:  # As the files have it.
        return (0.0, 1.0, 0.0), 0.0
    axis = turn[0] / length, turn[1] / length, turn[2] / length
    return axis, -2 * atan2(length, half)
