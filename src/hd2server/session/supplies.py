"""The boxes with ammunition and grenades on the maps of the occupation.

[CONFIRMED: static, experiment] docs/reference/occupation.md, "Boxes with supplies". The server
says who gets what. When a box is empty, how it vanishes and when a new one comes down on a
parachute every program works out on its own, so nothing is sent about it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import IntEnum
from math import inf

from hd2server.session import messages, reports
from hd2server.session.peer import Peer
from hd2server.session.things import Things
from hd2server.session.world import BoxStand, SupplyBox, World

_VANISHES = 2.4  # Seconds, as those below.
_CHUTE_FOLDS, _CHUTE_VANISHES, _OPENS = 2.0, 1.0, 1.0
_CHUTE_FALLS = 1.2  # Of the time in which it folds.
_ENGINE = 5.0  # The aeroplane is heard that long before the box drops.
_FALL_SPEED = 5.0  # Metres per second.
_HIGHEST = 85.0  # Metres above its place where a box begins to fall, on a map that is high enough,
_BELOW_TOP = 0.1  # else that much less than the height of the map's upper corner.
_FULL_FLAGS, _WAITING_FLAGS = 0b1, 0b100


class _Phase(IntEnum):
    """What a box does, by the numbers in the roster."""

    VANISHES = 1
    WAITS = 2
    FALLS = 3
    CHUTE_FOLDS = 4
    CHUTE_VANISHES = 5
    OPENS = 6


class _Movement(IntEnum):
    """What of a box moves, by the numbers in the roster."""

    OPENS = 1
    VANISHES = 2
    CHUTE_FOLDS = 3


@dataclass(slots=True)
class _Stock:
    box: SupplyBox
    left: int
    empty_since: float = 0.0  # Only when nothing is left.


class Supplies:
    """What is left in the boxes of one map."""

    def __init__(self, things: Things) -> None:
        self._things = things
        self._boxes: tuple[SupplyBox, ...] = ()
        self._stocks: dict[int, _Stock] = {}  # By entity.

    def set_world(self, world: World | None) -> None:
        """Take the boxes of another map."""
        things = () if world is None else world.things
        self._boxes = tuple(thing for thing in things if isinstance(thing, SupplyBox))
        self.clear()

    def clear(self) -> None:
        """Fill the boxes, as at the start of a round."""
        self._stocks = {box.entity: _Stock(box, box.supplies) for box in self._boxes}

    def take(self, peer: Peer, wish: reports.TakingSupplies, number: int, now: float) -> bool:
        """Give a player something out of a box as the object ``number``, if it can be carried.

        Like the original, the server does not ask how far away the box is.
        """
        stock = self._stocks.get(wish.box)
        if stock is None:
            return False
        if not stock.left and _phase(stock.box, now - stock.empty_since) is None:
            stock.left = stock.box.supplies
        if not stock.left or not stock.box.flags & _FULL_FLAGS:
            return False
        item = self._offer(stock.box, peer, wish.index)
        place = None if item is None else self._things.give(peer, item, number)
        if place is None:
            return False
        stock.left -= 1
        if not stock.left:
            stock.empty_since = now
        self._things.broadcast(messages.took_supplies(peer.number, wish, number, place))
        return True

    def _offer(self, box: SupplyBox, peer: Peer, index: int) -> int | None:
        """Return the item that a player finds there, or None."""
        if box.items is None:
            held = None if peer.held_item is None else self._things.table.get(peer.held_item)
            return None if held is None else held.ammunition
        # Not of the side chosen for the next life.
        items = box.items[0 if peer.loadout is None else peer.loadout.side]
        return items[index] if index < len(items) and items[index] >= 0 else None

    def now(self, world: World, now: float) -> World:
        """Return the map with the boxes as they are, for a player who joins."""
        boxes = {entity: _shown(stock, now) for entity, stock in self._stocks.items()}
        return replace(world, things=tuple(boxes.get(t.entity, t) for t in world.things))


def _fall(box: SupplyBox) -> float:
    """Return how many metres a new box falls."""
    return min(_HIGHEST, box.geometry.top - _BELOW_TOP)


def _times(box: SupplyBox) -> Mapping[_Phase, float]:
    """Return how long everything lasts between an empty box and the next one."""
    return {
        _Phase.VANISHES: _VANISHES,
        # [CONFIRMED: static, 0x40BCB2; experiment on Brest]
        _Phase.WAITS: float(box.seconds) if box.seconds > 0 else inf,
        _Phase.FALLS: max(0.0, _fall(box) / _FALL_SPEED),
        _Phase.CHUTE_FOLDS: _CHUTE_FOLDS,
        _Phase.CHUTE_VANISHES: _CHUTE_VANISHES,
        _Phase.OPENS: _OPENS,
    }


def _phase(box: SupplyBox, since: float) -> tuple[_Phase, float, float] | None:
    """Return what a box does so long after it was empty, since when, and for how long."""
    for phase, lasts in _times(box).items():
        if since < lasts:
            return phase, since, lasts - since
        since -= lasts
    return None


def _shown(stock: _Stock, now: float) -> SupplyBox:
    box = stock.box
    if stock.left:
        return replace(box, supplies=stock.left)
    present = _phase(box, now - stock.empty_since)
    if present is None:
        return box
    phase, since, left = present
    match phase:
        case _Phase.VANISHES:
            stand = BoxStand(phase, left, since, _Movement.VANISHES)
            return replace(box, supplies=0, stand=stand)
        case _Phase.WAITS:
            time = None if left == inf else left
            stand = BoxStand(phase, time, _VANISHES, engine=left <= _ENGINE)
            return replace(box, supplies=0, flags=_WAITING_FLAGS, stand=stand)
        case _Phase.FALLS:
            stand = BoxStand(phase, None, 0.0, engine=True, height=_fall(box) - since * _FALL_SPEED)
        case _Phase.CHUTE_FOLDS if since < _CHUTE_FALLS:
            stand = BoxStand(phase, left, since, _Movement.CHUTE_FOLDS)
        case _Phase.CHUTE_FOLDS | _Phase.CHUTE_VANISHES:
            stand = BoxStand(phase, left, _CHUTE_FALLS)
        case _Phase.OPENS:
            stand = BoxStand(phase, left, since, _Movement.OPENS)
    return replace(box, flags=_FULL_FLAGS, stand=stand)
