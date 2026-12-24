"""Doors that players open and close."""

from __future__ import annotations

import asyncio
import logging

from hd2server.session import reports
from hd2server.session.fight import Fight
from hd2server.session.peer import Peer

_MOVE_TIME = 0.75  # seconds; 0.71 to 0.78 in the four captured uses
_LOG = logging.getLogger(__name__)


class Doors:
    def __init__(self, fight: Fight) -> None:
        self._fight = fight

    def use(self, peer: Peer, body: bytes) -> None:
        """Show everybody the use of a door, then the end of its movement."""
        request = reports.used_door(body, peer.number)
        if request is None:
            _LOG.debug("in-game record ignored", extra={"slot": peer.number, "body": body.hex()})
            return
        door, opening = request
        points = self._fight.points
        if points is None or door not in points.world.usable:
            _LOG.debug("not a door", extra={"slot": peer.number, "door": door})
            return
        if not peer.message_allowance.take():
            return
        for moved in points.world.moved_by(door):
            if moved.is_open == opening:
                self._fight.used.discard(moved.entity)
            else:
                self._fight.used.add(moved.entity)
        _LOG.info("door used", extra={"slot": peer.number, "door": door, "opening": opening})
        end = points.world.end_of_use(door, opening=opening)
        self._fight.broadcast(body)
        asyncio.get_running_loop().call_later(_MOVE_TIME, self._finish, end, self._fight.restarts)

    def _finish(self, body: bytes, restarts: int) -> None:
        if restarts == self._fight.restarts:  # A restart puts the doors back.
            self._fight.broadcast(body)
