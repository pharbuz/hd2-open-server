"""Equipment choice against captures/doors-original-2026-12-22e.pcap, frames 208 and 209."""

from __future__ import annotations

from dataclasses import replace

import pytest

from hd2server.bits import BitReader, BitWriter
from hd2server.session import soldiers
from hd2server.session.loadout import (
    IN_HANDS,
    IN_UNIFORM,
    ON_HEAD,
    Loadout,
    parse_loadout,
)
from hd2server.session.maps import AFRICA1
from hd2server.session.messages import spawned
from hd2server.session.soldiers import MEASURED, Soldier
from scripted_players import ScriptedClient, hosting, run_exchange

NONE = 0xFFFF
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
    assert choice.side == 1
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
        replace(choice, side=0),  # As the server does in a deathmatch.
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


def test_objects_have_the_numbers_of_the_recorded_client() -> None:
    # captures/original-knife-grenades-mine-2026-12-22.pcapng: a uniform, a knife, 3 and 2
    # grenades and a mine; the client then called the knife 44, a grenade 45 and 50, the mine 47.
    choice = parse_loadout(_CHOICE)
    assert choice is not None
    bag = replace(
        choice, slots=(NONE, 114, NONE, NONE, NONE), stacks=((56, 1), (62, 3), (60, 2), (70, 1))
    )
    assert bag.objects(43) == {43: 114, 44: 56, 45: 62, 46: 60, 47: 70, 48: 60, 49: 62, 50: 62}
    assert bag.worn(43) == {IN_UNIFORM: 43}
    assert choice.worn(37) == {ON_HEAD: 37, IN_UNIFORM: 38, IN_HANDS: 39}
    assert choice.objects(37)[39] == 28


def _present(
    choice: Loadout, health: int, worn: dict[int, int]
) -> tuple[list[int], dict[int, int]]:
    """Read back the fixed slots and the pieces of a roster entry."""
    value, width = choice.encode_present(37, health, choice.objects(37), worn)
    reader = BitReader(value.to_bytes((width + 7) // 8, "little"), 8 + 31)
    slots = [reader.take(40) & 0xFFFFFFFF for _ in range(5)]
    pieces = [reader.take(40) for _ in range(reader.take(8))]
    return slots, {piece & 0xFFFF: piece >> 16 & 0xFFFF for piece in pieces}


def test_roster_shows_what_is_in_the_hands_now() -> None:
    choice = parse_loadout(_CHOICE)
    assert choice is not None
    empty = NONE << 16 | NONE
    all_items = choice.objects(37)
    worn = {ON_HEAD: 37, IN_UNIFORM: 38}
    slots, pieces = _present(choice, 585, worn | {IN_HANDS: 39})
    assert slots[4] == 39 | 28 << 16
    assert pieces == {n: item for n, item in all_items.items() if n > 39}
    slots, pieces = _present(
        choice, 585, worn | {IN_HANDS: 41}
    )  # A grenade; the gun is in the bags.
    assert slots[4] == 41 | 60 << 16
    assert pieces == {n: item for n, item in all_items.items() if n > 38 and n != 41}
    slots, pieces = _present(choice, 585, worn)
    assert slots[4] == empty
    assert 39 in pieces
    slots, pieces = _present(choice, 585, {IN_HANDS: 37})  # Whatever a client claims: the helmet.
    assert (slots[0], slots[4]) == (empty, 37 | 69 << 16)
    slots, pieces = _present(choice, 0, worn | {IN_HANDS: 41})  # The dead have dropped it.
    assert slots[4] == empty
    assert 41 not in pieces


def test_what_the_soldier_can_do_comes_from_the_table() -> None:
    who = Soldier(850, 65, 60, 92, 59, 60, 35, 15, 35)
    chosen = parse_loadout(_CHOICE)
    known = parse_loadout(_CHOICE, people=(who,) * 73)
    assert chosen is not None and known is not None
    assert chosen.person == MEASURED[chosen.soldier]
    assert known == replace(chosen, person=who)

    async def exchange() -> None:
        async with hosting() as host:
            host.set_people((who,) * 73)
            client = ScriptedClient(host)
            await client.join()
            peer = host._peers[client.number]
            assert peer.health == 850
            writer = BitWriter()
            soldiers.write(writer, who)
            end = int.from_bytes(writer.to_bytes(), "little")
            spawn = int.from_bytes(client.spawns()[0], "little")
            assert any(spawn >> at & (1 << 87) - 1 == end for at in range(8 * 200))

    run_exchange(exchange)
