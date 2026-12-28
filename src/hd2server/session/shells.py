"""What cannons and launchers fire, on its way.

[CONFIRMED: static, 0x4670C0, 0x4655A0; experiment] A shell leaves with the speed of its weapon, flies
straight for one pass and falls faster with every pass. It goes through what costs less than its power, such
as leaves and glass, and goes off at everything else, also at a closed door that costs less. One that has flown 600 m is gone. That of a gun on
wheels or on the ground flies the first tenth of a second at once.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from math import hypot, inf
from typing import TYPE_CHECKING

from hd2server.gamefiles.game_map import GameMap
from hd2server.session.explosions import Explosive
from hd2server.session.snapshot import Shot, Vector

if TYPE_CHECKING:
    from hd2server.session.fight import Fight, Fighter

_GRAVITY = 9.8
_PASS = 0.05  # Seconds.
_FARTHEST = 600.0  # Metres.
_AT_ONCE = 0.1  # Seconds.
_FROM_SURFACE = 0.2  # Metres, along the normal of a wall.
_BEFORE_THING = 0.01  # Metres.
_PAST = 0.001  # Metres behind a surface that it went through.
_MOST_SURFACES = 32  # In one pass; local policy.
_MOST_SHELLS = 8  # Of one shooter in the air at once; local policy.


@dataclass(slots=True, eq=False)
class _Shell:
    explosive: Explosive
    by: Fighter
    position: Vector
    velocity: Vector
    left: float  # Of the power with which it goes through things.
    flown: float = 0.0


class Shells:
    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._flying: set[_Shell] = set()

    def clear(self) -> None:
        """Take all of them out of the air for a new round."""
        self._flying.clear()

    def fire(self, by: Fighter, shot: Shot, explosive: Explosive) -> None:
        if sum(shell.by is by for shell in self._flying) >= _MOST_SHELLS:
            return
        x, y, z = (part * explosive.speed for part in shot.direction)
        shell = _Shell(
            explosive,
            by,
            shot.muzzle,
            (x, y, z),
            explosive.passes,
        )
        self._flying.add(shell)
        if by.seat is None or not self._move(shell, _AT_ONCE):
            self._later(shell)

    def _later(self, shell: _Shell) -> None:
        asyncio.get_running_loop().call_later(_PASS, self._go_on, shell)

    def _go_on(self, shell: _Shell) -> None:
        if shell not in self._flying:
            return  # Of a round that is over.
        if not self._fight.is_here(shell.by):
            self._flying.discard(shell)  # Local policy; [UNKNOWN] what the original does.
        elif not self._move(shell, _PASS):
            self._later(shell)

    def _move(self, shell: _Shell, time: float) -> bool:
        """Let it fly on; tell whether that was its end."""
        speed = hypot(*shell.velocity)
        length = speed * time
        x, y, z = (part / speed for part in shell.velocity)
        shot = Shot((x, y, z), shell.position)
        self._flying.discard(shell)  # Also if something goes wrong at its end.
        if self._meets(shell, shot, length) or shell.flown + length > _FARTHEST:
            return True
        self._flying.add(shell)
        shell.flown += length
        shell.position = _along(shot, length)
        x, y, z = shell.velocity
        shell.velocity = x, y - _GRAVITY * time, z
        return False

    def _meets(self, shell: _Shell, shot: Shot, length: float) -> bool:
        """Let it go off at the first thing in its way that stops it."""
        fight, explosive = self._fight, shell.explosive
        reached = [hit.reached for hit, _ in fight.traced(shot, shell.by)]
        thing = fight.in_the_way_of(shell.by).first_seen(shot.muzzle, shot.direction, length)
        if thing is not None:
            reached.append(thing)
        met = fight.wrecks.meet(shot, shell.by)
        if met is not None:
            reached.append(met.distance)
        first = min(reached, default=inf)
        wall = self._wall(shell, shot, length, first)
        nearest = inf if wall is None else wall[0]
        if min(first, nearest) >= length:
            return False
        if wall is not None and nearest <= first:
            place = wall[1]
        else:
            place = _along(shot, first - _BEFORE_THING)
            if met is not None and met.distance == first:
                fight.wrecks.mark(shot, explosive.power, is_bullet=False, car=met.car)
                explosive = fight.wrecks.hit_by_shell(met, explosive, shell.by)
        fight.blasts.explode(place, explosive, shell.by)
        return True

    def _wall(
        self, shell: _Shell, shot: Shot, length: float, first: float
    ) -> tuple[float, Vector] | None:
        """Return how far it is to a wall or closed door that stops the shell, and where it goes off."""
        doors = self._fight.solids_and_doors
        door = doors.first_door(shot.muzzle, shot.direction, min(first, length))
        if door is None:
            return self._fixed(shell, shot, length, first)
        found = self._fixed(shell, shot, length, door.distance)
        if found is not None and found[0] <= door.distance:
            return found
        return door.distance, _before(shot, door.distance, door.normal)

    def _fixed(
        self, shell: _Shell, shot: Shot, length: float, first: float
    ) -> tuple[float, Vector] | None:
        """Return the same for the walls and the scenery alone.

        [CONFIRMED: static, 0x4655A0] Scenery on the way stops it like a wall, and breaks in any case.
        Nothing breaks behind ``first``, where the shell meets something else.
        """
        walls, solids = self._fight.walls or GameMap(), self._fight.solids
        way = min(first, length)
        pieces = sorted(solids.broken(shot.muzzle, shot.direction, way), key=lambda it: it[0])
        start = 0.0
        for _ in range(_MOST_SURFACES):
            at = _along(shot, start)
            surface = walls.first_surface(at, shot.direction, length - start)
            wall = inf if surface is None else start + surface.distance
            while pieces and pieces[0][0] <= wall:
                distance, skin, piece = pieces.pop(0)
                self._fight.scenery.hurt([(piece, shell.explosive.power)])
                if skin.cost > shell.left:
                    return distance, _along(shot, distance - _BEFORE_THING)
                shell.left -= skin.cost
            if surface is None or start + surface.distance >= length:
                return None  # Where this pass ends the next one begins.
            cost = walls.power_lost(at, shot.direction, surface.distance + _PAST)
            if cost > shell.left:
                break
            shell.left -= cost
            start += surface.distance + _PAST
        else:
            return None
        distance = start + surface.distance
        return distance, _before(shot, distance, surface.normal)


def _before(shot: Shot, way: float, normal: Vector) -> Vector:
    """Return where a shell goes off that meets a surface."""
    x, y, z = _along(shot, way)
    a, b, c = (part * _FROM_SURFACE for part in normal)
    return x + a, y + b, z + c


def _along(shot: Shot, way: float) -> Vector:
    x, y, z = (a + b * way for a, b in zip(shot.muzzle, shot.direction, strict=True))
    return x, y, z
