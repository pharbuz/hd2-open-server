"""The soldiers that belong to a map: the enemies and helpers of a cooperative mission.

For the messages they are like players: the roster describes one with the fields of a player's own
soldier. Layout: docs/reference/cooperative.md, "The roster".
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from hd2server.bits import BitWriter
from hd2server.session.loadout import FIXED_PLACES, IN_BACKPACK, Loadout
from hd2server.session.snapshot import Vector

_NOTHING, _NO_ZONE = 0xFFFF, 0x3FF
# [CONFIRMED: experiment] What a soldier has whom no script has woken: an animation without a name and
# without a time, then a number that is 0 or 1 for the others [UNKNOWN].
_TIME_BITS, _POSTURE_BITS = 16, 3


@dataclass(frozen=True, slots=True)
class Carried:
    """Something that a soldier has when the map begins."""

    place: int  # By the numbers of places in ``loadout``.
    object: int
    item: int


NO_NUMBER = 0xFF


@dataclass(frozen=True, slots=True)
class MapSoldier:
    """What the roster tells about a soldier of the map."""

    entity: int
    side: int
    soldier: int  # Its number among the soldiers whom players can choose, or NO_NUMBER.
    health: int
    items: tuple[Carried, ...] = ()
    face: str = ""  # From a script, or of the one it is in the table of soldiers.
    is_hidden: bool = False
    was_woken: bool = False
    animation: tuple[str, int] = ("", 0)  # One that goes on, and its time.
    body: tuple[int, int] | None = None  # The bits of the place where a dead one lies.
    seat: tuple[int, int] | None = None  # The gun behind which he sits, and the place there.

    def _things(self) -> tuple[dict[int, int], dict[int, int], list[int]]:
        """Return all things by object, those in the fixed places, and those in the backpack."""
        return (
            {thing.object: thing.item for thing in self.items},
            {thing.place: thing.object for thing in self.items if thing.place in FIXED_PLACES},
            [thing.object for thing in self.items if thing.place == IN_BACKPACK],
        )

    def write_things(self, writer: BitWriter) -> None:
        """Write what the soldier has, as when the map begins again."""
        Loadout.write_things(writer, *self._things())

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        items, worn, backpack = self._things()
        writer.add(int(self.seat is not None), 1)
        if self.seat is not None:
            writer.add(self.seat[0], 10)
            writer.add(self.seat[1], 5)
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
        if self.body is not None:
            writer.add(*self.body)
        writer.add(int(self.is_hidden), 1)
        writer.add(int(bool(self.face)), 1)
        if self.face:
            writer.text(self.face.encode("cp1250", "replace"))
        name, time = self.animation
        has_one = bool(name) or not self.was_woken
        writer.add(int(has_one), 1)
        if has_one:
            writer.text(name.encode("cp1250", "replace"))
            writer.add(time & (1 << _TIME_BITS) - 1, _TIME_BITS)
        writer.add(0, _POSTURE_BITS)


@dataclass(frozen=True, slots=True)
class Stationed:
    """Where a soldier of the map stands when the map begins."""

    name: str  # In lower case; the scripts call it so.
    soldier: MapSoldier
    position: Vector
    yaw: float  # Radians.
    party: int = 2  # 2: an enemy.
    sight: float = 0.0  # Metres, and so is
    hearing: float = 0.0
    shooting: int = 0  # Per cent.
    reactions: int = 100
    voices: int = 0  # Which set of them; the first one is empty.
