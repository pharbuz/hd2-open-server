"""Soldiers of cooperative missions as the original server described them, 2026-12-26."""

import pytest

from hd2server.bits import BitWriter
from hd2server.session.loadout import (
    IN_BACKPACK,
    IN_BAGS,
    IN_HANDS,
    IN_UNIFORM,
    ON_BACK,
    ON_HEAD,
    ON_SHOULDER,
)
from hd2server.session.map_soldiers import Carried, MapSoldier

_NOBODY = 0xFF
_EMPTY = "00" * 32
_CASES = {
    # An enemy on Libya2 with something in every place but the hands.
    "backpack": (
        MapSoldier(
            127,
            0,
            _NOBODY,
            400,
            (
                Carried(ON_HEAD, 625, 74),
                Carried(IN_BAGS, 626, 0),
                Carried(IN_BAGS, 627, 170),
                Carried(ON_SHOULDER, 628, 264),
                Carried(IN_UNIFORM, 629, 140),
                Carried(ON_BACK, 630, 97),
                Carried(IN_BACKPACK, 631, 205),
                Carried(IN_BACKPACK, 632, 205),
                Carried(IN_BACKPACK, 633, 205),
            ),
        ),
        "00fcff0f6471024a000175028c000176026100017402080101ffffffff00027202000001"
        "7302aa0001037702cd00017802cd00017902cd0001" + _EMPTY + "04000000",
        742,
    ),
    # A prisoner on Burgundy3, who is in the table of soldiers.
    "face": (
        MapSoldier(95, 0, 35, 560, (Carried(IN_UNIFORM, 347, 277),), "e_f066.bmp"),
        "008cfc0f8cffffffff005b01150101ffffffff00ffffffff00ffffffff000000" + _EMPTY[2:] + "00"
        "967d99c1d8d8b888b5c10104000000",
        630,
    ),
}


@pytest.mark.parametrize("name", _CASES)
def test_entry_matches_the_recorded_roster(name: str) -> None:
    soldier, recorded, width = _CASES[name]
    writer = BitWriter()
    soldier.write(writer, ())
    assert (writer.to_bytes().hex(), writer.width) == (recorded, width)


def test_weapon_in_the_hands() -> None:
    writer = BitWriter()
    MapSoldier(95, 0, _NOBODY, 413, (Carried(IN_HANDS, 7, 18),)).write(writer, ())
    in_hands = writer.value >> 40 + 4 * 40 & (1 << 40) - 1
    assert in_hands == 7 | 18 << 16 | 1 << 32
