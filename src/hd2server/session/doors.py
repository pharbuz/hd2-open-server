"""Doors that players open and close, and scripts too."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from hd2server.session import reports
from hd2server.session.peer import Peer
from hd2server.session.script_machine import PASS
from hd2server.session.world import NO_KEY, Door, World, door_locked, door_wrong_key

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

_MOVE_TIME = 0.75  # From the request to the movement in seconds; 0.65 to 0.78 in 28 recorded uses.
# What scripts are told of a door; the two in the middle while it moves.
_IS_CLOSED, _IS_OPEN, _OPENS, _CLOSES, _IS_LOCKED = range(5)
_LOG = logging.getLogger(__name__)


class Doors:
    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._locks: dict[int, bool] = {}  # Those that a script or a player has changed.
        self._moving: dict[int, float] = {}  # For how many passes of the scripts still.
        self._world: World | None = None  # With these locks.

    def clear(self) -> None:
        """Put the locks back as the map begins."""
        self._locks.clear()
        self._moving.clear()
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
        """[CONFIRMED: static, 0x628EB0, 0x625AB0; experiment on Burma1]"""
        if (door := self._door(entity)) is None:
            return None
        if door.locked:
            return _IS_LOCKED
        if entity in self._moving:
            return _OPENS if self._is_open(door) else _CLOSES
        return _IS_OPEN if self._is_open(door) else _IS_CLOSED

    def go_through(self) -> None:
        """Let a pass of the scripts go by."""
        self._moving = {door: left - 1 for door, left in self._moving.items() if left > 1}

    def lock(self, entity: int, *, is_locked: bool) -> None:
        if self._can_be(entity, is_locked=is_locked):
            self._set(entity, is_locked=is_locked)
            self._fight.broadcast(door_locked(entity, is_locked=is_locked))

    def _can_be(self, entity: int, *, is_locked: bool) -> bool:
        """[CONFIRMED: static, 0x624EA0] Only a door that stands closed can be locked."""
        state = self.state(entity)
        return state == _IS_CLOSED if is_locked else state == _IS_LOCKED

    def _set(self, entity: int, *, is_locked: bool) -> None:
        """Lock or unlock a door, and its other wing too."""
        door = self._door(entity)
        if door is None or self._world is None:
            return
        self._locks[entity] = is_locked
        if door.other_wing is not None:
            self._locks[door.other_wing] = is_locked
        self._world = self.now(self._world)

    def move(self, entity: int, *, opening: bool) -> bool:
        """Open or close a door [CONFIRMED: static, 0x624CC0]; False if it is none."""
        if self._door(entity) is None or self._world is None:
            return False
        self._fight.broadcast(self._world.end_of_use(entity, opening=opening))
        self._turn(self._world, entity, opening=opening)
        return True

    def _turn(self, world: World, entity: int, *, opening: bool) -> None:
        """Turn all wings; each begins its script [CONFIRMED: static, 0x624CC0]."""
        for moved in world.moved_by(entity):
            if moved.is_open == opening:
                self._fight.used.discard(moved.entity)
            else:
                self._fight.used.add(moved.entity)
            self._moving[moved.entity] = moved.seconds / PASS
        for wing in world.wings(entity):
            self._fight.scripts.happen(wing.entity, "onuse")

    # --- Players -----------------------------------------------------------

    def use(self, peer: Peer, body: bytes) -> None:
        """Show everybody the use of a door, then the end of its movement."""
        request = reports.used_door(body, peer.number)
        if request is None:
            _LOG.debug("in-game record ignored", extra={"slot": peer.number, "body": body.hex()})
            return
        door, action = request
        world = self._world
        if world is None or door not in world.usable:
            _LOG.debug("not a door", extra={"slot": peer.number, "door": door})
            return
        if not peer.health or not peer.message_allowance.take():
            return
        _LOG.info("door used", extra={"slot": peer.number, "door": door, "action": action})
        if action in (reports.LOCK_DOOR, reports.UNLOCK_DOOR):
            self._turn_key(peer, door, body, is_locked=action == reports.LOCK_DOOR)
            return
        self._fight.broadcast(body)
        if action == reports.PICK_LOCK:  # No door of the maps can be picked.
            return
        opening = action == reports.OPEN_DOOR
        asyncio.get_running_loop().call_later(
            _MOVE_TIME, self._finish, door, opening, self._fight.restarts
        )

    def _turn_key(self, peer: Peer, entity: int, body: bytes, *, is_locked: bool) -> None:
        """[CONFIRMED: static, 0x58D110; experiment on Brest] The key can be in any place."""
        door = self._door(entity)
        if door is None or not self._can_be(entity, is_locked=is_locked):
            news = body
        elif door.key == NO_KEY or door.key in peer.items.values():
            self._set(entity, is_locked=is_locked)
            news = door_locked(entity, is_locked=is_locked, action=body)
        else:
            news = door_wrong_key(entity, body)
        self._fight.broadcast(news)

    def _finish(self, door: int, opening: bool, restarts: int) -> None:
        """Move the door when the player's hand has [CONFIRMED: experiment]."""
        world = self._world
        if world is None or restarts != self._fight.restarts:  # A restart puts the doors back.
            return
        if self._door(door) is None:  # A barrier.
            self._fight.broadcast(world.end_of_use(door, opening=opening))
        else:
            self.move(door, opening=opening)
