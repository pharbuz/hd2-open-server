"""The mines that players lay: when one lies on the ground and what sets it off."""

from __future__ import annotations

import asyncio
from time import monotonic
from typing import TYPE_CHECKING

from hd2server.session import explosions, messages
from hd2server.session.peer import Peer
from hd2server.session.troops import MapBody
from hd2server.session.vehicles import Vehicles
from hd2server.session.world import Car
from hd2server.session.wrecks import stands_on

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

# Local policy. Every mine is one record for whoever joins, and those may not pile up.
_MAX_MINES = 64


class Mines:
    """What players do with mines; those on the ground are in ``Things.mines``."""

    def __init__(self, fight: Fight, vehicles: Vehicles) -> None:
        self._fight = fight
        self._vehicles = vehicles

    def forget(self, peer: Peer) -> None:
        """Take away the mines of a player who left.

        Local policy: the next player with this number must not own these. The message is that of
        a mine that somebody has disarmed; what the original does was not recorded.
        """
        for entry in [entry for entry in self._fight.things.mines if entry[1] is peer]:
            self._fight.things.mines.remove(entry)
            self._fight.broadcast(messages.mine_taken_away(entry[0].number))

    def begin(self, peer: Peer) -> None:
        if peer.held_item in explosions.MINES and peer.laying is None and peer.seat is None:
            peer.laying = peer.held
            self._fight.works.stop(peer)
            self._fight.broadcast(messages.laying_mine(peer.number))
            asyncio.get_running_loop().call_later(
                explosions.MINE_LAID_AFTER, self.lay, peer, peer.held, self._fight.restarts
            )

    def lay(self, peer: Peer, number: int | None, restarts: int) -> None:
        """Put the mine from the player's hands on the ground."""
        fight = self._fight
        if (
            restarts != fight.restarts
            or fight.peers.get(peer.number) is not peer
            or not peer.health
            or number is None
            or not number == peer.laying == peer.held
            or fight.points is None
        ):
            return
        peer.laying = None
        position, normal = explosions.mine_place(fight.walls, peer.position, peer.yaw)
        geometry = fight.points.geometry
        if (
            not geometry.holds(*geometry.quantize(position))
            or len(fight.things.mines) >= _MAX_MINES
        ):
            return
        mine = explosions.Mine(
            fight.things.new_number(),
            peer.number,
            peer.items[number],
            position,
            normal,
            monotonic() + explosions.MINE_ARMED_AFTER,
        )
        peer.use_up(number)
        fight.things.mines.append((mine, peer))
        fight.broadcast(messages.mine_laid(mine, geometry))

    def step_on(self, peer: Peer) -> None:
        now = monotonic()
        for mine, owner in self._fight.things.mines:
            if (
                mine.item == explosions.PLAYER_MINE
                and owner is not peer
                and now >= mine.armed_at
                and mine.is_touched(peer.position)
            ):
                self._set_off(mine, owner)
                return

    def drive_over(self, driver: Peer | MapBody, car: Car) -> bool:
        """Let a heavy mine go off under a wheel of a car that anybody but the owner drives.

        The car can be a moment older than where the driver has it now; it stays there then.
        """
        now = monotonic()
        for mine, owner in self._fight.things.mines:
            if (
                mine.item == explosions.CAR_MINE
                and owner is not driver
                and now >= mine.armed_at
                and stands_on(car, mine.position)
            ):
                newest = self._vehicles.car(car.entity)
                self._vehicles.put(car.entity, car.position)
                self._set_off(mine, owner)
                after = self._vehicles.car(car.entity)
                if newest is not None and after is not None and not after.is_wrecked:
                    self._vehicles.put(car.entity, newest.position)
                return True
        return False

    def _set_off(self, mine: explosions.Mine, owner: Peer) -> None:
        self._fight.things.mines.remove((mine, owner))
        self._fight.broadcast(messages.mine_gone(mine.number))
        self._fight.blasts.explode(mine.blast, self._fight.arms.mines[mine.item], owner)
