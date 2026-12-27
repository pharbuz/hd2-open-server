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
from dataclasses import dataclass
from math import dist, hypot
from time import monotonic
from typing import TYPE_CHECKING

from hd2server.gamefiles.armour import Armour
from hd2server.gamefiles.bodywork import Box, PartKind, Seen
from hd2server.gamefiles.game_map import GameMap
from hd2server.gamefiles.turrets import Turns
from hd2server.session import combat, explosions, reports
from hd2server.session.peer import Peer
from hd2server.session.snapshot import Shot, Vector
from hd2server.session.world import (
    Car,
    car_burns,
    car_glass,
    car_piece,
    car_pushed,
    car_tyre,
    car_wrecked,
)

if TYPE_CHECKING:
    from hd2server.session.bodies import Body
    from hd2server.session.fight import Fight
    from hd2server.session.troops import MapBody
    from hd2server.session.vehicles import Vehicles

_MOST_WHEELS_LOST = 6  # The first ones, each with an even chance.
_WRECK_POWER, _WRECK_LOSS, _WRECK_HEIGHT = 1000.0, 0.2, 0.5  # Loss of the power for each metre.
_WRECK_RADIUS = 5.0
_SHELL_REST = 0.1  # The share of a shell's power that is left for its explosion at a car.
_SEATED_HEAD = 0.68  # [CONFIRMED: experiment] Metres above the seat, for the blast of a wreck.
# What a shot does to the parts that can be seen [CONFIRMED: static, experiment].
_PART_HEALTH, _PART_SHARE = 100.0, 0.2
_BULLET_PUSH, _PUSH_UP = 0.01, 0.1
_PUSHED_OUTWARDS = frozenset({PartKind.BUMPER, PartKind.WING})
_OUTWARDS, _OUTWARDS_UP = 0.2, 1.5
# Heavy mines [CONFIRMED: static]. The original looks on a line from the hub down to a little below
# the wheel for a ball around a place above the mine; both in metres.
_MINE_REACH = 0.4
_BELOW_WHEEL = 0.2
_FAST = 2.0  # Metres per second; a faster car kills [CONFIRMED: static, 0x5ACAF0; experiment].
# Damage for each metre per second lost, and what is nothing [CONFIRMED: static, 0x4C2020]. Of the
# speed 0.7 to 0.85 counted in four crashes at 6.4 to 8.4 m/s, which cost 27, 29, 30 and 30.
_CRASH, _HARMLESS_CRASH, _SPEED_LOST = 5.0, 20.0, 0.8
# Local policy: metres around the box of a car within which it is believed to run somebody over. A client is
# ahead of what this server knows; 5 m are 0.2 s at 25 m/s.
_AHEAD = 5.0
_CAR_SIZE = 10.0  # Metres; no car reaches farther from its middle.
# Seconds until a car is pushed once more [CONFIRMED: static, 0x4C1340; experiment].
_PUSHED_AGAIN = 1.0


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
    turns: Turns


class Wrecks:
    """The condition of the cars on the map."""

    def __init__(self, fight: Fight, vehicles: Vehicles) -> None:
        self._fight = fight
        self._vehicles = vehicles
        self._plates: dict[int, list[int]] = {}  # The health that is left, by entity.
        self._burning: set[tuple[int, int]] = set()  # Cars, and which of their charges.
        self._parts: dict[tuple[int, int], float] = {}  # Health of seen parts, by car and number.
        self._pushed_at: dict[int, float] = {}

    def clear(self) -> None:
        self._plates.clear()
        self._burning.clear()
        self._parts.clear()
        self._pushed_at.clear()

    def is_shielded(self, peer: Body) -> bool:
        """Tell whether a player sits in a car whose plates decide what gets through."""
        car = None if peer.seat is None else self._vehicles.car(peer.seat[0])
        return car is not None and car.model.armour is not None

    # --- Shots -------------------------------------------------------------

    def meet(self, shot: Shot, shooter: Body | None = None) -> Met | None:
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
        start, direction = _inside(car, shot)
        if not _passes(armour, start, direction):
            return None
        turns = self._vehicles.turns(car)
        taken = {seat for seat, _ in self._riders(car)}
        shapes = [
            *((plate.shape, number, None) for number, plate in enumerate(armour.plates)),
            *((shape, None, seat) for seat, shape in armour.seats.items() if seat in taken),
        ]
        ways = [
            (distance, plate, seat)
            for shape, plate, seat in shapes
            if (distance := shape.distance(start, direction, turns)) is not None
        ]
        if not ways:
            return None
        distance, plate, seat = min(ways, key=lambda way: way[0])
        return Met(car, armour, distance, plate, seat, start, direction, turns)

    def see(self, shot: Shot, shooter: Body) -> tuple[Car, Seen] | None:
        """Return which car a shot hits first where it can be seen, and what of it."""
        own = None if shooter.seat is None else shooter.seat[0]
        found = [
            (car, seen)
            for car in self._vehicles.cars
            if car.entity != own and (seen := self._seen(car, shot)) is not None
        ]
        return min(found, key=lambda one: one[1].distance, default=None)

    def hides(self, origin: Vector, way: Vector, length: float, without: set[int]) -> bool:
        """Tell whether a car stands in the way of a soldier's look [CONFIRMED: static, 0x4896C0].

        [HYPOTHESIS] What can be seen of it does, its panes too.
        """
        look = Shot(way, origin)
        return any(
            (seen := self._seen(car, look)) is not None and seen.distance < length
            for car in self._vehicles.cars
            if car.entity not in without and dist(car.position, origin) < length + _CAR_SIZE
        )

    def _seen(self, car: Car, shot: Shot) -> Seen | None:
        armour = car.model.armour
        if armour is None:
            return None
        start, direction = _inside(car, shot)
        if not _passes(armour, start, direction):
            return None
        return armour.bodywork.hit(start, direction, self._vehicles.turns(car))

    def mark(
        self, shot: Shot, damage: float, *, is_bullet: bool, car: Car, seen: Seen | None = None
    ) -> None:
        """Tell everybody what a shot, shell or explosion does to the car they see.

        Glass breaks, other parts fly off and tyres are hit. That changes nothing else.
        """
        armour = car.model.armour
        if armour is None or damage <= 0:
            return
        seen = seen or self._seen(car, shot)
        if seen is None:
            return
        if seen.part is not None:
            part, key = armour.bodywork.parts[seen.part], (car.entity, seen.part)
            felt = damage * (1 - car.model.resistances.get(part.kind, 0.0) / 100) * _PART_SHARE
            left = self._parts[key] = max(0.0, self._parts.get(key, _PART_HEALTH) - felt)
            if part.kind is PartKind.GLASS:
                body = car_glass(car.entity, seen.part, int(left), shot.direction)
            else:
                x, y, z = shot.direction
                if part.kind in _PUSHED_OUTWARDS:
                    at = car.locate(part.joint.locate(part.origin, self._vehicles.turns(car)))
                    x = (at[0] - car.position[0]) * _OUTWARDS
                    y = _OUTWARDS_UP - _PUSH_UP
                    z = (at[2] - car.position[2]) * _OUTWARDS
                force = damage * (_BULLET_PUSH if is_bullet else 1)
                push = (x * force, (y + _PUSH_UP) * force, z * force)
                body = car_piece(car.entity, seen.part, int(left), push, self._fight.geometry)
            self._fight.broadcast(body)
        if seen.tyre is not None:
            self._fight.broadcast(car_tyre(car.entity, seen.tyre))

    def hit_by_bullet(self, met: Met, shot: Shot, damage: float, by: Peer | MapBody) -> None:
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
            if (distance := charge.shape.distance(met.start, met.direction, met.turns)) is not None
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

    def _burn_out(self, entity: int, by: Peer | MapBody, restarts: int) -> None:
        car = self._vehicles.car(entity)
        if restarts == self._fight.restarts and car is not None:
            self._wreck(car, by)

    def hit_by_shell(
        self, met: Met, shell: explosions.Explosive, by: Peer | MapBody
    ) -> explosions.Explosive:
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

    def _riders(self, car: Car) -> list[tuple[int, Peer | MapBody]]:
        return self._vehicles.riders(car.entity)

    def _hurt_inside(
        self, met: Met, shot: Shot, damage: float, by: Peer | MapBody, only: int | None = None
    ) -> None:
        """Let a bullet hurt whoever sits in its line; their seats do not cover each other."""
        x, y, z = (a + b * met.distance for a, b in zip(shot.muzzle, shot.direction, strict=True))
        for seat, victim in self._riders(met.car):
            shape = met.armour.seats.get(seat)
            if (
                shape is not None
                and only in (None, seat)
                and shape.distance(met.start, met.direction, met.turns) is not None
            ):
                self._fight.hurt_inside(victim, damage, (x, y, z), shot.direction, by)

    # --- Explosions --------------------------------------------------------

    def near(self, place: Vector, radius: float) -> list[tuple[Car, float]]:
        """Return the cars that an explosion finds, with the squared distances to their boxes."""
        return [
            (car, _distance_squared(self._box(car, armour), car.place.undo(place)))
            for car in self._vehicles.cars
            if (armour := car.model.armour) is not None
            and any(_is_near(car.locate(body), place, radius) for body in armour.bodies)
        ]

    def _box(self, car: Car, armour: Armour) -> Box:
        riders = {seat for seat, _ in self._riders(car)}
        return armour.bodywork.box(self._vehicles.turns(car), riders)

    def is_open(self, walls: GameMap | None, car: Car, place: Vector) -> bool:
        return walls is None or explosions.is_clear(walls, car.position, place)

    def hit_by_blast(
        self, car: Car, place: Vector, damage: float, by: Peer | MapBody | None
    ) -> None:
        """Let an explosion hurt the plate that is nearest to it, on whatever side that is."""
        armour = car.model.armour
        if armour is None or not armour.plates:
            return
        if not car.is_wrecked:
            way = [a - b for a, b in zip(car.position, place, strict=True)]
            length = hypot(*way) or 1.0
            direction = (way[0] / length, way[1] / length, way[2] / length)
            self.mark(Shot(direction, place), damage, is_bullet=False, car=car)
        inside, turns = car.place.undo(place), self._vehicles.turns(car)
        number = min(
            range(len(armour.plates)),
            key=lambda n: _square(armour.plates[n].middle(turns), inside),
        )
        if self._damage(car, armour, number, damage) is not None:
            self._wreck(car, by)

    # --- The end -----------------------------------------------------------

    def lose(self, entity: int, reporter: Peer) -> None:
        """Destroy a car that touched deadly ground, which only the clients know.

        The original believes everybody. Here only the driver counts, or anybody if there is none:
        nobody else's client is known to send it.
        """
        car = self._vehicles.car(entity)
        if car is None:
            return
        drivers = [peer for seat, peer in self._riders(car) if seat == 0]
        if not drivers or reporter in drivers:
            # [CONFIRMED: static, 0x4CA180] The driver counts as who killed the people inside.
            self._wreck(car, None, next(iter(drivers), None))

    def crash(self, report: reports.CarHurts, reporter: Peer) -> None:
        """Hurt whom a car has run over, or everybody inside.

        [CONFIRMED: static, 0x4C97D0; experiment] The client of the driver works this out: the server
        of the original does nothing when a player's car goes through somebody. It believes
        everybody; here only the driver counts, and only for people near the car.
        """
        car = self._vehicles.car(report.entity)
        riders = [] if car is None else self._riders(car)
        if car is None or (0, reporter) not in riders or report.damage == 0:
            return  # Without damage nothing is told, as with bullets; local policy.
        if report.victim is None:
            for _, rider in sorted(riders, key=lambda ride: ride[0], reverse=True):
                self._fight.hurt_by_car(rider, reporter, report.damage)
            return
        for victim in self._fight.everybody():
            if victim.number == report.victim and _touches(car, victim, _AHEAD):
                self._fight.hurt_by_car(victim, reporter, report.damage)

    def push(self, report: reports.CarPushed, reporter: Peer) -> None:
        """Tell everybody that a car has run into one that somebody drives.

        [CONFIRMED: static, 0x4C15A0, 0x4C1340; experiment] The client of the other driver moves its
        car then. The original moves an empty one itself, by 0 to 2 m; here it stays. The
        original believes everybody; here only who drives the first car counts, and only places near the other.
        """
        car, by = self._vehicles.car(report.entity), self._vehicles.car(report.by)
        points = self._fight.points
        if points is None or car is None or by is None or car is by:
            return
        # Far from its middle a push would spin the car.
        place = points.geometry.position(*report.place)
        is_near = (
            dist(car.position, by.position) <= 2 * _CAR_SIZE + _AHEAD
            and dist(car.position, place) <= _CAR_SIZE + _AHEAD
        )
        if not is_near or (0, reporter) not in self._riders(by):
            return
        now, last = monotonic(), self._pushed_at.get(car.entity)
        is_driven = any(seat == 0 for seat, _ in self._riders(car))
        if is_driven and (last is None or now - last > _PUSHED_AGAIN):
            self._pushed_at[car.entity] = now
            self._fight.broadcast(car_pushed(car.entity, by.entity, report.place, points.geometry))

    def run_over(self, car: Car, speed: float) -> None:
        """Let a car that no player drives kill who is in its way [CONFIRMED: static, experiment].

        [HYPOTHESIS] It touches who is inside of the box around it; the original has its bodies for that.
        """
        if abs(speed) <= _FAST or self._vehicles.was_just_left(car.entity):
            return
        driver = next((rider for seat, rider in self._riders(car) if seat == 0), None)
        for victim in self._fight.everybody():
            if victim.seat is None and victim.health and _touches(car, victim):
                self._fight.hurt_by_car(victim, driver, by_soldier=True)

    def stop_hard(self, car: Car, lost: float) -> None:
        """Hurt who sits in a car that no player drives when something stops it.

        [CONFIRMED: static, 0x4C2020] The push for its mass counts, which is the speed it loses.
        """
        if (damage := abs(lost) * _SPEED_LOST * _CRASH) <= _HARMLESS_CRASH:
            return
        riders = sorted(self._riders(car), key=lambda ride: ride[0], reverse=True)
        driver = next((rider for seat, rider in riders if seat == 0), None)
        for _, rider in riders:
            self._fight.hurt_by_car(rider, driver, combat.truncated(damage))

    def _wreck(
        self, car: Car, by: Peer | MapBody | None, driver: Peer | MapBody | None = None
    ) -> None:
        """Destroy a car: everybody inside dies, wheels fly off, and it hurts who is near."""
        now = self._vehicles.car(car.entity)
        if now is None or now.is_wrecked:
            return
        cause = by if isinstance(by, Peer) and self._fight.peers.get(by.number) is by else None
        riders = [peer for _, peer in self._riders(now)]
        wheels = [
            number
            for number in range(min(_MOST_WHEELS_LOST, now.model.wheels))
            if self._fight.random.random() < 0.5
        ]
        self._vehicles.wreck(now.entity, wheels)
        for rider in riders:
            if rider.health:  # Who killed a friend in the same car is dead already.
                self._fight.hurt_by_car(rider, driver or cause)
        self._fight.broadcast(car_wrecked(now.entity, wheels))
        self._fight.charges.thing_destroyed(now.entity)
        x, y, z = now.position
        place = (x, y + _WRECK_HEIGHT, z)
        for victim in self._fight.everybody():
            if not victim.health:
                continue
            # [CONFIRMED: experiment] Unlike other explosions it also hurts who sits in another car.
            head = combat.head(victim.position, victim.stance)
            if self.is_shielded(victim):
                head = victim.position[0], victim.position[1] + _SEATED_HEAD, victim.position[2]
            distance = hypot(*(a - b for a, b in zip(head, place, strict=True)))
            walls = self._fight.walls
            if distance <= _WRECK_RADIUS and (
                walls is None or explosions.is_clear(walls, place, head)
            ):
                damage = _WRECK_POWER * (1 - _WRECK_LOSS * distance)
                self._fight.hurt_by_blast(victim, damage, cause)


def stands_on(car: Car, mine: Vector) -> bool:
    """Tell whether a wheel of a car is on a mine, seen straight down from the hub."""
    x, y, z = mine[0], mine[1] + explosions.MINE_CENTRE, mine[2]
    for wheel in car.model.armour.wheels if car.model.armour else ():
        hub_x, hub_y, hub_z = car.locate(wheel.hub)
        above = max(0.0, hub_y - wheel.radius - _BELOW_WHEEL - y, y - hub_y)
        if dist((hub_x, above, hub_z), (x, 0.0, z)) <= _MINE_REACH:
            return True
    return False


def _inside(car: Car, shot: Shot) -> tuple[Vector, Vector]:
    """Return where a shot starts and flies in the car's coordinates."""
    start = car.place.undo(shot.muzzle)
    x, y, z = (a + b for a, b in zip(shot.muzzle, shot.direction, strict=True))
    ahead = car.place.undo((x, y, z))
    return start, (ahead[0] - start[0], ahead[1] - start[1], ahead[2] - start[2])


def _touches(car: Car, body: Body, margin: float = 0.0) -> bool:
    """Tell whether somebody is inside of the box around a car, or that near to it."""
    if car.model.armour is None:
        return False
    low, high = car.model.armour.bodywork.outside
    x, y, z = car.place.undo(body.position)
    top = y + combat.tallness(body.stance)
    return (
        low[0] - margin <= x <= high[0] + margin
        and low[2] - margin <= z <= high[2] + margin
        and y <= high[1] + margin
        and top >= low[1] - margin
    )


def _passes(armour: Armour, start: Vector, direction: Vector) -> bool:
    """Tell whether a ray comes near the car at all."""
    low, high = armour.bodywork.outside
    middle = [(a + b) / 2 for a, b in zip(low, high, strict=True)]
    way = [a - b for a, b in zip(middle, start, strict=True)]
    along = max(0.0, sum(a * b for a, b in zip(way, direction, strict=True)))
    apart = hypot(*(a - along * b for a, b in zip(way, direction, strict=True)))
    # The plates stand a little outside of what is seen.
    return apart <= 1 + hypot(*(b - a for a, b in zip(low, high, strict=True))) / 2


def _is_near(body: Vector, place: Vector, radius: float) -> bool:
    return hypot(body[0] - place[0], body[2] - place[2]) <= radius


def _distance_squared(box: Box, place: Vector) -> float:
    return sum(
        max(0.0, least - value, value - most) ** 2
        for least, value, most in zip(box[0], place, box[1], strict=True)
    )


def _square(a: Vector, b: Vector) -> float:
    return sum((p - q) ** 2 for p, q in zip(a, b, strict=True))
