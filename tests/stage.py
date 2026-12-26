"""A map with one car and some players, without a server around them."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from itertools import product

from hd2server.gamefiles.armour import Armour, Charge, Face, Plate, Shape, Wheel
from hd2server.gamefiles.bodywork import Bodywork, Box, Branch
from hd2server.gamefiles.cars import CarModel
from hd2server.gamefiles.game_map import Place, Vector
from hd2server.gamefiles.turrets import Step
from hd2server.session import reports
from hd2server.session.fight import Fight
from hd2server.session.loadout import IN_HANDS
from hd2server.session.maps import AFRICA1, SpawnPoints
from hd2server.session.occupation import Occupation
from hd2server.session.peer import Peer
from hd2server.session.snapshot import Shot
from hd2server.session.vehicles import Vehicles
from hd2server.session.world import Car, World

BREN = 29


def box(low: Vector, high: Vector) -> Shape:
    corners = [
        (high[0] if x else low[0], high[1] if y else low[1], high[2] if z else low[2])
        for x, y, z in product((0, 1), repeat=3)
    ]
    sides = ((0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5))
    faces: list[Face] = []
    for a, b, c, d in sides:
        faces += [(corners[a], corners[b], corners[c]), (corners[a], corners[c], corners[d])]
    return Shape(tuple(faces))


CAR_SIZE: Box = ((-1, 0, -3), (1, 2, 3))
# A car of 2 x 2 x 6 metres: a thin plate on the left, a thick one ahead, fuel behind the first.
ARMOUR = Armour(
    (
        Plate(box((-1, 0, -3), (-0.9, 2, 3)), (-1, 1, 0), 500, 150),
        Plate(box((-1, 0, 2.9), (1, 2, 3)), (0, 1, 3), 2000, 1750),
    ),
    (Charge(box((-0.5, 0, -3), (0.5, 2, -2)), 10.0), Charge(box((-0.5, 0, 1), (0.5, 2, 2)), 0.0)),
    {0: box((-0.7, 0.5, -0.5), (-0.1, 1.5, 0.5)), 1: box((0.1, 0.5, -0.5), (0.7, 1.5, 0.5))},
    Bodywork(
        (),
        (),
        (Branch(0, Step(Place((0, 0, 0), (0, 0, 0, 1), (1, 1, 1))), CAR_SIZE, None),),
        CAR_SIZE,
    ),
    {},
    ((0, 1, -2), (0, 1, 2)),
    (Wheel((-1, 0.5, 2), 0.5), Wheel((1, 0.5, 2), 0.5)),
)
SEATS = ((0, (-0.4, 0.5, 0.0)), (1, (0.4, 0.5, 0.0)), (2, (0.0, 0.5, -1.0)))
MODEL = CarModel(4, 50.0, 25.6, SEATS, armour=ARMOUR)
CAR = Car(130, MODEL, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 0.0)


class Stage:
    """A map with one car and players far away from it."""

    def __init__(
        self, car: Car = CAR, players: int = 4, style: type[Occupation] = Occupation
    ) -> None:
        self.peers = {n: Peer(n, 1000 + n, b"Anna", "127.0.0.1", 0.0) for n in range(players)}
        for n, peer in self.peers.items():
            peer.health, peer.position = 585, (500.0 + 20 * n, 0.0, 0.0)
        self.sent: list[bytes] = []
        self.now = 0.0
        self.vehicles = Vehicles(self.peers, self.sent.append)
        self.vehicles.set_world(World((car,), 200))
        self.occupation = style(self.peers, self.sent.append)
        self.fight = Fight(
            self.peers, self.sent.append, self.vehicles, self.occupation, lambda: True
        )
        self.fight.points = replace(AFRICA1, world=World((car,), 200))
        self.fight.clear()
        self.fight.random.random = lambda: 0.0  # type: ignore[method-assign]

    def set_points(self, points: SpawnPoints) -> None:
        """Go to another map."""
        self.fight.points = points
        self.vehicles.set_world(points.world)
        self.fight.troops.set_points(points)
        self.fight.clear()

    def play(self, seconds: float) -> None:
        """Let the scripts go on, two looks in each of their passes."""
        for _ in range(round(seconds * 20)):
            self.fight.scripts.advance(self.now)
            self.now += 0.05

    def ride(self, number: int, seat: int, entity: int = 130) -> Peer:
        self.vehicles.act(self.peers[number], reports.Riding(reports.GET_IN, entity, seat))
        self.sent.clear()
        return self.peers[number]

    def shoot(
        self, start: Vector, way: Vector, by: int = 3, item: int = BREN, *, stab: bool = False
    ) -> None:
        shooter = self.peers[by]
        shooter.position = start
        shooter.items, shooter.worn = {7: item}, {IN_HANDS: 7}
        self.fight.shoot(shooter, Shot(way, start, stab=stab))

    @property
    def is_wrecked(self) -> bool:
        car = self.vehicles.car(130)
        assert car is not None
        return car.is_wrecked


def run_action(action: Callable[[], None]) -> None:
    async def inside() -> None:
        action()

    asyncio.run(inside())
