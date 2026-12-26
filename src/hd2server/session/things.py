"""Things that lie on the map during a game: dropped items and laid mines.

[CONFIRMED: static, experiment] docs/reference/session-transport-31568.md, "Dropped things". Every
program works out on its own how a dropped thing flies and where it comes to rest. The server
only knows where it left the hand, and that is also what players who join later are told.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from math import asin, atan2, cos, hypot, pi, sin
from random import Random

from hd2server.gamefiles.items import Item, Kind
from hd2server.gamefiles.stands import Stand
from hd2server.session import combat, explosions, messages, reports
from hd2server.session.bodies import Body
from hd2server.session.loadout import IN_BAGS, IN_HANDS, ON_BACK, ON_HEAD, ON_SHOULDER
from hd2server.session.peer import Peer
from hd2server.session.snapshot import Vector, single
from hd2server.session.world import Lying, lying_angles

_NUMBERS = 1 << 10
MAX_LYING = 200  # Local policy: every one makes the roster longer.
# Where a thing leaves the hand: metres up, ahead and aside, the same in every stance.
_HAND = 1.2, 0.12, -0.21
_LEAST_TIME, _MORE_TIME = 30.0, 10.0  # Seconds until a thing vanishes, and the chance in it.
_LEAST_SPEED, _MORE_SPEED, _FULL_FORCE = 1.0, 4.0, 15  # Metres per second.
_HOLSTERS_VOLUME = 12
_HOLSTERS_SIZE = 1  # The largest that fits.
_HELD_KINDS = frozenset({Kind.KNIFE, Kind.MINE, Kind.GRENADE, Kind.WEAPON})
_FINE_HALF_TURN = 127.5
_HALF_TURN = 254  # A yaw of almost 180 degrees.
_LEVEL = 127  # A pitch of about zero; it is not sent.


class Things:
    """What lies on one map. Dropped things and mines share their numbers."""

    def __init__(self, broadcast: Callable[[bytes], None], random: Random) -> None:
        self.broadcast = broadcast
        self.random = random
        self.table: Mapping[int, Item] = {}  # Without the game's files nobody can take anything.
        self.lying: dict[int, Lying] = {}  # By number.
        self.mines: list[tuple[explosions.Mine, Peer]] = []  # With their owners.
        self._first_number = self.next_number = 0

    def clear(self, first_number: int, lying: Iterable[Lying] = ()) -> None:
        """Leave only what lies there from the start; the map's own things have the first numbers."""
        self.lying = {thing.number: thing for thing in lying}
        self.mines.clear()
        self._first_number = self.next_number = first_number

    def new_number(self) -> int:
        used = self.lying.keys() | {mine.number for mine, _ in self.mines}
        number = self.next_number
        while number in used:
            number = self._after(number)
        self.next_number = self._after(number)
        return number

    def _after(self, number: int) -> int:
        return number + 1 if number + 1 < _NUMBERS else self._first_number

    def move(self, model: str, stand: Stand) -> None:
        """Put the thing that a script calls by its model somewhere else, turned like the place.

        [CONFIRMED: experiment] docs/reference/occupation.md, "The radio of Africa5". Meant for
        what lies there from the start: a dropped thing would not vanish any more.
        """
        for thing in self.lying.values():
            known = self.table.get(thing.item)
            if known is not None and known.model.lower() == model:
                yaw, pitch = lying_angles(stand.ahead)
                self.lying[thing.number] = replace(
                    thing, position=stand.position, yaw=yaw, pitch=pitch
                )
                self.broadcast(messages.thing_moved(thing.number, stand.name))
                return

    # --- Dropping ----------------------------------------------------------

    def drop(self, body: Body, report: reports.Dropping) -> None:
        """Let a player drop something of the equipment."""
        if report.object not in body.items:
            return
        pitch = None if report.pitch == _LEVEL else report.pitch
        # [CONFIRMED: experiment] The original server repeats a turn of -180 degrees as 179.
        yaw = report.yaw or _HALF_TURN
        dropped = self._drop(body, report.object, yaw, pitch, _same_force(report.force))
        self.broadcast(messages.dropped(body.number, dropped))

    def drop_at_death(self, body: Body) -> tuple[messages.Dropped, ...]:
        """Let a dead player lose what was in the hands, then what objectives are about.

        [CONFIRMED: experiment] The last of these comes first; each flies up and ahead. Recorded
        in the objectives style only, assumed in the others. Who dies in a car loses nothing
        (never recorded with documents), but the seat is free again.
        """
        if body.seat is not None:
            body.seat = None
            return ()
        lost = [] if body.held is None else [body.held]
        for number, item in reversed(body.items.items()):
            if self._is_for_mission(item) and number != body.held:
                lost.append(number)
        return tuple(self._fall_from(body, number) for number in lost)

    def _fall_from(self, body: Body, number: int) -> messages.Dropped:
        most = 2 * self.random.random()
        ahead = 2 / hypot(1, 1)
        x, y, z = (
            part + 0.2 * most * self.random.random()
            for part in (ahead * cos(body.yaw), ahead, ahead * sin(body.yaw))
        )
        return self._fling(body, number, (x, y, z))

    def drop_helmet(self, body: Body, direction: Vector) -> messages.Dropped | None:
        """Let the helmet of a player who was hit fly off, away from the shot."""
        helmet = body.worn.get(ON_HEAD)
        if helmet is None or not body.has_helmet:
            return None
        x, y, z = direction
        return self._fling(body, helmet, (2 * x, 2 * y + 1, 2 * z))

    def _fling(self, body: Body, number: int, velocity: Vector) -> messages.Dropped:
        x, y, z = velocity
        speed = hypot(x, y, z)
        pitch = _angle(asin(max(-1.0, min(1.0, y / speed)))) if speed else _LEVEL
        yaw = _angle(atan2(z, x))
        return self._drop(body, number, yaw, None if pitch == _LEVEL else pitch, _force(speed))

    def _drop(
        self, body: Body, number: int, yaw: int, pitch: int | None, force: int
    ) -> messages.Dropped:
        if len(self.lying) >= MAX_LYING:
            others = (one for one in self.lying.values() if not self._is_for_mission(one.item))
            self._vanish(next(others, next(iter(self.lying.values()))))
        up, ahead, aside = _HAND
        x, y, z = body.position
        c, s = cos(body.yaw), sin(body.yaw)
        place = (x + ahead * c - aside * s, y + up, z + ahead * s + aside * c)
        item = body.items[number]
        body.use_up(number)
        thing = Lying(self.new_number(), item, number, place, yaw, pitch)
        self.lying[thing.number] = thing
        if not self._is_for_mission(item):  # [CONFIRMED: experiment] Those stay.
            asyncio.get_running_loop().call_later(
                _LEAST_TIME + _MORE_TIME * self.random.random(), self._vanish, thing
            )
        return messages.Dropped(number, yaw, pitch, force, thing.number)

    def _is_for_mission(self, item: int) -> bool:
        known = self.table.get(item)
        return known is not None and known.kind == Kind.MISSION

    def _vanish(self, thing: Lying) -> None:
        # A restart takes everything away, and then the number can be another thing's.
        if self.lying.get(thing.number) is thing:
            del self.lying[thing.number]
            self.broadcast(messages.thing_gone(thing.number))

    # --- Taking ------------------------------------------------------------

    def take(self, body: Body, number: int) -> None:
        """Let a player take a thing, if it can be carried.

        Like the original, the server chooses the place and does not ask how far away it is.
        """
        thing = self.lying.get(number)
        place = None if thing is None else self.give(body, thing.item, thing.object)
        if place is not None:
            del self.lying[number]
            self.broadcast(messages.taken(body.number, number, place))

    def give(self, body: Body, item: int, number: int) -> int | None:
        """Put an object into the equipment and return its place, or None if it does not fit."""
        place = None if body.seat is not None else self._place(body, item)
        if place is not None:
            body.items[number] = item
            if place != IN_BAGS:
                body.worn[place] = number
        return place

    def _place(self, body: Body, number: int) -> int | None:
        """Return the place of the equipment for an item, or None if there is none."""
        item = self.table.get(number)
        if item is None or body.loadout is None:
            return None
        carried = [self.table.get(own) for own in body.items.values()]
        weight = sum(own.weight for own in carried if own is not None)
        if weight + item.weight > body.loadout.person.strength:
            return None
        if item.kind == Kind.BACK:
            return None if ON_BACK in body.worn else ON_BACK
        if item.kind == Kind.HEAD_GEAR and ON_HEAD not in body.worn:
            return ON_HEAD
        if item.kind in _HELD_KINDS and body.held is None:
            return IN_HANDS
        if item.kind == Kind.WEAPON and number not in combat.PISTOLS and body.shouldered is None:
            return ON_SHOULDER
        worn = set(body.worn.values())
        bags = [self.table.get(own) for n, own in body.items.items() if n not in worn]
        volume = sum(own.volume for own in bags if own is not None) + item.volume
        # The program would also try a backpack; its limits are not known.
        fits = item.size <= _HOLSTERS_SIZE and volume <= _HOLSTERS_VOLUME
        return IN_BAGS if fits else None


def _angle(radians: float) -> int:
    return int((radians / pi + 1) * _FINE_HALF_TURN)


def _force(speed: float) -> int:
    share = (max(_LEAST_SPEED, speed) - _LEAST_SPEED) / _MORE_SPEED
    return min(_FULL_FORCE, int(share * _FULL_FORCE))


def _same_force(force: int) -> int:
    """Return a client's force as the server repeats it.

    [CONFIRMED: experiment] 4 comes back as 3: the program goes over the speed in 32-bit numbers.
    """
    speed = single(_LEAST_SPEED + single(force / _FULL_FORCE) * _MORE_SPEED)
    return _force(speed)
