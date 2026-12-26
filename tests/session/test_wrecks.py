"""Damage to cars against what the original server did with scripted clients on 2026-12-23."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from functools import cache
from itertools import product
from math import inf

import pytest

from conftest import GAME_DIR
from hd2server.bits import BitWriter
from hd2server.gamefiles.armour import Armour, Charge, Face, Plate, Shape, Wheel
from hd2server.gamefiles.bodywork import Bodywork, Box, Branch
from hd2server.gamefiles.cars import CarModel
from hd2server.gamefiles.figures import CROUCHING, Figures, Zone
from hd2server.gamefiles.game_map import GameFiles, MapModels, Place, Vector
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.turrets import Step
from hd2server.session import explosions, messages, reports
from hd2server.session.fight import Fight
from hd2server.session.loadout import IN_HANDS
from hd2server.session.maps import AFRICA1
from hd2server.session.occupation import Occupation
from hd2server.session.peer import Peer
from hd2server.session.snapshot import Shot, VehicleState
from hd2server.session.vehicles import Vehicles
from hd2server.session.world import Car, Gun, World, car_burns, car_wrecked
from hd2server.session.wrecks import stands_on

_BREN, _FLAK, _GRENADE = 29, 209, 60
_AT, _AXIS, _ANGLE = (68.0808, -0.568297, -85.0101), (0.0, -1.0, 0.0), 1.60204
_NORTH, _WEST = (0.0, 0.0, -1.0), (-1.0, 0.0, 0.0)


def _box(low: Vector, high: Vector) -> Shape:
    corners = [
        (high[0] if x else low[0], high[1] if y else low[1], high[2] if z else low[2])
        for x, y, z in product((0, 1), repeat=3)
    ]
    sides = ((0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5))
    faces: list[Face] = []
    for a, b, c, d in sides:
        faces += [(corners[a], corners[b], corners[c]), (corners[a], corners[c], corners[d])]
    return Shape(tuple(faces))


_SIZE: Box = ((-1, 0, -3), (1, 2, 3))
# A car of 2 x 2 x 6 metres: a thin plate on the left, a thick one ahead, fuel behind the first.
_ARMOUR = Armour(
    (
        Plate(_box((-1, 0, -3), (-0.9, 2, 3)), (-1, 1, 0), 500, 150),
        Plate(_box((-1, 0, 2.9), (1, 2, 3)), (0, 1, 3), 2000, 1750),
    ),
    (Charge(_box((-0.5, 0, -3), (0.5, 2, -2)), 10.0), Charge(_box((-0.5, 0, 1), (0.5, 2, 2)), 0.0)),
    {0: _box((-0.7, 0.5, -0.5), (-0.1, 1.5, 0.5)), 1: _box((0.1, 0.5, -0.5), (0.7, 1.5, 0.5))},
    Bodywork(
        (), (), (Branch(0, Step(Place((0, 0, 0), (0, 0, 0, 1), (1, 1, 1))), _SIZE, None),), _SIZE
    ),
    {},
    ((0, 1, -2), (0, 1, 2)),
    (Wheel((-1, 0.5, 2), 0.5), Wheel((1, 0.5, 2), 0.5)),
)
_SEATS = ((0, (-0.4, 0.5, 0.0)), (1, (0.4, 0.5, 0.0)), (2, (0.0, 0.5, -1.0)))
_MODEL = CarModel(4, 50.0, 25.6, _SEATS, armour=_ARMOUR)
_CAR = Car(130, _MODEL, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 0.0)


class _Stage:
    """A map with one car and players far away from it."""

    def __init__(self, car: Car = _CAR, players: int = 4) -> None:
        self.peers = {n: Peer(n, 1000 + n, b"Anna", "127.0.0.1", 0.0) for n in range(players)}
        for n, peer in self.peers.items():
            peer.health, peer.position = 585, (500.0 + 20 * n, 0.0, 0.0)
        self.sent: list[bytes] = []
        self.vehicles = Vehicles(self.peers, self.sent.append)
        self.vehicles.set_world(World((car,), 200))
        self.occupation = Occupation(self.peers, self.sent.append)
        self.fight = Fight(
            self.peers, self.sent.append, self.vehicles, self.occupation, lambda: True
        )
        self.fight.points = replace(AFRICA1, world=World((car,), 200))
        self.fight.clear()
        self.fight.random.random = lambda: 0.0  # type: ignore[method-assign]

    def ride(self, number: int, seat: int, entity: int = 130) -> Peer:
        self.vehicles.act(self.peers[number], reports.Riding(reports.GET_IN, entity, seat))
        self.sent.clear()
        return self.peers[number]

    def shoot(
        self, start: Vector, way: Vector, by: int = 3, item: int = _BREN, *, stab: bool = False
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


def _run(action: Callable[[], None]) -> None:
    async def inside() -> None:
        action()

    asyncio.run(inside())


def test_messages_match_the_recordings() -> None:
    assert car_wrecked(130, [0, 2]).hex() == "4d106a820800194d1011206302"
    # Recorded together with what followed; the last 5 bits only end the message.
    recorded = bytes.fromhex("0d8000404100803907")
    assert messages.killed_in_wreck(0, 1)[: len(recorded)] == recorded
    # Who destroyed a car with a friend in it, on Czech4 of the original server; the friend follows.
    recorded = bytes.fromhex("0d002500f0f773020004000a0000cc39b809100028000030e7e009")
    value = int.from_bytes(recorded, "little")
    weapon = messages.Dropped(2, value >> 36 & 255, value >> 45 & 255, value >> 53 & 15, 0)
    width = 74 + 5 + 10 + 4 + 4 + 16 + 1 + 5 + 8 + 1 + 5  # Without the end of all messages.
    own = int.from_bytes(messages.killed_in_wreck(0, 0, (weapon,)), "little")
    assert (own ^ value) & (1 << width) - 1 == 0
    burns = int.from_bytes(car_burns(130, 0), "little")
    together = int.from_bytes(bytes.fromhex("4d90d000001b7ab03c86c02b8fc1f2d8042998"), "little")
    assert together >> 124 & (1 << 28) - 1 == burns & (1 << 28) - 1


def test_wreck_in_the_roster() -> None:
    """A truck without its second and third wheel, as a client that joined was told."""
    writer, whole = BitWriter(), BitWriter()
    car = replace(_CAR, is_wrecked=True, wheels_lost=frozenset({1, 2}))
    car.write(writer, ())
    _CAR.write(whole, ())
    assert writer.width == whole.width
    assert writer.value >> (writer.width - 16 - 4 - 1 - 32) == (1 | 6 << 1) << 32
    assert whole.value >> (whole.width - 16 - 5) & 31 == 0


def test_plates_take_what_their_material_leaves() -> None:
    def action() -> None:
        stage = _Stage()
        driver, passenger = stage.ride(0, 0), stage.ride(1, 1)
        for _ in range(2):  # 550, less 150: 100 of 500 are left, then none.
            assert driver.health == 585
            stage.shoot((-5.0, 1.0, 0.0), (1.0, 0.0, 0.0))
        # What comes through hits both, one behind the other.
        assert driver.health == passenger.health == 185
        assert not stage.is_wrecked  # Neither fuel nor ammunition is there.
        assert car_burns(130, 0) not in stage.sent
        stage.shoot((0.5, 1.0, 9.0), (0.0, 0.0, -1.0))
        assert driver.health == passenger.health == 185  # The thick plate holds.

    _run(action)


def test_bullets_need_fuel_or_ammunition() -> None:
    async def exchange() -> None:
        stage = _Stage()
        driver = stage.ride(0, 0)
        for _ in range(2):
            stage.shoot((-5.0, 1.0, -2.5), (1.0, 0.0, 0.0))
        assert stage.sent == [car_burns(130, 0)]
        stage.shoot((-5.0, 1.0, -2.5), (1.0, 0.0, 0.0))
        assert len(stage.sent) == 1  # It burns only once.
        stage.shoot((-5.0, 1.0, 1.5), (1.0, 0.0, 0.0))
        assert stage.is_wrecked and driver.health == 0
        assert stage.peers[3].score.kills == 1
        stage.sent.clear()
        stage.fight.wrecks._burn_out(130, stage.peers[3], stage.fight.restarts)
        stage.shoot((-5.0, 1.0, 1.5), (1.0, 0.0, 0.0))
        assert not stage.sent  # Nothing more happens to a wreck.

    asyncio.run(exchange())


def test_fire_ends_in_an_explosion_unless_the_round_is_over() -> None:
    async def exchange() -> None:
        armour = replace(_ARMOUR, charges=(replace(_ARMOUR.charges[0], delay=0.02),))
        car = replace(_CAR, model=replace(_MODEL, armour=armour))
        for restart in (False, True):
            stage = _Stage(car)
            for _ in range(2):
                stage.shoot((-5.0, 1.0, -2.5), (1.0, 0.0, 0.0))
            if restart:
                stage.fight.clear()
            await asyncio.sleep(0.05)
            assert stage.is_wrecked is not restart

    asyncio.run(exchange())


def test_who_sits_in_a_car_is_hidden_and_who_stands_behind_it_too() -> None:
    def action() -> None:
        stage = _Stage()
        driver = stage.ride(0, 0)
        behind = stage.peers[1]
        behind.position = (3.0, 0.0, 0.0)
        stage.shoot((-5.0, 1.2, 0.0), (1.0, 0.0, 0.0))
        assert (driver.health, behind.health) == (585, 585)
        stage.shoot((-1.8, 1.2, 0.0), (1.0, 0.0, 0.0), item=56, stab=True)
        assert driver.health == 585
        stage.shoot((-5.0, 2.5, 0.0), (1.0, 0.0, 0.0))  # Over the car.
        assert behind.health == 585
        # The gunner's own car is not in the way.
        behind.position = (-9.0, 0.0, 0.0)
        stage.fight.fire(driver, Shot((-1.0, 0.0, 0.0), (0.0, 1.2, 0.0)), 216)
        assert behind.health == 0

    _run(action)


def test_shell_destroys_a_car_and_keeps_a_tenth() -> None:
    def action() -> None:
        stage = _Stage(players=5)
        driver, gunner, near = stage.ride(0, 0), stage.peers[3], stage.peers[4]
        gunner.position, near.position = (-5.0, 0.0, 0.0), (-2.5, 0.0, 0.0)
        near.protected_until = 1e12
        stage.fight.fire(gunner, Shot((1.0, 0.0, 0.0), (-5.0, 1.0, 1.0)), _FLAK)
        assert stage.is_wrecked and driver.health == 0 and driver.seat is None
        assert (gunner.score.kills, gunner.score.points) == (1, 1)
        assert stage.sent[0] == messages.killed_in_wreck(0, 3)
        # Clients are told where it stands from now on, in the next round too.
        assert len(list(stage.vehicles.poses(1.0, AFRICA1.geometry))) == 1
        stage.vehicles.clear()
        assert len(list(stage.vehicles.poses(9.0, AFRICA1.geometry))) == 1
        stage.vehicles.wreck(130, [])
        assert stage.sent[1] == car_wrecked(130, [0, 1, 2, 3])
        met = stage.fight.wrecks.meet(Shot((0.0, 0.0, -1.0), (0.0, 1.0, 9.0)))
        assert met is not None and met.plate == 1 and met.distance == pytest.approx(6)
        rest = stage.fight.wrecks.hit_by_shell(met, explosions.SHELLS[_FLAK], gunner)
        assert rest == explosions.Explosive(140, 5)
        # Nobody gets into a wreck.
        stage.sent.clear()
        stage.vehicles.act(near, reports.Riding(reports.GET_IN, 130, 1))
        assert near.seat is None and not stage.sent

    _run(action)


def test_wreck_hurts_who_stands_near() -> None:
    """The original took 265, 265 and 64 from these three, and nothing from the other two."""

    def action() -> None:
        car = replace(_CAR, position=_AT, axis=_AXIS, angle=_ANGLE)
        stage = _Stage(car, players=7)
        places = ((68.08, -81.5), (68.08, -88.5), (72.6, -85.0), (63.4, -83.0), (68.08, -79.4))
        for number, (x, z) in enumerate(places):
            stage.peers[number].position = (x, -0.6, z)
        stage.fight.wrecks._wreck(car, stage.peers[6])
        lost = [585 - stage.peers[number].health for number in range(5)]
        assert lost == pytest.approx([265, 265, 64, 0, 0], abs=15)

    _run(action)


def test_explosions_choose_the_nearest_plate() -> None:
    def action() -> None:
        stage = _Stage()
        driver, thrower = stage.ride(0, 0), stage.peers[3]
        stage.fight.explode((0.0, 1.0, 5.0), explosions.Explosive(2000, 5), thrower)
        assert not stage.fight.wrecks._plates  # The plate ahead holds 1750.
        # Like people, a car loses half of a shell's power if something else was hit.
        shell = explosions.Explosive(600, 5, to_people=0.5)
        stage.fight.explode((-1.0, 1.0, 0.0), shell, thrower)
        assert stage.fight.wrecks._plates[130] == [350, 2000]  # 300, less 150.
        assert not stage.is_wrecked and driver.health == 585  # Whoever sits inside is safe.
        stage.fight.explode((-1.5, 1.0, 0.0), explosions.Explosive(600, 5), thrower)
        assert stage.is_wrecked and driver.health == 0
        assert thrower.score.kills == 1

    _run(action)


def test_grenade_that_needs_no_fuse_goes_off_at_a_car() -> None:
    def action() -> None:
        stage = _Stage()
        grenade = explosions.Grenade.thrown(
            explosions.GRENADES[_GRENADE], (-2.0, 1.0, 0.0), (1.0, 0.0, 0.0), 15
        )
        assert stage.fight._touches_player(grenade, stage.peers[3])
        assert grenade.position[0] == pytest.approx(-1)
        away = explosions.Grenade.thrown(
            explosions.GRENADES[_GRENADE], (-4.0, 1.0, 0.0), (1.0, 0.0, 0.0), 15
        )
        assert not stage.fight._touches_player(away, stage.peers[3])

    _run(action)


def test_death_without_a_known_cause_gives_nobody_a_point() -> None:
    def action() -> None:
        stage = _Stage()
        driver, by = stage.ride(0, 0), stage.peers.pop(3)
        stage.fight.wrecks._wreck(_CAR, by)
        assert driver.health == 0 and stage.sent[0] == messages.killed_in_wreck(0, 0)
        assert (driver.score.deaths, driver.score.points, by.score.kills) == (1, 0, 0)

    _run(action)


def test_a_new_life_survives_the_wreck() -> None:
    """As recorded on Alps3: the tank was lost 3 s after its driver had begun."""

    def action() -> None:
        stage = _Stage()
        driver = stage.ride(0, 0)
        driver.protected_until = inf
        stage.fight.wrecks._wreck(_CAR, None, driver)
        assert (driver.health, driver.score.deaths) == (585, 0)
        assert len(stage.sent) == 1  # Only the wreck.

    _run(action)


def test_who_is_protected_survives_the_friend_in_the_car() -> None:
    def action() -> None:
        stage = _Stage()
        stage.occupation.are_friends = (  # type: ignore[method-assign]
            lambda peer, other: peer is not other
        )
        by, friend = stage.peers[3], stage.ride(0, 0)
        by.protected_until = inf
        stage.fight.wrecks._wreck(_CAR, by)
        assert stage.sent[0] == messages.killed_in_wreck(0, 3)
        assert (by.health, friend.health) == (585, 0)
        assert (by.score.deaths, by.score.points, friend.score.deaths) == (0, -10, 1)

    _run(action)


@pytest.mark.parametrize(("driver", "friend"), [(0, 1), (1, 0)])
def test_the_driver_answers_for_a_friend_on_deadly_ground(driver: int, friend: int) -> None:
    def action() -> None:
        stage = _Stage()
        stage.occupation.are_friends = (  # type: ignore[method-assign]
            lambda peer, other: peer is not other
        )
        by, other = stage.ride(driver, 0), stage.ride(friend, 1)
        stage.fight.wrecks.lose(_CAR.entity, by)
        assert sorted(stage.sent[:2]) == sorted(
            messages.killed_in_wreck(slot, driver) for slot in (driver, friend)
        )
        assert by.health == other.health == 0
        assert (by.score.deaths, by.score.points, other.score.deaths) == (1, -11, 1)

    _run(action)


@pytest.mark.parametrize("killer_rides", [False, True])
def test_who_destroys_a_car_with_a_friend_dies_too(killer_rides: bool) -> None:
    def action() -> None:
        stage = _Stage()
        stage.occupation.are_friends = (  # type: ignore[method-assign]
            lambda peer, other: peer is not other and other.number != 2
        )
        by, friend, enemy = stage.peers[3], stage.ride(0, 0), stage.ride(2, 2)
        if killer_rides:
            stage.ride(3, 1)
        by.health, by.items, by.worn = 100, {7: _BREN}, {IN_HANDS: 7}
        stage.fight.wrecks._wreck(_CAR, by)
        own = messages.killed_in_wreck(3, 3)
        assert (stage.sent[0] == own) == killer_rides  # Otherwise the weapon is lost too.
        assert stage.sent[0][0] == own[0] and (by.held is None or killer_rides)
        assert stage.sent[1:3] == [
            messages.killed_in_wreck(0, 3),
            messages.killed_in_wreck(2, 3),
        ]
        assert not by.health and not friend.health and not enemy.health
        assert messages.killed_in_wreck(3, 3) not in stage.sent[1:]
        assert (by.score.deaths, by.score.kills, by.score.points) == (1, 1, -10)

    _run(action)


# --- Heavy mines ------------------------------------------------------------------------------


def _lay(stage: _Stage, item: int, x: float, owner: int = 2) -> explosions.Mine:
    mine = explosions.Mine(9, owner, item, (x, 0.0, 6.0), (0.0, 1.0, 0.0), 0.0)
    stage.fight.things.mines.append((mine, stage.peers[owner]))
    return mine


def _drive(stage: _Stage, driver: Peer) -> None:
    before = stage.vehicles.car(130)
    assert before is not None
    stage.vehicles._cars[130] = replace(before, position=(0.0, 0.0, 90.0))
    for way in range(37):
        if stage.fight.drive_over_mine(driver, replace(before, position=(0.0, 0.0, way / 4))):
            break


def test_heavy_mine_destroys_a_car() -> None:
    def action() -> None:
        stage = _Stage()
        driver, owner = stage.ride(0, 0), stage.peers[2]
        mine = _lay(stage, 71, -1.2)
        driver.position = mine.position
        stage.fight.step_on_mine(driver)
        assert stage.fight.things.mines  # Nobody sets it off on foot.
        _drive(stage, driver)
        assert stage.sent[:2] == [messages.mine_gone(9), messages.killed_in_wreck(0, 2)]
        assert stage.is_wrecked and not stage.fight.things.mines
        assert (driver.health, owner.score.kills) == (0, 1)

    _run(action)


def test_car_that_survives_a_mine_is_where_its_driver_has_it() -> None:
    def action() -> None:
        stage = _Stage()
        driver = stage.ride(0, 0)
        _lay(stage, 71, -1.0)
        stage.fight.wrecks.is_open = lambda *_: False  # type: ignore[method-assign]
        before = stage.vehicles.car(130)
        assert before is not None
        after = replace(before, position=(0.0, 0.0, 90.0))
        stage.vehicles._cars[130] = after
        ways = (replace(before, position=(0.0, 0.0, way / 4)) for way in range(37))
        assert any(stage.fight.drive_over_mine(driver, car) for car in ways)
        assert stage.vehicles.car(130) == after and not stage.fight.things.mines

    _run(action)


def test_deadly_ground_destroys_a_car() -> None:
    def action() -> None:
        stage = _Stage()
        driver = stage.ride(0, 0)
        other = stage.ride(1, 1)
        stage.fight.wrecks.lose(130, other)  # The driver's client says it.
        stage.fight.wrecks.lose(131, driver)  # No car.
        assert driver.health and other.health
        stage.fight.wrecks.lose(130, driver)
        car = stage.vehicles.car(130)
        assert car is not None and car.is_wrecked
        assert not driver.health and not other.health
        assert driver.score.deaths == other.score.deaths == 1
        stage.sent.clear()
        stage.fight.wrecks.lose(130, driver)
        assert stage.sent == []

    _run(action)


def test_empty_car_is_lost_if_anybody_says_so() -> None:
    def action() -> None:
        stage = _Stage()
        stage.fight.wrecks.lose(130, stage.ride(0, 1))
        car = stage.vehicles.car(130)
        assert car is not None and car.is_wrecked

    _run(action)


def test_car_stays_at_the_mine_that_destroys_it() -> None:
    def action() -> None:
        stage = _Stage()
        driver = stage.ride(0, 0)
        _lay(stage, 71, -1.0)
        _drive(stage, driver)
        car = stage.vehicles.car(130)
        assert car is not None and car.is_wrecked and car.position[2] < 6
        assert stage.vehicles.now(World((_CAR,), 200)).things == (car,)

    _run(action)


def test_what_a_wheel_does_not_set_off() -> None:
    def action() -> None:
        # Between the wheels, a mine against people, the driver's own.
        for item, x, owner in ((71, 0.0, 2), (71, -1.5, 2), (70, -1.0, 2), (71, -1.0, 0)):
            stage = _Stage()
            _lay(stage, item, x, owner)
            _drive(stage, stage.ride(0, 0))
            assert stage.fight.things.mines and not stage.is_wrecked
        stage = _Stage()
        late = _lay(stage, 71, -1.0)
        late.armed_at = 1e12
        _drive(stage, stage.ride(0, 0))
        assert stage.fight.things.mines

    _run(action)


def test_wheels_that_stand_on_mines() -> None:
    assert stands_on(_CAR, (1.0, 0.0, 2.0))
    assert stands_on(_CAR, (1.0, 0.0, 2.39)) and not stands_on(_CAR, (1.0, 0.0, 2.41))
    assert not stands_on(_CAR, (1.0, 1.5, 2.0))  # On a bridge above.
    assert not stands_on(_CAR, (1.0, -2.0, 2.0))
    assert not stands_on(replace(_CAR, model=replace(_MODEL, armour=None)), (1.0, 0.0, 2.0))


def test_wheels_meet_mines_ten_times_a_second(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 50.0
    monkeypatch.setattr("hd2server.session.vehicles.monotonic", lambda: now)
    stage = _Stage()
    start = stage.vehicles.car(130)
    assert start is not None
    x, y, z = start.position

    def follow(after: float, way: float) -> list[float]:
        nonlocal now
        now += after
        state = VehicleState(130, 0, 0, 1, position=(x, y, z + way))
        return [round(car.position[2] - z, 3) for car in stage.vehicles.follow(state)]

    assert follow(0.0, 0.0) == []
    assert follow(0.06, 0.6) == []
    assert follow(0.06, 1.2) == [1.0]  # Between two states.
    assert follow(0.28, 4.0) == [2.0, 3.0, 4.0]
    assert len(follow(30.0, 5.0)) == 10  # Not all steps of a long silence.


# --- The recordings ---------------------------------------------------------------------------


@cache
def _truck() -> Car:
    with GameFiles(GAME_DIR) as files:
        model = load_objects(MapModels(files, "Africa5_mp")).cars["opelflak01"]
    return Car(130, model, _AT, _AXIS, _ANGLE)


_needs_game = pytest.mark.skipif(
    not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present"
)


@_needs_game
def test_recorded_shots_at_a_truck() -> None:
    """A Bren at one side after the other; the health of the plates was read in the original."""

    async def exchange() -> None:
        stage = _Stage(_truck())
        passenger = stage.ride(1, 1)
        assert stage.vehicles.car(130) is not None
        armour = _truck().model.armour
        assert armour is not None
        plates = [plate.health for plate in armour.plates]
        shots: tuple[tuple[Vector, Vector, int | None, int], ...] = (
            ((69.2, 0.4, -81.0), _NORTH, 2, 1800),
            ((69.2, 0.4, -81.0), _NORTH, 2, 1400),
            ((69.25, 1.15, -81.0), _NORTH, 1, 0),
            ((69.25, 1.15, -81.0), _NORTH, 1, 0),
            ((66.67, -0.1, -81.0), _NORTH, 7, 750),
            ((66.67, -0.45, -81.0), _NORTH, None, 0),
            ((64.0, 0.5, -84.6), (1.0, 0.0, 0.0), 15, 1800),
            ((64.0, 0.5, -84.6), (1.0, 0.0, 0.0), 15, 1400),
            ((73.0, 0.46, -85.8), _WEST, 3, 1800),
            ((73.0, 0.75, -84.61), _WEST, 2, 1000),
            ((73.0, 0.75, -84.61), _WEST, 2, 600),
            ((73.0, 0.75, -84.61), _WEST, 2, 200),
            ((73.0, 0.75, -85.38), _WEST, 16, 1600),
            ((73.0, 0.75, -85.38), _WEST, 16, 1200),
            *(((73.0, 0.42, -85.01), _WEST, 16, left) for left in (800, 400, 0)),
        )
        alive = [585, 585, 35] + [0] * 14  # The passenger, hit through the side window.
        for (start, way, number, left), health in zip(shots, alive, strict=True):
            stage.shoot(start, way)
            if number is not None:
                plates[number] = left
            assert stage.fight.wrecks._plates[130] == plates
            assert passenger.health == health
        assert car_burns(130, 0) not in stage.sent
        stage.shoot((73.0, 0.42, -85.01), _WEST)
        assert stage.sent[-1] == car_burns(130, 0)  # Ten seconds later it was a wreck.

    asyncio.run(exchange())


@_needs_game
def test_recorded_explosions_beside_a_truck() -> None:
    def action() -> None:
        truck = _truck()
        found = (
            ((68.081, -0.474, -80.998), 7.82),
            ((68.081, -0.474, -82.202), 2.54),
            ((73.002, -0.474, -84.998), 3.40),
            ((61.602, -0.474, -84.998), 11.59),
        )
        for place, square in found:
            stage = _Stage(truck)
            ((_, ours),) = stage.fight.wrecks.near(place, 5)
            # The rest is how the wheels stand on their springs.
            assert ours**0.5 == pytest.approx(square**0.5, abs=0.04)
        assert not stage.fight.wrecks.near((68.081, -0.474, -80.002), 5)
        driver, thrower = stage.ride(0, 0), stage.peers[3]
        stage.fight.explode((68.081, -0.474, -80.998), explosions.GRENADES[60], thrower)
        assert not stage.is_wrecked
        stage.fight.explode((68.081, -0.474, -82.202), explosions.GRENADES[60], thrower)
        assert stage.is_wrecked and driver.health == 0

    _run(action)


def test_shots_see_how_a_gunner_sits() -> None:
    """The stance and the direction come from the seat, not from what the player reports."""
    stage = _Stage()
    gun = Gun(140, 216, (9,), ((0, (0.0, 0.0, 0.0)),), posture=(CROUCHING, 0.0))
    stage.vehicles.set_world(World((_CAR, gun), 200))
    turn = (0.0, 0.0, 0.0, 1.0)
    chest = Zone(0, Place((0.0, 0.5, 0.4), turn, (1, 1, 1)), (-0.1, -0.1, -0.1), (0.1, 0.1, 0.1))
    stage.fight.figures = Figures({(CROUCHING, None): [chest]})
    gunner = stage.ride(0, 0, entity=140)
    gunner.yaw = 2.0
    for x, hurt in ((-0.4, False), (0.4, True)):
        gunner.health = 585
        _run(lambda x=x: stage.shoot((x, 5.0, 0.0), (0.0, -1.0, 0.0)))  # type: ignore[misc]
        assert (gunner.health < 585) is hurt
    # Without what is known about the seat, a cylinder where the player says that nobody bends.
    stage.vehicles.set_world(World((_CAR, replace(gun, posture=None)), 200))
    gunner.health = 585
    _run(lambda: stage.shoot((-0.1, 5.0, 0.0), (0.0, -1.0, 0.0)))
    assert gunner.health < 585
