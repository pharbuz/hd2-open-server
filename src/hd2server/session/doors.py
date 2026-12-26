"""Doors that players open and close, and scripts too."""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

from hd2server.session import reports
from hd2server.session.peer import Peer
from hd2server.session.world import Door, World, door_locked

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

_MOVE_TIME = 0.75  # seconds; 0.71 to 0.78 in the four captured uses
_IS_CLOSED, _IS_OPEN, _IS_LOCKED = 0, 1, 4  # What scripts are told of a door.
_LOG = logging.getLogger(__name__)


class Doors:
    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._locks: dict[int, bool] = {}  # Those that a script has changed.
        self._scripted: Counter[int] = Counter()  # How often scripts have touched each door.
        self._world: World | None = None  # With these locks.

    def clear(self) -> None:
        """Put the locks back as the map begins."""
        self._locks.clear()
        self._world = None if self._fight.points is None else self._fight.points.world

    def now(self, world: World) -> World:
        """Return the world with the locks as they are, for somebody who joins."""
        return replace(
            world,
            things=tuple(
                (
                    replace(thing, locked=self._locks.get(thing.entity, thing.locked))
                    if isinstance(thing, Door)
                    else thing
                )
                for thing in world.things
            ),
        )

    # --- Scripts -----------------------------------------------------------

    def _door(self, entity: int) -> Door | None:
        things = () if self._world is None else self._world.things
        return next((t for t in things if isinstance(t, Door) and t.entity == entity), None)

    def _is_open(self, door: Door) -> bool:
        return door.is_open != (door.entity in self._fight.used)

    def state(self, entity: int) -> int | None:
        """[CONFIRMED: static, 0x628EB0] The original has two more for a door that moves."""
        if (door := self._door(entity)) is None:
            return None
        return _IS_LOCKED if door.locked else _IS_OPEN if self._is_open(door) else _IS_CLOSED

    def lock(self, entity: int, *, is_locked: bool) -> None:
        """[CONFIRMED: static, 0x624EA0] Only a closed door can be locked; its other wing too."""
        door = self._door(entity)
        if door is None or self._world is None or door.locked == is_locked:
            return
        if is_locked and self._is_open(door):
            return
        self._scripted.update(wing.entity for wing in self._world.wings(entity))
        self._locks[entity] = is_locked
        if door.other_wing is not None:
            self._locks[door.other_wing] = is_locked
        self._world = self.now(self._world)
        self._fight.broadcast(door_locked(entity, is_locked=is_locked))

    def move(self, entity: int, *, opening: bool) -> bool:
        """Open or close a door [CONFIRMED: static, 0x624CC0]; False if it is none."""
        if self._door(entity) is None or self._world is None:
            return False
        self._scripted.update(wing.entity for wing in self._world.wings(entity))
        self._turn(self._world, entity, opening=opening)
        self._fight.broadcast(self._world.end_of_use(entity, opening=opening))
        return True

    def _turn(self, world: World, entity: int, *, opening: bool) -> None:
        """Turn all wings; each begins its script [CONFIRMED: static, 0x624CC0]."""
        for moved in world.moved_by(entity):
            if moved.is_open == opening:
                self._fight.used.discard(moved.entity)
            else:
                self._fight.used.add(moved.entity)
        for wing in world.wings(entity):
            self._fight.scripts.happen(wing.entity, "onuse")

    # --- Players -----------------------------------------------------------

    def use(self, peer: Peer, body: bytes) -> None:
        """Show everybody the use of a door, then the end of its movement."""
        request = reports.used_door(body, peer.number)
        if request is None:
            _LOG.debug("in-game record ignored", extra={"slot": peer.number, "body": body.hex()})
            return
        door, opening = request
        world = self._world
        if world is None or door not in world.usable:
            _LOG.debug("not a door", extra={"slot": peer.number, "door": door})
            return
        if not peer.health or not peer.message_allowance.take():
            return
        self._turn(world, door, opening=opening)
        _LOG.info("door used", extra={"slot": peer.number, "door": door, "opening": opening})
        end = world.end_of_use(door, opening=opening)
        self._fight.broadcast(body)
        since = self._fight.restarts, self._scripted[door]
        asyncio.get_running_loop().call_later(_MOVE_TIME, self._finish, door, end, since)

    def _finish(self, door: int, body: bytes, since: tuple[int, int]) -> None:
        # A restart puts the doors back; what a script has done to this one meanwhile is told.
        if since == (self._fight.restarts, self._scripted[door]):
            self._fight.broadcast(body)
