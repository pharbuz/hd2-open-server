"""Who is run over, and who is hurt when a car runs into something."""

from __future__ import annotations

from dataclasses import replace
from math import pi

import pytest

from hd2server.gamefiles.game_map import Surface
from hd2server.gamefiles.scene import Vector
from hd2server.session import messages, reports
from hd2server.session.peer import Peer
from hd2server.session.snapshot import Geometry, VehicleState
from hd2server.session.world import World, car_pushed
from stage import CAR, Stage

_REPORT = bytes.fromhex("cd8e0c009001000000fe01000000020000020200000000000000000000fc9d")
_OF_ALL = bytes.fromhex("cd8efcffffff070000fe01000000020000020200000000000000000000fc9d")
_THERE = (0.0, 0.0, 3.5)
# What the real client of a driver sent on Africa5: a player run over, and a crash.
_REAL = bytes.fromhex("cd8e0c00401f000000000400000000000000e45488183288d4f969cab7139e")
_REAL_CRASH = bytes.fromhex("cd8efcffcf0060f2852a3abdddcd0537e02c06821a18ba208af199b86a149e")

# The original to everybody: car 118 has run into car 128.
_PUSH = bytes.fromhex("0d9015809b8de22ad98eb9")
_AFRICA5 = Geometry(
    (17, 15, 17),
    (-329.04986572265625, -6.143463611602783, -401.0675964355469),
    (0.005263212245176278, 0.0010481364748776041, 0.005471648949895238),
)


@pytest.fixture(autouse=True)
def _everybody_is_heard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.voices._CRY_AGAIN", -1)
    monkeypatch.setattr("hd2server.session.voices._SILENT_AFTER", -1)


def _friends(stage: Stage, *slots: int) -> None:
    stage.occupation.are_friends = (  # type: ignore[method-assign]
        lambda peer, other: peer is not other and {peer.number, other.number} <= {*slots}
    )


def _crash(stage: Stage, by: int, victim: int | None, damage: int | None) -> None:
    stage.fight.wrecks.crash(reports.CarHurts(CAR.entity, victim, damage), stage.peers[by])


def test_report_that_the_original_understood() -> None:
    assert reports.parse_reports(_REPORT, 0) == (reports.CarHurts(118, 1, 50),)
    assert reports.parse_reports(_OF_ALL, 0) == (reports.CarHurts(118, None, None),)
    assert reports.parse_reports(_REAL, 0) == (reports.CarHurts(118, 1, 1000),)
    assert reports.parse_reports(_REAL_CRASH, 0) == (reports.CarHurts(118, None, 25),)
    for size in range(len(_REPORT)):
        assert reports.parse_reports(_REPORT[:size], 0) == ()


def test_push_as_the_original_passed_it_on() -> None:
    (push,) = reports.parse_reports(_PUSH, 0, _AFRICA5.widths)
    assert isinstance(push, reports.CarPushed)
    assert (push.entity, push.by) == (128, 118)
    assert _AFRICA5.position(*push.place) == pytest.approx((166.8, -0.66, 162.98), abs=0.01)
    # The four bits after its end are whatever they were.
    assert car_pushed(128, 118, push.place, _AFRICA5) == _PUSH[:-1] + bytes([_PUSH[-1] & 0xF])
    for size in range(len(_PUSH) - 1):
        assert reports.parse_reports(_PUSH[:size], 0, _AFRICA5.widths) == ()


def test_a_car_pushes_another_one_that_is_driven(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Africa5: the second report after 0.4 s was dropped, that after 2 s was not."""
    now = 100.0
    monkeypatch.setattr("hd2server.session.wrecks.monotonic", lambda: now)
    stage = Stage()
    other = replace(CAR, entity=131, position=(0.0, 0.0, 6.0))
    stage.vehicles.set_world(World((CAR, other), 200))
    assert stage.fight.points is not None
    stage.fight.points = replace(stage.fight.points, geometry=_AFRICA5)
    place = _AFRICA5.quantize((0.0, 1.0, 3.0))

    def push(entity: int, by: int, reporter: int) -> int:
        stage.sent.clear()
        report = reports.CarPushed(entity, by, place)
        stage.fight.wrecks.push(report, stage.peers[reporter])
        assert all(sent == car_pushed(entity, by, place, _AFRICA5) for sent in stage.sent)
        return len(stage.sent)

    stage.ride(0, 0)
    assert push(131, 130, 0) == 0  # Nobody drives it.
    stage.ride(1, 0, 131)
    assert push(131, 130, 0) == 1
    now += 0.4
    assert push(131, 130, 0) == 0
    assert push(130, 131, 1) == 1  # Each car has a time of its own.
    now += 1.6
    assert push(131, 130, 0) == 1
    now += 2
    # Local policy: only the driver of the car that hits is believed, and no nonsense.
    for wrong in ((131, 130, 1), (131, 130, 2), (131, 500, 0), (500, 130, 0), (130, 130, 0)):
        assert push(*wrong) == 0
    near, place = place, _AFRICA5.quantize((150.0, 1.0, -300.0))
    assert push(131, 130, 0) == 0
    place = near
    stage.vehicles.put(131, (0.0, 0.0, 40.0))
    assert push(131, 130, 0) == 0
    stage.vehicles.put(131, (0.0, 0.0, 6.0))
    assert push(131, 130, 0) == 1


def test_driver_runs_over_an_enemy() -> None:
    """As recorded on Africa5: 50 leave 535 of 585, 1000 kill."""
    stage = Stage()
    driver, enemy = stage.ride(0, 0), stage.peers[1]
    enemy.position = _THERE
    _crash(stage, 0, 1, 50)
    assert stage.sent == [messages.hurt_by_car(1, 535, 0)]
    _crash(stage, 0, 1, 1000)
    assert stage.sent[1:] == [messages.hurt_by_car(1, 0, 0)]
    assert (enemy.health, driver.health, driver.score.kills) == (0, 585, 1)
    _crash(stage, 0, 1, 1000)
    assert len(stage.sent) == 2 and enemy.score.deaths == 1  # Nobody dies twice.


def test_running_over_a_friend_comes_back() -> None:
    stage = Stage()
    _friends(stage, 0, 1)
    driver, friend = stage.ride(0, 0), stage.peers[1]
    friend.position = _THERE
    _crash(stage, 0, 1, 50)
    assert stage.sent == [messages.hurt_by_car(0, 535, 0), messages.hurt_by_car(1, 535, 0)]
    _crash(stage, 0, 1, 1000)
    assert driver.health == friend.health == 0


def test_crash_hurts_everybody_inside() -> None:
    """As recorded on Africa5: the driver of two friends pays for the other one too."""
    stage = Stage()
    _friends(stage, 0, 1)
    driver, friend, outside = stage.ride(0, 0), stage.ride(1, 1), stage.peers[2]
    outside.position = _THERE
    _crash(stage, 0, None, 15)
    assert (driver.health, friend.health, outside.health) == (555, 570, 585)
    _crash(stage, 0, None, 30)
    assert (driver.health, friend.health) == (495, 540)
    _crash(stage, 0, None, None)
    assert not driver.health and not friend.health


def test_reports_that_are_not_believed() -> None:
    stage = Stage()
    stage.ride(0, 0)
    stage.ride(1, 1)
    stage.peers[2].position = _THERE
    for by in (1, 2, 3):  # Only the driver's client knows.
        _crash(stage, by, 2, 1000)
        _crash(stage, by, None, 1000)
    _crash(stage, 0, 3, 1000)  # He is 500 metres away.
    stage.peers[3].position = (0.0, 0.0, 8.1)  # More than 5 metres from the bumper.
    _crash(stage, 0, 3, 1000)
    _crash(stage, 0, 77, 1000)
    _crash(stage, 0, 2, 0)
    _crash(stage, 0, None, 0)
    stage.fight.wrecks.crash(reports.CarHurts(999, 2, 1000), stage.peers[0])
    stage.peers[2].protected_until = float("inf")
    _crash(stage, 0, 2, 1000)
    assert not stage.sent and all(peer.health == 585 for peer in stage.peers.values())


# --- Cars that no player drives ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("place", "speed", "is_hit"),
    [
        (_THERE, 10.0, False),
        ((0.0, 0.0, 2.9), 10.0, True),
        ((0.0, 0.0, 2.9), -2.1, True),
        ((0.0, 0.0, 2.9), 2.0, False),
        ((1.1, 0.0, 0.0), 10.0, False),
        ((0.0, 2.1, 0.0), 10.0, False),
        ((0.0, -1.0, 0.0), 10.0, True),
        ((0.0, -3.0, 0.0), 10.0, False),
    ],
)
def test_fast_car_kills_who_is_in_its_way(place: Vector, speed: float, is_hit: bool) -> None:
    stage = Stage()
    stage.peers[1].position = place
    stage.fight.wrecks.run_over(CAR, speed)
    assert stage.peers[1].health == (0 if is_hit else 585)
    assert stage.sent == ([messages.hurt_by_car(1, 0, 1, by_soldier=True)] if is_hit else [])


def test_nobody_is_run_over_just_after_somebody_got_out(monkeypatch: pytest.MonkeyPatch) -> None:
    stage, now = Stage(), 50.0
    monkeypatch.setattr("hd2server.session.vehicles.monotonic", lambda: now)
    stage.ride(0, 0)
    stage.vehicles.act(stage.peers[0], reports.Riding(reports.GET_OUT, CAR.entity, 0))
    stage.peers[0].position = (0.0, 0.0, 0.0)
    now = 52.9
    stage.fight.wrecks.run_over(CAR, 10)
    assert stage.peers[0].health == 585
    now = 53.1
    stage.fight.wrecks.run_over(CAR, 10)
    assert stage.peers[0].health == 0


class _Wall:
    """Flat ground and a wall across the way, at a place along x."""

    lost = 0

    def first_surface(self, origin: Vector, way: Vector, length: float) -> Surface | None:
        if way[1] < -0.9:
            return Surface(origin[1], (0.0, 1.0, 0.0))
        away = (12.0 - origin[0]) / way[0]
        return Surface(away, (-1.0, 0.0, 0.0)) if 0 <= away <= length else None


@pytest.mark.parametrize(("speed", "hurts"), [(18.0, True), (6.0, False)])
def test_wall_hurts_who_stayed_in_the_car(speed: float, hurts: bool) -> None:
    """The damage is four times the speed, and nothing up to 20."""
    model = replace(CAR.model, mass=1000, top_speed=30.0)
    stage = Stage(replace(CAR, model=model, angle=-pi / 2), players=2)
    stage.fight.walls = _Wall()
    stage.ride(0, 0)
    rider: Peer = stage.ride(1, 1)
    stage.vehicles.follow(VehicleState(130, 0, 0, 0, (5.0, 0.0, 0.0), velocity=(speed, 0.0)))
    stage.play(0.1)
    stage.vehicles.act(stage.peers[0], reports.Riding(reports.GET_OUT, 130, 0))
    stage.play(5)
    lost = 585 - rider.health
    assert (20 < lost < 4 * speed) if hurts else not lost
    assert stage.peers[0].health == 585
