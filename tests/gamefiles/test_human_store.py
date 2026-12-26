from math import inf, nan
from struct import pack

import pytest
from test_game_map import _chunk

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles
from hd2server.gamefiles.human_store import PATH, Person, read_people
from hd2server.session.soldiers import MEASURED, OTHER, Soldier, from_people, soldier


def person(health: float, picture: str) -> bytes:
    """Build a record of the table with the parts that the reader needs and one that it skips."""
    return _chunk(
        0x2328,
        _chunk(0x2396, b"Harry\0")
        + _chunk(0x23F0, picture.encode() + b"\0")
        + _chunk(0x26AD, pack("<I9f", 3028, health, 25, 52, 90, 69, 70, 33, 33, 28)),
    )


def test_health_face_and_abilities() -> None:
    table = bytes(6) + _chunk(1, b"else") + person(620, "x_f_012.bmp") + person(560, "x_f_066.bmp")
    assert read_people(table) == (
        Person(620, "e_f012.bmp", (52, 25, 90, 69, 70, 33, 33, 28)),
        Person(560, "e_f066.bmp", (52, 25, 90, 69, 70, 33, 33, 28)),
    )


@pytest.mark.parametrize(
    "record",
    [
        _chunk(0x2328, _chunk(0x26AD, bytes(40))),  # Without a face.
        _chunk(0x2328, _chunk(0x23F0, b"x\0")),
        _chunk(0x2328, _chunk(0x23F0, b"x\0") + _chunk(0x26AD, bytes(36))),
        person(1024, "x_f_012.bmp"),
        person(-1, "x_f_012.bmp"),
        person(nan, "x_f_012.bmp"),
        person(inf, "x_f_012.bmp"),
        person(620, "x_f_012.bmp") + b"\x28\x23",  # Cut in the next one.
        b"",
    ],
)
def test_damaged_table(record: bytes) -> None:
    with pytest.raises(ValueError):
        read_people(bytes(6) + record)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_soldiers_as_the_original_server_answers() -> None:
    """All 65 were asked on 2026-12-22; some with Sabre Squadron on 2026-12-26."""
    with GameFiles(GAME_DIR) as files:
        assert from_people(read_people(files.read(PATH))) == MEASURED
    with GameFiles(GAME_DIR, sabre=True) as files:
        people = from_people(read_people(files.read(PATH)))
    assert len(people) == 73 and people[:65] == MEASURED
    assert people[65:] == (
        Soldier(850, 65, 60, 92, 59, 60, 35, 15, 35),
        Soldier(820, 49, 58, 91, 54, 55, 25, 30, 18),
        Soldier(820, 50, 55, 95, 60, 55, 48, 25, 50),
        Soldier(790, 50, 55, 95, 60, 55, 48, 25, 50),
        Soldier(750, 60, 50, 92, 53, 51, 62, 21, 21),
        Soldier(780, 45, 60, 93, 49, 53, 41, 31, 24),
        Soldier(800, 60, 55, 93, 57, 62, 53, 25, 24),
        Soldier(515, 84, 45, 96, 71, 50, 35, 25, 15),
    )
    assert soldier(73, people) == OTHER
