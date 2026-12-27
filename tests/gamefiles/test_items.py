"""The table of items: made up here, and the one of the local game copy."""

from __future__ import annotations

from struct import pack, pack_into

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles
from hd2server.gamefiles.items import ITEM_TABLE, Firearm, FirearmClass, Item, Kind, read_items
from hd2server.session import combat, explosions

_BREN = Firearm(FirearmClass.MACHINE_GUN, 0.1, 2.4, 2.0)


def _entry(weight: float, size: int, kind: int) -> bytes:
    record = bytearray(b"\xcc" * 508)
    pack_into("<I", record, 0, 1)
    pack_into("<fI", record, 4 + 0x6C, weight, size)
    pack_into("<I", record, 4 + 0x84, kind)
    pack_into("<I", record, 4 + 0x2C, 0)
    return bytes(record)


def test_unused_numbers_are_left_out() -> None:
    data = _entry(1.5, 2, 4) + pack("<I", 0) + _entry(0.5, 0, 1)
    assert read_items(data) == {0: Item(1.5, 2, Kind.WEAPON), 2: Item(0.5, 0, Kind.KNIFE)}
    assert read_items(data + b"\xcd" * 6) == read_items(data)
    assert read_items(b"") == {}
    for broken in (data[:-1], data[:510], b"\1\0"):
        with pytest.raises(ValueError, match="invalid table"):
            read_items(broken)


@pytest.mark.parametrize(
    ("kind", "form", "at"), [(4, (0x108, 0), 0x138), (4, (0x108, 5), 0x148), (3, (0x110, 5), 0x150)]
)
def test_ammunition_of_a_weapon(kind: int, form: tuple[int, int], at: int) -> None:
    record = bytearray(_entry(1.5, 2, kind))
    pack_into("<I", record, 4 + form[0], form[1])
    for number, expected in ((198, 198), (-1, None)):
        pack_into("<i", record, 4 + at, number)
        assert read_items(bytes(record))[0].ammunition == expected


@pytest.mark.parametrize(
    ("kind", "stored", "hold"), [(4, 3, 3), (4, 0xCDCDCDCD, None), (4, 0, None), (3, 3, None)]
)
def test_how_a_weapon_is_held(kind: int, stored: int, hold: int | None) -> None:
    record = bytearray(_entry(1.5, 2, kind))
    pack_into("<I", record, 4 + 0x13C, stored)
    pack_into("<8s", record, 4 + 0x2C, b"w_kar98")
    assert read_items(bytes(record))[0].hold == hold
    assert read_items(bytes(record))[0].model == "w_kar98"


@pytest.mark.parametrize(
    ("stored", "rounds"), [(5.0, 5), (255.0, 255), (256.0, 0), (-1.0, 0), (0.5, 0)]
)
def test_rounds_that_a_message_can_tell(stored: float, rounds: int) -> None:
    record = bytearray(_entry(0.1, 0, 0))
    pack_into("<f", record, 4 + 0xAC, stored)
    assert read_items(bytes(record))[0].rounds == rounds


@pytest.mark.parametrize(
    ("kind", "numbers", "damage", "blast"),
    [
        (4, {0x94: 300, 0xBC: 15, 0xC0: 14}, (300, 15, 14), None),
        (4, {0x94: 300, 0xBC: 15}, None, None),
        (1, {0x94: 500}, (500, 0, 0), None),
        (2, {0x94: 2500, 0xAC: 5}, None, (2500, 5, 0)),
        (2, {0x94: 2500, 0xAC: 0}, None, None),  # It reaches nobody, and is divided by.
        (3, {0xE0: 1500, 0xE4: 5}, None, (1500, 5, 0)),
        (0, {0x94: 1, 0xAC: 1, 0xE0: 1, 0xE4: 1}, None, None),
    ],
)
def test_what_an_item_does_to_people(
    kind: int, numbers: dict[int, float], damage: object, blast: object
) -> None:
    record = bytearray(_entry(1.5, 2, kind))
    for at, number in numbers.items():
        pack_into("<f", record, 4 + at, number)
    item = read_items(bytes(record))[0]
    assert (item.damage, item.blast) == (damage, blast)


def test_volume_grows_with_the_size() -> None:
    assert [Item(1.0, size, 0).volume for size in range(3)] == [1, 2, 4]


@pytest.mark.skipif(not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize("sabre", [False, True])
def test_items_of_the_game(sabre: bool) -> None:
    with GameFiles(GAME_DIR, sabre=sabre) as files:
        items = read_items(files.read(ITEM_TABLE))
    assert items[29] == Item(
        pytest.approx(10.13),
        2,
        Kind.WEAPON,
        198,
        "w_bren",
        hold=4,
        firearm=_BREN,
        pause=0.1,
        damage=(550, 75, 2),
    )
    kar98 = items[4]
    # No shot of an honest client falls between two tenths of a second.
    weapons = [item for item in items.values() if item.firearm or item.launch]
    assert all(abs(item.pause * 10 - round(item.pause * 10)) < 1e-6 for item in weapons)
    assert kar98.firearm == Firearm(FirearmClass.RIFLE, *map(pytest.approx, (1.4, 3.8, 0.18)))
    assert kar98.ammunition is not None and items[kar98.ammunition].rounds == 5
    assert items[0].firearm is not None and items[0].firearm.kind == FirearmClass.PISTOL
    loaded = {item.ammunition for item in items.values() if item.ammunition is not None}
    assert {items[number].kind for number in loaded} == {Kind.OTHER}
    assert items[69] == Item(2.0, 2, Kind.HEAD_GEAR, model="B_US_HELMA")
    # Whoever shoots from the hands hurts somebody, but for the flare pistol.
    fixed = {FirearmClass.MOUNTED, FirearmClass.CANNON}
    armed = {n for n, i in items.items() if i.model and i.firearm and i.firearm.kind not in fixed}
    assert armed - {261} <= combat.WEAPONS.keys()
    pistols = {n for n, i in items.items() if i.firearm and i.firearm.kind == FirearmClass.PISTOL}
    assert pistols == combat.PISTOLS & items.keys()
    kinds = {
        Kind.WEAPON: combat.WEAPONS,
        Kind.KNIFE: combat.KNIVES,
        Kind.GRENADE: explosions.GRENADES,
        Kind.MINE: explosions.MINES,
        Kind.HEAD_GEAR: combat.HELMETS,
    }
    for kind, numbers in kinds.items():
        assert {n: items[n].kind for n in numbers if n in items and items[n].kind != kind} == {}
