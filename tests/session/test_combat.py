"""Hits against what the original server did, captures/original-hits-*-2026-12-22.log."""

from __future__ import annotations

from hashlib import sha256
from math import inf
from struct import unpack_from

import pytest

from conftest import GAME_DIR
from hd2server.bits import BitWriter
from hd2server.gamefiles.game_map import GameFiles
from hd2server.session import combat, explosions, soldiers
from hd2server.session.snapshot import Shot


def _hit(
    height: float, side: float = 0.0, distance: float = 2.5, stance: int = 0
) -> combat.Hit | None:
    shot = Shot((0.0, 0.0, 1.0), (10.0 + side, 5.0 + height, 20.0 - distance))
    return combat.trace(shot, combat.Pose((10.0, 5.0, 20.0), stance))


@pytest.mark.parametrize(
    ("height", "side", "part"),
    [
        (0.1, 0.0, 6),
        (0.5, 0.12, 6),
        (0.9, 0.0, 6),
        (1.1, 0.0, 0),
        (1.4, 0.1, 0),
        (1.2, 0.25, 2),
        (1.55, 0.0, 1),
        (1.7, 0.0, 11),
        (1.9, 0.0, None),
        (0.5, 0.3, None),
        (1.2, 0.5, None),
    ],
)
def test_parts_of_a_standing_player(height: float, side: float, part: int | None) -> None:
    hit = _hit(height, side)
    assert (hit and hit.part) == part


@pytest.mark.parametrize(
    ("stance", "height", "part"),
    [(2, 0.1, 6), (2, 0.6, 0), (2, 1.0, 0), (2, 1.1, None), (1, 0.15, 0), (1, 0.45, None)],
)
def test_lower_stances(stance: int, height: float, part: int | None) -> None:
    hit = _hit(height, stance=stance)
    assert (hit and hit.part) == part


def test_place_and_distance_of_a_hit() -> None:
    hit = _hit(1.25, 0.1, 50.0)
    assert hit is not None
    assert hit.distance == pytest.approx(49.45)
    assert hit.offset == pytest.approx((0.1, 1.25, -0.55))


def test_shots_from_above_behind_and_beside() -> None:
    down = Shot((0.0, -1.0, 0.0), (0.05, 5.0, 0.0))
    hit = combat.trace(down, combat.Pose((0.0, 0.0, 0.0)))
    assert hit is not None
    assert hit.part == combat.HEAD
    assert combat.trace(down, combat.Pose((3.0, 0.0, 0.0))) is None
    away = Shot((0.0, 0.0, -1.0), (0.0, 1.2, -1.0))
    assert combat.trace(away, combat.Pose((0.0, 0.0, 0.0))) is None


@pytest.mark.parametrize(
    ("item", "distance", "damage"),
    [(29, 40.0, 550), (29, 75.0, 550), (29, 105.0, 490), (18, 30.0, 340), (18, 50.0, 230)],
)
def test_damage_falls_off(item: int, distance: float, damage: int) -> None:
    assert combat.WEAPONS[item].damage(distance) == damage


def test_damage_is_never_negative() -> None:
    assert combat.WEAPONS[0].damage(500.0) == 0


@pytest.mark.parametrize(("power", "left"), [(340, 38), (480, 66), (550, 80), (100, 0)])
def test_helmet(power: int, left: int) -> None:
    assert combat.through_helmet(power) == left


@pytest.mark.parametrize(
    ("direction", "muzzle", "plausible"),
    [
        ((1.0, 0.0, 0.0), (0.0, 1.5, 0.5), True),
        ((1.0, 0.0, 0.0), (0.0, 1.5, 5.0), False),
        ((0.0, 0.0, 0.0), (0.0, 1.5, 0.0), False),
        ((3e38, 3e38, 3e38), (0.0, 1.5, 0.0), False),
        ((inf, 0.0, 0.0), (0.0, 1.5, 0.0), False),
    ],
)
def test_plausible_shots(
    direction: tuple[float, float, float], muzzle: tuple[float, float, float], plausible: bool
) -> None:
    assert combat.is_plausible(Shot(direction, muzzle), (0.0, 0.0, 0.0), 4.0) is plausible


def test_health_of_soldiers() -> None:
    assert [soldiers.soldier(number).health for number in (0, 1, 64, 65, 122)] == [
        515,
        585,
        450,
        800,
        800,
    ]
    assert soldiers.soldier(127).health == 800


@pytest.mark.skipif(not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize("sabre", [False, True])
def test_numbers_are_those_of_the_games_item_table(sabre: bool) -> None:
    with GameFiles(GAME_DIR, sabre=sabre) as files:
        data = files.read("tables\\items.sav")
    items, at = [], 0
    while at < len(data):  # A flag, then 504 bytes for an item that exists.
        there = data[at : at + 4] == b"\1\0\0\0"
        items.append(data[at + 4 : at + 508] if there else b"")
        at += 508 if there else 4
    names = [item[0x54:0x70].split(b"\0")[0].decode("cp1250").strip() for item in items]
    assert (names[0], names[18], names[29]) == ("Parabellum P08", "MP 40", "Bren gun")
    for number, power in combat.KNIVES.items():
        assert names[number].startswith("knife")
        assert power == unpack_from("<f", items[number], 0x94)[0]
    # Three weapons differ in Sabre Squadron (B52); its own ones are only in its table.
    others = {23, 26, 28} if sabre else {260, 262, 263}
    for number, weapon in combat.WEAPONS.items():
        if number in others:
            continue
        assert weapon.power == unpack_from("<f", items[number], 0x94)[0]
        assert (weapon.reach, weapon.falloff) == pytest.approx(
            unpack_from("<2f", items[number], 0xBC)
        )
    # Mounted guns are found by what they fire.
    for number, weapon in combat.MOUNTED.items():
        guns = [
            (*unpack_from("<f", item, 0x94), *unpack_from("<2f", item, 0xBC))
            for item in items
            if item and unpack_from("<I", item, 0x84)[0] == 4
            if unpack_from("<I", item, 0x148)[0] == number
        ]
        assert pytest.approx((weapon.power, weapon.reach, weapon.falloff)) in guns
    for number, name in ((209, "flak 38"), (213, "KwK 40 (Tiger)")):
        gun = items[names.index(name)]
        assert unpack_from("<I", gun, 0x150)[0] == number
        shell = explosions.SHELLS[number]
        if not (sabre and number == 209):  # Another one of B52.
            assert (shell.power, shell.radius) == unpack_from("<2f", gun, 0xE0)


def _record(number: int) -> int:
    writer = BitWriter()
    soldiers.write(writer, soldiers.soldier(number))
    assert writer.width == 87
    assert writer.value >> 66 == 50 | 80 << 7  # The same for everybody.
    return writer.value & (1 << 66) - 1


def test_soldiers_have_named_abilities() -> None:
    # The numbers that the client shows for two of them.
    british, german = soldiers.soldier(0), soldiers.soldier(13)
    assert (british.health, british.strength, british.stamina, british.shooting) == (
        515,
        21,
        75,
        75,
    )
    assert (british.stealth, british.first_aid, british.lock_picking) == (37, 15, 70)
    assert (german.health, german.strength, german.stamina, german.shooting) == (535, 25, 49, 74)
    assert (german.stealth, german.first_aid, german.lock_picking) == (68, 55, 15)
    assert _record(0) == 0x230F4B425E12B2E03
    # All answers of the original server, as they were recorded in bits.
    answers = b"".join(_record(number).to_bytes(9, "little") for number in range(66))
    assert sha256(answers).hexdigest().startswith("8052a167fe3750af")


def test_every_part_has_a_factor() -> None:
    assert set(combat.PART_FACTORS) == {*range(10), combat.HEAD}
