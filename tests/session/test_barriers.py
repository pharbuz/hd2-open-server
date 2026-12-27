"""The barrier of Burgundy1 and the truck that comes to it, as on the original server."""

from __future__ import annotations

from dataclasses import replace

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, MapModels, load_map
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.script_language import read_code
from hd2server.session import messages
from hd2server.session.maps import playable
from hd2server.session.world import Car
from stage import Stage

_BARRIER = "la_zavora_.zavora"
_DRIVER, _TRUCK = "bu1_driver01", "La_OpelE_02"
# The orders are those of the drivers' own scripts.
_ORDERS = (
    ("path01_01", 70),
    ("path01_02", 70),
    ("path01_03", 30),
    ("path01_04", 60),
    ("path01_05", 40),
)
_OTHER_ORDERS = (
    ("path02_01", 250),
    ("path02_setev", 200),
    ("path02_02", 40),
    ("path02_03", 40),
    ("path02_04", 40),
    ("path02_05", 40),
)

pytestmark = pytest.mark.skipif(
    not (GAME_DIR / "SabreSquadron.dta").is_file(), reason="needs the game with Sabre Squadron"
)


def _drive(
    driver: str = _DRIVER,
    truck_name: str = _TRUCK,
    orders: tuple[tuple[str, int], ...] = _ORDERS,
    *,
    is_up: bool = False,
    seconds: int = 55,
) -> tuple[Stage, list[tuple[float, float, float]], int]:
    """Let the truck drive as in the recording, with one player beside its road."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        models = MapModels(files, "co_burgundy1")
        points, walls = playable(load_objects(models), "co_burgundy1"), load_map(models)
    program = f'HUMAN_BoardVehicle("{truck_name}", 1, 0);'
    program += "".join(f'HUMAN_Drive("{point}", {speed});' for point, speed in orders)
    stage = Stage(players=1)
    stage.fight.walls = walls
    stage.set_points(replace(points, programs={driver: read_code(program)}))
    if is_up:
        stage.fight.doors.move(points.entities[_BARRIER], opening=True)
    truck, trail = points.entities[truck_name.lower()], []
    for _ in range(seconds * 2):
        stage.play(0.5)
        car = stage.vehicles.car(truck)
        assert isinstance(car, Car)
        trail.append(car.position)
    return stage, trail, points.entities[driver]


def test_barrier_that_is_down_stops_the_truck() -> None:
    """The original's stood at x = -0.4, its driver lost 29 or 30 of 400; then it went round at z = 15 to 17."""
    stage, trail, number = _drive(is_up=False)
    assert -1.0 < max(x for x, _, z in trail if z > 21) < 0.2
    assert 14 < min(z for x, _, z in trail if -5 < x < 5) < 18
    driver = stage.fight.troops.bodies[number]
    assert 365 <= driver.health <= 380
    told = [body for body in stage.sent if body[:2] == messages.hurt_by_car(number, 1, number)[:2]]
    assert any(
        messages.hurt_by_car(number, driver.health, number, is_heard=heard) in told
        for heard in (True, False)
    )


def test_truck_passes_a_barrier_that_is_up() -> None:
    stage, trail, number = _drive(is_up=True)
    assert max(x for x, _, _ in trail) > 10
    assert stage.fight.troops.bodies[number].health == 400


def test_border_of_the_map_stops_a_truck() -> None:
    """An invisible wall across the road: the original's stood at z = 182.4, its driver lost 27 of 400."""
    stage, trail, number = _drive("bu1_o03_driver", "La_OpelE_03", _OTHER_ORDERS, seconds=90)
    assert 181.9 < max(z for _, _, z in trail) < 182.9
    assert 368 <= stage.fight.troops.bodies[number].health <= 380
