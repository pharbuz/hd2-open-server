"""How far noises are heard: a table made up here, and the one of the local game copy."""

from __future__ import annotations

from struct import pack

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles
from hd2server.gamefiles.items import ITEM_TABLE, read_items
from hd2server.gamefiles.sounds import SOUNDS, read_ranges


def _chunk(number: int, *inside: bytes) -> bytes:
    data = b"".join(inside)
    return pack("<HI", number, len(data) + 6) + data


def _sound(near: float, far: float) -> bytes:
    return _chunk(1300, _chunk(1420, pack("<f", near)), _chunk(1430, pack("<f", far)))


def test_the_first_sound_of_a_group_counts() -> None:
    shots = _chunk(1100, _chunk(1200, _sound(5, 100), _sound(5, 20)), _chunk(1200))
    data = _chunk(1000, _chunk(1100), _chunk(1100, _chunk(1200, _sound(1, 18))), shots)
    assert read_ranges(data) == (100.0, 0.0)
    assert read_ranges(data, 1) == (18.0,)
    for broken in (b"", data[:-3], _chunk(1000, shots), _chunk(1000)):
        with pytest.raises(ValueError, match="invalid scene chunk|sounds is missing"):
            read_ranges(broken)


@pytest.mark.skipif(not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize("sabre", [False, True])
def test_weapons_of_the_game(sabre: bool) -> None:
    """100 m is what was recorded on the original with the Thompson."""
    with GameFiles(GAME_DIR, sabre=sabre) as files:
        ranges = read_ranges(files.read(SOUNDS))
        items = read_items(files.read(ITEM_TABLE), ranges)
        assert all(not item.heard for item in read_items(files.read(ITEM_TABLE)).values())
    heard = {item.model: item.heard for item in items.values()}
    assert heard["w_thom"] == 100.0
    assert heard["w_stensil"] == 15.0
    assert items[33].heard == 150.0  # MG 42 on its stand.
    assert items[37].heard == 50.0  # MG 15, with the same ammunition.
