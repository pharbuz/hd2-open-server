"""Explosions against what the original server had in its memory (2026-12-22)."""

from __future__ import annotations

from math import dist, inf, pi, sqrt
from struct import unpack_from

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, GameMap, _Triangle
from hd2server.gamefiles.scene import Vector
from hd2server.session import explosions


def _plate(corner: Vector, edge1: Vector, edge2: Vector, into: Vector, *more: float) -> GameMap:
    game_map = GameMap()
    a, b = (tuple(p + q for p, q in zip(corner, edge, strict=True)) for edge in (edge1, edge2))
    triangle = _Triangle(corner, edge1, edge2, into, False, *(more or (inf,)), 0)
    game_map.add(triangle, [corner, a, b])  # type: ignore[list-item]
    return game_map


def _ground(height: float) -> GameMap:
    corner = (-50.0, height, -50.0)
    return _plate(corner, (400.0, 0, 0), (0, 0, 400.0), (0, -1.0, 0))


def _fly(item: int, direction: Vector, strength: int, walls: GameMap) -> explosions.Grenade:
    grenade = explosions.Grenade.thrown(
        explosions.GRENADES[item], (0.0, 1.71, 0.0), direction, strength
    )
    while not grenade.advance(walls):
        assert not grenade.is_lost
    return grenade


@pytest.mark.parametrize(
    ("item", "squares", "losses"),
    [
        (60, (1.4, 0.0), (1080.7, 1500.0)),
        (62, (5.3,), (939.3,)),
        (60, (6.336, 1.4), (0.0, 1168.5)),
        (61, (16.78, 0.01, 18.703), (205.7, 1997.8, 0.0)),
        (61, (24.0, 5.59), (0.0, 1533.2)),
    ],
)
def test_damage_matches_the_original(
    item: int, squares: tuple[float, ...], losses: tuple[float, ...]
) -> None:
    grenade = explosions.GRENADES[item]
    reach = max(grenade.radius, *squares)
    computed = [grenade.loss(square, reach) for square in squares]
    assert computed == pytest.approx(losses, abs=2.5)  # The squares were noted with two digits.


@pytest.mark.parametrize(
    ("place", "feet", "item", "square"),
    [
        # With a grenade in the hands, then with a Bren gun.
        ((91.59, 0.24, 19.96), (91.95, 0.21, 27.99), 61, 58.37),
        ((92.12, 0.25, 39.22), (91.97, 0.21, 32.06), 61, 44.44),
        ((3.0, 0.436, -14.0), (5.95, 0.21, -14.01), 29, 1.4),
        ((-60.351, 0.255, 111.865), (-56.05, 0.21, 112.0), 29, 5.3),
        ((37.584, 0.249, -63.04), (37.95, 0.21, -57.0), 29, 16.78),
        ((37.584, 0.249, -63.04), (37.95, 0.21, -70.0), 29, 18.703),
        ((94.001, 0.436, 6.999), (89.96, 0.21, 7.0), 29, 1.66),
        ((-39.387, 0.275, 48.934), (-43.05, 0.21, 55.93), 29, 24.0),
        ((-39.387, 0.275, 48.934), (-35.05, 0.21, 49.0), 29, 5.59),
    ],
)
def test_box_around_a_player(place: Vector, feet: Vector, item: int, square: float) -> None:
    distance = sqrt(explosions.distance_squared(place, feet, 0.0, item))
    assert distance == pytest.approx(sqrt(square), abs=0.2)  # It moves with the breath.


def test_box_turns_with_the_player() -> None:
    ahead = explosions.distance_squared((4, 0.9, 0), (0, 0, 0), 0.0, 29)
    behind = explosions.distance_squared((4, 0.9, 0), (0, 0, 0), pi, 29)
    assert ahead == pytest.approx((4 - 2.54) ** 2, abs=0.05)
    assert behind == pytest.approx((4 - 1.8) ** 2, abs=0.1)
    turned = explosions.distance_squared((0, 0.9, 4), (0, 0, 0), pi / 2, 29)
    assert turned == pytest.approx(ahead)


def test_box_has_a_top_and_a_bottom() -> None:
    assert explosions.distance_squared((0, 3.81, 0), (0, 0, 0), 0, None) == pytest.approx(4)
    assert explosions.distance_squared((0, -2.02, 0), (0, 0, 0), 0, None) == pytest.approx(4)
    assert explosions.is_within((0, 6.7, 0), (0, 0, 0), 5)
    assert not explosions.is_within((0, 6.9, 0), (0, 0, 0), 5)
    assert not explosions.is_within((5.4, 1, 0), (0, 0, 0), 5)


def test_grenade_without_a_fuse_goes_off_above_the_ground() -> None:
    grenade = _fly(60, (0.0, -1.0, 0.0), 1, _ground(0.236))
    assert grenade.position == pytest.approx((0, 0.436, 0), abs=1e-3)
    assert 0.2 < grenade.age < 0.4
    grenade = _fly(60, (1.0, 0.0, 0.0), 15, _ground(0.21))
    assert grenade.position[0] == pytest.approx(9.96, abs=0.05)


@pytest.mark.parametrize(
    ("item", "direction", "strength", "end"),
    [
        (61, (1.0, 0.0, 0.0), 15, 32.32),
        (61, (1.0, 0.0, 0.0), 10, 15.93),
        (61, (1.0, 0.0, 0.0), 5, 5.38),
        (62, (sqrt(0.5), sqrt(0.5), 0.0), 10, 19.06),
        (61, (sqrt(0.5), sqrt(0.5), 0.0), 10, 18.38),
        (61, (0.0, -1.0, 0.0), 1, 0.0),
    ],
)
def test_grenade_with_a_fuse_ends_near_the_recorded_place(
    item: int, direction: Vector, strength: int, end: float
) -> None:
    grenade = _fly(item, direction, strength, _ground(0.21))
    assert grenade.age == pytest.approx(explosions.GRENADES[item].fuse)
    assert dist(grenade.position, (end, 0.24, 0)) < 1.5


def test_grenade_stops_at_a_wall_and_falls_over_an_edge() -> None:
    wall = _plate((5.0, -50.0, -50.0), (0, 200.0, 0), (0, 0, 200.0), (1.0, 0, 0))
    ground = _ground(0.21)
    for triangle in ground.triangles:
        a, b = (
            tuple(p + q for p, q in zip(triangle.corner, edge, strict=True))
            for edge in (triangle.edge1, triangle.edge2)
        )
        wall.add(triangle, [triangle.corner, a, b])  # type: ignore[list-item]
    grenade = _fly(61, (1.0, 0.0, 0.0), 15, wall)
    assert grenade.position == pytest.approx((4.97, 0.24, 0), abs=0.02)
    corner = (-50.0, 0.21, -50.0)
    ledge = _plate(corner, (56.0, 0, 50.0), (0, 0, 100.0), (0, -1.0, 0))
    assert _fly(61, (1.0, 0.0, 0.0), 10, ledge).position[1] < -5


def test_grenade_that_leaves_the_map_is_given_up() -> None:
    grenade = explosions.Grenade.thrown(explosions.GRENADES[60], (0, 0, 0), (1, 0, 0), 15)
    for _ in range(201):
        assert not grenade.advance(None)
    assert grenade.is_lost


def test_mine_lies_ahead_and_a_little_aside() -> None:
    # Two scripted players and a real one: where they stood, looked and found the mine.
    for feet, yaw, mine in (
        ((38.0, 0.21, -63.0), 0.0, (38.798, 0.205, -62.826)),
        ((-25.09, -0.8, -97.41), (870 / 511.5 - 1) * pi, (-25.71, -0.806, -96.871)),
    ):
        place, normal = explosions.mine_place(_ground(mine[1]), feet, yaw)
        if feet[0] > 0:
            assert place == pytest.approx(mine, abs=0.02)
        else:
            assert (place[0], place[2]) == pytest.approx((mine[0], mine[2]), abs=0.02)
        assert normal == (0, 1, 0)
    assert explosions.mine_place(None, (1, 2, 3), 0)[0] == pytest.approx((1.8, 2, 3.18))


def test_mine_is_touched_within_its_reach() -> None:
    mine = explosions.Mine(0, 0, 70, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 0)
    assert mine.is_touched((0.6, 0.0, 0.0))
    assert not mine.is_touched((0.64, 0.0, 0.0))
    assert not mine.is_touched((0.0, 0.9, 0.0))


@pytest.mark.skipif(not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present")
def test_numbers_are_those_of_the_games_item_table() -> None:
    with GameFiles(GAME_DIR) as files:
        data = files.read("tables\\items.sav")
    items, at = [], 0
    while at < len(data):  # A flag, then 504 bytes for an item that exists.
        there = data[at : at + 4] == b"\1\0\0\0"
        items.append(data[at + 4 : at + 508] if there else b"")
        at += 508 if there else 4
    for number, grenade in explosions.GRENADES.items():
        assert unpack_from("<2f", items[number], 0xE0) == (grenade.power, grenade.radius)
        fuse = unpack_from("<i", items[number], 0xD0)[0]
        assert fuse == (0 if grenade.fuse is None else 1000 * grenade.fuse)
    for number, mine in explosions.MINES.items():
        record = items[number]
        assert unpack_from("<f", record, 0x94)[0] == mine.power
        assert unpack_from("<f", record, 0xAC)[0] == mine.radius
