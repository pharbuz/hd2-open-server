"""Shots, grenades and shells at doors as the original servers let them end (December 2026)."""

from __future__ import annotations

from dataclasses import replace
from math import dist
from typing import Any

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_bombs import Part
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.scene import Vector
from hd2server.session.explosions import GRENADES, Explosive, Grenade
from hd2server.session.grenades import Grenades
from hd2server.session.maps import playable
from hd2server.session.shells import Shells
from hd2server.session.snapshot import Shot
from stage import Stage

pytestmark = pytest.mark.skipif(
    not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present"
)

_ROCKET = Explosive(2400, 4.5, to_people=0.5, speed=91, passes=99)


def _through(part: Part) -> tuple[Vector, Vector]:
    """Return a place a metre before the middle of a door, and the way through it."""
    thin = min(range(3), key=lambda axis: part.high[axis] - part.low[axis])
    ahead = [(low + high) / 2 for low, high in zip(part.low, part.high, strict=True)]
    ahead[thin] += 1.0
    point = (ahead[0], ahead[1], ahead[2])
    for place in part.places:
        point = place.apply(point)
    x, y, z = (b - a for a, b in zip(part.middle, point, strict=True))
    return (part.middle[0] - x, part.middle[1] - y, part.middle[2] - z), (x, y, z)


@pytest.mark.parametrize(
    ("directory", "is_sabre", "name", "cost"),
    [
        ("africa5_mp", False, "mu_dv14", 90),
        ("africa5_mp", False, "f_dvere_hang03", 300),
        ("africa5_mp", False, "vrata40", 600),  # More than the Bren had: it was stopped.
        ("africa5_mp", False, "h_dvere88", 0),
        ("co_burgundy3", True, "f_door_wood06", 260),
        ("co_burgundy3", True, "f_b_door_00", 900),  # The same.
    ],
)
def test_a_closed_door_takes_its_material_from_a_bullet(
    directory: str, name: str, cost: float, *, is_sabre: bool
) -> None:
    with GameFiles(GAME_DIR, sabre=is_sabre) as files:
        points = playable(load_objects(MapModels(files, directory)), directory)
    stage = Stage(players=1)
    stage.set_points(replace(points, programs={}, obstacles=(), scenery=()))
    (part,) = (part for part in points.doors if part.owner == name)
    start, way = _through(part)
    shooter = stage.peers[0]

    def lost(length: float) -> float:
        return stage.fight.in_the_way_of(shooter).power_lost(start, way, length)

    assert lost(2.0) == cost
    assert lost(0.5) == 0  # The bullet ends before it.
    # Recorded on Burgundy3; many doors of the other map go on stopping bullets there.
    stage.fight.doors.move(points.entities[name], opening=True)
    stage.play(2)
    assert lost(2.0) == 0
    stage.fight.doors.move(points.entities[name], opening=False)
    stage.play(2)
    assert lost(2.0) == cost


@pytest.mark.parametrize(
    ("directory", "is_sabre", "name", "stops"),
    [
        ("africa5_mp", False, "h_dvere68", True),  # Costs 90; a bazooka goes through 99 of a wall.
        ("africa5_mp", False, "h_dvere86", False),
        ("co_burgundy3", True, "f_door_wood09", True),
    ],
)
def test_a_closed_door_of_some_material_stops_grenades_and_shells(
    directory: str, name: str, *, is_sabre: bool, stops: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[CONFIRMED: experiment, 2026-12-28] An open one lets them pass, and one without a material."""
    with GameFiles(GAME_DIR, sabre=is_sabre) as files:
        points = playable(load_objects(MapModels(files, directory)), directory)
    stage = Stage(players=1)
    stage.set_points(replace(points, programs={}, obstacles=(), scenery=()))
    (part,) = (part for part in points.doors if part.owner == name)
    start, way = _through(part)
    fight, thrower = stage.fight, stage.peers[0]
    ended: list[Vector] = []
    waiting: list[Any] = []
    monkeypatch.setattr(fight.blasts, "explode", lambda at, what, by: ended.append(at))
    monkeypatch.setattr(Shells, "_later", lambda _, shell: waiting.append(shell))
    monkeypatch.setattr(Grenades, "_fly_later", lambda _, *flight: None)
    thrower.position = (start[0], start[1] - 50, start[2])  # Not in the way itself.

    def goes_through() -> list[bool]:
        ended.clear()
        grenade = Grenade(GRENADES[60], start, (way[0] * 30, way[1] * 30, way[2] * 30))
        fight.grenades.fly(grenade, thrower, fight.restarts, 0.0)
        found = [not ended]
        ended.clear()
        fight.shells.fire(thrower, Shot(way, start), _ROCKET)
        fight.shells._go_on(waiting.pop())
        assert all(0.1 < dist(at, start) < 1.0 for at in ended)
        return [*found, not ended]

    assert goes_through() == [not stops] * 2
    fight.doors.move(points.entities[name], opening=True)
    stage.play(2)
    assert goes_through() == [True, True]
