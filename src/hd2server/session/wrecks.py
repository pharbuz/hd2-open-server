"""What shots, shells and explosions do to cars, and to who sits in them.

Every car has plates with their own health. What hits one loses the threshold of its material and
takes the rest from it. A plate that falls below zero lets the rest through: an explosion or a
shell then destroys the car at once, a bullet only if it finds fuel or ammunition behind the plate,
at once or after a fire. Everybody inside dies, and the wreck itself explodes.

The rules are the original server's [CONFIRMED: static, experiment], the shapes and numbers come
from the game's files (``gamefiles.armour``). Evidence and what is different here:
docs/reference/session-transport-31568.md, "Damage to cars".
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass
from math import hypot
from typing import TYPE_CHECKING

from hd2server.gamefiles.armour import Armour
from hd2server.gamefiles.game_map import GameMap
from hd2server.session import combat, explosions
from hd2server.session.snapshot import Shot, Vector
from hd2server.session.world import Car, car_burns, car_wrecked

if TYPE_CHECKING:
    from hd2server.session.fight import Fight
    from hd2server.session.peer import Peer
    from hd2server.session.vehicles import Vehicles

_MOST_WHEELS_LOST = 6  # The first ones, each with an even chance.
_WRECK_POWER, _WRECK_LOSS, _WRECK_HEIGHT = 1000.0, 0.2, 0.5  # Loss of the power for each metre.
_WRECK_RADIUS = 5.0
_SHELL_REST = 0.1  # The share of a shell's power that is left for its explosion at a car.
# Heavy mines [CONFIRMED: static]. The original looks on a line from the hub down to a little below
# the wheel for a ball around a place above the mine; both in metres.
_MINE_REACH = 0.4
_BELOW_WHEEL = 0.2


@dataclass(frozen=True, slots=True)
class Met:
    """The first thing of a car in the way of a shot: a plate or somebody's seat."""

    car: Car
    armour: Armour
    distance: float
    plate: int | None
    seat: int | None
    # The shot in the car's coordinates.
    start: Vector
    direction: Vector


class Wrecks:
    """The condition of the cars on the map."""

    def __init__(self, fight: Fight, vehicles: Vehicles) -> None:
        self._fight = fight
        self._vehicles = vehicles
        self._plates: dict[int, list[int]] = {}  # The health that is left, by entity.
        self._burning: set[tuple[int, int]] = set()  # Cars, and which of their charges.

    def clear(self) -> None:
        self._plates.clear()
        self._burning.clear()

    def is_shielded(self, peer: Peer) -> bool:
        """Tell whether a player sits in a car whose plates decide what gets through."""
        car = None if peer.seat is None else self._vehicles.car(peer.seat[0])
        return car is not None and car.model.armour is not None

    # --- Shots -------------------------------------------------------------

    def meet(self, shot: Shot, shooter: Peer | None = None) -> Met | None:
        """Return what a shot hits first, except the car in which the shooter sits."""
        own = None if shooter is None or shooter.seat is None else shooter.seat[0]
        found = [
            met
            for car in self._vehicles.cars
            if car.entity != own and (met := self._meet(car, shot)) is not None
        ]
        return min(found, key=lambda met: met.distance, default=None)

    def _meet(self, car: Car, shot: Shot) -> Met | None:
        armour = car.model.armour
        if armour is None:
            return None
        start = car.place.undo(shot.muzzle)
        x, y, z = (a + b for a, b in zip(shot.muzzle, shot.direction, strict=True))
        ahead = car.place.undo((x, y, z))
        direction = (ahead[0] - start[0], ahead[1] - start[1], ahead[2] - start[2])
        if not _passes(armour, start, direction):
            return None
        taken = {seat for seat, _ in self._riders(car)}
        shapes = [
            *((plate.shape, number, None) for number, plate in enumerate(armour.plates)),
            *((shape, None, seat) for seat, shape in armour.seats.items() if seat in taken),
        ]
        ways = [
            (distance, plate, seat)
            for shape, plate, seat in shapes
            if (distance := shape.distance(start, direction)) is not None
        ]
        if not ways:
            return None
        distance, plate, seat = min(ways, key=lambda way: way[0])
        return Met(car, armour, distance, plate, seat, start, direction)

    def hit_by_bullet(self, met: Met, shot: Shot, damage: float, by: Peer) -> None:
        if damage <= 0:
            return
        if met.plate is None:
            self._hurt_inside(met, shot, damage, by, met.seat)
            return
        rest = self._damage(met.car, met.armour, met.plate, damage)
        if rest is None:
            return
        self._hurt_inside(met, shot, rest, by)
        behind = [
            (distance, number)
            for number, charge in enumerate(met.armour.charges)
            if (distance := charge.shape.distance(met.start, met.direction)) is not None
        ]
        if not behind:
            return
        charge = min(behind)[1]
        if (met.car.entity, charge) in self._burning:
            return
        delay = met.armour.charges[charge].delay
        if not delay:
            self._wreck(met.car, by)
            return
        self._burning.add((met.car.entity, charge))
        self._fight.broadcast(car_burns(met.car.entity, charge))
        asyncio.get_running_loop().call_later(
            delay, self._burn_out, met.car.entity, by, self._fight.restarts
        )

    def _burn_out(self, entity: int, by: Peer, restarts: int) -> None:
        car = self._vehicles.car(entity)
        if restarts == self._fight.restarts and car is not None:
            self._wreck(car, by)

    def hit_by_shell(self, met: Met, shell: explosions.Explosive, by: Peer) -> explosions.Explosive:
        """Let a shell hit; return what explodes at that place afterwards."""
        if met.plate is None:
            return shell
        if self._damage(met.car, met.armour, met.plate, shell.power) is not None:
            self._wreck(met.car, by)
        return explosions.Explosive(shell.power * _SHELL_REST, shell.radius)

    def _damage(self, car: Car, armour: Armour, number: int, damage: float) -> float | None:
        """Take health from a plate; return what comes through, None if it holds."""
        rest = damage - armour.plates[number].threshold
        if rest <= 0 or car.is_wrecked:
            return None
        plates = self._plates.setdefault(car.entity, [plate.health for plate in armour.plates])
        left = int(plates[number] - rest)
        plates[number] = max(0, left)
        return rest if left < 0 else None

    def _riders(self, car: Car) -> Iterator[tuple[int, Peer]]:
        for peer in list(self._fight.peers.values()):
            if peer.seat is not None and peer.seat[0] == car.entity and peer.health:
                yield peer.seat[1], peer

    def _hurt_inside(
        self, met: Met, shot: Shot, damage: float, by: Peer, only: int | None = None
    ) -> None:
        """Let a bullet hurt whoever sits in its line; their seats do not cover each other."""
        x, y, z = (a + b * met.distance for a, b in zip(shot.muzzle, shot.direction, strict=True))
        for seat, victim in self._riders(met.car):
            shape = met.armour.seats.get(seat)
            if (
                shape is not None
                and only in (None, seat)
                and shape.distance(met.start, met.direction) is not None
            ):
                self._fight.hurt_inside(victim, damage, (x, y, z), shot.direction, by)

    # --- Explosions --------------------------------------------------------

    def near(self, place: Vector, radius: float) -> list[tuple[Car, float]]:
        """Return the cars that an explosion finds, with the squared distances to their boxes."""
        return [
            (car, _distance_squared(armour, car.place.undo(place)))
            for car in self._vehicles.cars
            if (armour := car.model.armour) is not None
            and any(_is_near(car.locate(body), place, radius) for body in armour.bodies)
        ]

    def is_open(self, walls: GameMap | None, car: Car, place: Vector) -> bool:
        return walls is None or explosions.is_clear(walls, car.position, place)

    def hit_by_blast(self, car: Car, place: Vector, damage: float, by: Peer) -> None:
        """Let an explosion hurt the plate that is nearest to it, on whatever side that is."""
        armour = car.model.armour
        if armour is None or not armour.plates:
            return
        inside = car.place.undo(place)
        number = min(
            range(len(armour.plates)),
            key=lambda n: _square(armour.plates[n].middle, inside),
        )
        if self._damage(car, armour, number, damage) is not None:
            self._wreck(car, by)

    # --- The end -----------------------------------------------------------

    def _wreck(self, car: Car, by: Peer) -> None:
        """Destroy a car: everybody inside dies, wheels fly off, and it hurts who is near."""
        now = self._vehicles.car(car.entity)
        if now is None or now.is_wrecked:
            return
        cause = by if self._fight.peers.get(by.number) is by else None
        riders = [peer for _, peer in self._riders(now)]
        wheels = [
            number
            for number in range(min(_MOST_WHEELS_LOST, now.model.wheels))
            if self._fight.random.random() < 0.5
        ]
        self._vehicles.wreck(now.entity, wheels)
        for victim in riders:
            self._fight.kill_in_wreck(victim, cause)
        self._fight.broadcast(car_wrecked(now.entity, wheels))
        x, y, z = now.position
        place = (x, y + _WRECK_HEIGHT, z)
        for victim in list(self._fight.peers.values()):
            # [UNKNOWN] whether the original spares who sits in another car, as other explosions do.
            if not victim.health or self.is_shielded(victim):
                continue
            head = combat.head(victim.position, victim.stance)
            distance = hypot(*(a - b for a, b in zip(head, place, strict=True)))
            walls = self._fight.walls
            if distance <= _WRECK_RADIUS and (
                walls is None or explosions.is_clear(walls, place, head)
            ):
                damage = _WRECK_POWER * (1 - _WRECK_LOSS * distance)
                self._fight.hurt_by_blast(victim, damage, cause)


def runs_over(before: Car, after: Car, mine: Vector) -> bool:
    """Tell whether a wheel of a car that moved came over a mine.

    The original tests the wheels in steps of its physics and misses some; here none is missed.
    """
    armour = after.model.armour
    if armour is None:
        return False
    x, y, z = mine[0], mine[1] + explosions.MINE_CENTRE, mine[2]
    for wheel in armour.wheels:
        ax, ay, az = before.locate(wheel.hub)
        bx, by, bz = after.locate(wheel.hub)
        length = (bx - ax) ** 2 + (bz - az) ** 2
        along = ((x - ax) * (bx - ax) + (z - az) * (bz - az)) / length if length else 0.0
        along = max(0.0, min(1.0, along))
        beside = hypot(ax + along * (bx - ax) - x, az + along * (bz - az) - z)
        hub = ay + along * (by - ay)
        below = max(0.0, hub - wheel.radius - _BELOW_WHEEL - y, y - hub)
        if hypot(beside, below) <= _MINE_REACH:
            return True
    return False


def _passes(armour: Armour, start: Vector, direction: Vector) -> bool:
    """Tell whether a ray comes near the car at all."""
    middle = [(a + b) / 2 for a, b in zip(armour.low, armour.high, strict=True)]
    way = [a - b for a, b in zip(middle, start, strict=True)]
    along = max(0.0, sum(a * b for a, b in zip(way, direction, strict=True)))
    apart = hypot(*(a - along * b for a, b in zip(way, direction, strict=True)))
    # The plates stand a little outside of what is seen.
    return apart <= 1 + hypot(*(b - a for a, b in zip(armour.low, armour.high, strict=True))) / 2


def _is_near(body: Vector, place: Vector, radius: float) -> bool:
    return hypot(body[0] - place[0], body[2] - place[2]) <= radius


def _distance_squared(armour: Armour, place: Vector) -> float:
    return sum(
        max(0.0, least - value, value - most) ** 2
        for least, value, most in zip(armour.low, place, armour.high, strict=True)
    )


def _square(a: Vector, b: Vector) -> float:
    return sum((p - q) ** 2 for p, q in zip(a, b, strict=True))
