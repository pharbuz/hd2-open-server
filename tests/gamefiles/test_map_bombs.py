"""Fuel tanks, barrels and the plane against what the original server had in its memory (2026-12-23)."""

from __future__ import annotations

from math import cos, hypot, radians, sin
from struct import pack

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import (
    GameFiles,
    GameMap,
    MapModels,
    _Triangle,
    damage_reported,
    load_map,
)
from hd2server.gamefiles.map_bombs import ANIMATION, MapBomb, Part, explosion
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.obstacles import BARREL
from hd2server.gamefiles.scene import Place, Vector
from hd2server.gamefiles.scripts import read_bindings
from hd2server.session import explosions
from hd2server.session.explosions import GRENADES, Grenade, Target, is_clear, is_open
from hd2server.session.solids import Solids

_TURN = 0.5**0.5
_NO_TURN = (0.0, 0.0, 0.0, 1.0)


def _bomb(kind: int = ANIMATION, health: float = 1500, *, at: Vector = (0, 0, 0)) -> MapBomb:
    part = Part((Place(at, _NO_TURN, (1, 1, 1)),), (-1, -1, -1), (1, 1, 1), in_metres=False)
    return MapBomb(16, kind, at, health, 2000, 10, (part,))


def _nearest(
    walls: GameMap | None, place: Vector, near: list[tuple[float, Part]]
) -> tuple[float, float] | None:
    """Return the smallest square of a part with nothing in between, and the armour of the part."""
    for square, part in sorted(near, key=lambda found: found[0]):
        if walls is None or is_clear(walls, part.origin, place):
            return square, part.armour
    return None


def _squares(target: Target, place: Vector, radius: float) -> list[float]:
    return [square for square, _ in target.near(place, radius)]


def test_scripts_are_paired_with_their_things() -> None:
    names = b"".join(
        pack("<HI", 1, 6 + len(name)) + name
        for name in (b"m_Tank\0", b"Tank.scr\0", b"m_AF5_bar\0", b"barrel.scr\0")
    )
    data = pack("<HI", 0, 6 + len(names)) + names
    assert read_bindings(data) == {"m_tank": "tank.scr", "m_af5_bar": "barrel.scr"}


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ("OnDeath()\r\n{\r\n\tMakeExplosion(me, 2000000, 10000);\r\n}", (2000, 10)),
        (
            "OnDeath(){ // MakeExplosion(me, 1, 1);\n MakeExplosion( this , 150000,15000);}",
            (150, 15),
        ),
        ("// OnDeath() { MakeExplosion(me, 1, 1); }", None),
        ("OnDeath() { EndScript(); } OnUse() { MakeExplosion(me, 1000, 1000); }", None),
        ("", None),
    ],
)
def test_only_the_explosion_of_a_death_counts(
    script: str, expected: tuple[float, float] | None
) -> None:
    assert explosion(script) == expected


def test_distance_to_a_part_in_its_own_units_and_in_metres() -> None:
    inner = Place((1.0, 0.0, 0.0), _NO_TURN, (0.5, 0.5, 0.5))
    outer = Place((10.0, 0.0, 0.0), (0.0, _TURN, 0.0, _TURN), (1.0, 1.0, 1.0))
    own, metres = (
        Part((inner, outer), (-1, -1, -1), (1, 1, 1), in_metres=in_metres)
        for in_metres in (False, True)
    )
    assert own.middle == pytest.approx(outer.apply(inner.position))
    away = (own.middle[0], own.middle[1] + 2.5, own.middle[2])
    assert own.distance_squared(away) == pytest.approx(16)
    assert metres.distance_squared(away) == pytest.approx(4)
    assert own.distance_squared(own.middle) == 0


def test_things_on_the_map_stretch_the_radius() -> None:
    assert GRENADES[62].loss(5.0, 10.0) == 1999 * 0.5
    assert GRENADES[62].loss(5.0, 50.0) == pytest.approx(1999 * 0.9)


def test_target_needs_more_than_its_health() -> None:
    target = Target(_bomb())
    assert _squares(target, (10.1, 0, 0), 10) == []
    assert _squares(target, (0, 11, 0), 10) == [100]  # The height does not count.
    assert _squares(target, (0, 3, 0), 10) == [4]
    target.lost = 1500
    assert not target.is_gone
    target.lost = 1500.1
    assert target.is_gone
    barrel = Target(_bomb(BARREL), lost=1499.9)
    assert not barrel.is_gone
    barrel.lost = 1500
    assert barrel.is_gone
    assert _squares(target, (0, 3, 0), 10) == []


def test_only_barrels_are_left_to_the_clients() -> None:
    tank, barrel = Target(_bomb()), Target(_bomb(BARREL))
    assert (tank.is_announced, barrel.is_announced) == (True, False)
    assert (tank.delay, barrel.delay) == (0.3, 0.2)
    assert (tank.explosive.power, tank.explosive.radius) == (2000, 10)


_NEEDS_GAME = pytest.mark.skipif(
    not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present"
)


@_NEEDS_GAME
@pytest.mark.parametrize(
    ("directory", "kinds"),
    [
        ("africa1_mp", {(ANIMATION, 1500, 2000, 10): 5, (ANIMATION, 3000, 150, 15): 1}),
        ("africa3_mp", {}),
        ("africa5_mp", {(ANIMATION, 1500, 2000, 10): 7}),
        ("arctic1_mp", {(ANIMATION, 1500, 2000, 10): 4}),
        ("normandy_mp", {(BARREL, 1000, 1500, 5): 29, (ANIMATION, 10000, 0, 0): 7}),
    ],
)
def test_bombs_of_real_maps(
    directory: str, kinds: dict[tuple[int, float, float, float], int]
) -> None:
    with GameFiles(GAME_DIR) as files:
        bombs = load_objects(MapModels(files, directory)).bombs
    found = [(bomb.kind, bomb.health, bomb.power, bomb.radius) for bomb in bombs]
    assert {kind: found.count(kind) for kind in found} == kinds


@_NEEDS_GAME
@pytest.mark.parametrize(
    ("directory", "entity", "place", "nearest", "farthest", "tolerance"),
    [
        ("africa1_mp", 48, (-14.994, 0.252, 35.175), 0.08, 19503.27, 0.03),
        ("africa1_mp", 45, (-20.071, 0.277, 16.344), 0.05, 15971.94, 0.03),
        ("africa1_mp", 46, (-36.177, 0.247, 38.212), 8.7, 1234.199, 0.01),
        ("africa1_mp", 46, (-28.871, 0.249, 38.547), 8.38, 2027.131, 0.01),
        ("normandy_mp", 235, (8.625, -0.228, 45.853), 3.1, 3.1, 0.1),
        ("normandy_mp", 247, (8.625, -0.228, 45.853), 9.44, 9.44, 0.1),
    ],
)
def test_distances_are_those_of_the_original(
    directory: str,
    entity: int,
    place: Vector,
    nearest: float,
    farthest: float,
    tolerance: float,
) -> None:
    with GameFiles(GAME_DIR) as files:
        bombs = load_objects(MapModels(files, directory)).bombs
    (bomb,) = [bomb for bomb in bombs if bomb.index + 32 == entity]
    squares = _squares(Target(bomb), place, 10)
    assert min(squares) == pytest.approx(nearest, abs=tolerance)
    assert max(squares) == pytest.approx(farthest, rel=0.001, abs=tolerance)


@_NEEDS_GAME
def test_grenade_reaches_the_recorded_barrels_past_each_other() -> None:
    place = (8.625, -0.228, 45.853)
    with GameFiles(GAME_DIR) as files:
        models = MapModels(files, "normandy_mp")
        walls, bombs = load_map(models), load_objects(models).bombs
    reached = {
        bomb.index + 32
        for bomb in bombs
        if (parts := Target(bomb).near(place, 10)) and _nearest(walls, place, parts) is not None
    }
    assert reached == {235, 236, 237, 247, 283}


@_NEEDS_GAME
def test_what_stops_shots_and_grenades_at_a_tank() -> None:
    """Recorded on Arctic3: a bullet flew past the edge of a tank where a grenade went off."""
    with GameFiles(GAME_DIR) as files:
        bombs = load_objects(MapModels(files, "arctic3_obj")).bombs
    (target,) = [Target(bomb) for bomb in bombs if bomb.index + 32 == 69]
    solids = Solids(None, [target])
    x, _, z = target.bomb.position
    angle = radians(143.1)
    along = (cos(angle), 0.0, sin(angle))

    def beside(side: float, height: float) -> Vector:
        return x - 6 * along[0] - side * along[2], height, z - 6 * along[2] + side * along[0]

    for start, meets in ((beside(1.1, 3.47), False), (beside(0, 2.87), True)):
        struck = solids.struck(start, along, 12)
        assert [(skin.armour, skin.cost) for _, skin, _ in struck] == [(300, 600)] * meets
        surface = solids.first_surface(start, along, 12)
        assert surface is not None
        assert surface.distance == pytest.approx(3.28, abs=0.03)
    for start in (beside(1.1, 3.6), beside(-1.1, 3.6)):
        grenade = Grenade.thrown(GRENADES[60], start, along, 15)
        while not grenade.advance(solids):
            pass
        reached = hypot(grenade.position[0] - start[0], grenade.position[2] - start[2])
        assert (reached, grenade.position[1]) == pytest.approx((2.99, 3.639), abs=0.03)
    target.lost = 1201
    assert not solids.struck(start, along, 12)
    assert solids.first_surface(start, along, 12) is None


@_NEEDS_GAME
def test_first_grenade_at_a_tank_is_not_enough() -> None:
    """Recorded: it takes 1499.8 and the material keeps 300 of it, so 1200 are not exceeded."""
    with GameFiles(GAME_DIR) as files:
        bombs = load_objects(MapModels(files, "arctic3_obj")).bombs
    (target,) = [Target(bomb) for bomb in bombs if bomb.index + 32 == 62]
    nearest = _nearest(None, (-26.69, 2.799, 85.929), target.near((-26.69, 2.799, 85.929), 5))
    assert nearest is not None
    assert target.bomb.health == 1200
    assert 1199 < 1500 * (1 - nearest[0] / 13.722) - nearest[1] <= 1200


@_NEEDS_GAME
@pytest.mark.parametrize(
    ("entity", "place", "expected"),
    [
        (74, (-20.84, 0.436, 34.764), [12.98]),
        (74, (-12.375, 0.363, 36.946), [5.94, 7.71, 452.12, 1137.22, 9858.53, 12335.5, 14145.82]),
    ],
)
def test_only_the_parts_within_the_radius_count(
    entity: int, place: Vector, expected: list[float]
) -> None:
    """Read on Africa1 with objectives: the tank there has eight parts."""
    with GameFiles(GAME_DIR) as files:
        bombs = load_objects(MapModels(files, "africa1_obj")).bombs
    (target,) = [Target(bomb) for bomb in bombs if bomb.index + 32 == entity]
    assert len(target.bomb.parts) == 8
    assert sorted(_squares(target, place, 5)) == pytest.approx(expected, rel=0.001, abs=0.05)


_WRECKS = [
    # Map, tank, seconds until its pieces lie still, their boxes, an explosion and its list there.
    (
        ("arctic3_obj", 62, 6.4, 6),
        ((-23.25, 2.211, 86.327), [4.19, 354.29, 410.15, 1218.72]),
    ),
    (("arctic3_obj", 60, 6.4, 6), ((-23.274, 1.937, 93.271), [21.24, 301.17])),
    # Its box 07 is not found, as there is no 06.
    (
        ("africa1_obj", 43, 8.04, 6),
        ((-15.228, 0.436, 4.388), [12.85, 18.26, 96.84, 98.25, 212.88]),
    ),
]


@_NEEDS_GAME
@pytest.mark.parametrize(("wreck", "recorded"), _WRECKS)
def test_wreck_widens_the_reach_once_its_pieces_lie_still(
    monkeypatch: pytest.MonkeyPatch,
    wreck: tuple[str, int, float, int],
    recorded: tuple[Vector, list[float]],
) -> None:
    (directory, entity, seconds, boxes), (place, expected) = wreck, recorded
    with GameFiles(GAME_DIR) as files:
        bombs = load_objects(MapModels(files, directory)).bombs
    (target,) = [Target(bomb) for bomb in bombs if bomb.index + 32 == entity]
    assert (target.bomb.wreck.after, len(target.bomb.wreck.parts)) == (seconds, boxes)
    now = 100.0
    monkeypatch.setattr(explosions, "monotonic", lambda: now)
    target.removed_at = now
    now += seconds - 0.1
    assert target.near(place, 5) == []
    assert target.body is None
    now += 0.2
    assert sorted(_squares(target, place, 5)) == pytest.approx(expected, rel=0.002, abs=0.05)


@_NEEDS_GAME
@pytest.mark.parametrize("damage", [None, b"5DS\0", b"\xff" * 40])
def test_wreck_without_a_good_animation(
    monkeypatch: pytest.MonkeyPatch, damage: bytes | None
) -> None:
    """Without the file nobody knows when it is there, so it is left out; a damaged one is refused."""
    read = GameFiles.read

    def changed(files: GameFiles, name: str) -> bytes:
        if not name.endswith(".5ds"):
            return read(files, name)
        if damage is None:
            raise FileNotFoundError(name)
        return damage

    monkeypatch.setattr(GameFiles, "read", changed)
    with GameFiles(GAME_DIR) as files:
        models = MapModels(files, "arctic3_obj")
        if damage is None:
            assert not any(bomb.wreck.parts for bomb in load_objects(models).bombs)
        else:
            with pytest.raises(ValueError, match="not an animation|invalid map files"):
                load_objects(models)


@_NEEDS_GAME
def test_wreck_stops_grenades_but_no_bullets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Recorded on Arctic3, 7 to 15 s after the end of the tank."""
    with GameFiles(GAME_DIR) as files:
        bombs = load_objects(MapModels(files, "arctic3_obj")).bombs
    (target,) = [Target(bomb, removed_at=0.0) for bomb in bombs if bomb.index + 32 == 60]
    start, along = (-27.4304, 2.684, 87.88), (0.08712, 0.02889, 0.99578)
    solids = Solids(None, [target])
    monkeypatch.setattr(explosions, "monotonic", lambda: 15.0)
    grenade = Grenade.thrown(GRENADES[60], start, along, 15)
    while not grenade.advance(solids):
        assert not grenade.is_lost
    assert grenade.position == pytest.approx((-27.062, 2.809, 90.777), abs=0.25)
    assert solids.power_lost(start, along, 10) == 0
    monkeypatch.setattr(explosions, "monotonic", lambda: 6.0)
    assert solids.first_surface(start, along, 10) is None


@_NEEDS_GAME
def test_doors_of_a_house_stretch_the_radius_as_recorded() -> None:
    place = (8.625, -0.228, 45.853)
    with GameFiles(GAME_DIR) as files:
        doors = load_objects(MapModels(files, "normandy_mp")).doors
    squares = sorted(door.distance_squared(place) for door in doors if door.is_near(place, 10))
    assert len(squares) == 25
    assert squares[0] == pytest.approx(21.4, abs=0.1)
    assert squares[-1] == pytest.approx(234.252, abs=0.1)


def _wall(normal: float) -> GameMap:
    corner: Vector = (2.5, -9.0, -9.0)
    walls = GameMap()
    wall = _Triangle(corner, (0, 40.0, 0), (0, 0, 40.0), (normal, 0, 0), False, 1500, 0)
    walls.add(wall, [corner, (2.5, 31.0, -9.0), (2.5, -9.0, 31.0)])
    return walls


def test_only_the_front_of_a_wall_shelters() -> None:
    """The player at (8.65, 0.59, 53.99) died behind the back of a wall on Normandy."""
    target, place, feet = Target(_bomb(at=(5.0, 0.0, 0.0))), (0.0, 0.0, 0.0), (5.0, 0.0, 0.0)
    near = target.near(place, 10)
    faces = {normal: _wall(normal) for normal in (1.0, -1.0)}
    seen = {n: _nearest(walls, place, near) for n, walls in faces.items()}
    assert sorted(seen.values(), key=str) == [(16.0, 0.0), None]
    for normal, walls in faces.items():
        assert is_open(walls, place, feet) is (seen[normal] is not None)
        assert is_open(walls, (3.0, 0.0, 0.0), feet)
    assert _nearest(None, place, near) == (16, 0)


@_NEEDS_GAME
def test_explosion_in_the_cellar_reaches_the_recorded_players() -> None:
    place = (8.625, -0.228, 45.853)
    with GameFiles(GAME_DIR) as files:
        walls = load_map(MapModels(files, "normandy_mp"))
    assert is_open(walls, place, (8.65, -0.3, 53.99))
    assert not is_open(walls, place, (13.95, -0.3, 48.0))


def test_a_thing_without_size_is_damage() -> None:
    flat = Place((0.0, 0.0, 0.0), _NO_TURN, (1.0, 0.0, 1.0))
    with pytest.raises(ValueError, match="invalid map files in here"), damage_reported("here"):
        GameMap().add_box((flat,), (-1, -1, -1), (1, 1, 1))
