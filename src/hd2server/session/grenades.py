"""Grenades between the hand and the explosion."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from hd2server.session import combat, explosions
from hd2server.session.peer import Peer
from hd2server.session.snapshot import Shot, Throw

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

_MAX_FLYING = 8  # Of one player.


class Grenades:
    def __init__(self, fight: Fight) -> None:
        self._fight = fight

    def throw(self, peer: Peer, throw: Throw) -> None:
        """Let a grenade fly that the player really has."""
        bagged = peer.bagged_grenades()
        if throw.quick:
            # Which one the client takes is not known, so none leaves the list: a wrong guess
            # would make the server ignore the client's next move of that one.
            left = bagged[: max(0, len(bagged) - peer.quick_throws)]
            number = left[-1] if left else None
        else:
            number = peer.held if peer.held_item in explosions.GRENADES else None
        start = Shot(throw.direction, throw.hand)
        if (
            number is None
            or peer.flying >= _MAX_FLYING
            or not combat.is_plausible(start, peer.position, combat.MAX_MUZZLE_DISTANCE)
        ):
            return
        explosive = self._fight.arms.grenades[peer.items[number]]
        if throw.quick:
            peer.quick_throws += 1
        else:
            peer.use_up(number)
        peer.flying += 1
        grenade = explosions.Grenade.thrown(explosive, throw.hand, throw.direction, throw.strength)
        now = asyncio.get_running_loop().time()
        self._fly_later(grenade, peer, self._fight.restarts, now)

    def _fly_later(
        self, grenade: explosions.Grenade, thrower: Peer, restarts: int, now: float
    ) -> None:
        asyncio.get_running_loop().call_at(
            now + explosions.THROW_STEP, self.fly, grenade, thrower, restarts, now
        )

    def fly(self, grenade: explosions.Grenade, thrower: Peer, restarts: int, before: float) -> None:
        if (
            restarts != self._fight.restarts
            or self._fight.peers.get(thrower.number) is not thrower  # Nobody to name as the cause.
            or grenade.is_lost
        ):
            thrower.flying -= 1
            return
        touched = grenade.explosive.fuse is None and self.touches_player(grenade, thrower)
        if touched or grenade.advance(self._fight.solids_and_doors):
            thrower.flying -= 1
            self._fight.blasts.explode(grenade.position, grenade.explosive, thrower)
        else:
            self._fly_later(grenade, thrower, restarts, before + explosions.THROW_STEP)

    def touches_player(self, grenade: explosions.Grenade, thrower: Peer) -> bool:
        """Stop a grenade without a fuse at the first player in its next step.

        [CONFIRMED: experiment] One that begins in the body of somebody else passes that body too.
        """
        is_new = grenade.age < explosions.LEAVES_THROWER_AFTER
        direction, length = grenade.way(explosions.THROW_STEP)
        start = Shot(direction, grenade.position)
        surface = self._fight.solids_and_doors.first_surface(grenade.position, direction, length)
        length = length if surface is None else surface.distance
        reached = [
            hit.reached
            for other in self._fight.everybody()
            if other.health
            and not self._fight.wrecks.is_shielded(other)
            and not (is_new and other is thrower)
            and not (is_new and explosions.is_within(grenade.position, other.position, 0))
            and (hit := self._fight.trace(start, other)) is not None
            and hit.reached <= length
        ]
        met = self._fight.wrecks.meet(start)
        if met is not None and met.distance <= length:
            reached.append(met.distance)
        if reached:
            grenade.go(direction, min(reached))
        return bool(reached)
