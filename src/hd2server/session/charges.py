"""What players do for the objectives of a map, and what its scripts do then.

Players lay charges, take pictures and bring things; the scripts also wait for destroyed things.

The rules are those of the original server; docs/reference/objectives.md has them with their
evidence.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from math import dist
from typing import TYPE_CHECKING

from hd2server.session import messages, world
from hd2server.session.explosions import Explosive
from hd2server.session.mission import (
    Carrying,
    Destroy,
    Effect,
    Mission,
    SaveValue,
    SetCharge,
    SetObjective,
    Signal,
)
from hd2server.session.peer import Peer
from hd2server.session.reports import DEFUSE, LAY_CHARGE, USE
from hd2server.session.world import (
    DELIVERED,
    DELIVERY_WAITS,
    PHOTO_WAITS,
    PHOTOGRAPHED,
    Charge,
    ChargeState,
    Delivery,
    Photo,
    World,
)

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

# From the request to the end of the work [CONFIRMED: experiment, both within 0.1 s].
_WORK_TIMES = {LAY_CHARGE: 3.0, DEFUSE: 4.0, USE: 2.0}  # Seconds; the last one a picture.
_CAMERA = 229  # [CONFIRMED: static, 0x58CBF0; experiment]


class Charges:
    """The places of one map where something can be done; most maps have none."""

    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._charges: dict[int, Charge] = {}  # By entity.
        self._places: dict[int, Delivery | Photo] = {}
        self._states: dict[int, int] = {}  # Of these places.
        self._mission = Mission()
        self._carried: set[Carrying] = set()  # What was so at the last look.
        self._values: dict[int, int] = {}  # What the scripts have saved.
        self._destroyed: set[int] = set()
        self._working: dict[int, object] = {}  # What each player, by number, is doing now.

    def clear(self) -> None:
        """Put everything back as the map begins; what was timed before does nothing."""
        points = self._fight.points
        things = () if points is None else points.world.things
        self._charges = {thing.entity: thing for thing in things if isinstance(thing, Charge)}
        self._places = {
            thing.entity: thing for thing in things if isinstance(thing, Delivery | Photo)
        }
        self._states = {
            entity: DELIVERY_WAITS if isinstance(place, Delivery) else PHOTO_WAITS
            for entity, place in self._places.items()
        }
        self._carried.clear()
        self._mission = Mission() if points is None else points.mission
        self._values = dict(self._mission.values)
        self._destroyed.clear()
        self._working.clear()

    def now(self, present: World) -> World:
        """Return the map with the charges as they are, for a player who joins."""
        things = tuple(self._charges.get(thing.entity, thing) for thing in present.things)
        return replace(present, things=things)

    def forget(self, peer: Peer) -> None:
        self._working.pop(peer.number, None)

    # --- Players -----------------------------------------------------------

    def act(self, peer: Peer, action: int, entity: int, parameter: int = 0) -> bool:
        """Do something for an objective; False if that thing is not there for it."""
        place = self._places.get(entity)
        if place is None or action != USE:
            return self.work(peer, action, entity)
        if isinstance(place, Photo):
            if _CAMERA in peer.items.values():  # Otherwise nobody sees anything.
                self._begin(peer, action, entity, parameter)
        elif self._can_deliver(peer, place):
            # Like the original, also when it is there already, and from any distance.
            self._fight.broadcast(messages.delivered(entity, peer.number, action, parameter))
            self._set_state(entity, DELIVERED, peer)
        else:
            self._fight.broadcast(messages.acted(peer.number, action, entity, parameter))
        return True

    def _can_deliver(self, peer: Peer, place: Delivery) -> bool:
        has_item = place.item is None or place.item in peer.items.values()
        return has_item and (place.side is None or peer.team == place.side)

    def work(self, peer: Peer, action: int, entity: int) -> bool:
        """Begin to lay or to defuse a charge; False if there is no place for one.

        The original server shows the work also when nothing can come of it, and looks at the
        charge only at the end. Like it, this one does not ask how far away the player is.
        """
        if entity not in self._charges or action not in (LAY_CHARGE, DEFUSE):
            return False
        self._begin(peer, action, entity, 0)
        return True

    def _begin(self, peer: Peer, action: int, entity: int, parameter: int) -> None:
        work = self._working[peer.number] = object()
        self._fight.broadcast(messages.acted(peer.number, action, entity, parameter))
        asyncio.get_running_loop().call_later(
            _WORK_TIMES[action], self._finish, peer, peer.spawn, work, action, entity
        )

    def _finish(
        self,
        peer: Peer,
        life: messages.Spawn | None,
        work: object,
        action: int,
        entity: int,
    ) -> None:
        # A restart, another work and leaving take the work away; another life has another start.
        if self._working.get(peer.number) is not work:
            return
        del self._working[peer.number]
        if not peer.health or peer.spawn is not life:
            return
        if action == USE:
            self._set_state(entity, PHOTOGRAPHED, peer)
            return
        charge = self._charges[entity]
        if action == DEFUSE:
            if charge.state is ChargeState.LAID:
                self._fight.broadcast(world.charge_taken_away(entity))
                self._change(charge, ChargeState.FREE, peer)
        elif charge.state is ChargeState.FREE:
            fitting = [number for number, item in peer.items.items() if item == charge.item]
            if fitting:
                number = fitting[-1]  # As recorded, twice.
                peer.use_up(number)
                self._fight.broadcast(world.charge_laid(entity, peer.number, number))
                self._change(charge, ChargeState.LAID, peer)
                asyncio.get_running_loop().call_later(
                    charge.fuse, self._explode, self._charges[entity], peer
                )

    def _explode(self, laid: Charge, by: Peer) -> None:
        # A new object for every charge that is laid: this one can be gone.
        if self._charges.get(laid.entity) is not laid:
            return
        self._fight.broadcast(world.charge_explodes(laid.entity))
        self._change(laid, ChargeState.EXPLODED, by)
        self._fight.explode(laid.position, Explosive(laid.power, laid.radius), by)

    # --- Scripts -----------------------------------------------------------

    def thing_destroyed(self, entity: int, by: Peer) -> None:
        """Do what the script of a thing says about its end."""
        if entity not in self._destroyed:
            self._destroyed.add(entity)
            self._run(self._mission.deaths.get(entity, ()), by)

    def look(self) -> None:
        """Do what the scripts say about who has something now, and where."""
        for wanted in self._mission.carrying:
            carrier = next((p for p in self._fight.peers.values() if self._is_so(wanted, p)), None)
            if carrier is None:
                self._carried.discard(wanted)
            elif wanted not in self._carried:
                self._carried.add(wanted)
                self._run(wanted.effects, carrier)

    def _is_so(self, wanted: Carrying, peer: Peer) -> bool:
        return (
            peer.team == wanted.side
            and peer.health > 0
            and wanted.item in peer.items.values()
            and (wanted.place is None or dist(peer.position, wanted.place) < wanted.distance)
            and (wanted.value is None or bool(self._values.get(wanted.value)))
        )

    def _set_state(self, entity: int, state: int, by: Peer) -> None:
        before, self._states[entity] = self._states[entity], state
        self._watch(entity, before, state, by)

    def _change(self, charge: Charge, state: ChargeState, by: Peer) -> None:
        self._charges[charge.entity] = replace(charge, state=state)
        self._watch(charge.entity, charge.state, state, by)

    def _watch(self, entity: int, before: int, after: int, by: Peer) -> None:
        for watch in self._mission.watches:
            if watch.entity == entity and watch.begins(before, after):
                self._run(watch.effects, by)

    def _run(self, effects: tuple[Effect, ...], by: Peer) -> None:
        for effect in effects:
            match effect:
                case SetCharge(entity, state):
                    charge = self._charges[entity]
                    if charge.state is not state:
                        self._fight.broadcast(world.charge_state(entity, state))
                        self._change(charge, state, by)
                case SetObjective(number, status):
                    self._fight.occupation.set_objective(number, status)
                case Destroy(entity):
                    self._fight.destroy(entity)
                    self.thing_destroyed(entity, by)
                case SaveValue(number, value):
                    self._values[number] = value
                case Signal():
                    self._answer(effect, by)

    def _answer(self, signal: Signal, by: Peer) -> None:
        answer = self._mission.answers.get(signal)
        if (
            answer is not None
            and not any(self._values.get(number) for number in answer.values)
            and self._destroyed.issuperset(answer.things)
        ):
            self._run(answer.effects, by)
