"""What stops shots and grenades: the walls of the map and the things on it that can be destroyed.

``tree.klz`` has only the walls. The tanks, planes and guns that explosions destroy stand in the way by the
shapes of their own models, until they are gone. Evidence: docs/reference/session-transport-31568.md,
"Things that explode".
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from hd2server.gamefiles.game_map import GameMap, Surface
from hd2server.gamefiles.map_bombs import Skin
from hd2server.session.explosions import Target
from hd2server.session.snapshot import Vector


@dataclass(frozen=True, slots=True)
class Solids:
    walls: GameMap | None
    targets: Sequence[Target]

    def first_surface(self, origin: Vector, direction: Vector, length: float) -> Surface | None:
        """Return what a grenade meets first; it touches the boxes around a thing."""
        maps = [target.bomb.body for target in self.targets if not target.is_gone]
        if self.walls is not None:
            maps.append(self.walls)
        met = (solid.first_surface(origin, direction, length) for solid in maps)
        return min((it for it in met if it is not None), key=lambda it: it.distance, default=None)

    def power_lost(self, origin: Vector, direction: Vector, length: float) -> float:
        """Return what a bullet loses on its way, ``inf`` when something stops it."""
        walls = 0.0 if self.walls is None else self.walls.power_lost(origin, direction, length)
        return walls + sum(skin.cost for _, skin, _ in self.struck(origin, direction, length))

    def struck(
        self, origin: Vector, direction: Vector, length: float
    ) -> list[tuple[float, Skin, Target]]:
        """Return the things in the way of a shot in order; it needs to meet what can be seen."""
        return sorted(self._struck(origin, direction, length), key=lambda found: found[0])

    def _struck(
        self, origin: Vector, direction: Vector, length: float
    ) -> Iterator[tuple[float, Skin, Target]]:
        for target in self.targets:
            if target.is_gone:
                continue
            met = [
                (surface.distance, skin)
                for skin in target.bomb.skins
                if (surface := skin.shape.first_surface(origin, direction, length)) is not None
            ]
            if met:
                yield (*min(met, key=lambda found: found[0]), target)
