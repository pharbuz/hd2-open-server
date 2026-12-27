"""What everybody sees of a hit on a car, against records of the original server of 2026-12-23.

The shots are those of scripted clients at the truck of Africa5; every body below was recorded.
"""

from __future__ import annotations

from dataclasses import replace
from functools import cache
from math import hypot, pi

import pytest
from test_wrecks import _AT, _FLAK, _NORTH, _WEST, _needs_game, _truck

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.scene import Vector
from hd2server.session import explosions
from hd2server.session.maps import SpawnPoints, playable
from hd2server.session.snapshot import Shot
from hd2server.session.world import World, car_glass, car_tyre, car_wrecked
from stage import Stage, run_action


@cache
def _points() -> SpawnPoints:
    with GameFiles(GAME_DIR) as files:
        return playable(load_objects(MapModels(files, "Africa5_mp")), "Africa5_mp")


def _stage(players: int = 4) -> Stage:
    stage = Stage(_truck(), players)
    points = _points()
    stage.fight.points = replace(points, world=World((_truck(),), 200))
    stage.fight.random.random = lambda: 0.9  # type: ignore[method-assign]
    return stage


def _along(x: float, y: float, z: float) -> Vector:
    length = hypot(x, y, z)
    return x / length, y / length, z / length


def test_glass_and_tyres() -> None:
    assert car_glass(130, 2, 0, _NORTH).hex() == "4d101000801f13"
    assert car_tyre(130, 2).hex() == "4d901198"
    # A pitch takes nine bits more; a level one is not sent.
    assert len(car_glass(130, 2, 0, (0.6, 0.8, 0.0))) == 8


@_needs_game
def test_recorded_marks_of_a_rifle() -> None:
    stage = _stage()
    door, other = "4d900000001b7ab03cdad02b8f59d33801", "4d90d000001b7ab03c86c02b8fc1f23801"
    lamp = "4d906800001b7ab03ce2d41b2ec10f3901"
    steep = _along(0.247, -0.296, 0.923)
    shots: tuple[tuple[Vector, Vector, str], ...] = (
        ((69.2, 0.4, -81.0), _NORTH, "4d9000808109"),
        ((69.2, 0.4, -81.0), _NORTH, door),
        ((69.25, 1.15, -81.0), _NORTH, "4d101000801f13"),
        ((69.25, 1.15, -81.0), _NORTH, "4d101000801f13"),
        ((66.67, -0.1, -81.0), _NORTH, "4d901198"),
        ((66.67, -0.45, -81.0), _NORTH, "4d901198"),
        ((64.0, 0.5, -84.6), (1.0, 0.0, 0.0), "4d90c0e08209"),
        ((64.0, 0.5, -84.6), (1.0, 0.0, 0.0), "4d90c000001b7ab03c2ee12b8fc1f23801"),
        ((73.0, 0.46, -85.8), _WEST, ""),  # The glow of a lamp.
        ((73.0, 0.75, -84.61), _WEST, "4d90d0e08209"),
        ((73.0, 0.75, -84.61), _WEST, other),
        ((73.0, 0.75, -85.38), _WEST, other),
        ((73.0, 0.42, -85.01), _WEST, other),
        ((70.34, 0.46, -88.42), (0.0, 0.0, 1.0), "4d9068808109"),
        ((69.722, 1.199, -88.227), steep, lamp),
        ((72.5, 2.4, -84.61), _along(-0.8776, -0.4794, 0.0), "4d9018e08209"),
    )

    def action() -> None:
        for start, way, body in shots:
            stage.sent.clear()
            stage.shoot(start, way)
            assert [sent.hex() for sent in stage.sent[:1]] == [body] * bool(body), (start, way)

    run_action(action)


@_needs_game
def test_bullet_that_meets_no_plate_flies_on() -> None:
    """The original told of the player behind the truck first, then of the tyre."""

    def action() -> None:
        stage = _stage()
        behind = stage.peers[1]
        behind.position = (66.67, -0.6, -88.5)
        stage.shoot((66.67, -0.45, -81.0), _NORTH)
        assert behind.health < 585
        assert len(stage.sent) == 2 and stage.sent[1].hex() == "4d901198"
        # Nothing is told of a car behind the player who stops the bullet.
        stage.sent.clear()
        behind.position = (66.67, -0.6, -82.5)
        stage.shoot((66.67, -0.45, -81.0), _NORTH)
        assert len(stage.sent) == 1

    run_action(action)


@_needs_game
def test_recorded_shell() -> None:
    def action() -> None:
        stage = _stage()
        gunner = stage.peers[3]
        gunner.position, gunner.seat = (66.9, 0.0, -81.0), (199, 0)  # At a gun.
        shot = Shot(_NORTH, (66.9, 0.3, -81.0))
        stage.fight.fire(gunner, shot, _FLAK)
        # The sideways push differs by the way in which the truck stands on its springs.
        assert stage.sent[0].hex()[:26] == "4d905000001b7ab03cfe4d9f94"
        assert stage.is_wrecked
        # Shells still mark a wreck, the explosion that follows does not.
        stage.sent.clear()
        stage.fight.fire(gunner, shot, _FLAK)
        assert len(stage.sent) == 1 and stage.sent[0].hex()[:26] == "4d905000001b7ab03cfe4d9f94"

    run_action(action)


@_needs_game
def test_marks_end_with_the_round() -> None:
    def action() -> None:
        stage = _stage()
        for _ in range(2):
            stage.shoot((69.2, 0.4, -81.0), _NORTH)
        stage.fight.clear()
        stage.sent.clear()
        stage.shoot((69.2, 0.4, -81.0), _NORTH)
        assert stage.sent[0].hex() == "4d9000808109"

    run_action(action)


@_needs_game
def test_grenades_on_the_ground_leave_no_marks() -> None:
    def action() -> None:
        for place in ((68.081, -0.474, -82.202), (73.002, -0.474, -84.998)):
            stage = _stage()
            stage.fight.blasts.explode(place, explosions.GRENADES[60], stage.peers[3])
            # The second one hurts the truck but does not reach a part; the first destroys it.
            assert [sent.hex() for sent in stage.sent] in ([], [car_wrecked(130, []).hex()])

    run_action(action)


# --- The gun on the truck ---------------------------------------------------------------------


@_needs_game
def test_gun_follows_the_eyes_of_its_gunner(monkeypatch: pytest.MonkeyPatch) -> None:
    """The box around the truck, as the debugger showed it after each look."""
    now = 100.0
    monkeypatch.setattr("hd2server.session.vehicles.monotonic", lambda: now)
    stage = _stage()
    gunner = stage.ride(1, 2)
    looks = (
        ((0.0, 0.0), 2.0, (-1.214, -4.242), (1.246, 3.833, 3.074)),
        ((pi / 2, 0.6), 2.0, (-2.220, -3.072), (2.929, 3.826, 3.074)),
        ((pi / 2, -0.6), 2.0, (-2.387, -3.072), (2.930, 3.829, 3.074)),
        ((pi / 2, 0.0), 2.0, (-2.368, -3.072), (2.933, 3.832, 3.074)),
        ((-pi / 2, 0.0), 2.3, (-2.906, -3.072), (2.398, 3.835, 3.074)),
        ((0.8, 0.0), 2.0, (-2.127, -3.704), (2.588, 3.823, 3.074)),
    )
    for eyes, time, (left, back), high in looks:
        stage.vehicles.before_look(gunner)
        gunner.yaw, gunner.pitch = eyes
        now += time
        car = stage.vehicles.car(130)
        assert car is not None and car.model.armour is not None
        low, top = stage.fight.wrecks._box(car, car.model.armour)
        assert (low[0], low[2]) == pytest.approx((left, back), abs=0.035)
        assert top == pytest.approx(high, abs=0.035)


@_needs_game
def test_gun_stays_when_its_gunner_leaves(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 100.0
    monkeypatch.setattr("hd2server.session.vehicles.monotonic", lambda: now)
    stage = _stage()
    truck = _truck()
    rest = dict(stage.vehicles.turns(truck))
    gunner = stage.ride(1, 2)
    gunner.yaw = pi / 2
    now += 0.5  # A quarter of a turn takes this long at half a turn a second.
    halfway = dict(stage.vehicles.turns(truck))
    assert halfway[2][0] - rest[2][0] == pytest.approx(pi / 2, abs=0.05)
    gunner.seat = None
    now += 5
    assert dict(stage.vehicles.turns(truck)) == halfway
    stage.vehicles.clear()
    assert dict(stage.vehicles.turns(truck)) == rest


@_needs_game
def test_gun_waits_for_its_next_gunner(monkeypatch: pytest.MonkeyPatch) -> None:
    """The time that it stood alone does not count."""
    now = 100.0
    monkeypatch.setattr("hd2server.session.vehicles.monotonic", lambda: now)
    stage, truck = _stage(), _truck()
    rest = dict(stage.vehicles.turns(truck))
    now += 30
    stage.peers[1].yaw = pi / 2
    stage.ride(1, 2)
    assert dict(stage.vehicles.turns(truck)) == rest


@_needs_game
def test_plates_of_a_tank_turn_with_its_turret() -> None:
    with GameFiles(GAME_DIR) as files:
        tiger = load_objects(MapModels(files, "Africa5_mp")).cars["la_tiger_1"].armour
    assert tiger is not None
    turned = {2: (pi / 2, 0.0)}
    moved = [
        number
        for number, plate in enumerate(tiger.plates)
        if plate.middle(turned) != pytest.approx(plate.middle({}), abs=1e-3)
        or plate.shape.joint.steps
    ]
    assert len(moved) == 6  # D_ZONE12 to 17 hang on the turret.


# --- The blast of a wreck ---------------------------------------------------------------------


@_needs_game
def test_wreck_hurts_who_sits_in_another_car() -> None:
    """The driver of the truck lost 133 when the tank beside it exploded."""

    def action() -> None:
        stage = _stage(players=6)
        driver = stage.ride(0, 0)
        tank = replace(_truck(), entity=137, position=(_AT[0] + 0.8, _AT[1], _AT[2] - 4.0))
        stage.vehicles._cars[137] = tank
        x, y, z = tank.position
        head = driver.position[0], driver.position[1] + 0.68, driver.position[2]
        away = hypot(head[0] - x, head[1] - y - 0.5, head[2] - z)
        assert away < 5
        stage.fight.wrecks._wreck(tank, stage.peers[3])
        assert 585 - driver.health == int(1000 * (1 - 0.2 * away))
        # Other explosions do not reach whoever sits in a car.
        before = driver.health
        stage.fight.blasts.explode(driver.position, explosions.Explosive(100, 1), stage.peers[3])
        assert driver.health == before

    run_action(action)
