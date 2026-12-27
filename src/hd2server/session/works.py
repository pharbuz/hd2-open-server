"""What takes a player some seconds: a charge, a picture, a lock, a wire, somebody's mine."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING

from hd2server.session import messages, reports
from hd2server.session.explosions import Mine
from hd2server.session.peer import Peer

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

# From the request to the end [CONFIRMED: static, 0x58D110; experiment on Brest].
_CUTTING_TIME, _DISARMING_TIME = 3.9, 4.0
_PLIERS = 59


class Works:
    """One work for each player. Another work, a door or the laying of a mine ends it.

    Whether getting into a car or changing the seat does is [UNKNOWN]; here it does not.
    """

    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self.cut: list[int] = []  # The wires that are cut, in this order.

    def clear(self) -> None:
        """Begin the map again; what was timed before does nothing."""
        for peer in self._fight.peers.values():
            peer.work = None
        self.cut.clear()

    def stop(self, peer: Peer) -> None:
        peer.work = None

    def begin(self, peer: Peer, seconds: float, done: Callable[[], None]) -> None:
        work = peer.work = object()
        asyncio.get_running_loop().call_later(seconds, self._finish, peer, work, done)

    @staticmethod
    def _finish(peer: Peer, work: object, done: Callable[[], None]) -> None:
        if peer.work is not work:  # Also in another life.
            return
        peer.work = None
        if peer.health:
            done()

    # --- What lies on the map ----------------------------------------------

    def cut_wire(self, peer: Peer, number: int) -> None:
        """Begin to cut, from any distance, as on the original.

        Without pliers nobody sees anything; a wire that is cut can be cut again.
        """
        points = self._fight.points
        has_pliers = _PLIERS in peer.items.values()
        if points is None or not 0 <= number < points.world.wires or not has_pliers:
            return
        self._fight.broadcast(messages.acted(peer.number, reports.CUT_WIRE, number, 0))
        self.begin(peer, _CUTTING_TIME, lambda: self._cut(number))

    def _cut(self, number: int) -> None:
        if number not in self.cut:
            self.cut.append(number)
        self._fight.broadcast(messages.wire_cut(number))

    def disarm(self, peer: Peer, wish: reports.Disarming) -> None:
        """Begin to make a mine harmless, also an own one; nobody gets it [CONFIRMED: experiment].

        The original takes away wires and dropped things in this way too, which no real client
        asks for; not here.
        """
        if not self._mine(wish.mine):
            return
        self._fight.broadcast(
            messages.acted(peer.number, reports.DISARM, wish.mine, wish.parameter)
        )
        self.begin(peer, _DISARMING_TIME, lambda: self._disarm(wish.mine))

    def _mine(self, number: int) -> list[tuple[Mine, Peer]]:
        return [entry for entry in self._fight.things.mines if entry[0].number == number]

    def _disarm(self, number: int) -> None:
        for entry in self._mine(number):  # It can have gone off meanwhile.
            self._fight.things.mines.remove(entry)
            self._fight.broadcast(messages.mine_taken_away(number))
