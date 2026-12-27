"""Cars and mounted guns: who sits where, and what the driver and the gunners do.

[CONFIRMED: experiment] The driver's client works out the movement of the car and the server
passes it on. Docs/reference/session-transport-31568.md, "Vehicles", has the messages and what is
different here: only the driver moves a car. What it does without one: ``drivers``.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import replace
from math import cos, floor, pi, sin
from time import monotonic

from hd2server.gamefiles.turrets import Turns
from hd2server.session import messages, reports, snapshot
from hd2server.session.bodies import Body
from hd2server.session.peer import Peer
from hd2server.session.snapshot import Form, Geometry, Vector, VehicleState
from hd2server.session.troops import MapBody
from hd2server.session.world import Car, Gun, World, car_fuel

_DRIVER = 0  # The driver's seat.
_NOTHING = 0xFFFF  # The target that the game names when a player gets out.
# [CONFIRMED: experiment] The original looks where the wheels of a car are ten times a second.
_STEP = 0.1
_HARMLESS = 3.0  # [CONFIRMED: static, 0x4C19B0] Seconds after somebody got out.
_LONGEST_WAY = 1.0  # Local policy: seconds between two states in which steps are counted.
_POSE_INTERVAL = 1.0  # Seconds; the original server repeats where a car is about that often.


class Vehicles:
    """The cars and mounted guns of one map."""

    def __init__(self, peers: Mapping[int, Peer], broadcast: Callable[[bytes], None]) -> None:
        self._peers = peers
        self._broadcast = broadcast
        self._world: World | None = None
        self.lay: Callable[[Car], Car] = lambda car: car  # How it stands when the map begins.
        self._guns: dict[int, Gun] = {}
        self._cars: dict[int, Car] = {}  # As they stand now.
        self._next_poses_at = 0.0
        self._turns: dict[int, dict[int, tuple[float, float]]] = {}  # Of the guns, by car and seat.
        self._turned_at: dict[int, float] = {}
        self._drivers: dict[tuple[int, int], Peer] = {}  # Of this round, by car and number.
        self._followed_at: dict[int, float] = {}  # When the last state of a driver came, by car.
        self._velocities: dict[int, tuple[Peer, tuple[float, float]]] = {}  # As the driver said.
        self._soldiers: dict[tuple[int, int], MapBody] = {}  # Those of the map, by the seat.
        self._left_at: dict[int, float] = {}  # When somebody last got out of a car.

    def set_world(self, world: World | None) -> None:
        """Take the cars and guns of another map."""
        self._world = world
        self.clear()

    def clear(self) -> None:
        """Put the cars back to where they stood when the map began."""
        things = () if self._world is None else self._world.things
        self._guns = {thing.entity: thing for thing in things if isinstance(thing, Gun)}
        self._cars = {thing.entity: self.lay(thing) for thing in things if isinstance(thing, Car)}
        self._turns.clear()
        self._turned_at.clear()
        self._followed_at.clear()
        self._drivers.clear()
        self._velocities.clear()
        self._soldiers.clear()
        self._left_at.clear()

    def now(self, world: World) -> World:
        """Return the map with the cars where they are, for a player who joins."""
        return replace(world, things=tuple(self._cars.get(t.entity, t) for t in world.things))

    def posture(self, entity: int) -> tuple[int, float] | None:
        """Return the stance and the yaw of who sits at a mounted gun, if they are known."""
        gun = self._guns.get(entity)
        return None if gun is None else gun.posture

    @property
    def cars(self) -> Collection[Car]:
        return self._cars.values()

    def car(self, entity: int) -> Car | None:
        return self._cars.get(entity)

    def turns(self, car: Car) -> Turns:
        """Return how the guns of a car stand now; they follow the eyes of who sits behind them."""
        armour, now = car.model.armour, monotonic()
        time = now - self._turned_at.get(car.entity, now)
        self._turned_at[car.entity] = now
        if armour is None:
            return {}
        turns = self._turns.setdefault(
            car.entity, {gun: turret.rest for gun, turret in armour.turrets.items()}
        )
        for gun, who in self.riders(car.entity):
            if gun in turns and not car.is_wrecked:
                turns[gun] = armour.turrets[gun].follow(
                    turns[gun], gun, car.place, (who.yaw, who.pitch), time
                )
        return turns

    def before_look(self, body: Peer | MapBody) -> None:
        """Let somebody's gun turn as far as it came until the eyes move on."""
        car = None if body.seat is None else self._cars.get(body.seat[0])
        if car is not None:
            self.turns(car)

    def wreck(self, entity: int, wheels: Iterable[int]) -> None:
        """Remember that a car is destroyed and which wheels it lost."""
        self._cars[entity] = replace(
            self._cars[entity], is_wrecked=True, wheels_lost=frozenset(wheels)
        )

    # --- Seats -------------------------------------------------------------

    def act(self, peer: Peer, report: reports.Riding) -> None:
        """Let a player get in, change the seat or get out."""
        self.before_look(peer)
        if report.action == reports.GET_OUT:
            if peer.seat is None:
                return
            known = report.target in (0, _NOTHING, peer.seat[0])
            report = replace(report, target=report.target if known else peer.seat[0], seat=0)
            self._left_at[peer.seat[0]] = monotonic()
            peer.seat = None
        else:
            seat = report.target, report.seat
            if report.seat not in self._seats_of().get(report.target, {}):
                return
            if report.action == reports.GET_IN:
                # A taken seat gets no answer, and neither does a wreck [CONFIRMED: experiment].
                car = self._cars.get(report.target)
                if car is not None and car.is_wrecked:
                    return
                if not self.is_free(seat):
                    return
                if car is not None:
                    self.turns(car)  # The gun begins to turn now.
                peer.seat, peer.laying = seat, None
                self._carry(peer)
            elif peer.seat is None or peer.seat[0] != report.target:
                return
        if peer.seat is not None and peer.seat[1] == _DRIVER:
            self._drivers[peer.seat[0], peer.number] = peer
        self._broadcast(messages.rode(peer.number, report))
        car = self._cars.get(report.target)
        if car is not None and report.action == reports.GET_IN:
            self._broadcast(car_fuel(car.entity, car.fuel))

    def is_free(self, seat: tuple[int, int]) -> bool:
        """Tell whether neither a player nor a living soldier of the map sits there."""
        soldier = self._soldiers.get(seat)
        return not (
            any(other.seat == seat for other in self._peers.values())
            or (soldier is not None and soldier.health and soldier.seat == seat)
        )

    # --- Soldiers of the map ---------------------------------------------------

    @property
    def guns(self) -> Collection[Gun]:
        return self._guns.values()

    def gun(self, entity: int) -> Gun | None:
        return self._guns.get(entity)

    def board(self, body: MapBody, seat: tuple[int, int]) -> bool:
        """Let a soldier of the map sit down at a gun or in a car; tell whether he does."""
        car, gun = self._cars.get(seat[0]), self._guns.get(seat[0])
        place = self._seats_of().get(seat[0], {}).get(seat[1])
        if place is None or not self.is_free(seat) or (car is not None and car.is_wrecked):
            return False
        if car is not None:
            self.turns(car)  # The gun begins to turn now.
        body.seat, body.position, body.walk, body.told = seat, place, None, None
        if gun is not None and gun.posture is not None:
            body.stance, body.yaw = gun.posture
        if car is not None:
            body.yaw = car.heading  # [CONFIRMED: experiment] He looks to the front.
        self._soldiers[seat] = body
        self._carry(body)
        self._broadcast(messages.rode(body.number, reports.Riding(reports.GET_IN, *seat)))
        if car is not None:
            self._broadcast(car_fuel(car.entity, car.fuel))
        return True

    def riders(self, entity: int) -> list[tuple[int, Peer | MapBody]]:
        """Return who sits in a car and lives, with the seats."""
        inside: list[tuple[int, Peer | MapBody]] = [
            (peer.seat[1], peer)
            for peer in self._peers.values()
            if peer.seat is not None and peer.seat[0] == entity and peer.health
        ]
        inside += (
            (seat[1], body)
            for seat, body in self._soldiers.items()
            if seat[0] == entity and body.seat == seat and body.health
        )
        return inside

    def leave(self, body: MapBody) -> None:
        self.before_look(body)
        if body.seat is not None:
            self._left_at[body.seat[0]] = monotonic()
        body.seat, body.pitch, body.told = None, 0.0, None
        self._broadcast(messages.rode(body.number, reports.Riding(reports.GET_OUT, 0, 0)))

    def was_just_left(self, entity: int) -> bool:
        """Tell whether somebody has just got out, when a car runs nobody over [CONFIRMED: static]."""
        return monotonic() < self._left_at.get(entity, -_HARMLESS) + _HARMLESS

    def use_fuel(self, peer: Peer, left: reports.FuelLeft) -> None:
        """Believe who has driven the car what is left in the tank, and tell everybody.

        The report comes just after getting out, when somebody else may drive already.

        Local policy: the original believes everybody, and also that there is more than before.
        """
        car = self._cars.get(left.entity)
        if (
            car is None
            or car.is_wrecked
            or self._drivers.get((car.entity, peer.number)) is not peer
        ):
            return
        self.set_fuel(car.entity, min(left.litres, car.fuel))

    def set_fuel(self, entity: int, litres: float) -> None:
        """Say what is left in the tank, at most a full one [CONFIRMED: static, 0x4E3BA0]."""
        if (car := self._cars.get(entity)) is not None and not car.is_wrecked:
            litres = min(litres, car.model.fuel)
            self._cars[entity] = replace(car, used_fuel=car.model.fuel - litres)
            self._broadcast(car_fuel(entity, litres))

    def _seats_of(self) -> dict[int, dict[int, Vector]]:
        """Return the places of the seats, for a car in its own coordinates."""
        return {entity: dict(gun.seats) for entity, gun in self._guns.items()} | {
            entity: dict(car.model.seats) for entity, car in self._cars.items()
        }

    def _carry(self, body: Body) -> None:
        """Move somebody along with the seat."""
        if body.seat is None:
            return
        entity, seat = body.seat
        place = self._seats_of()[entity][seat]
        car = self._cars.get(entity)
        body.position = place if car is None else car.locate(place)

    # --- States ------------------------------------------------------------

    def form(self, peer: Peer) -> Form | None:
        """Tell how the client writes the state of what the player sits in."""
        if peer.seat is None:
            return None
        entity, seat = peer.seat
        car = self._cars.get(entity)
        if car is None:
            magazines = frozenset(self._guns[entity].magazines)
            return Form(entity, seat, magazines, barrels=frozenset({seat}))
        return Form(
            entity,
            seat,
            frozenset(number for number, _ in car.items),
            car.model.top_speed,
            car.model.wheels,
            seat == _DRIVER,
            car.model.barrels,
        )

    def follow(self, state: VehicleState) -> tuple[Car, ...]:
        """Remember where the driver has taken the car, and take everybody along.

        Return the car at every step of the original's physics since the previous state: only
        there its wheels meet mines. The state of a gunner moves nothing.
        """
        car = self._cars.get(state.entity)
        if car is None or state.seat != _DRIVER:
            return ()
        x, y, z = state.position or car.position
        if state.step is not None:
            x, y, z = (a + b for a, b in zip((x, y, z), state.step, strict=True))
        axis, angle = car.axis, car.angle
        if state.turn is not None:
            around, steep, angle = state.turn
            axis = cos(steep) * cos(around), sin(steep), cos(steep) * sin(around)
        after = replace(car, position=(x, y, z), axis=axis, angle=angle)
        self._turn_riders(car, after)
        self._cars[car.entity] = after
        self.carry_all()
        now = monotonic()
        before = max(self._followed_at.get(car.entity, now), now - _LONGEST_WAY)
        self._followed_at[car.entity] = now
        if state.velocity is not None:
            for seat, who in self.riders(car.entity):
                if seat == _DRIVER and isinstance(who, Peer):
                    self._velocities[car.entity] = who, state.velocity
        return tuple(
            replace(after, position=_between(car.position, after.position, share))
            for step in range(floor(before / _STEP) + 1, floor(now / _STEP) + 1)
            for share in ((step * _STEP - before) / (now - before),)
        )

    def abandoned(self) -> list[tuple[Car, Peer, float]]:
        """Return the cars whose driver has just left them, with him and the speed to the front."""
        found = []
        for entity, (peer, (x, z)) in list(self._velocities.items()):
            if any(seat == _DRIVER for seat, _ in self.riders(entity)):
                continue
            del self._velocities[entity]
            car = self._cars[entity]
            # Who has not said anything for a while was not driving any more.
            if not car.is_wrecked and monotonic() - self._followed_at[entity] < _LONGEST_WAY:
                found.append((car, peer, x * cos(car.heading) + z * sin(car.heading)))
        return found

    def put(self, entity: int, position: Vector) -> None:
        """Let a car be where it was a moment ago, or back again."""
        self._cars[entity] = replace(self._cars[entity], position=position)
        self.carry_all()

    def move(self, car: Car) -> None:
        """Let a car that a soldier of the map drives be somewhere else, with everybody inside."""
        self._turn_riders(self._cars[car.entity], car)
        self._cars[car.entity] = car
        for _, body in self.riders(car.entity):
            self._carry(body)

    def _turn_riders(self, before: Car, after: Car) -> None:
        """Let the soldiers of the map look to where the car has turned.

        [HYPOTHESIS] The states of the original keep the yaw with which they got in.
        """
        turned = after.heading - before.heading
        for seat, body in self._soldiers.items():
            if turned and body.seat == seat and seat[0] == after.entity:
                body.yaw = (body.yaw + turned + pi) % (2 * pi) - pi

    def carry_all(self) -> None:
        """Keep everybody who sits in something in the seat."""
        for peer in self._peers.values():
            self._carry(peer)
        for seat, body in self._soldiers.items():
            if body.seat == seat and seat[0] in self._cars:
                self._carry(body)

    def ammunition(self, state: VehicleState) -> int | None:
        """Return what the gun fires that belongs to the seat.

        [CONFIRMED: experiment] The only car with two kinds, the Tiger, has them in the order of
        its gunners' seats: 1 the machine gun and 2 the cannon.
        """
        gun = self._guns.get(state.entity)
        if gun is not None:
            return gun.item
        return self._fires(self._cars[state.entity], state.seat)

    @staticmethod
    def _fires(car: Car, seat: int) -> int | None:
        kinds = sorted({item for _, item in car.items})
        if len(kinds) > 1:
            return kinds[seat - 1] if 0 < seat <= len(kinds) else None
        return kinds[0] if kinds and seat in car.model.barrels else None

    def gun_of(self, seat: tuple[int, int]) -> Gun | None:
        """Return the gun that who sits there fires, the one of a car as it stands now."""
        entity, number = seat
        car = self._cars.get(entity)
        if car is None:
            gun = self._guns.get(entity)
            return gun if gun is not None and gun.seat == number else None
        weapon = car.model.weapons.get(number)
        turret = None if car.model.armour is None else car.model.armour.turrets.get(number)
        if weapon is None or turret is None or car.is_wrecked:
            return None
        item = self._fires(car, number)
        magazines = tuple(own for own, kind in car.items if kind == item)
        mount = turret.mount(car.place, self.turns(car)[number], number)
        return Gun(
            entity, item or 0, magazines, weapon=weapon, mount=mount, seat=number, is_on_car=True
        )

    def points_at(self, gun: Gun, way: Vector) -> float:
        """Return the cosine between where a gun points and a way of length one."""
        car = self._cars.get(gun.entity)
        if car is not None and car.model.armour is not None:
            turret, turn = car.model.armour.turrets[gun.seat], self.turns(car)[gun.seat]
            now = turret.way(turn, gun.seat, car.place)
        elif gun.mount is not None:
            now = gun.mount.held(
                way
            )  # [UNKNOWN] how fast a mounted gun turns; it is there at once.
        else:
            return -1.0
        return sum(a * b for a, b in zip(now, way, strict=True))

    def weapon(self, state: VehicleState) -> int | None:
        """Return which item fires from the seat."""
        if (gun := self._guns.get(state.entity)) is not None:
            return gun.weapon
        car = self._cars.get(state.entity)
        return None if car is None else car.model.weapons.get(state.seat)

    def poses(
        self, now: float, geometry: Geometry, under_way: Collection[int] = ()
    ) -> Iterable[bytes]:
        """Say once a second where the cars are that nobody drives, also those that never moved.

        Without this a real client shows the Tigers of Africa5 turned by 90 degrees after a restart.
        """
        if now < self._next_poses_at:
            return ()
        self._next_poses_at = now + _POSE_INTERVAL
        driven = {peer.seat[0] for peer in self._peers.values() if peer.seat and not peer.seat[1]}
        driven.update(under_way)
        return [
            snapshot.car_at_rest(car.entity, car.position, car.axis, _turn(car.angle), geometry)
            for car in self._cars.values()
            if car.entity not in driven
        ]


def _between(start: Vector, end: Vector, share: float) -> Vector:
    x, y, z = (a + (b - a) * share for a, b in zip(start, end, strict=True))
    return x, y, z


def _turn(angle: float) -> float:
    """Return the same angle from -pi to pi."""
    return (angle + pi) % (2 * pi) - pi
