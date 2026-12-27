"""An explosion: a front that goes from thing to thing.

[CONFIRMED: static, 0x726C90, 0x727640, 0x74B8A0 of HD2DS.exe; experiment] The program lists what is within the radius, and hurts
one thing after the other when the front has reached the square of its distance.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field
from math import ceil
from time import monotonic
from typing import TYPE_CHECKING

from hd2server.gamefiles.game_map import Grid
from hd2server.gamefiles.map_bombs import Part
from hd2server.session import explosions
from hd2server.session.explosions import Explosive, Target
from hd2server.session.peer import Peer
from hd2server.session.scenery import Broken
from hd2server.session.snapshot import Vector
from hd2server.session.troops import MapBody
from hd2server.session.world import Car

if TYPE_CHECKING:
    from hd2server.session.fight import Fight, Fighter

_STEP = 0.1  # Seconds.
_AT_ONCE, _EACH_STEP = 40.0, 20.0  # Square metres [CONFIRMED: experiment].

type Victim = Peer | MapBody | Car | Target | Broken | None  # None: something that nothing hurts.


@dataclass(slots=True)
class _Entry:
    square: float  # Of its distance from the explosion.
    middle: Vector
    victim: Victim = None
    part: Part | None = None  # The one of the victim.
    came: float = (
        0.0  # When it came into its cell of the grid; what the map brings was always there.
    )
    life: int | None = None  # Which one of a player.


@dataclass(slots=True)
class _Blast:
    place: Vector
    explosive: Explosive
    by: Fighter | None
    restarts: int
    reach: float
    waiting: deque[_Entry]
    front: float = _AT_ONCE
    hurt: list[Victim] = field(default_factory=list)  # Everything is hurt once.

    def loss(self, entry: _Entry) -> float:
        return self.explosive.loss(entry.square, self.reach)


def in_turn(found: list[_Entry]) -> list[_Entry]:
    """Return the entries in the order in which the front hurts them; ``found`` as the program finds them.

    [CONFIRMED: static, 0x726F4A; experiment] It begins with the last one and puts each before the first
    that is farther away, but does not look at the last of the list: something near can so come behind
    something far, and waits.
    """
    turns: list[_Entry] = []
    for entry in reversed(found):
        behind = (n for n, other in enumerate(turns[:-1]) if entry.square < other.square)
        turns.insert(next(behind, len(turns)), entry)
    return turns


def _life(body: Fighter) -> int | None:
    """Tell the lives of a player apart: each has its own objects."""
    return body.first_object if isinstance(body, Peer) else None


class Blasts:
    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._came: dict[tuple[bool, int], tuple[tuple[int, int], float]] = {}

    @property
    def _grid(self) -> Grid:
        return Grid() if self._fight.walls is None else self._fight.walls.grid

    def clear(self) -> None:
        self._came.clear()

    def advance(self) -> None:
        """Look who has gone into another cell of the grid."""
        fight, grid, now = self._fight, self._grid, monotonic()
        moving = [((True, car.entity), car.position) for car in fight.vehicles.cars]
        moving += [
            ((False, body.number), body.position) for body in fight.everybody() if body.health
        ]
        came = {}
        for key, place in moving:
            cell, before = grid.cell(place), self._came.get(key)
            came[key] = before if before is not None and before[0] == cell else (cell, now)
        self._came = came

    def explode(self, place: Vector, explosive: Explosive, by: Fighter | None) -> None:
        """Hurt everybody near an explosion, the one who caused it too, and what can explode.

        When the one who caused it has left, only other things are hurt. None: it was the map.
        """
        self.advance()
        grid = self._grid
        found = sorted(
            self._within(place, explosive.radius), key=lambda it: (grid.cell(it.middle), it.came)
        )
        if found:
            reach = max(explosive.radius, *(entry.square for entry in found))
            waiting = deque(in_turn(found))
            self._go_on(_Blast(place, explosive, by, self._fight.restarts, reach, waiting))

    def _within(self, place: Vector, radius: float) -> Iterator[_Entry]:
        """Yield what an explosion finds.

        A cell keeps its things in the order in which they came in [CONFIRMED: static, 0x73B580]:
        first what the map brings, and the pieces of a wreck when they lie still.
        """
        fight = self._fight
        for target in fight.targets:
            victim = None if target.is_gone else target
            came = target.fell_at if target.is_gone else 0.0
            for square, part in target.near(place, radius):
                yield _Entry(square, part.middle, victim, part, came)
        for thing, parts in fight.scenery.near(place, radius):
            is_over = all(fragment.is_gone for fragment in thing.fragments)
            for square, part in parts:
                yield _Entry(square, part.middle, None if is_over else thing, part)
        for door in () if fight.points is None else fight.points.doors:
            if door.is_near(place, radius):
                yield _Entry(door.distance_squared(place), door.middle)
        for car, square in fight.wrecks.near(place, radius):
            yield _Entry(square, car.position, car, came=self._came[True, car.entity][1])
        for peer in fight.everybody():
            if (
                peer.health
                and not fight.wrecks.is_shielded(peer)  # [CONFIRMED: experiment]
                and explosions.is_within(place, peer.position, radius)
            ):
                square = explosions.distance_squared(place, peer.position, peer.yaw, peer.held_item)
                came = self._came[False, peer.number][1]
                yield _Entry(square, peer.position, peer, came=came, life=_life(peer))

    def _go_on(self, blast: _Blast) -> None:
        """Hurt what the front has reached, and come back later for the rest."""
        fight, scenery = self._fight, []
        while blast.waiting and blast.restarts == fight.restarts:
            if (missing := blast.waiting[0].square - blast.front) > 0:
                steps = ceil(missing / _EACH_STEP)
                blast.front += steps * _EACH_STEP
                asyncio.get_running_loop().call_later(steps * _STEP, self._go_on, blast)
                break
            entry = blast.waiting.popleft()
            victim = entry.victim
            if victim is None or any(victim is other for other in blast.hurt):
                continue
            if self._is_sheltered(entry, blast.place):
                continue
            blast.hurt.append(victim)
            if isinstance(victim, Broken):
                # [CONFIRMED: static, experiment] Every piece of a thing loses the same.
                loss = blast.loss(entry)
                scenery += [(fragment, loss) for fragment in reversed(victim.fragments)]
            else:
                self._hurt(blast, entry, victim)
        fight.scenery.hurt(scenery)

    def _is_sheltered(self, entry: _Entry, place: Vector) -> bool:
        walls = self._fight.walls
        if isinstance(entry.victim, Car):
            return not self._fight.wrecks.is_open(walls, entry.victim, place)
        if entry.part is not None:
            # Other things do not count as something in between [CONFIRMED: experiment].
            return walls is not None and not explosions.is_clear(walls, entry.part.origin, place)
        assert isinstance(entry.victim, Peer | MapBody)
        return not explosions.is_open(walls, place, entry.victim.position)

    def _hurt(self, blast: _Blast, entry: _Entry, victim: Peer | MapBody | Car | Target) -> None:
        fight, by, loss = self._fight, blast.by, blast.loss(entry)
        if isinstance(victim, Target):
            if victim.is_gone:
                return  # Another explosion was there first.
            armour = 0.0 if entry.part is None else entry.part.armour
            fight.damage_targets([(victim, loss - armour)], by if isinstance(by, Peer) else None)
            return
        loss *= blast.explosive.to_people
        if isinstance(victim, Car):
            fight.wrecks.hit_by_blast(victim, blast.place, loss, by)
        elif fight.wrecks.is_shielded(victim):
            return  # [UNKNOWN] what the original does with who got in while the front came.
        elif (by is None or fight.is_here(by)) and self._is_same(entry, victim):
            fight.hurt_by_blast(victim, loss, by, is_of_the_map=by is None)

    def _is_same(self, entry: _Entry, victim: Fighter) -> bool:
        """Tell whether a player is still there, and in the life in which the explosion found them."""
        return self._fight.is_here(victim) and entry.life == _life(victim)
