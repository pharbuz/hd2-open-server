from struct import pack

import pytest
from test_game_map import _chunk

from hd2server.gamefiles.human_store import Person, read_people


def person(health: float, picture: str) -> bytes:
    """Build a record of the table with the parts that the reader needs and one that it skips."""
    return _chunk(
        0x2328,
        _chunk(0x2396, b"Harry\0")
        + _chunk(0x23F0, picture.encode() + b"\0")
        + _chunk(0x26AD, pack("<I9f", 3028, health, 25, 52, 90, 69, 70, 33, 33, 28)),
    )


def test_health_and_face() -> None:
    table = bytes(6) + _chunk(1, b"else") + person(620, "x_f_012.bmp") + person(560, "x_f_066.bmp")
    assert read_people(table) == (Person(620, "e_f012.bmp"), Person(560, "e_f066.bmp"))


def test_record_without_a_face() -> None:
    with pytest.raises(KeyError):
        read_people(bytes(6) + _chunk(0x2328, _chunk(0x26AD, bytes(40))))
