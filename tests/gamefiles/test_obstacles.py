"""Shots and grenades at things on the maps as the original server let them end (2026-12-25)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from functools import cache
from math import dist

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_objects import ActorType, MapObjects, load_objects
from hd2server.gamefiles.obstacles import BARREL
from hd2server.gamefiles.scene import Model, Vector
from hd2server.session.explosions import GRENADES, Grenade, Target
from hd2server.session.solids import Solids

pytestmark = pytest.mark.skipif(
    not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present"
)


@cache
def _objects(directory: str) -> MapObjects:
    with GameFiles(GAME_DIR) as files:
        return load_objects(MapModels(files, directory))


@pytest.fixture(autouse=True, scope="module")
def _forget_the_maps() -> Iterator[None]:
    yield
    _objects.cache_clear()


def _solids(directory: str) -> Solids:
    objects = _objects(directory)
    return Solids(None, [Target(bomb) for bomb in objects.bombs], objects.obstacles)


@pytest.mark.parametrize(
    ("directory", "start", "along", "lost"),
    [
        # A gun of Normandy: through its shield, and only through what the gunner sees.
        ("normandy_mp", (-16.067, 13.5, 55.927), (-0.9381, 0.0576, -0.3415), 120),
        ("normandy_mp", (-23.584, 13.5, 55.927), (0.9388, 0.0428, -0.3417), 0),
        # The sight of that gun hangs on the gun itself.
        ("normandy_mp", (-15.826, 13.5, 54.559), (-0.9983, 0.0576, 0.0), 120),
        # An MG 42 of Africa1: past its sight only, then also through its barrel.
        ("africa1_obj", (61.997, 0.484, 74.465), (0.0, 0.1926, -0.9813), 0),
        ("africa1_obj", (61.997, 0.445, 66.465), (0.0, 0.2016, 0.9795), 120),
        # The place of a charge, and boxes of ammunition with many parts in the line.
        ("africa1_obj", (-17.436, 0.399, 16.532), (-0.9811, 0.1937, 0.0), 120),
        ("africa1_obj", (17.723, 4.462, 74.231), (0.707, 0.0182, -0.707), 90),
        ("africa1_obj", (95.966, 0.415, -89.035), (0.0, 0.0323, 0.9995), 90),
        # A barrel, and ladders of three materials.
        ("normandy_mp", (-82.905, -4.678, 80.189), (-0.4406, 0.4726, -0.7632), 120),
        ("normandy_mp", (-80.209, -4.387, 61.813), (0.0, -0.0764, -0.9971), 120),
        ("africa5_mp", (102.304, -0.011, -16.197), (-0.6972, 0.1666, -0.6972), 0),
        ("africa5_mp", (62.345, 10.125, 96.211), (0.0, -0.1224, -0.9925), 0),
    ],
)
def test_what_a_bullet_loses_to_a_thing(
    directory: str, start: Vector, along: Vector, lost: float
) -> None:
    assert _solids(directory).power_lost(start, along, 8) == lost


@pytest.mark.parametrize(
    ("directory", "hand", "aim", "place", "tolerance"),
    [
        (
            "normandy_mp",
            (-16.067, 13.5, 55.927),
            (-0.9326, 0.1225, -0.3394),
            (-17.46, 13.84, 55.42),
            0.1,
        ),
        (
            "normandy_mp",
            (-16.067, 13.9, 55.927),
            (-0.9367, -0.0797, -0.3409),
            (-17.47, 13.94, 55.42),
            0.1,
        ),
        (
            "normandy_mp",
            (-15.826, 13.9, 54.559),
            (-0.9996, -0.0282, 0.0),
            (-17.86, 14.04, 54.55),
            0.1,
        ),
        (
            "normandy_mp",
            (-82.905, -4.678, 80.189),
            (-0.4387, 0.4798, -0.7598),
            (-84.64, -2.73, 77.1),
            0.5,
        ),
        (
            "normandy_mp",
            (-2.941, 1.912, 54.352),
            (0.486, -0.2353, -0.8417),
            (-0.76, 0.71, 50.58),
            0.5,
        ),
        (
            "normandy_mp",
            (-82.014, -4.678, 61.437),
            (0.4999, -0.0191, -0.8659),
            (-79.91, -4.87, 58.05),
            0.5,
        ),
        ("africa1_obj", (95.694, 0.371, -89.023), (0.0, 0.0981, 0.9952), (95.75, 0.68, -85.1), 0.5),
        (
            "africa1_obj",
            (39.755, 0.725, -68.988),
            (0.9999, 0.0159, 0.0),
            (43.74, 0.68, -69.11),
            0.5,
        ),
        (
            "africa1_obj",
            (100.728, 0.525, -87.076),
            (-0.7054, 0.0695, 0.7054),
            (97.84, 0.71, -84.36),
            0.5,
        ),
        ("africa1_obj", (15.735, 4.774, 70.921), (0.9999, 0.0154, 0.0), (19.68, 4.73, 70.84), 0.5),
        (
            "africa1_obj",
            (57.535, 0.834, -41.413),
            (0.0, 0.0343, -0.9994),
            (57.53, 0.98, -44.4),
            0.1,
        ),
        (
            "africa1_obj",
            (16.212, 1.852, -42.526),
            (0.0, -0.2344, 0.9721),
            (16.39, 0.71, -38.42),
            0.5,
        ),
    ],
)
def test_grenades_go_off_at_the_box_around_a_thing(
    directory: str, hand: Vector, aim: Vector, place: Vector, tolerance: float
) -> None:
    grenade = Grenade.thrown(GRENADES[60], hand, aim, 15)
    solids = _solids(directory)
    while not grenade.advance(solids):
        assert not grenade.is_lost
    assert dist(grenade.position, place) < tolerance


def test_grenades_pass_the_place_of_a_charge() -> None:
    objects = _objects("africa1_obj")
    charges = [it for it in objects.obstacles if objects.actors[it.index].kind == ActorType.CHARGE]
    assert charges
    for charge in charges:
        x, y, z = objects.places[objects.actors[charge.index].name].place.position
        for start, along in (((x - 2, y, z), (1.0, 0.0, 0.0)), ((x, y, z - 2), (0.0, 0.0, 1.0))):
            assert charge.body.first_surface(start, along, 4) is None


def test_barrel_without_health_only_stands_in_the_way() -> None:
    objects = _objects("africa1_obj")
    assert not [bomb for bomb in objects.bombs if bomb.kind == BARREL]
    (barrel,) = [it for it in objects.obstacles if objects.actors[it.index].kind == BARREL]
    assert len(barrel.skins) == 2  # Its body names no material, its lid number 31.
    assert (50, 120) in [(skin.armour, skin.cost) for skin in barrel.skins]


def test_material_of_a_barrel() -> None:
    barrels = [bomb for bomb in _objects("normandy_mp").bombs if bomb.kind == BARREL]
    assert len(barrels) == 29
    for barrel in barrels:
        assert [(skin.armour, skin.cost) for skin in barrel.skins] == [(50, 120)]
        assert [part.armour for part in barrel.parts] == [50]


@pytest.mark.parametrize(
    ("directory", "old", "new"),
    [
        ("normandy_mp", b"matid11", b"matid99"),  # A material that the table does not have.
        ("africa5_mp", b"matid75", b"matid99"),
    ],
)
def test_ladder_of_an_unknown_material_is_refused(
    monkeypatch: pytest.MonkeyPatch, directory: str, old: bytes, new: bytes
) -> None:
    read = GameFiles.read

    def changed(files: GameFiles, name: str) -> bytes:
        data = read(files, name)
        return data.replace(old, new) if name.lower().endswith(".4ds") else data

    monkeypatch.setattr(GameFiles, "read", changed)
    with GameFiles(GAME_DIR) as files, pytest.raises(ValueError, match="no material 99"):
        load_objects(MapModels(files, directory))


def test_model_with_a_missing_corner_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    read = MapModels.with_faces

    def broken(models: MapModels, name: str) -> Model | None:
        model = read(models, name)
        if model is not None and name == "m_n1_zebr3":
            model.nodes[0] = replace(model.nodes[0], faces=[(0, 1, 9999)])
        return model

    monkeypatch.setattr(MapModels, "with_faces", broken)
    with GameFiles(GAME_DIR) as files, pytest.raises(ValueError, match="invalid map files"):
        load_objects(MapModels(files, "normandy_mp"))
