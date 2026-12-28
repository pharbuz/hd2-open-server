"""The things on a map: the reader of the game's files and the messages made from them.

The small map is made up here; no game data are part of the tests. The numbers of the real maps
are those that the original server sent (captures/original-maps-2026-12-22/*.log).
"""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from math import pi, sqrt
from pathlib import Path
from struct import pack

import pytest
from test_game_map import _ONE, _chunk, _materials, _mesh, _model, _node, _scene_object
from test_human_store import person

from archives import write_archive
from conftest import GAME_DIR
from hd2server.bits import BitWriter
from hd2server.gamefiles.bodywork import PartKind
from hd2server.gamefiles.cars import read_car, read_exits, unpack
from hd2server.gamefiles.default_map import AFRICA1 as DEFAULT_MAP
from hd2server.gamefiles.dta import ISD0_KEYS
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_objects import (
    Actor,
    ActorType,
    MapItem,
    MapObjects,
    Start,
    load_objects,
    read_items,
)
from hd2server.gamefiles.maplist import parse_map_list
from hd2server.rotation import _read_map
from hd2server.session import messages
from hd2server.session.map_soldiers import Carried, MapSoldier
from hd2server.session.maps import AFRICA1, playable
from hd2server.session.settings import build_settings
from hd2server.session.snapshot import Geometry, appeared, encode_snapshot
from hd2server.session.world import Animation, Car, Door, Ground, Gun, Switch, World, quantize_angle
from replay_records import RECORD_SIX_UPDATE, WORLD_RESET

_TURNED = (0.0, sqrt(0.5), 0.0, sqrt(0.5))  # x, y, z, w: a quarter turn.
_DOOR, _START, _GUN, _ANIMATION, _BARREL, _SWITCH, _CAR = 6, 10, 21, 25, 5, 13, 4


def _actor(kind: int, name: str, data: bytes = b"", *children: bytes) -> bytes:
    return _chunk(
        0xAE21,
        _chunk(0xAE23, name.encode() + b"\0")
        + _chunk(0xAE22, pack("<I", kind))
        + _chunk(0xAE24, data)
        + b"".join(children),
    )


def _start(name: str, kind: int = 1, team: int = 0) -> bytes:
    data = _chunk(0, pack("<I", 3)) + _chunk(1, pack("<I", kind)) + _chunk(2, pack("<I", team))
    return _actor(_START, name, data)


def _car_data(fuel: float = 450, body: float = 30) -> bytes:
    """Pack a definition as the game does: 3000 rpm, two gears, the last with the ratio 2."""
    plain = bytearray(4687)
    places = {0x10: 3000, 0x4C: 2, 0x5C: 8, 0x68: 2, 0x154: fuel, 0x776: body, 0x862: 20}
    for at, value in places.items():
        plain[at : at + 4] = pack("<f", value)
    mark, packed = 0xEE, bytearray()
    for byte in plain:
        if packed and packed[-3] == mark and packed[-2] == byte and packed[-1] < 255:
            packed[-1] += 1
        else:
            packed += bytes((mark, byte, 1))
    body = b"COMP" + pack("<2IB", len(plain), len(packed), mark) + packed
    return pack("<2I", 3, len(body)) + body


def _door(state: int, locked: int, wing: str = "", key: int = -1) -> bytes:
    chunks = _chunk(0x66, b"\1") + (_chunk(0x67, wing.encode() + b"\0") if wing else b"")
    return pack("<2I20xiB6x", 0, state, key, locked) + chunks


def _frame(
    name: str, x: float, y: float, z: float, parent: str = "none", model: str = "missing"
) -> bytes:
    return _scene_object(name, (x, y, z), _ONE, parent, model=model)


def _items(*items: tuple[str, int, int] | tuple[str, int, int, int]) -> bytes:
    """Pack the owner, the item, a number that nothing uses and the place on the owner."""
    return pack("<I", 16) + b"".join(
        pack("<I", len(owner) + 1)
        + owner.encode()
        + b"\0"
        + pack("<BB3xII12x", 1, place[0] if place else 0, item, number)
        for owner, item, number, *place in items
    )


def _write_game(
    directory: Path, *more: bytes, items: bytes | None = None, frames: bytes = b""
) -> None:
    lamp = _node(
        "glow",
        (0, 0, 0),
        properties="version = 1",
        body=pack("<B2fH", 1, 0, 1.0, 2),
        kind=b"\x01\x06\x00\x00",
    )
    files = {
        "TABLES\\hdmaterials.def": _materials(*[0] * 12),
        "MISSIONS\\SMALL_MP\\scene.4ds": _model(
            _mesh("Wall", (10, 0, 0)),
            _node("sector", (0, 0, 0), _TURNED),
            _node("fence", (0, 0, 0), properties="PhObj = 1 break = 1 plotdir = 2"),
            _node("crate", (0, 0, 0), properties="phobj = 1"),
        ),
        "MISSIONS\\SMALL_MP\\scene2.bin": bytes(6)
        + _chunk(
            0x4000,
            _scene_object("hut1", (5, 0, 30), _ONE, "Primary sector")
            + _scene_object("sky", (900, 0, 0), _ONE, "Backdrop sector"),
        )
        + _chunk(
            0xAE20,
            _actor(_DOOR, "door1", _door(1, 0, "Door2"))
            + _actor(_DOOR, "door2", _door(3, 1, "door2", key=240)),
        ),
        "MISSIONS\\SMALL_MP\\actors.bin": bytes(6)
        + _chunk(
            0x4000,
            _frame("tiger", 6, 0, 5, model="la_tiger")
            + _frame("start1", 6, 1, 7)
            + _frame("start2", 7, 0, 9, "sector")
            + _frame("s3", 8, 1, 9)
            + frames,
        )
        + _chunk(
            0xAE20,
            _actor(_GUN, "gun")
            + _actor(_BARREL, "barrel", b"", _start("start1"), _start("start2", team=2))
            + _start("s3", team=1)
            + _actor(_ANIMATION, "plane")
            + _actor(_SWITCH, "lever", _chunk(0, pack("<I", 1)))
            + _actor(_CAR, "tiger", _car_data())
            + b"".join(more),
        ),
        "MISSIONS\\SMALL_MP\\items.dat": items
        or _items(("GUN", 216, 0), ("GUN", 216, 1), ("tiger", 211, 2)),
        "MODELS\\hut.4ds": _model(_mesh("wall", (0, 0, 0)), lamp),
    }
    write_archive(directory / "Missions.dta", files, *ISD0_KEYS["missions.dta"])
    car = _model(_node("DWHL00", (0, 0, 0)), _mesh("WHL00", (0, 0, 0), 1))
    write_archive(directory / "Models.dta", {"MODELS\\la_tiger.4ds": car}, *ISD0_KEYS["models.dta"])


def test_small_map(tmp_path: Path) -> None:
    _write_game(tmp_path)
    with GameFiles(tmp_path) as files:
        objects = load_objects(MapModels(files, "small_mp"))
    # The wall, the hut with the glow of its lamp, and not the sky.
    assert objects.low == (4.95, -0.05, 0)
    assert objects.high == (10, 2, 32)
    names = ["door1", "door2", "gun", "barrel", "start1", "start2", "s3", "plane", "lever", "tiger"]
    assert [actor.name for actor in objects.actors] == names
    assert objects.items == (
        MapItem("gun", 216, 0),
        MapItem("gun", 216, 1),
        MapItem("tiger", 211, 2),
    )
    # The third one is for a team; the second one is turned by its sector.
    assert [start.position for start in objects.starts] == [(6, 1, 7), (7, 0, 9)]
    first, second = (start.heading for start in objects.starts)
    assert first == pytest.approx(pi / 2)
    assert abs(abs(first - second) - pi / 2) < 1e-6

    points = playable(objects)
    assert points.geometry.widths == (10, 11, 12)
    assert points.spawns[0].heading == quantize_angle(pi / 2) == 191
    assert points.spawns[1].y is None  # At a height of zero.
    assert points.world == World(
        (
            Door(32, is_open=True, other_wing=33),
            Door(33, locked=True, key=240),
            Gun(34, 216, (0, 1)),
            Animation(39),
            Switch(40, 1),
            Car(41, objects.cars["tiger"], (6, 0, 5), (0, 1, 0), 0, ((2, 211),)),
        ),
        first_start=36,
        groups=2,
        falling=2,
        wires=1,
        object_count=3,
    )
    assert points.world.usable == {32, 33}


def test_car_definition(tmp_path: Path) -> None:
    _write_game(tmp_path)
    with GameFiles(tmp_path) as files:
        models = MapModels(files, "small_mp")
        car = load_objects(models).cars["tiger"]
        model = models.model("la_tiger")
    assert model is not None
    ys = [y for _, y, _ in model.nodes[1].vertices]
    height = max(ys) - min(ys)
    assert (car.wheels, car.fuel) == (1, 450)
    assert car.top_speed == pytest.approx(pi * height * 3000 / 60 / 2)
    assert car.resistances[PartKind.BODY] == 30 and car.resistances[PartKind.DOOR] == 20
    assert set(car.resistances) == set(PartKind)
    for wrong in (-1, 101, float("nan")):
        with pytest.raises(ValueError, match="percentage"):
            read_car(_car_data(body=wrong), model.nodes)
    with pytest.raises(ValueError, match="without wheels"):
        read_car(_car_data(), [])
    for damaged in (b"\2" + _car_data()[1:], _car_data()[:-3]):
        with pytest.raises(ValueError, match="not the definition"):
            unpack(damaged)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_cars_of_the_game() -> None:
    """The fuel, wheels and widths that the original server uses on Africa5."""
    with GameFiles(GAME_DIR) as files:
        cars = load_objects(MapModels(files, "Africa5_mp")).cars
    found = {(car.wheels, car.fuel, round(car.top_speed, 1)) for car in cars.values()}
    assert found == {(4, 50, 25.6), (18, 450, 12.0)}


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_where_who_leaves_a_car_stands() -> None:
    """Recorded on the original on Libya3: beside the seat, or behind the tail from the load area."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        objects = load_objects(MapModels(files, "co_libye3"))
    (truck,) = {
        id(it): it for car in objects.cars.values() if (it := car.exits).get(5, (0, 0))[1] < -3
    }.values()
    assert truck[0] == pytest.approx((-2.26, 1.04), abs=0.05)
    assert truck[1] == pytest.approx((2.26, 1.04), abs=0.05)
    assert truck[3] == pytest.approx((-1.75, -3.71), abs=0.05)
    for seat in (2, 4, 5):  # Who sits in the middle goes to the right.
        assert truck[seat] == pytest.approx((1.76, -3.71), abs=0.05)
    assert read_exits([]) == {}


def _zone(name: str, order: int, shape: int, owner: int) -> bytes:
    data = pack("<5I48xiIB", 0x8001, order, shape, owner, 0, -1, 15, 1)
    return _actor(ActorType.ZONE, name, data)


def test_zones_have_a_place_and_starts(tmp_path: Path) -> None:
    frames = b"".join(
        (
            _scene_object("zone1", (7, 1, 9), _ONE, "none", "missing", (4, 2, 6)),
            _frame("zone1spawn", 0, 0, 0),
            _frame("a", 6, 0, 8, "zone1spawn"),
            _frame("b", 7, 0, 8, "zone1spawn"),
        )
    )
    _write_game(tmp_path, _zone("zone1", 3, 1, 2), frames=frames)
    with GameFiles(tmp_path) as files:
        (zone,) = load_objects(MapModels(files, "small_mp")).zones
    assert (zone.name, zone.order, zone.is_round, zone.owner, zone.seconds) == (
        "zone1",
        3,
        True,
        2,
        15,
    )
    assert (zone.place.position, zone.place.scale) == ((7, 1, 9), (4, 2, 6))
    assert [start.position for start in zone.starts] == [(6, 0, 8), (7, 0, 8)]


def test_a_zone_without_size_is_refused(tmp_path: Path) -> None:
    flat = _scene_object("zone1", (7, 1, 9), _ONE, "none", "missing", (4, 0, 6))
    _write_game(tmp_path, _zone("zone1", 0, 0, 1), frames=flat)
    with GameFiles(tmp_path) as files, pytest.raises(ValueError, match="no size"):
        load_objects(MapModels(files, "small_mp"))


def _soldier(name: str, party: int, health: int, number: int = 0xFFFFFFFF) -> bytes:
    return _actor(3, name, pack("<B15I7x", 15, party, 1, health, *(50,) * 11, number))


def test_soldiers_of_the_map(tmp_path: Path) -> None:
    things = (_soldier("guard", 2, 413), _soldier("doctor", 3, 500, 58), _soldier("pow", 5, 800, 1))
    items = _items(("GUN", 216, 0), ("Guard", 93, 0), ("Guard", 18, 0, 3), ("Guard", 97, 0, 6))
    frames = b"".join(_frame(name, x, 1, 2) for x, name in enumerate(("Guard", "doctor", "pow")))
    _write_game(tmp_path, *things, items=items, frames=frames)
    table = bytes(6) + person(500, "x_f_001.bmp") + person(560, "x_f_066.bmp")
    others = {"TABLES\\HumanStore.def": table}
    write_archive(tmp_path / "Others.dta", others, *ISD0_KEYS["others.dta"])
    with GameFiles(tmp_path) as files:
        points = playable(load_objects(MapModels(files, "small_mp")))
    world = points.world
    assert [(post.name, post.position) for post in points.posts] == [
        ("guard", (0.0, 1.0, 2.0)),
        ("doctor", (1.0, 1.0, 2.0)),
        ("pow", (2.0, 1.0, 2.0)),
    ]
    assert [post.soldier for post in points.posts] == list(world.things[-3:])
    assert world.things[-3:] == (
        MapSoldier(42, 0, 0xFF, 413, (Carried(0, 1, 93), Carried(3, 2, 18), Carried(6, 3, 97))),
        MapSoldier(43, 0, 58, 500),
        MapSoldier(44, 0, 1, 560, (), "e_f066.bmp"),
    )
    assert world.object_count == 4  # The first number for the players.


def test_soldiers_that_are_not_understood_are_refused(tmp_path: Path) -> None:
    table = {"TABLES\\HumanStore.def": bytes(6) + person(500, "x_f_001.bmp")}
    for name, thing, problem in (
        ("party", _soldier("guard", 6, 413), "side of the soldier guard"),
        ("number", _soldier("guard", 4, 413, 1), "invalid map files"),
        ("short", _actor(3, "guard", bytes(60)), "invalid map files"),
        ("dead", _soldier("guard", 2, 0), "guard is dead"),
        ("place", _soldier("guard", 2, 413), "place of something that guard has"),
        ("nowhere", _soldier("guard", 2, 413), "guard has no place"),
    ):
        folder = tmp_path / name
        folder.mkdir()
        _write_game(folder, thing, items=_items(("guard", 93, 0, 7 if name == "place" else 0)))
        write_archive(folder / "Others.dta", table, *ISD0_KEYS["others.dta"])
        with GameFiles(folder) as files:
            objects = load_objects(MapModels(files, "small_mp"))
        with pytest.raises(ValueError, match=problem):
            playable(objects)


def test_unknown_things_and_damage_are_refused(tmp_path: Path) -> None:
    for number, (thing, problem) in enumerate(
        (
            (_actor(_CAR, "truck"), "car truck"),
            (_actor(77, "device"), "kind 77"),
            (_actor(_DOOR, "gate"), "invalid map files"),
            (_actor(_SWITCH, "lever2"), "invalid map files"),
        )
    ):
        folder = tmp_path / f"map{number}"
        folder.mkdir()
        _write_game(folder, thing)
        with GameFiles(folder) as files:
            objects = load_objects(MapModels(files, "small_mp"))
        with pytest.raises(ValueError, match=problem):
            playable(objects)
    for more, items in ((_start("nowhere"), None), (b"", _items(("GUN", 1, 1))[:-20])):
        folder = tmp_path / str(len(more))
        folder.mkdir()
        _write_game(folder, more, items=items)
        with GameFiles(folder) as files, pytest.raises(ValueError, match="invalid map files"):
            load_objects(MapModels(files, "small_mp"))


@pytest.mark.parametrize("name", ["scene.4ds", "scene2.bin", "actors.bin", "items.dat"])
def test_damaged_files_do_not_stop_the_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    _write_game(tmp_path)
    game_map = replace(DEFAULT_MAP, directory="SMALL_MP")
    points, walls = _read_map(tmp_path, game_map)
    assert points is not None and len(points.spawns) == 2
    assert walls is None  # There is no tree.klz.
    read = GameFiles.read

    def cut(files: GameFiles, wanted: str) -> bytes:
        data = read(files, wanted)
        return data[: len(data) // 2] if wanted.lower().endswith(name) else data

    monkeypatch.setattr(GameFiles, "read", cut)
    with GameFiles(tmp_path) as files, pytest.raises(ValueError, match="invalid|unpack|chunk"):
        load_objects(MapModels(files, "SMALL_MP"))
    assert _read_map(tmp_path, game_map) == (None, None)


def test_useless_starts_and_numbers_that_do_not_fit() -> None:
    start = Actor(_START, "s", b"")
    here, outside = Start((1, 1, 1), 0.0), Start((500, 1, 1), 0.0)
    objects = MapObjects(
        (0, 0, 0), (9, 9, 9), (start,), (), (here, here, outside), {}, (), False, 0
    )
    assert len(playable(objects).spawns) == 1
    with pytest.raises(ValueError, match="no start positions"):
        playable(replace(objects, starts=(outside,)))
    with pytest.raises(ValueError, match="invalid map files"):
        playable(replace(objects, high=(float("inf"), 9, 9)))
    with pytest.raises(ValueError):
        playable(
            replace(
                objects,
                actors=(start, Actor(_GUN, "gun", b"")),
                items=(MapItem("gun", 999, 0),),
            )
        )


def test_things_nested_too_deep_are_refused(tmp_path: Path) -> None:
    thing = b""
    for _ in range(3000):
        thing = _actor(_BARREL, "b", b"", thing)
    _write_game(tmp_path, thing)
    with GameFiles(tmp_path) as files, pytest.raises(ValueError, match="invalid map files"):
        load_objects(MapModels(files, "small_mp"))


def test_empty_item_list() -> None:
    assert read_items(pack("<I", 16)) == ()
    # What lies on the map has no owner, but a place. The numbers in the file do not count.
    lying = pack("<2IBIII8f8x", 0, 1, 0, 243, 204, 1, 5, 6, 7, 1, 0, 1, 0, 0)
    thing, held = read_items(pack("<I", 16) + lying + _items(("gun", 216, 31))[4:])
    assert (thing.owner, thing.item, thing.number, held.number) == ("", 243, 0, 1)
    assert thing.place is not None
    assert (thing.place.position, held.place) == ((5, 6, 7), None)


def test_reset_matches_recording() -> None:
    built = AFRICA1.world.reset()
    size = int.from_bytes(built, "little").bit_length()
    assert len(built) == len(WORLD_RESET)
    assert int.from_bytes(WORLD_RESET, "little") & (1 << size) - 1 == int.from_bytes(
        built, "little"
    )


def test_state_after_a_start_matches_recording() -> None:
    built = encode_snapshot(0, *appeared((27529, 3685, 48811), AFRICA1.geometry))
    assert built[:-1] == RECORD_SIX_UPDATE[:-1]
    assert built[-1] == RECORD_SIX_UPDATE[-1] & 0x0F  # The rest is garbage.


def test_used_doors_stand_open_for_new_players() -> None:
    # The original server on 2026-12-22, after doors 34 to 37 and the locked door 32 were used;
    # the latter did not move.
    writer = BitWriter()
    AFRICA1.world.write(writer, (None,), {34, 35, 36, 37})
    doors = [
        (writer.value >> bit & 1, writer.value >> bit + 1 & 7) for bit in range(56, 56 + 36, 4)
    ]
    assert doors == [(1, 1), (0, 1), (0, 0), (0, 0), (0, 0), (0, 0), (0, 1), (0, 1), (0, 1)]


def test_destroyed_tanks_match_the_recording() -> None:
    """What a player got who joined after three fuel tanks of Africa1 had exploded (2026-12-23)."""
    recorded = (
        "23222222120000760000b60000f60000360100760100b60100f6ffbfd60100360200760200b60200f6020036"
        "0300f6ff7f0d00d80e00d80f00d81000d81100d81200d8ffff4d00605300605700605b00605f0060630060ff"
        "ff970180ad0180bd0180cd0180dd0180ed0180fdffdf0700360800760800b60800f60800360900f6ffff04"
    )
    writer = BitWriter()
    for thing in AFRICA1.world.things:
        thing.write(writer, {45, 48, 50})
    writer.add(19, 5)
    assert writer.to_bytes().hex() == recorded


def test_scale_follows_the_size() -> None:
    geometry = Geometry.of_map((0, 0, 0), (100, 10, 200))
    assert geometry.widths == (14, 13, 15)
    assert geometry.quantize((50, 0.001, 100)) == (8191, None, 16383)
    x, y, z = geometry.quantize((-0.05, 5, 200.04))
    assert (x, y, z) == (0, 4095, 32765)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize(
    ("directory", "widths", "actors", "first_start", "recorded"),
    [
        (
            "africa3_mp",
            (17, 16, 17),
            49,
            44,
            (
                (46147, 7976, 68557, 4),
                (46151, 8142, 70495, 4),
                (46663, 8881, 73471, 96),
                (46677, 13733, 70025, 64),
            ),
        ),
        (
            "africa5_mp",
            (17, 15, 17),
            130,
            109,
            (
                (40958, 3857, 49206, 123),
                (41509, 3849, 71276, 129),
                (41522, 3849, 60692, 123),
                (51522, 4246, 71008, 181),
            ),
        ),
        (
            "arctic1_mp",
            (16, 16, 16),
            55,
            46,
            (
                (16180, 16606, 33240, 102),
                (16793, 14571, 29218, 102),
                (18924, 16280, 30850, 102),
                (22109, 16594, 29101, 82),
            ),
        ),
        (
            "burma1_mp",
            (16, 16, 15),
            101,
            83,
            (
                (38404, 23534, 18691, 159),
                (24215, 20600, 30548, 84),
                (24448, 20124, 20654, 129),
                (29919, 18910, 21467, 219),
            ),
        ),
        (
            "czech3_mp",
            (15, 15, 16),
            44,
            44,
            (
                (10548, None, 37518, 97),
                (6241, 6405, 30742, 193),
                (6955, 6761, 41610, 52),
                (7820, 9257, 37720, 101),
            ),
        ),
        (
            "arctic2_mp",
            (14, 15, 14),
            70,
            69,
            (
                (2349, 14301, 8694, 76),
                (2569, 3934, 8584, 88),
                (3214, 3918, 9815, 88),
                (3220, 16524, 7062, 102),
            ),
        ),
        (
            "normandy_mp",
            (17, 17, 17),
            267,
            199,
            (
                (77419, 89148, 76352, 24),
                (79688, 89145, 71516, 3),
                (67182, 118434, 76935, 161),
                (69517, 85695, 73789, 123),
            ),
        ),
    ],
)
def test_real_maps_match_recordings(
    directory: str,
    widths: tuple[int, int, int],
    actors: int,
    first_start: int,
    recorded: tuple[tuple[int, int | None, int, int], ...],
) -> None:
    with GameFiles(GAME_DIR) as files:
        objects = load_objects(MapModels(files, directory))
    geometry = Geometry.of_map(objects.low, objects.high)
    assert geometry.widths == widths
    assert len(objects.actors) == actors
    assert len(objects.starts) == 32
    starts = {
        (*geometry.quantize(start.position), quantize_angle(start.heading))
        for start in objects.starts
    }
    assert set(recorded) <= starts
    kinds = [actor.kind for actor in objects.actors]
    assert 32 + kinds.index(_START) == first_start


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize(
    ("directory", "bits", "digest"),
    [
        ("africa1_mp", 1098, "34f6e6da47ad54a6"),
        ("africa3_mp", 576, "44dcfa6883d617a2"),
        ("arctic1_mp", 2730, "718b82d5e4641933"),
        ("arctic2_mp", 204, "2d7f56146e49587c"),
        ("burma1_mp", 8278, "9b62e36020704502"),
        ("czech3_mp", 1477, "17c0e77907037207"),
        ("normandy_mp", 1793, "14fd6565ad1a30ed"),
        # Recorded with cars that had settled: their places differ by up to 0.13 m, all other
        # bits are the same. The digest is that of the places in the files.
        ("africa5_mp", 4061, "8ef90a3e515119d7"),
        # With zones and boxes, as they were for the second player to join. The same again: only
        # the places of cars differ, by up to 0.6 m, on the maps that have some.
        ("africa2_mp_zone", 13077, "71d2236c5e4f8142"),
        ("Africa5_mp_zone", 6435, "c0ac300d7b3e7900"),
        ("alps1_mp_zone", 3085, "a89081d2571759e9"),
        ("arctic4_mp_zone", 4811, "5e22b4befa8606a3"),
        ("burma1_mp_zone", 5038, "8c96ab742f40ca0f"),
        ("czech2_mp_zone", 120, "48199da058ada31b"),
        ("czech4_mp_zone", 4596, "f3a82e2686d054d7"),
        ("Czech5_mp_zone", 7496, "4403a4acad8159f1"),
        ("czech6_mp_zone", 6705, "2863dc337b03f5f6"),
        ("normandy2_mp_zone", 3033, "23897424b2ce9400"),
        ("normandy2b_mp_zone", 3033, "cea9476ed2dd49e3"),
        ("normandy3_mp", 3696, "c2aae1de369b3308"),
    ],
)
def test_state_of_real_maps_matches_recorded_rosters(
    directory: str, bits: int, digest: str
) -> None:
    with GameFiles(GAME_DIR) as files:
        points = playable(load_objects(MapModels(files, directory)), directory)
    writer = BitWriter()
    world = points.world
    ground = Ground(world.own_things, world.lying, points.geometry, wires=world.wires)
    world.write(writer, (), (), ground)
    assert writer.width == bits
    assert sha256(writer.to_bytes()).hexdigest()[:16] == digest


@pytest.mark.skipif(
    not (GAME_DIR / "SabreSquadron.dta").exists(), reason="Sabre Squadron not present"
)
@pytest.mark.parametrize(
    ("directory", "soldiers", "bits", "digest"),
    [
        # Every soldier is as in the roster of the original but for the faces and animations that
        # scripts give; what else differs is in docs/reference/cooperative.md.
        ("co_brest", 112, 78874, "bc58440a48d47516"),
        ("co_libye1", 81, 61360, "47871396ecefafae"),
        ("co_libye2", 94, 76984, "c0451d210e7cfeac"),
        ("co_libye3", 116, 94152, "dc99542f056b70db"),
        ("co_sicily1", 85, 74736, "1a06360cd6b5b819"),
        ("co_sicily2", 71, 61667, "eec66bb95295a346"),
        ("co_burgundy1", 62, 48622, "f48b76f34986bdbc"),
        ("co_burgundy2", 68, 46725, "d9b540c73436017e"),
        ("co_burgundy3", 46, 35465, "2a7a60e1afbb3d9d"),
    ],
)
def test_cooperative_missions(directory: str, soldiers: int, bits: int, digest: str) -> None:
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, directory)), directory)
    writer = BitWriter()
    world = points.world
    ground = Ground(world.own_things, world.lying, points.geometry, wires=world.wires)
    world.write(writer, (), (), ground)
    assert sum(isinstance(thing, MapSoldier) for thing in world.things) == soldiers
    assert (writer.width, sha256(writer.to_bytes()).hexdigest()[:16]) == (bits, digest)
    # Only a part of a model with a script of its own is not found.
    assert set(points.programs) - set(points.stands) <= {"la_zavora_.zavora"}


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_items_of_a_missing_gun_have_numbers_too() -> None:
    with GameFiles(GAME_DIR) as files:
        points = playable(load_objects(MapModels(files, "czech2_obj")), "czech2_obj")
    # Recorded from the original server on 2026-12-26: the first player's objects are 12 to 24.
    assert points.world.object_count == 12


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_africa1_is_the_same_with_and_without_the_files() -> None:
    with GameFiles(GAME_DIR) as files:
        points = playable(load_objects(MapModels(files, "africa1_mp")))
    assert set(AFRICA1.spawns) < set(points.spawns)
    assert points.geometry.widths == AFRICA1.geometry.widths
    assert points.geometry.step == pytest.approx(AFRICA1.geometry.step, rel=1e-6)
    assert points.world.reset() == AFRICA1.world.reset()
    assert points.thing_count == AFRICA1.thing_count


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_change_to_africa5_fills_guns_and_cars() -> None:
    with GameFiles(GAME_DIR) as files:
        world = playable(load_objects(MapModels(files, "africa5_mp")), "africa5_mp").world
    # Recorded from the original server on 2026-12-23: four cars and four guns.
    reset = world.reset()
    assert reset is not None and len(reset) == 335
    assert reset.hex().startswith("4d900300880e00881600881e0088")
    assert sha256(reset).hexdigest()[:16] == "c51c91bd5ef6f64c"


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_change_to_burma1_matches_the_recording() -> None:
    """What the clients got after the round on the map before was over (2026-12-23)."""
    game_map = next(
        game_map
        for style in parse_map_list(GAME_DIR / "mpmaplist.txt").styles
        if style.type == "deathmatch"
        for game_map in style.maps
        if game_map.name == "Burma1"
    )
    with GameFiles(GAME_DIR) as files:
        world = playable(load_objects(MapModels(files, "burma1_mp")), "burma1_mp").world
    scripts, weather = world.script_state(new_map=True), world.weather_state()
    assert scripts is not None
    assert weather is not None
    assert weather.hex() == (
        "2417f4010000f99502c302407c95949400125d0000a041a4976666e6cfc2f5480fc17502"
    )
    recorded = {
        messages.next_map(build_settings(game_map)): "74618a57effa1961",
        scripts: "9bcc4aad15023f85",
        world.reset(): "e8abd3a0a43903d2",
    }
    for body, digest in recorded.items():
        assert sha256(body).hexdigest()[:16] == digest
    # A round that begins again on the same map gets the doors before and the sounds after "7".
    sounds = world.script_state(new_map=False)
    assert sounds is not None
    assert sounds.hex().startswith("e4cbd417d99bdcd89bdb57cc0d00f265ea8bec4d6eeccded0b2606")
    doors = world.open_doors()
    assert doors is not None
    assert doors.hex() == "ad094c"
    assert AFRICA1.world.open_doors() is None
    assert AFRICA1.world.script_state(new_map=True) is None
    assert AFRICA1.world.weather_state() is None
    assert replace(AFRICA1.world, things=()).reset() is None  # Never an empty record.
