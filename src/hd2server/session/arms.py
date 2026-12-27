"""What weapons do: the numbers of the played game's item table, by item number.

The base game and Sabre Squadron have a table each, and some weapons differ. Without the game's files
the numbers of the base game in ``combat`` and ``explosions`` count.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from hd2server.gamefiles.items import FirearmClass, Item
from hd2server.session import combat, explosions
from hd2server.session.combat import Weapon
from hd2server.session.explosions import Explosive

_TO_PEOPLE = 0.5  # Of the power of a shell.


class Arms:
    """What a hit of each weapon does; only the numbers come from the table, not what is known to work."""

    def __init__(self, table: Mapping[int, Item] | None = None) -> None:
        self._table = table or {}
        self.weapons = {n: self._weapon(n, known) for n, known in combat.WEAPONS.items()}
        self.knives = {n: self._weapon(n, Weapon(p, 0, 0)).power for n, p in combat.KNIVES.items()}
        self.grenades = {n: self._explosive(n, e) for n, e in explosions.GRENADES.items()}
        self.launchers = {
            number: shell
            for number, item in self._table.items()
            if item.firearm is None and (shell := _shell(item)) is not None
        }
        self.mines = {n: self._explosive(n, e) for n, e in explosions.MINES.items()}

    def _weapon(self, item: int, known: Weapon) -> Weapon:
        there = self._table.get(item)
        return known if there is None or there.damage is None else Weapon(*there.damage)

    def _explosive(self, item: int, known: Explosive) -> Explosive:
        there = self._table.get(item)
        if there is None or there.blast is None:
            return known
        power, radius, fuse = there.blast
        return replace(known, power=power, radius=radius, fuse=fuse or None)

    def of_gun(self, weapon: int | None, ammunition: int | None) -> Weapon | Explosive | None:
        """Return what a mounted gun or the gun of a car does: with bullets, or with shells."""
        there = None if weapon is None else self._table.get(weapon)
        if there is not None and there.firearm is not None:
            is_cannon = there.firearm.kind == FirearmClass.CANNON
            if is_cannon and (shell := _shell(there)) is not None:
                return shell
            if not is_cannon and there.damage is not None:
                return Weapon(*there.damage)
        if ammunition is None:
            return None
        return combat.MOUNTED.get(ammunition) or explosions.SHELLS.get(ammunition)


def _shell(item: Item) -> Explosive | None:
    if item.blast is None or item.launch is None:
        return None
    power, radius, _ = item.blast
    speed, passes = item.launch
    return Explosive(power, radius, to_people=_TO_PEOPLE, speed=speed, passes=passes)
