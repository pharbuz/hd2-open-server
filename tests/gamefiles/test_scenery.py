"""What breaks on a map: the order in which the messages count it, its health and its pieces."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_game_map import _ONE, _chunk, _materials, _mesh, _model, _node, _scene_object, _text

from archives import write_archive
from conftest import GAME_DIR
from hd2server.gamefiles.dta import ISD0_KEYS
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.obstacles import Shapes
from hd2server.gamefiles.scene import read_scene
from hd2server.gamefiles.scenery import Scenery, load_scenery

_LIGHT = _chunk(0x4090, bytes(4))


def _breaking(name: str, properties: str, parent: int = 0) -> bytes:
    """Return a square that breaks: ``_mesh`` with properties."""
    plain, end = _mesh(name, (0, 0, 0), parent), _text(name) + b"\0"
    head, body = plain.split(end)
    return head + _text(name) + _text(properties) + body


def _lit(name: str) -> bytes:
    """Return a record about a node of the map's own model."""
    return _chunk(0x4010, _chunk(0x10, name.encode() + b"\0") + _LIGHT)


def _read(directory: Path, *records: bytes) -> list[Scenery]:
    files = {
        "TABLES\\hdmaterials.def": _materials(*range(0, 120, 10)),
        "MISSIONS\\SMALL_MP\\scene.4ds": _model(
            _node("first", (0, 0, 0)), _node("second", (0, 0, 0)), _node("third", (0, 0, 0))
        ),
        "MISSIONS\\SMALL_MP\\scene2.bin": bytes(6) + _chunk(0x4000, b"".join(records)),
        "MODELS\\vase.4ds": _model(_breaking("Vase", "version50 matid3")),
        "MODELS\\dvase.4ds": _model(
            _breaking("vase", "version matid2"),
            _node("dust", (0, 0, 0), parent=1),
            _breaking("rest", "version20 matid1", 1),
        ),
        "MODELS\\lamp.4ds": _model(
            _breaking("a", "version10"), _breaking("b", "version20"), _mesh("foot", (0, 0, 0))
        ),
    }
    write_archive(directory / "Missions.dta", files, *ISD0_KEYS["missions.dta"])
    with GameFiles(directory) as opened:
        models = MapModels(opened, "small_mp")
        places = models.objects | read_scene(b"", models.turned, models.stretched)
        return list(load_scenery(models, Shapes(models), b"", places))


def _thing(name: str, model: str, parent: str = "Primary sector") -> bytes:
    return _scene_object(name, (5, 0, 0), _ONE, parent, model=model)


def test_pieces_have_versions_with_their_own_health_and_material(tmp_path: Path) -> None:
    (vase,) = _read(tmp_path, _thing("Vase1", "vase"))
    (piece,) = vase.pieces
    assert vase.thing == "vase1"
    # Whole, then the node of the same name, then its first visible child.
    assert piece.healths == (50, 100, 20)
    assert [skin.cost for skin in piece.skins] == [30, 20, 10]
    assert vase.corners[0][0] == 5  # On the map.


def test_without_a_model_of_the_pieces_there_is_one_version(tmp_path: Path) -> None:
    (lamp,) = _read(tmp_path, _thing("lamp1", "lamp"))
    # The last node is the first piece; the foot does not break.
    assert [piece.healths for piece in lamp.pieces] == [(20,), (10,)]
    assert len(lamp.parts) == 3


def test_things_are_counted_from_the_last_child_to_the_first(tmp_path: Path) -> None:
    things = [_thing(f"on_{name}", "lamp", name) for name in ("first", "second", "third")]
    names = [thing.thing for thing in _read(tmp_path, *things, _thing("outside", "lamp"))]
    assert names == ["outside", "on_third", "on_second", "on_first"]
    # The light on a node makes it the last child of its parent.
    names = [thing.thing for thing in _read(tmp_path, _lit("first"), *things)]
    assert names == ["on_first", "on_third", "on_second"]


def test_a_thing_can_hang_on_a_part_of_another_one(tmp_path: Path) -> None:
    things = [_thing("table", "lamp"), _thing("cup", "lamp", "table.foot"), _thing("z", "lamp")]
    assert [thing.thing for thing in _read(tmp_path, *things)] == ["z", "table", "cup"]


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_libya1_is_counted_as_recorded() -> None:
    """The original server, 2026-12-27: a shot at each thing told its number."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        scenery = load_objects(MapModels(files, "co_libye1")).scenery
    assert [thing.thing for thing in scenery] == [
        "m_af5_kos_2",
        "m_af5_archiv_5",
        "m_af5_archiv_4",
        "m_af5_archiv_6",
        "m_af5_stul_",
        "m_af5_stul_2",
        "m_af5_archiv_7",
        "m_af5_archiv_8",
        "m_af5_kos_3",
        "m_af5_archiv_9",
        "m_af5_archiv_",
        "m_af5_kos_",
        "m_radiog_",
        "m_af5_archiv_2",
        "m_af5_archiv_3",
        "radio",
    ]
    assert scenery[15].pieces[0].healths == (150, 100)
    chair = [piece.healths for piece in scenery[5].pieces]
    assert chair == [(200, 100), (200, 100), (200, 200, 100), (200, 100), (200, 100)]


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_sicily1_is_counted_as_recorded() -> None:
    with GameFiles(GAME_DIR, sabre=True) as files:
        scenery = load_objects(MapModels(files, "co_sicily1")).scenery
    recorded = {
        0: "m_a1_sklo_",
        1: "m_a1_sklo_2",
        3: "la_n_lavice_4",
        14: "m_af5_zid_6",
        16: "m_af5_police_2",
        22: "m_af5_zid_4",
        24: "la_n_skrn_4",
        44: "m_af5_zid_7",
    }
    assert {number: scenery[number].thing for number in recorded} == recorded
    assert len(scenery) == 50
