"""Hits against what the original server did, captures/original-hits-*-2026-12-22.log."""

from __future__ import annotations

from math import inf

import pytest

from hd2server.net import combat, soldiers
from hd2server.net.snapshot import Shot


def _hit(
    height: float, side: float = 0.0, distance: float = 2.5, stance: int = 0
) -> combat.Hit | None:
    shot = Shot((0.0, 0.0, 1.0), (10.0 + side, 5.0 + height, 20.0 - distance))
    return combat.trace(shot, (10.0, 5.0, 20.0), stance)


@pytest.mark.parametrize(
    ("height", "side", "part"),
    [
        (0.1, 0.0, 6),
        (0.5, 0.12, 6),
        (0.9, 0.0, 6),
        (1.1, 0.0, 0),
        (1.4, 0.1, 0),
        (1.2, 0.25, 2),
        (1.55, 0.0, 1),
        (1.7, 0.0, 11),
        (1.9, 0.0, None),
        (0.5, 0.3, None),
        (1.2, 0.5, None),
    ],
)
def test_parts_of_a_standing_player(height: float, side: float, part: int | None) -> None:
    hit = _hit(height, side)
    assert (hit and hit.part.number) == part


@pytest.mark.parametrize(
    ("stance", "height", "part"),
    [(2, 0.1, 6), (2, 0.6, 0), (2, 1.0, 0), (2, 1.1, None), (1, 0.15, 0), (1, 0.45, None)],
)
def test_lower_stances(stance: int, height: float, part: int | None) -> None:
    hit = _hit(height, stance=stance)
    assert (hit and hit.part.number) == part


def test_place_and_distance_of_a_hit() -> None:
    hit = _hit(1.25, 0.1, 50.0)
    assert hit is not None
    assert hit.distance == pytest.approx(49.45)
    assert hit.offset == pytest.approx((0.1, 1.25, -0.55))


def test_shots_from_above_behind_and_beside() -> None:
    down = Shot((0.0, -1.0, 0.0), (0.05, 5.0, 0.0))
    hit = combat.trace(down, (0.0, 0.0, 0.0), 0)
    assert hit is not None
    assert hit.part.number == combat.HEAD
    assert combat.trace(down, (3.0, 0.0, 0.0), 0) is None
    away = Shot((0.0, 0.0, -1.0), (0.0, 1.2, -1.0))
    assert combat.trace(away, (0.0, 0.0, 0.0), 0) is None


@pytest.mark.parametrize(
    ("item", "distance", "damage"),
    [(29, 40.0, 550), (29, 75.0, 550), (29, 105.0, 490), (18, 30.0, 340), (18, 50.0, 230)],
)
def test_damage_falls_off(item: int, distance: float, damage: int) -> None:
    assert combat.WEAPONS[item].damage(distance) == damage


def test_damage_is_never_negative() -> None:
    assert combat.WEAPONS[0].damage(500.0) == 0


@pytest.mark.parametrize(("power", "left"), [(340, 38), (480, 66), (550, 80), (100, 0)])
def test_helmet(power: int, left: int) -> None:
    assert combat.through_helmet(power) == left


@pytest.mark.parametrize(
    ("direction", "muzzle", "plausible"),
    [
        ((1.0, 0.0, 0.0), (0.0, 1.5, 0.5), True),
        ((1.0, 0.0, 0.0), (0.0, 1.5, 5.0), False),
        ((0.0, 0.0, 0.0), (0.0, 1.5, 0.0), False),
        ((3e38, 3e38, 3e38), (0.0, 1.5, 0.0), False),
        ((inf, 0.0, 0.0), (0.0, 1.5, 0.0), False),
    ],
)
def test_plausible_shots(
    direction: tuple[float, float, float], muzzle: tuple[float, float, float], plausible: bool
) -> None:
    assert combat.is_plausible(Shot(direction, muzzle), (0.0, 0.0, 0.0), 4.0) is plausible


def test_health_of_soldiers() -> None:
    assert [soldiers.health(number) for number in (0, 1, 64, 65, 122)] == [515, 585, 450, 800, 800]
    assert soldiers.health(127) == 800
