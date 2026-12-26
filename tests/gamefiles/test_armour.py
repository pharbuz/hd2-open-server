"""The hidden models that tell what protects a car."""

from __future__ import annotations

from pathlib import Path
from struct import pack

import pytest
from test_game_map import _mesh, _model, _node

from archives import write_archive
from conftest import GAME_DIR
from hd2server.gamefiles.armour import Armour, read_armour, read_thresholds
from hd2server.gamefiles.dta import ISD0_KEYS
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.scene import Vector


def _plate(name: str, properties: str, position: Vector) -> bytes:
    mesh = _mesh(name, position)
    old = bytes([len(name)]) + name.encode() + b"\0"
    assert mesh.count(old) == 1
    return mesh.replace(old, old[:-1] + bytes([len(properties)]) + properties.encode())


def _materials(*thresholds: int) -> bytes:
    return b"".join(pack("<40sI212x", b"m", threshold) for threshold in thresholds)


def _read(directory: Path, *hidden: bytes, name: str = "la_car") -> Armour | None:
    empty = {
        "MISSIONS\\SMALL_MP\\scene.4ds": _model(_node("a", (0, 0, 0))),
        "MISSIONS\\SMALL_MP\\scene2.bin": bytes(6),
    }
    car = _model(
        _node("DWHL00", (1, 0.5, 2)),
        _mesh("WHL00", (0, 0, 0), 1),
        _node("BODYCOLB00", (0, 1, 3), body=pack("<8f", -1, -1, -1, 0, 1, 1, 1, 0)),
    )
    models = {"MODELS\\la_car.4ds": car, "MODELS\\la_boat.4ds": car}
    if hidden:
        models["MODELS\\dmla_car.4ds"] = _model(*hidden)
    write_archive(directory / "Missions.dta", empty, *ISD0_KEYS["missions.dta"])
    write_archive(directory / "Models.dta", models, *ISD0_KEYS["models.dta"])
    table = {"TABLES\\hdmaterials.def": _materials(0, 150, 300)}
    write_archive(directory / "Others.dta", table, *ISD0_KEYS["others.dta"])
    with GameFiles(directory) as files:
        return read_armour(MapModels(files, "small_mp"), name)


def test_small_car(tmp_path: Path) -> None:
    armour = _read(
        tmp_path,
        _plate("D_ZONE00", "HP1000,matid1", (0, 0, 5)),
        _plate("EXPL_D00", "EXPL10,PARTID75", (0, 0, 4)),
        _plate("d_zone01", "HP200matid2\r\n", (0, 0, 3)),
        _plate("EXPL_D01", "HP100,matid2", (0, 0, 2)),
        _plate("SEAT02", "", (0, 0, 1)),
        _node("SEAT03", (0, 0, 0)),
        _plate("D_ZONE02", "\r\n", (0, 0, 6)),  # Without settings it protects nothing.
    )
    assert armour is not None
    # The last in the file is the first for the program.
    assert [(p.health, p.threshold, p.middle({})) for p in armour.plates] == [
        (200, 300, (0, 0, 3)),
        (1000, 150, (0, 0, 5)),
    ]
    assert [charge.delay for charge in armour.charges] == [0, 10]
    assert list(armour.seats) == [2]  # The other one is only a box.
    assert armour.bodies == ((0, 1, 3),)
    (wheel,) = armour.wheels
    assert wheel.hub == (1, 0.5, 2)
    # The square of two triangles, met from both sides, missed beside it.
    shape = armour.plates[1].shape
    assert len(shape.faces) == 2
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = shape.faces[0]
    x, y, z = (ax + bx + cx) / 3, (ay + by + cy) / 3, (az + bz + cz) / 3
    normal: Vector = max(
        ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        key=lambda way: shape.distance((x - way[0], y - way[1], z - way[2]), way, {}) is not None,
    )
    for side in (1, -1):
        way = (side * normal[0], side * normal[1], side * normal[2])
        start = (x - way[0], y - way[1], z - way[2])
        assert shape.distance(start, way, {}) == pytest.approx(1)
        assert shape.distance((start[0] + 9, start[1] + 9, start[2] + 9), way, {}) is None
        assert shape.distance(start, (-way[0], -way[1], -way[2]), {}) is None


def test_car_without_data_and_with_damaged_data(tmp_path: Path) -> None:
    for number, (name, hidden, problem) in enumerate(
        (
            ("la_boat", (_plate("D_ZONE00", "HP1,matid1", (0, 0, 0)),), None),
            ("la_ship", (_plate("D_ZONE00", "HP1,matid1", (0, 0, 0)),), None),
            ("la_car", (), None),
            ("la_car", (_plate("SEAT00", "", (0, 0, 0)),), None),
            ("la_car", (_plate("D_ZONE00", "matid1", (0, 0, 0)),), ValueError),
            ("la_car", (_plate("D_ZONE00", "HP1,matid9", (0, 0, 0)),), IndexError),
        )
    ):
        directory = tmp_path / str(number)
        directory.mkdir()
        if problem is None:
            assert _read(directory, *hidden, name=name) is None
        else:
            with pytest.raises(problem):
                _read(directory, *hidden, name=name)


def test_thresholds() -> None:
    assert read_thresholds(_materials(5, 150) + b"rest") == (5, 150)


@pytest.mark.skipif(not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present")
def test_cars_of_the_game() -> None:
    """The plates as the debugger showed them in the original server."""
    with GameFiles(GAME_DIR) as files:
        cars = load_objects(MapModels(files, "Africa5_mp")).cars
        others = load_objects(MapModels(files, "Normandy3_mp")).cars
    truck = cars["opelflak01"].armour
    assert truck is not None
    assert [plate.health for plate in truck.plates] == [
        *(200, 200, 2200, 2200, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 200),
        *(2200, 2000, 2200, 2000, 1000),
    ]
    assert [plate.threshold for plate in truck.plates[:8]] == [0, 0, 150, 150, 150, 300, 100, 300]
    assert [charge.delay for charge in truck.charges] == [10, 0, 0]
    assert sorted(truck.seats) == [0, 1, 2, 3]
    assert (len(truck.wheels), len(truck.bodies)) == (4, 4)
    tiger = cars["la_tiger_1"].armour
    assert tiger is not None and len(tiger.plates) == 19 and not tiger.seats
    assert all(car.armour is not None for car in others.values())
