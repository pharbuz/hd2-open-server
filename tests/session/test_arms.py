"""What weapons do comes from the table of the game that is played."""

from __future__ import annotations

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles
from hd2server.gamefiles.items import ITEM_TABLE, Firearm, FirearmClass, Item, Kind, read_items
from hd2server.session import combat, explosions
from hd2server.session.arms import Arms
from hd2server.session.combat import Weapon
from hd2server.session.explosions import Explosive

_CANNON = Firearm(FirearmClass.CANNON, 5, 6, 0)


def test_without_a_table_the_numbers_of_the_base_game_count() -> None:
    arms = Arms()
    assert arms.weapons == combat.WEAPONS and arms.knives == combat.KNIVES
    assert arms.grenades == explosions.GRENADES and arms.mines == explosions.MINES
    assert arms.of_gun(48, 211) == combat.MOUNTED[211]
    assert arms.of_gun(None, 213) == explosions.SHELLS[213]
    assert arms.of_gun(None, None) is None and arms.of_gun(99, 98) is None


def test_table_comes_first() -> None:
    arms = Arms(
        {
            18: Item(4, 1, Kind.WEAPON, damage=(1, 2, 3)),
            56: Item(1, 0, Kind.KNIFE, damage=(7, 0, 0)),
            60: Item(1, 0, Kind.GRENADE, blast=(8, 9, 0)),
            61: Item(1, 0, Kind.GRENADE, blast=(8, 9, 2.5)),
            70: Item(1, 0, Kind.MINE, blast=(5, 6, 0)),
            46: Item(420, 4, Kind.GRENADE, firearm=_CANNON, blast=(1400, 3, 0), launch=(800, 450)),
            45: Item(420, 4, Kind.GRENADE, firearm=_CANNON, blast=(2500, 8, 0), launch=(700, 90)),
            44: Item(420, 4, Kind.GRENADE, firearm=_CANNON),  # Without its numbers.
            99: Item(1, 1, Kind.WEAPON, damage=(1, 1, 1)),  # Nobody knows that it shoots.
        }
    )
    assert arms.weapons[18] == Weapon(1, 2, 3) and arms.weapons[4] == combat.WEAPONS[4]
    assert 99 not in arms.weapons and arms.of_gun(99, None) is None
    assert arms.knives[56] == 7 and arms.mines[70] == Explosive(5, 6)
    assert arms.grenades[60] == Explosive(8, 9) and arms.grenades[61] == Explosive(8, 9, 2.5)
    # Two guns fire the same shells, but do not do the same.
    assert arms.of_gun(46, 209) == Explosive(1400, 3, to_people=0.5, speed=800, passes=450)
    assert arms.of_gun(44, 209) == explosions.SHELLS[209]
    assert arms.of_gun(45, 209) == Explosive(2500, 8, to_people=0.5, speed=700, passes=90)


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize("sabre", [False, True])
def test_both_games_have_their_own_numbers(sabre: bool) -> None:
    with GameFiles(GAME_DIR, sabre=sabre) as files:
        arms = Arms(read_items(files.read(ITEM_TABLE)))
    others = {23, 26, 28}  # Side by Side, MP 44, BAR.
    for number, weapon in combat.WEAPONS.items():
        found = arms.weapons[number]
        numbers = found.power, found.reach, found.falloff
        same = pytest.approx((weapon.power, weapon.reach, weapon.falloff))
        assert (numbers == same) != (sabre and number in others)
    assert arms.weapons[26].power == (380 if sabre else 333)
    assert arms.knives == combat.KNIVES
    assert arms.grenades == explosions.GRENADES and arms.mines == explosions.MINES
    flak = arms.of_gun(46, 209)
    assert flak == Explosive(1400, 3 if sabre else 5, to_people=0.5, speed=800, passes=450)
    # The Panzer's cannon and machine gun, which no typed number is about.
    assert arms.of_gun(51, 214) == Explosive(3250, 6, to_people=0.5, speed=250, passes=99)
    # Bazooka, Panzerfaust and Panzerschreck.
    assert arms.launchers.keys() == ({38, 39, 264} if sabre else {38, 39})
    assert (arms.launchers[38].speed, arms.launchers[39].speed) == (45, 91)
    assert arms.of_gun(48, 211) == Weapon(450, 75, 2)
