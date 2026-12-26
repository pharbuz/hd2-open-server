"""The soldiers that belong to a map: the enemies and helpers of a cooperative mission.

For the messages they are like players: the roster describes one with the fields of a player's own
soldier. Layout: docs/reference/cooperative.md, "The roster".
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from hd2server.bits import BitWriter
from hd2server.session.loadout import FIXED_PLACES, IN_BACKPACK, Loadout

_NOTHING, _NO_ZONE = 0xFFFF, 0x3FF
# [CONFIRMED: experiment] What a soldier has whom no script has woken: an animation without a name and
# without a time, then a number that is 0 or 1 for the others [UNKNOWN].
_ANIMATED, _TIME_BITS, _POSTURE_BITS = 1, 16, 3


@dataclass(frozen=True, slots=True)
class Carried:
    """Something that a soldier has when the map begins."""

    place: int  # By the numbers of places in ``loadout``.
    object: int
    item: int


@dataclass(frozen=True, slots=True)
class MapSoldier:
    """A soldier of the map as it is when the map begins."""

    entity: int
    side: int
    soldier: int  # Its number among the soldiers whom players can choose, or 0xFF.
    health: int
    items: tuple[Carried, ...] = ()
    face: str = ""  # Of the one it is in the table of soldiers.

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        worn = {thing.place: thing.object for thing in self.items if thing.place in FIXED_PLACES}
        backpack = [thing.object for thing in self.items if thing.place == IN_BACKPACK]
        items = {thing.object: thing.item for thing in self.items}
        writer.add(0, 1)  # Not in a car or at a gun.
        soldier = Loadout(
            preset=b"",
            soldier=self.soldier,
            zone=_NO_ZONE,
            flags=0,
            health=self.health,
            slots=(_NOTHING,) * len(FIXED_PLACES),
            stacks=(),
            copied=0,
            side=self.side,
        )
        writer.add(*soldier.encode_present(0, self.health, items, worn, backpack))
        writer.add(0, 1)  # Not hidden; a script does that.
        # The scripts also choose faces; those do not run here.
        writer.add(int(bool(self.face)), 1)
        if self.face:
            writer.text(self.face.encode("latin-1"))
        writer.add(_ANIMATED, 1)
        writer.text(b"")
        writer.add(0, _TIME_BITS)
        writer.add(0, _POSTURE_BITS)
