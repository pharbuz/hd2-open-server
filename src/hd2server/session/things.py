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
from hd2server.session.loadout import (
    IN_BACKPACK,
    IN_BAGS,
    IN_HANDS,
    IN_UNIFORM,
    ON_BACK,
    ON_HEAD,
    ON_SHOULDER,
    Loadout,
)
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
_TOLERANCE = 0.0001  # Of weights, in the original too.
_HELD_KINDS = frozenset({Kind.KNIFE, Kind.MINE, Kind.GRENADE, Kind.WEAPON})
_KINDS: Mapping[int, frozenset[Kind]] = {
    ON_HEAD: frozenset({Kind.HEAD_GEAR}),
    IN_HANDS: _HELD_KINDS,
    IN_UNIFORM: frozenset({Kind.UNIFORM}),
    ON_BACK: frozenset({Kind.BACK}),
}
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
            body.seat, body.pitch = None, 0.0
            return ()
        lost = [] if body.held is None else [body.held]
        for number, item in reversed(body.items.items()):
            if self._is_for_mission(item) and number != body.held:
                lost.append(number)
        return tuple(self._fall_from(body, number) for number in lost)

    def throw_away(self, body: Body) -> None:
        """Let what a soldier who surrenders has in the hands fly ahead [CONFIRMED: static, 0x5AF5D0]."""
        if body.held is None:
            return
        r = self.random.random
        ahead, up, aside = cos(body.yaw) + 0.2 * r(), 0.1 * r(), sin(body.yaw) + 0.2 * r()
        thrown = self._fling(body, body.held, (2.5 * ahead, 2.5 * up, 2.5 * aside))
        self.broadcast(messages.dropped(body.number, thrown))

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
            others = (one for one in self.lying.values() if not self._stays(one))
            self._vanish(next(others, next(iter(self.lying.values()))))
        up, ahead, aside = _HAND
        x, y, z = body.position
        c, s = cos(body.yaw), sin(body.yaw)
        place = (x + ahead * c - aside * s, y + up, z + ahead * s + aside * c)
        item = body.items[number]
        _, *inside = _lift(body, number).items()  # A backpack goes with what is in it.
        thing = Lying(self.new_number(), item, number, place, yaw, pitch, dict(inside))
        self.lying[thing.number] = thing
        # [CONFIRMED: experiment] Those stay. That a backpack with one inside does is local policy.
        if not self._stays(thing):
            asyncio.get_running_loop().call_later(
                _LEAST_TIME + _MORE_TIME * self.random.random(), self._vanish, thing
            )
        return messages.Dropped(number, yaw, pitch, force, thing.number)

    def _stays(self, thing: Lying) -> bool:
        return any(self._is_for_mission(item) for item in (thing.item, *thing.inside.values()))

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
        place = None if thing is None else self.give(body, thing.item, thing.object, thing.inside)
        if place is not None:
            del self.lying[number]
            self.broadcast(messages.taken(body.number, number, place))

    def give(
        self, body: Body, item: int, number: int, inside: Mapping[int, int] | None = None
    ) -> int | None:
        """Put an object into the equipment and return its place, or None if it does not fit.

        ``inside`` is what a backpack holds [CONFIRMED: experiment], by object.
        """
        inside = inside or {}
        can_take = body.seat is None and body.loadout is not None
        place = self._place(body, item, self._weight(inside.values())) if can_take else None
        if place is not None:
            _put(body, {number: item, **inside}, place)
        return place

    def refused(self, loadout: Loadout) -> frozenset[int]:
        """Return what of a choice the soldier cannot carry, counted from the first object.

        [CONFIRMED: experiment] The original puts one thing after the other into its place, and
        leaves out what does not fit. Without the game's files everything does.
        """
        body = Body(0, loadout=loadout)
        body.items, body.worn = replace(loadout, stacks=(), packed=()).objects(0), loadout.worn(0)
        refused = set()
        for number, item, place in loadout.pieces() if self.table else ():
            if self._takes(body, item, place):
                _put(body, {number: item}, place)
            else:
                refused.add(number)
        return frozenset(refused)

    def moved(self, body: Body, move: reports.Handling) -> reports.Handling | None:
        """Return a move of the own things to or from the backpack as it is done, or None.

        [CONFIRMED: experiment, 0x812E30] An exchange was never recorded; both things must fit.
        Without the game's files every move is believed.
        """
        if body.place_of(move.item) != move.start or IN_UNIFORM in (move.start, move.end):
            return None
        if not self.table:
            there = move.other is None or body.place_of(move.other) == move.end
            place = IN_BAGS if move.end == messages.ANYWHERE else move.end
            return replace(move, end=place) if there else None
        item = body.items[move.item]
        if move.other is not None:
            fits = (
                body.place_of(move.other) == move.end
                and self._takes(body, item, move.end, move.other, is_own=True)
                and self._takes(body, body.items[move.other], move.start, move.item, is_own=True)
            )
            return move if fits else None
        if move.end == messages.ANYWHERE:
            places = [IN_HANDS, ON_SHOULDER, IN_BAGS]
        else:
            places = [move.end]
        fitting = (p for p in places if self._takes(body, item, p, is_own=True))
        end = next(fitting, None)
        return None if end is None else replace(move, end=end)

    def hand_over(self, taker: Body, owner: Body, move: reports.Handling) -> None:
        """Let somebody take a thing from another, or exchange one, if there is room for it.

        [CONFIRMED: static, 0x5AF720, 0x5AF8B0, 0x812E30; experiment on Burgundy3]
        """
        is_exchange = move.other is not None
        wanted = move.item if move.other is None else move.other
        start = move.end if is_exchange else move.start
        if owner.place_of(wanted) != start:
            return
        item = owner.items[wanted]
        weight = self._weight(_inside(owner, wanted).values())
        if not is_exchange:
            place: int | None = move.end
            if start == IN_UNIFORM and place != IN_UNIFORM:
                return
            if place == messages.ANYWHERE:
                place = self._place(taker, item, weight)
            elif not self._takes(taker, item, move.end, more=weight):
                place = None
            if place is None:
                return
            _put(taker, _lift(owner, wanted), place)
            self.broadcast(messages.handled(taker.number, replace(move, end=place)))
            return
        given = move.item
        if taker.place_of(given) != move.start:
            return
        back = self._weight(_inside(taker, given).values())
        if self._takes(taker, item, move.start, given, more=weight) and self._takes(
            owner, taker.items[given], move.end, wanted, more=back
        ):
            lifted, given_back = _lift(owner, wanted), _lift(taker, given)
            _put(taker, lifted, move.start)
            _put(owner, given_back, move.end)
            self.broadcast(messages.handled(taker.number, move))

    def _weight(self, items: Iterable[int]) -> float:
        return sum(self.table[item].weight for item in items if item in self.table)

    def _place(self, body: Body, number: int, more: float = 0.0) -> int | None:
        """Return the place of the equipment for an item, or None if there is none."""
        item = self.table.get(number)
        if item is None:
            return None
        if item.kind == Kind.BACK:
            places = [ON_BACK]
        elif item.kind == Kind.HEAD_GEAR:
            places = [ON_HEAD, IN_BAGS]
        else:
            places = [IN_HANDS, ON_SHOULDER, IN_BAGS, IN_BACKPACK]
        fitting = (place for place in places if self._takes(body, number, place, more=more))
        return next(fitting, None)

    def _takes(
        self,
        body: Body,
        number: int,
        place: int,
        leaving: int | None = None,
        *,
        more: float = 0.0,
        is_own: bool = False,
    ) -> bool:
        """Tell whether an item fits into a place; ``leaving`` is the object that makes room.

        ``more`` are the kilograms of what is in it; what the body has already weighs no more.
        """
        item = self.table.get(number)
        if item is None:
            return False
        gone = {leaving, *body.thrown()}
        if leaving is not None:
            gone |= _inside(body, leaving).keys()
        stays = {n: self.table.get(own) for n, own in body.items.items() if n not in gone}
        # Nobody asks how much a soldier of the map can carry.
        if body.loadout is not None and not is_own:
            weight = sum(own.weight for own in stays.values() if own is not None)
            if weight + item.weight + more > body.loadout.person.strength + _TOLERANCE:
                return False
        if place == IN_BACKPACK:
            return self._goes_in(body, item, {n: o for n, o in stays.items() if n in body.packed})
        if place == IN_BAGS:
            elsewhere = {*body.worn.values(), *body.packed}
            volume = sum(
                own.volume for n, own in stays.items() if own is not None and n not in elsewhere
            )
            return item.size <= _HOLSTERS_SIZE and volume + item.volume <= _HOLSTERS_VOLUME
        if body.worn.get(place) != leaving:
            return False
        if place == ON_SHOULDER:
            return item.kind == Kind.WEAPON and number not in combat.PISTOLS
        return item.kind in _KINDS.get(place, ())

    def _goes_in(self, body: Body, item: Item, there: Mapping[int, Item | None]) -> bool:
        """Tell whether an item fits into the backpack with what is there; ammunition of any size."""
        bag = self.table.get(body.items.get(body.worn.get(ON_BACK, -1), -1))
        if bag is None or bag.room is None:
            return False
        kilograms, volume, size = bag.room
        known = [own for own in there.values() if own is not None]
        return (
            sum(own.weight for own in known) + item.weight <= kilograms + _TOLERANCE
            and sum(own.volume for own in known) + item.volume <= volume
            and (item.kind == Kind.OTHER or item.size <= size)
        )


def _inside(body: Body, number: int) -> dict[int, int]:
    """Return what is in an object, by object: something only if it is the backpack."""
    if body.worn.get(ON_BACK) != number:
        return {}
    return {own: item for own, item in body.items.items() if own in body.packed}


def _lift(body: Body, number: int) -> dict[int, int]:
    """Take an object out of the equipment, and after it what is inside; return the items."""
    lifted = {number: body.items[number], **_inside(body, number)}
    for own in lifted:
        body.use_up(own)
    return lifted


def _put(body: Body, lifted: Mapping[int, int], place: int) -> None:
    """Put an object, the first one, into a place that has room; the others are inside."""
    number, *inside = lifted
    body.items |= lifted
    body.packed |= {*inside}
    if place == IN_BACKPACK:
        body.packed |= {number}
    elif place != IN_BAGS:
        body.worn[place] = number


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
