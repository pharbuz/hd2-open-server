"""What stops shots and grenades: the walls of the map and the things on it.

``tree.klz`` has only the walls. Barrels, mounted guns, ladders and the like stand in the way by the shapes
of their own models; tanks, planes and barrels until they are destroyed. A wreck stops only grenades. Evidence:
docs/reference/session-transport-31568.md, "Things in the way" and "Doors in the way".
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from hd2server.gamefiles.game_map import GameMap, Surface
from hd2server.gamefiles.obstacles import Obstacle, Skin
from hd2server.session.explosions import Target
from hd2server.session.scenery import Broken, Fragment
from hd2server.session.snapshot import Vector


@dataclass(frozen=True, slots=True)
class Solids:
    walls: GameMap | None
    targets: Sequence[Target]
    obstacles: Sequence[Obstacle] = ()
    scenery: Sequence[Broken] = ()  # Only bullets and shells pay for it.
    doors: Sequence[tuple[GameMap, float]] = ()  # Closed, with what each takes from a bullet.

    def first_surface(self, origin: Vector, direction: Vector, length: float) -> Surface | None:
        """Return what a grenade meets first; it touches the boxes around a thing."""
        maps = [body for target in self.targets if (body := target.body) is not None]
        maps += (obstacle.body for obstacle in self.obstacles)
        maps += (leaf for leaf, _ in self.doors)
        if self.walls is not None:
            maps.append(self.walls)
        return _first(maps, origin, direction, length)

    def first_door(self, origin: Vector, direction: Vector, length: float) -> Surface | None:
        """Return the closed door that a shell meets first; it stops there, whatever that costs."""
        return _first([leaf for leaf, _ in self.doors], origin, direction, length)

    def power_lost(self, origin: Vector, direction: Vector, length: float) -> float:
        """Return what a bullet loses on its way, ``inf`` when something stops it."""
        of_things = sum(skin.cost for _, skin, _ in self.struck(origin, direction, length))
        return of_things + self.power_kept(origin, direction, length)

    def power_kept(self, origin: Vector, direction: Vector, length: float) -> float:
        """Return what a bullet loses to walls and to things that it cannot destroy."""
        walls = 0.0 if self.walls is None else self.walls.power_lost(origin, direction, length)
        met = (_nearest(obstacle.skins, origin, direction, length) for obstacle in self.obstacles)
        doors = sum(
            cost
            for leaf, cost in self.doors
            if leaf.first_surface(origin, direction, length) is not None
        )
        return walls + doors + sum(found[1].cost for found in met if found is not None)

    def first_seen(self, origin: Vector, direction: Vector, length: float) -> float | None:
        """Return how far it is to the first visible thing, without the walls."""
        skins = [obstacle.skins for obstacle in self.obstacles]
        skins += (target.bomb.skins for target in self.targets if not target.is_gone)
        met = (_nearest(those, origin, direction, length) for those in skins)
        return min((found[0] for found in met if found is not None), default=None)

    def is_clear(self, origin: Vector, direction: Vector, length: float) -> bool:
        """Tell whether a soldier can look along a ray."""
        if self.walls is not None and not self.walls.is_clear(origin, direction, length):
            return False
        return self.first_seen(origin, direction, length) is None

    def struck(
        self, origin: Vector, direction: Vector, length: float
    ) -> list[tuple[float, Skin, Target | Fragment]]:
        """Return what a shot can destroy on its way, in order."""
        return sorted(self._struck(origin, direction, length), key=lambda found: found[0])

    def _struck(
        self, origin: Vector, direction: Vector, length: float
    ) -> Iterator[tuple[float, Skin, Target | Fragment]]:
        for target in self.targets:
            if target.is_gone:
                continue
            found = _nearest(target.bomb.skins, origin, direction, length)
            if found is not None:
                yield (*found, target)
        yield from self.broken(origin, direction, length)

    def broken(
        self, origin: Vector, direction: Vector, length: float
    ) -> Iterator[tuple[float, Skin, Fragment]]:
        """Yield the scenery that a bullet or a shell meets, in any order."""
        for thing in self.scenery:
            if thing.is_near(origin, direction, length):
                for fragment in thing.fragments:
                    found = _nearest(fragment.skins, origin, direction, length)
                    if found is not None:
                        yield (*found, fragment)


def _first(
    solids: Sequence[GameMap], origin: Vector, direction: Vector, length: float
) -> Surface | None:
    met = (solid.first_surface(origin, direction, length) for solid in solids)
    return min((it for it in met if it is not None), key=lambda it: it.distance, default=None)


def _nearest(
    skins: Sequence[Skin], origin: Vector, direction: Vector, length: float
) -> tuple[float, Skin] | None:
    """Return the first part of a thing that a shot meets, which has to be one that can be seen."""
    met = (
        (surface.distance, skin)
        for skin in skins
        if (surface := skin.shape.first_surface(origin, direction, length)) is not None
    )
    return min(met, key=lambda found: found[0], default=None)
