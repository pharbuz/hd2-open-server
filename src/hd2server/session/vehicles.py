"""Cars and mounted guns: who sits where, and what the driver and the gunners do.

[CONFIRMED: experiment] The driver's client works out the movement of the car and the server
passes it on. Docs/reference/session-transport-31568.md, "Vehicles", has the messages and what is
different here: only the driver moves a car, and without one it stays where it is.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from math import cos, pi, sin

from hd2server.session import messages, snapshot
from hd2server.session.peer import Peer
from hd2server.session.snapshot import Form, Geometry, Vector, VehicleState
from hd2server.session.world import Car, Gun, World

_DRIVER = 0  # The driver's seat.
_NOTHING = 0xFFFF  # The target that the game names when a player gets out.
_POSE_INTERVAL = 1.0  # Seconds; the original server repeats where a car is about that often.


class Vehicles:
    """The cars and mounted guns of one map."""

    def __init__(self, peers: Mapping[int, Peer], broadcast: Callable[[bytes], None]) -> None:
        self._peers = peers
        self._broadcast = broadcast
        self._world: World | None = None
        self._guns: dict[int, Gun] = {}
        self._cars: dict[int, Car] = {}  # As they stand now.
        self._moved: set[int] = set()  # Cars that anybody drove on this map.
        self._next_poses_at = 0.0

    def set_world(self, world: World | None) -> None:
        """Take the cars and guns of another map."""
        self._world = world
        self._moved.clear()
        self.clear()

    def clear(self) -> None:
        """Put the cars back to where they stood when the map began."""
        things = () if self._world is None else self._world.things
        self._guns = {thing.entity: thing for thing in things if isinstance(thing, Gun)}
        self._cars = {thing.entity: thing for thing in things if isinstance(thing, Car)}

    def now(self, world: World) -> World:
        """Return the map with the cars where they are, for a player who joins."""
        return replace(world, things=tuple(self._cars.get(t.entity, t) for t in world.things))

    # --- Seats -------------------------------------------------------------

    def act(self, peer: Peer, report: messages.Riding) -> None:
        """Let a player get in, change the seat or get out."""
        if report.action == messages.GET_OUT:
            if peer.seat is None:
                return
            known = report.target in (0, _NOTHING, peer.seat[0])
            report = replace(report, target=report.target if known else peer.seat[0], seat=0)
            peer.seat = None
        else:
            seat = report.target, report.seat
            if report.seat not in self._seats_of().get(report.target, {}):
                return
            if report.action == messages.GET_IN:
                # A taken seat gets no answer.
                if any(other.seat == seat for other in self._peers.values()):
                    return
                peer.seat, peer.laying = seat, None
                self._carry(peer)
            elif peer.seat is None or peer.seat[0] != report.target:
                return
        self._broadcast(messages.rode(peer.number, report))
        car = self._cars.get(report.target)
        if car is not None and report.action == messages.GET_IN:
            self._broadcast(messages.fuel(car.entity, car.model.fuel))

    def _seats_of(self) -> dict[int, dict[int, Vector]]:
        """Return the places of the seats, for a car in its own coordinates."""
        return {entity: dict(gun.seats) for entity, gun in self._guns.items()} | {
            entity: dict(car.model.seats) for entity, car in self._cars.items()
        }

    def _carry(self, peer: Peer) -> None:
        """Move a player along with the seat."""
        if peer.seat is None:
            return
        entity, seat = peer.seat
        place = self._seats_of()[entity][seat]
        car = self._cars.get(entity)
        peer.position = place if car is None else car.locate(place)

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

    def follow(self, state: VehicleState) -> None:
        """Remember where the driver has taken the car, and take everybody along."""
        car = self._cars.get(state.entity)
        if car is None:
            return
        x, y, z = state.position or car.position
        if state.step is not None:
            x, y, z = (a + b for a, b in zip((x, y, z), state.step, strict=True))
        axis, angle = car.axis, car.angle
        if state.turn is not None:
            around, steep, angle = state.turn
            axis = cos(steep) * cos(around), sin(steep), cos(steep) * sin(around)
        self._cars[car.entity] = replace(car, position=(x, y, z), axis=axis, angle=angle)
        self._moved.add(car.entity)
        self.carry_all()

    def carry_all(self) -> None:
        """Keep everybody who sits in something in the seat."""
        for peer in self._peers.values():
            self._carry(peer)

    def ammunition(self, state: VehicleState) -> int | None:
        """Return what the gun fires that belongs to the seat.

        [CONFIRMED: experiment] The only car with two kinds, the Tiger, has them in the order of
        its gunners' seats: 1 the machine gun and 2 the cannon.
        """
        gun = self._guns.get(state.entity)
        if gun is not None:
            return gun.item
        car = self._cars[state.entity]
        kinds = sorted({item for _, item in car.items})
        if len(kinds) > 1:
            return kinds[state.seat - 1] if 0 < state.seat <= len(kinds) else None
        return kinds[0] if kinds and state.seat in car.model.barrels else None

    def poses(self, now: float, geometry: Geometry) -> Iterable[bytes]:
        """Say once a second where the cars are that nobody drives any more."""
        if now < self._next_poses_at:
            return ()
        self._next_poses_at = now + _POSE_INTERVAL
        driven = {peer.seat[0] for peer in self._peers.values() if peer.seat and not peer.seat[1]}
        return [
            snapshot.car_at_rest(car.entity, car.position, car.axis, _turn(car.angle), geometry)
            for car in self._cars.values()
            if car.entity in self._moved - driven
        ]


def _turn(angle: float) -> float:
    """Return the same angle from -pi to pi."""
    return (angle + pi) % (2 * pi) - pi
