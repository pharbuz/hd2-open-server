"""Equipment choice against captures/doors-original-2026-12-22e.pcap, frames 208 and 209."""

from __future__ import annotations

import pytest

from hd2server.net.loadout import parse_loadout
from hd2server.net.maps import AFRICA1
from hd2server.net.messages import spawned

_CHOICE = bytes.fromhex(
    "140000000000000080e8adee8c2d6c0e8429acae4c0e20c0ff00f0ff5f0410f0ff2f0710f0ffffff0ff0ffff"
    "ff0ff0ffcf011050f0ff5f0c60f0ffcf0310f0ff1f0010f0ff6f0310f0ffbf0a1000500100009012031a0400"
    "00000000000000000000000000003008ac08c40000003001"
)
_SPAWN = bytes.fromhex(
    "4d050000f8c7c234427f43005095cdd1016066559213bdd59db185cd813085d595c90100f81f004a008a0002"
    "4c00e40002feffffff01feffffff014e003800021450008a01025200780002540002000256006c0002580056"
    "01025a008a01025c008a01025e008a010260008a010262008a0102002a000000526240830000000000000000"
    "00000000000000000681158118000000065c56c24b68e96194410113"
)


def test_choice_fields() -> None:
    choice = parse_loadout(_CHOICE)
    assert choice is not None
    assert choice.preset == b"Douglas Lauer"
    assert choice.slots == (69, 114, 0xFFFF, 0xFFFF, 28)
    assert choice.stacks == ((197, 6), (60, 1), (1, 1), (54, 1), (171, 1))
    assert choice.object_count == 13


def test_spawn_record_matches_capture_up_to_its_padding() -> None:
    choice = parse_loadout(_CHOICE)
    assert choice is not None
    dpnid = int.from_bytes(_SPAWN, "little") >> 138 & 0xFFFFFFFF
    body = spawned(
        0,
        dpnid,
        b"Test",
        next(s for s in AFRICA1.spawns if s.x == 25596),
        choice,
        37,
        AFRICA1.geometry,
        42,
    )
    assert len(body) == len(_SPAWN)
    known = 8 * len(_SPAWN) - 8  # The end is garbage.
    mask = (1 << known) - 1
    assert int.from_bytes(body, "little") & mask == int.from_bytes(_SPAWN, "little") & mask


@pytest.mark.parametrize("size", [0, 9, 23, 30, 60, 85])
def test_truncated_choice_is_rejected(size: int) -> None:
    assert parse_loadout(_CHOICE[:size]) is None


def test_unreasonable_choices_are_rejected() -> None:
    value = int.from_bytes(_CHOICE, "little")
    first_count = 69 + 14 * 8 + 31 + 5 * 40 + 8 + 32
    huge = value | 0xFF << first_count
    assert parse_loadout(huge.to_bytes(len(_CHOICE), "little")) is None
    empty = value & ~(0xFF << first_count)
    assert parse_loadout(empty.to_bytes(len(_CHOICE), "little")) is None
    assert parse_loadout(_CHOICE + bytes(500)) is None
    assert parse_loadout(b"\x15" + _CHOICE[1:]) is None
    assert parse_loadout(_CHOICE, 1) is None  # Another player's slot.
