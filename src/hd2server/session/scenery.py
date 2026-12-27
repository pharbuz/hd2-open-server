"""What has become of the windows, lamps, radios and furniture of the map.

The shapes come from ``gamefiles.scenery``. Evidence: docs/reference/map-objects.md, "Scenery that breaks".
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from hd2server.gamefiles.map_bombs import Part
from hd2server.gamefiles.obstacles import Skin
from hd2server.gamefiles.scenery import Piece, Scenery
from hd2server.session import messages
from hd2server.session.world import GONE, World

if TYPE_CHECKING:
    from hd2server.session.fight import Fight
    from hd2server.session.snapshot import Vector


@dataclass(slots=True, eq=False)
class Fragment:
    """The state of one piece of a thing."""

    group: int
    number: int
    piece: Piece
    version: int = 0
    lost: float = 0.0  # Of the health of this version.

    @property
    def is_gone(self) -> bool:
        """Whether nothing changes it any more; the last pieces still stop bullets."""
        healths = self.piece.healths
        return self.version == len(healths) - 1 and (len(healths) > 1 or self.lost >= healths[0])

    @property
    def skins(self) -> Sequence[Skin]:
        if self.is_gone and len(self.piece.healths) == 1:
            return ()
        return self.piece.skins[self.version : self.version + 1]

    def hurt(self, damage: float) -> bool:
        """Take some health away; tell whether it shows another version now.

        [CONFIRMED: static, 0x45ED20; experiment] Damage that is left goes on to the next version. A
        version that has just appeared has the health of the one after it.
        """
        if self.is_gone or (whole := int(damage)) <= 0:
            return False
        before, healths = self.version, self.piece.healths
        self.lost += whole
        left = healths[0] if not self.version else healths[self.version + 1]
        while self.lost >= left and self.version < len(healths) - 1:
            self.lost -= left
            self.version += 1
            if self.version < len(healths) - 1:
                left = healths[self.version + 1]
        return self.version != before


@dataclass(slots=True, eq=False)
class Broken:
    """A thing of which something may be broken."""

    scenery: Scenery
    fragments: tuple[Fragment, ...]
    has_ended: bool = False  # Whether its script knows.
    # The middle of a ball around it, and the square of its radius.
    _middle: Vector = field(init=False)
    _size: float = field(init=False)

    def __post_init__(self) -> None:
        low, high = self.scenery.corners
        x, y, z = ((a + b) / 2 for a, b in zip(low, high, strict=True))
        self._middle = x, y, z
        self._size = sum((b - a) ** 2 for a, b in zip(low, high, strict=True)) / 4

    def is_near(self, origin: Vector, direction: Vector, length: float) -> bool:
        """Tell whether a shot may meet it."""
        x, y, z = (a - b for a, b in zip(self._middle, origin, strict=True))
        ahead = x * direction[0] + y * direction[1] + z * direction[2]
        ahead = max(0.0, min(length, ahead))
        a, b, c = x - ahead * direction[0], y - ahead * direction[1], z - ahead * direction[2]
        return a * a + b * b + c * c <= self._size


class SceneryState:
    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self.things: tuple[Broken, ...] = ()

    def clear(self) -> None:
        points = self._fight.points
        self.things = tuple(
            Broken(thing, tuple(Fragment(group, n, it) for n, it in enumerate(thing.pieces)))
            for group, thing in enumerate(() if points is None else points.scenery)
        )

    def near(self, place: Vector, radius: float) -> list[tuple[Broken, list[tuple[float, Part]]]]:
        """Return the things within the radius of an explosion: their parts with squared distances."""
        return [
            (thing, parts)
            for thing in self.things
            if (
                parts := [
                    (part.distance_squared(place), part)
                    for part in thing.scenery.parts
                    if part.is_near(place, radius)
                ]
            )
        ]

    def hurt(self, losses: Sequence[tuple[Fragment, float]]) -> None:
        """Break what has lost its health, and tell everybody."""
        broken = [fragment for fragment, loss in losses if fragment.hurt(loss)]
        if not broken:
            return
        self._fight.broadcast(messages.broken((it.group, it.number, it.version) for it in broken))
        for thing in dict.fromkeys(self.things[fragment.group] for fragment in broken):
            if not thing.has_ended:
                thing.has_ended = True
                self._fight.scripts.break_down(thing.scenery.thing)

    def now(self, world: World) -> World:
        """Return the map as somebody finds it who joins."""
        return replace(
            world,
            versions=tuple(
                tuple(GONE if it.is_gone else it.version for it in thing.fragments)
                for thing in self.things
            ),
        )
