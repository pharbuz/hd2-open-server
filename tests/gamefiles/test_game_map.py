"""What stops a shot: the reader of the game's map files and the way of a shot through a map.

The small map is made up here; no game data are part of the tests.
"""

from __future__ import annotations

from math import hypot, inf, nan, sqrt
from pathlib import Path
from struct import pack

import pytest

from archives import write_archive
from conftest import GAME_DIR
from hd2server.gamefiles.dta import ISD0_KEYS, ISD1_KEYS
from hd2server.gamefiles.game_map import (
    GameFiles,
    GameMap,
    Grid,
    MapModels,
    _read_round,
    _Triangle,
    load_map,
    read_costs,
)
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.scene import Model, Vector, read_scene
from hd2server.session.maps import AFRICA1, playable

_HALF = sqrt(0.5)
_ONE = (0.0, 0.0, 0.0, 1.0)  # No rotation, as x, y, z, w.
_SQUARE = ((0.0, 0.0, 0.0), (0.0, 2.0, 0.0), (0.0, 2.0, 2.0), (0.0, 0.0, 2.0))
_IDENTITY = (1.0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)


def _text(text: str) -> bytes:
    return bytes([len(text)]) + text.encode("cp1250")


def _node(
    name: str,
    position: Vector,
    rotation: tuple[float, ...] = _ONE,
    scale: Vector = (1, 1, 1),
    parent: int = 0,
    body: bytes = bytes(32),
    kind: bytes = b"\x06",
    properties: str = "",
) -> bytes:
    place = pack("<11f", *position, *rotation, *scale, 0)
    return kind + pack("<H", parent) + place + b"\0" + _text(name) + _text(properties) + body


def _mesh(name: str, position: Vector, parent: int = 0, instance: int = 0) -> bytes:
    if instance:
        body = pack("<H", instance)
    else:
        points = b"".join(pack("<8f", *point, 0, 0, 0, 0, 0) for point in _SQUARE)
        faces = pack("<BH6HH", 1, 2, 0, 1, 2, 0, 2, 3, 0)
        body = pack("<HBfIH", 0, 1, 0, 0, len(_SQUARE)) + points + faces
    return _node(name, position, parent=parent, body=body, kind=b"\x01\x00\x00\x00")


def _model(*nodes: bytes) -> bytes:
    plain = pack("<I18f", 0, *[0.0] * 18) + _text("")
    shiny = pack("<I18f", 0x4008 << 16, *[0.0] * 18) + bytes(4) + _text("e") + _text("d")
    return (
        b"4DS\0"
        + pack("<H8xH", 41, 2)
        + plain
        + shiny
        + _text("alpha")
        + pack("<H", len(nodes))
        + b"".join(nodes)
        + b"\0"
    )


def _chunk(number: int, data: bytes) -> bytes:
    return pack("<HI", number, 6 + len(data)) + data


def _scene_object(
    name: str,
    position: Vector,
    rotation: tuple[float, ...],
    parent: str,
    model: str = "hut",
    scale: Vector = (1, 1, 1),
) -> bytes:
    x, y, z, w = rotation
    return _chunk(
        0x4010,
        _chunk(0x10, name.encode() + b"\0")
        + _chunk(0x2C, pack("<3f", *position))
        + _chunk(0x22, pack("<4f", w, x, y, z))
        + _chunk(0x2D, pack("<3f", *scale))
        + _chunk(0x4020, _chunk(0x10, parent.encode() + b"\0"))
        + _chunk(0x2012, model.encode() + b"\0"),
    )


def _face(
    link: int, material: int, plane: tuple[float, ...], corners: tuple[int, ...], flags: int = 0
) -> bytes:
    a, b, c = corners
    return pack("<4B6H4f", 1, 0, flags, material, a, link, b, link, c, link, *plane)


def _collision(names: list[str], faces: list[bytes], box: bytes, turned: bytes) -> bytes:
    texts = [pack("<I", 1) + name.encode() + b"\0" for name in names]
    offsets, at = [], 24 + 4 * len(names)
    for text in texts:
        offsets.append(at)
        at += len(text)
    pairs = [len(faces), 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0]
    grid = (
        pack("<6f2If", -50, -60, 50, 60, 0, 0, 1, 1, 30.0) + bytes(12) + pack("<I", 1) + bytes(20)
    )
    grid += pack("<12I", *pairs) + bytes(44) + bytes(4 * 6) + bytes(16)
    head = b"GifC" + pack("<3I8x", 0x10005, at, len(names))
    links = pack(f"<{len(names)}I", *offsets) + b"".join(texts)
    plain = pack("<4BI6f", 0x81, 0, 0, 1, 0, 0, 0, -41, 1, 2, -40)
    pole = pack("<4BI3f12x", 0x84, 0, 0x10, 2, 0, -30, -20, 1)
    bush = pack("<4BI6f", 0x82, 0, 0, 1, 0, 2, 0, -20, 1, -20, 1)
    return head + links + grid + b"".join(faces) + plain + box + pole + turned + bush


def _materials(*costs: int) -> bytes:
    return b"".join(pack("<32s3Ii208x", b"m", 0, 0, 0, cost) for cost in costs)


def _write_game(directory: Path, scene_end: bytes = b"") -> None:
    """A wall at x = 10, a canvas at x = 20, a hut's wall at z = 30 and three boxes, a pole and a bush."""
    turned = (0.0, _HALF, 0.0, _HALF)
    scene = _model(
        _node("group", (10, 0, 0)),
        _mesh("Wall", (0, 0, 0), parent=1),
        _mesh("canvas", (20, 0, 0), instance=2),
        _node("sector", (0, 0, 0), turned),
    )
    corners = (0, 1, 2), (0, 2, 3)
    faces = [_face(0, 1, (1, 0, 0, -10), three) for three in corners]
    faces += [_face(1, 2, (1, 0, 0, -20), three, flags=0x14) for three in corners]
    # The hut stands turned by the sector alone: its wall runs along x.
    faces += [_face(2, 1, (0, 0, 1, -30), three) for three in corners]
    faces.append(_face(3, 1, (0, 0, 1, 0), corners[0]))
    moved = (*_IDENTITY[:12], 40.0, 0.0, 0.0, 1.0)
    back = (*_IDENTITY[:12], -40.0, 0.0, 0.0, 1.0)
    box = pack("<4BI24x4f4f16f16f", 0x80, 0, 0, 3, 0, 0, 0, 0, 0, 1, 2, 2, 0, *moved, *back)
    high = (*_IDENTITY[:12], 0.0, 50.0, 0.0, 1.0)
    low = (*_IDENTITY[:12], 0.0, -50.0, 0.0, 1.0)
    second = pack("<4BI3f3f16f16f", 0x83, 0, 0x10, 2, 0, 0, 0, 0, 1, 1, 1, *high, *low)
    files = {
        "MISSIONS\\SMALL_MP\\tree.klz": _collision(
            ["wall", "canvas", "Hut1.wall", "nobody"], faces, box, second.ljust(160, b"\0")
        ),
        "MISSIONS\\SMALL_MP\\SCENE.4ds": scene,
        "MISSIONS\\SMALL_MP\\scene2.bin": bytes(6)
        + _chunk(1, b"note")
        + _chunk(0x4000, _scene_object("hut1", (5, 0, 30), _ONE, "sector"))
        + scene_end,
        "TABLES\\hdmaterials.def": _materials(0, 100, 40, -1),
    }
    write_archive(directory / "Missions.dta", files, *ISD0_KEYS["missions.dta"])
    hut = {"MODELS\\hut.4ds": _model(_mesh("wall", (0, 0, 0)))}
    write_archive(directory / "Models.dta", hut, *ISD0_KEYS["models.dta"])


@pytest.fixture(name="small")
def _small(tmp_path: Path) -> GameMap:
    _write_game(tmp_path)
    with GameFiles(tmp_path) as files:
        return load_map(MapModels(files, "small_mp"))


def test_map_is_read(small: GameMap) -> None:
    assert (len(small.triangles), len(small.boxes), small.lost) == (6, 3, 1)
    assert len(small.rounds) == 2
    assert small.triangles[0].corner == (10, 0, 0)
    corners = [thing.corner for thing in small.triangles[4:]]
    assert corners == [pytest.approx((5, 0, 30))] * 2


@pytest.mark.parametrize(
    ("origin", "direction", "length", "lost"),
    [
        ((0, 1, 0.5), (1, 0, 0), 9.9, 0),  # Not there yet.
        ((0, 1, 0.5), (1, 0, 0), 10.1, 100),
        ((0, 1, 1), (1, 0, 0), 10.1, 100),  # The common edge of both triangles counts once.
        ((0, 1, 0.5), (1, 0, 0), 25, 140),  # The wall and the canvas.
        ((15, 1, 0.5), (-1, 0, 0), 14, 0),  # Out of the wall costs nothing.
        ((25, 1, 0.5), (-1, 0, 0), 24, 40),  # The canvas has two sides.
        ((0, 1, 0.5), (1, 0, 0), 41, inf),  # The box takes everything.
        ((40.5, 1, 0.5), (1, 0, 0), 9, 0),  # From inside the box.
        ((0, 3, 0.5), (1, 0, 0), 50, 0),  # Above everything.
        ((50, 1, 0.5), (-1, 0, 0), 5, 0),  # The box is behind the target.
        ((0.5, 60, 0.5), (0, -1, 0), 20, 40),  # Straight down on the other box.
        ((1.5, 60, 0.5), (0, -1, 0), 20, 0),  # Beside it.
        ((0.5, 1, 0), (0, 0, -1), 39.9, 0),  # Before the straight box,
        ((0.5, 1, 0), (0, 0, -1), 50, 100),  # through it.
        ((1.5, 1, 0), (0, 0, -1), 50, 0),
        ((-20, 1, -30), (0, 0, 1), 7.9, 0),  # The bush has a radius of two metres.
        ((-20, 1, -30), (0, 0, 1), 8.1, 100),
        ((-20, 2.9, -30), (0, 0, 1), 20, 100),
        ((-20, 3.1, -30), (0, 0, 1), 20, 0),  # Over it.
        ((-20, 1, -20), (0, 0, 1), 20, 0),  # From inside.
        ((-20, 1, -10), (0, 0, 1), 20, 0),  # Away from it.
        ((-30, 1, -30), (0, 0, 1), 20, 40),
        ((-30, 90, -30), (0, 0, 1), 20, 40),  # The pole has no end,
        ((-28.9, 1, -30), (0, 0, 1), 20, 0),
        ((-30, 90, -20), (0, -1, 0), 200, 0),  # and none to fall on.
    ],
)
def test_way_of_a_shot(
    small: GameMap, origin: Vector, direction: Vector, length: float, lost: float
) -> None:
    assert small.power_lost(origin, direction, length) == lost
    assert small.is_free(origin, direction, length) == (not lost)


@pytest.mark.parametrize(
    ("origin", "direction", "length", "is_clear"),
    [
        ((0, 1, 0.5), (1, 0, 0), 9.9, True),
        ((0, 1, 0.5), (1, 0, 0), 10.1, False),
        ((15, 1, 0.5), (1, 0, 0), 10, True),  # Through the canvas, which has the flag for it.
        ((15, 1, 0.5), (1, 0, 0), 26, False),  # The box behind it has not,
        ((0.5, 60, 0.5), (0, -1, 0), 20, True),  # the other one has.
        ((15, 1, 0.5), (-1, 0, 0), 14, True),  # Out of the wall.
        ((-20, 1, -30), (0, 0, 1), 20, False),  # The bush hides,
        ((-30, 1, -30), (0, 0, 1), 20, True),  # the pole has the flag.
    ],
)
def test_what_a_look_goes_through(
    small: GameMap, origin: Vector, direction: Vector, length: float, is_clear: bool
) -> None:
    assert small.is_clear(origin, direction, length) == is_clear


@pytest.mark.parametrize("radius", [0.0, -1.0, nan])
def test_round_thing_without_size_is_refused(radius: float) -> None:
    for record in (
        pack("<4BI6f", 0x82, 0, 0, 0, 0, radius, 0, 0, 0, 0, 1),
        pack("<4BI3f12x", 0x84, 0, 0, 0, 0, 0, 0, radius),
    ):
        with pytest.raises(ValueError, match="no size"):
            _read_round(GameMap(), record, 0, (0.0,))


def test_surface_of_round_things(small: GameMap) -> None:
    bush = small.first_surface((-21, 1, -30), (0, 0, 1), 20)
    assert bush is not None and bush.distance == pytest.approx(10 - sqrt(3))
    assert bush.normal == pytest.approx((-0.5, 0, -sqrt(3) / 2))
    pole = small.first_surface((-40, 5, -20), (0.6, 0.8, 0), 20)
    assert pole is not None and pole.distance == pytest.approx(15)
    assert pole.normal == pytest.approx((-1, 0, 0))


def test_wall_of_an_object_with_its_own_model(small: GameMap) -> None:
    ways = [small.power_lost((x, 1, 20), (0, 0, 1), 15) for x in (4.0, 4.5, 5.5, 6.0)]
    assert sorted(ways) == [0, 0, 100, 100]
    assert small.power_lost((4.5, 1, 35), (0, 0, -1), 15) == 0


def test_long_shot_across_cells(small: GameMap) -> None:
    way = (40.0, 0.0, 50.0)
    direction = (way[0] / hypot(*way), 0.0, way[2] / hypot(*way))
    start = (10.0 - 2 * way[0], 1.0, 0.5 - 2 * way[2])
    assert small.power_lost(start, direction, 2.2 * hypot(*way)) == 100


@pytest.mark.parametrize("place", [1e9, inf, nan])
def test_thing_out_of_bounds_is_refused(small: GameMap, place: float) -> None:
    with pytest.raises(ValueError, match="out of bounds"):
        small.add(small.boxes[0], [(0, 0, 0), (place, 0, 0)])


def test_common_edge_with_unequal_distances() -> None:
    game_map = GameMap()
    for x in (5.0004999, 5.0005001):
        corners = [(x, -1.0, -1.0), (x, 3.0, -1.0), (x, -1.0, 3.0)]
        triangle = _Triangle(corners[0], (0, 4, 0), (0, 0, 4), (1, 0, 0), False, 260, 7)
        game_map.add(triangle, corners)
    assert game_map.power_lost((0, 0, 0), (1, 0, 0), 9) == 260


def test_costs() -> None:
    assert read_costs(_materials(0, 260, -1)) == (0, 260, inf)


def test_damaged_files_are_refused(tmp_path: Path) -> None:
    _write_game(tmp_path, scene_end=b"\0\0\1\0\0\0")
    with GameFiles(tmp_path) as files:
        with pytest.raises(ValueError, match="scene chunk"):
            load_map(MapModels(files, "small_mp"))
        with pytest.raises(FileNotFoundError):
            load_map(MapModels(files, "other_mp"))
    for data in (b"", b"4DS\0\x1d\0" + bytes(20), _model(_node("a", (0, 0, 0), parent=1))):
        with pytest.raises(ValueError, match="4DS model|before its parent"):
            Model(data)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_real_map() -> None:
    with GameFiles(GAME_DIR) as files:
        africa = load_map(MapModels(files, "africa1_mp"))
    assert (len(africa.triangles), len(africa.boxes), africa.lost) == (18252, 458, 0)
    assert africa.grid.count[0] > 1 and africa.grid.count[1] > 1
    # Every known start position stands on the ground.
    for spawn in AFRICA1.spawns:
        x, y, z = AFRICA1.geometry.position(spawn.x, spawn.y, spawn.z)
        assert africa.power_lost((x, y + 1, z), (0, -1, 0), 0.9) == 0
        assert africa.power_lost((x, y + 1, z), (0, -1, 0), 1.1) == inf
    # What the original server took from shots of a Bren (550) on 2026-12-22.
    for origin, direction, lost in (
        ((13.8, 3.1, 4.8), (0.9, 0.0, 0.4359), 260.0),  # A crate.
        ((114.9, 1.2, 12.1), (-1.0, 0.0, 0.0), 350.0),  # A thin wall.
    ):
        assert africa.power_lost(origin, direction, 3.0) == lost


def test_cells_of_the_grid() -> None:
    grid = Grid.over((-50, -60), (50, 60), 30)
    assert grid == Grid((-50, -60), (100 / 3, 30), (3, 4))
    assert grid.cell((-49, 5, -59)) == (0, 0)
    assert grid.cell((0, 0, 59)) == (3, 1)  # The row comes first.
    assert grid.cell((-900, 0, 900)) == (3, 0)
    assert Grid().cell((7, 7, -7)) == (0, 0)
    assert Grid.over((0, 0), (5, 5), 30).count == (1, 1)
    for low, high, size in (((0, 0), (0, 5), 30), ((0, 0), (5, 5), 0), ((0, 0), (inf, 5), 30)):
        with pytest.raises(ValueError, match="out of bounds"):
            Grid.over(low, high, size)


def test_a_thing_grows_with_its_parent() -> None:
    quarter = (
        0.0,
        sqrt(0.5),
        0.0,
        sqrt(0.5),
    )  # Around the height: its x lies along the parent's z.
    scene = bytes(6) + _chunk(
        0x4000,
        _scene_object("outer", (0, 0, 0), _ONE, "", scale=(2, 3, 5))
        + _scene_object("inner", (0, 0, 0), quarter, "outer", scale=(1, 1, 4)),
    )
    found = read_scene(scene, {}, {})
    assert found["outer"].place.scale == pytest.approx((2, 3, 5))
    assert found["inner"].place.scale == pytest.approx((5, 3, 8))


def test_files_of_sabre_squadron_come_first(tmp_path: Path) -> None:
    names = {"missions.dta": b"base", "sabresquadron.dta": b"add-on", "patchx01.dta": None}
    for name, content in names.items():
        files = {"other.txt": b""} if content is None else {"both.txt": content}
        write_archive(tmp_path / name, files, *(ISD0_KEYS | ISD1_KEYS)[name])
    with GameFiles(tmp_path) as base, GameFiles(tmp_path, sabre=True) as sabre:
        assert (base.read("both.txt"), sabre.read("BOTH.txt")) == (b"base", b"add-on")
    (tmp_path / "patchx01.dta").unlink()
    with pytest.raises(FileNotFoundError, match="patchx01"):
        GameFiles(tmp_path, sabre=True)


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="no Sabre Squadron")
def test_the_size_of_poland() -> None:
    """A lamp there is large by itself and stands in something small."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "london_mp")), "london_mp")
    geometry = points.geometry
    # Where the original server let a player begin on 2026-12-25.
    assert any(
        geometry.position(s.x, s.y, s.z) == pytest.approx((10.20, 10.51, 23.90), abs=0.02)
        for s in points.spawns
    )
