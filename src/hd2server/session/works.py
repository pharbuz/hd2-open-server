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
    """One work for each player; whatever else he begins ends it, as recorded with several."""

    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._now: dict[int, object] = {}  # By the number of the player.
        self.cut: list[int] = []  # The wires that are cut, in this order.

    def clear(self) -> None:
        """Begin the map again; what was timed before does nothing."""
        self._now.clear()
        self.cut.clear()

    def stop(self, peer: Peer) -> None:
        self._now.pop(peer.number, None)

    def is_busy(self, peer: Peer) -> bool:
        return peer.number in self._now

    def begin(self, peer: Peer, seconds: float, done: Callable[[], None]) -> None:
        work = self._now[peer.number] = object()
        asyncio.get_running_loop().call_later(seconds, self._finish, peer, peer.spawn, work, done)

    def _finish(
        self, peer: Peer, life: messages.Spawn | None, work: object, done: Callable[[], None]
    ) -> None:
        # Another life has another start.
        if self._now.get(peer.number) is not work:
            return
        del self._now[peer.number]
        if peer.health and peer.spawn is life:
            done()

    # --- What lies on the map ----------------------------------------------

    def cut_wire(self, peer: Peer, number: int) -> None:
        """Without pliers nobody sees anything; a wire that is cut can be cut again, as there."""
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
