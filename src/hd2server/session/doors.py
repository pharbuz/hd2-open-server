"""Doors that players open and close, and scripts too."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from hd2server.gamefiles.game_map import GameMap
from hd2server.session import reports
from hd2server.session.peer import Peer
from hd2server.session.script_machine import PASS
from hd2server.session.snapshot import Vector
from hd2server.session.world import NO_KEY, Barrier, Door, World, door_locked, door_wrong_key

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

_MOVE_TIME = 0.75  # From the request to the movement in seconds; 0.65 to 0.78 in 28 recorded uses.
# What scripts are told of a door; the two in the middle while it moves.
_IS_CLOSED, _IS_OPEN, _OPENS, _CLOSES, _IS_LOCKED = range(5)
# [CONFIRMED: static, 0x58D437; experiment on Brest] Who cannot pick locks at all takes both.
_PICK_TIME, _SLOWER = 0.5, 5.0
_STAYS_OPEN = 15.0  # Seconds from the opening [CONFIRMED: static, 0x624CC0; experiment].
_LOG = logging.getLogger(__name__)


class Doors:
    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._locks: dict[int, bool] = {}  # Those that a script or a player has changed.
        self._moving: dict[int, float] = {}  # For how many passes of the scripts still.
        self._closing: dict[int, int] = {}  # After how many passes the open ones close.
        self._world: World | None = None  # With these locks.
        self._leaves: dict[int, GameMap] = {}  # The boxes of the closed doors
        self._costs: dict[int, float] = {}  # with what a bullet loses to them,
        self._arms: dict[int, GameMap] = {}  # and of the barriers that are down.

    def clear(self) -> None:
        """Put the locks back as the map begins."""
        self._locks.clear()
        self._moving.clear()
        self._closing.clear()
        self._leaves.clear()
        self._costs.clear()
        self._arms.clear()
        points = self._fight.points
        self._world = None if points is None else points.world
        if points is None:
            return
        for boxes, parts in ((self._leaves, points.doors), (self._arms, points.barriers)):
            for part in parts:
                if (entity := points.entities.get(part.owner)) is not None:
                    leaf = boxes.setdefault(entity, GameMap())
                    leaf.add_box(part.places, part.low, part.high)
                    self._costs[entity] = max(part.cost, self._costs.get(entity, 0.0))

    def bars(self, origin: Vector, direction: Vector, length: float) -> bool:
        """Tell whether a barrier that is down stands in the way of a car."""
        return any(
            arm.first_surface(origin, direction, length) is not None
            for entity, arm in self._arms.items()
            if entity not in self._fight.used
        )

    def hides(self, origin: Vector, direction: Vector, length: float) -> bool:
        """Tell whether a closed door stands in the way of a look [CONFIRMED: experiment on Burgundy2].

        One that is open hides nobody here, wherever its leaf is now.
        """
        return any(
            leaf.first_surface(origin, direction, length) is not None and self._is_shut(entity)
            for entity, leaf in self._leaves.items()
        )

    def _is_shut(self, entity: int) -> bool:
        return self.is_in_the_way(entity) and not self.is_moving(entity)

    def is_in_the_way(self, entity: int) -> bool:
        """Tell whether a door is not open yet, or not any more.

        A soldier also opens one that is locked, and that stays locked [CONFIRMED: experiment].
        """
        door = self._door(entity)
        return door is not None and (self.is_moving(entity) or not self._is_open(door))

    def is_moving(self, entity: int) -> bool:
        return entity in self._moving

    def closed(self) -> list[tuple[GameMap, float]]:
        """Return the doors that take something from a bullet, and how much [CONFIRMED: experiment].

        One that is open takes nothing here. On the original its leaf does, where it stands then, and
        many doors of Africa5 and Burma1 go on where they stood closed; [UNKNOWN] why.
        """
        return [
            (leaf, cost)
            for entity, leaf in self._leaves.items()
            if (cost := self._costs[entity]) and self._is_shut(entity)
        ]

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
        for entity in self._closing:
            self._closing[entity] -= 1
        for entity in sorted(door for door, left in self._closing.items() if left <= 0):
            # The other wing may have closed this one a moment ago.
            if self._closing.pop(entity, None) is not None:
                self.move(entity, opening=False)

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

    def move(self, entity: int, *, opening: bool, by_soldier: bool = False) -> bool:
        """Open or close a door [CONFIRMED: static, 0x624CC0] or a barrier; False if it is neither.

        No lock holds a soldier of the map, nor a door that is open [CONFIRMED: experiment].
        """
        for thing in () if self._world is None else self._world.things:
            if isinstance(thing, Barrier) and thing.entity == entity:
                (self._fight.used.add if opening else self._fight.used.discard)(entity)
                # Also if it stands so already [CONFIRMED: experiment].
                self._fight.broadcast(thing.moved(is_up=opening))
                return True
        if self._door(entity) is None or self._world is None:
            return False
        free = {
            door.entity
            for door in self._world.wings(entity)
            if by_soldier or (not opening and self._is_open(door))
        }
        world = replace(
            self._world,
            things=tuple(
                replace(it, locked=False) if isinstance(it, Door) and it.entity in free else it
                for it in self._world.things
            ),
        )
        self._fight.broadcast(world.end_of_use(entity, opening=opening))
        self._turn(world, entity, opening=opening)
        return True

    def _turn(self, world: World, entity: int, *, opening: bool) -> None:
        """Turn all wings; each begins its script [CONFIRMED: static, 0x624CC0]."""
        for moved in world.moved_by(entity):
            if moved.is_open == opening:
                self._fight.used.discard(moved.entity)
            else:
                self._fight.used.add(moved.entity)
            self._moving[moved.entity] = moved.seconds / PASS
            self._closing.pop(moved.entity, None)
            if opening and moved.closes:
                self._closing[moved.entity] = round(_STAYS_OPEN / PASS)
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
        self._fight.works.stop(peer)  # As recorded with the opening of another door.
        if action in (reports.LOCK_DOOR, reports.UNLOCK_DOOR):
            self._turn_key(peer, door, body, is_locked=action == reports.LOCK_DOOR)
            return
        self._fight.broadcast(body)
        if action == reports.PICK_LOCK:
            self._pick(peer, door)
            return
        opening = action == reports.OPEN_DOOR
        asyncio.get_running_loop().call_later(
            _MOVE_TIME, self._finish, door, opening, self._fight.restarts
        )

    def _pick(self, peer: Peer, door: int) -> None:
        if peer.loadout is not None:
            skill = peer.loadout.person.lock_picking / 100.0
            seconds = _PICK_TIME + _SLOWER * (1.0 - skill)
            self._fight.works.begin(peer, seconds, lambda: self._picked(door))

    def _picked(self, entity: int) -> None:
        """Open a lock that names no key, and begin the script of the door.

        [CONFIRMED: experiment on Libya1, two doors without a script; on Brest a door with a key stayed
        locked, and one with a key and a script was opened by that]
        """
        # Whether the script of a door that is not locked would begin too is [UNKNOWN].
        door = self._door(entity)
        if door is not None and self.state(entity) == _IS_LOCKED:
            if door.key == NO_KEY:
                self.lock(entity, is_locked=False)
            self._fight.scripts.happen(entity, "onuse")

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
