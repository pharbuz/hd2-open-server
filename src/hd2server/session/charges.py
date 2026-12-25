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
    DestroyGun,
    Effect,
    GiveZone,
    Mission,
    Nearing,
    SaveValue,
    SetCharge,
    SetObjective,
    SetOff,
    Signal,
    Unless,
    Wait,
)
from hd2server.session.peer import Peer
from hd2server.session.reports import DEFUSE, LAY_CHARGE, USE
from hd2server.session.world import (
    DELIVERED,
    DELIVERY_WAITS,
    PHOTO_WAITS,
    PHOTOGRAPHED,
    Blast,
    Charge,
    ChargeState,
    Delivery,
    Gun,
    Photo,
    World,
)

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

# From the request to the end of the work [CONFIRMED: experiment, both within 0.1 s].
_WORK_TIMES = {LAY_CHARGE: 3.0, DEFUSE: 4.0, USE: 2.0}  # Seconds; the last one a picture.
_WHOLE, _GONE = 1, 0  # What a script is told about a car, or a thing with an animation.
_CAMERA = 229  # [CONFIRMED: static, 0x58CBF0; experiment]


class Charges:
    """The places of one map where something can be done; most maps have none."""

    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._charges: dict[int, Charge] = {}  # By entity.
        self._places: dict[int, Delivery | Photo] = {}
        self._states: dict[int, int] = {}  # Of these places.
        self._others: dict[int, Blast | Gun] = {}  # What a script can change once.
        self._mission = Mission()
        self._carried: set[Carrying] = set()  # What was so at the last look.
        self._near: set[Nearing] = set()
        self._ended: set[str] = set()  # The scripts that do nothing more.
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
        self._others = {thing.entity: thing for thing in things if isinstance(thing, Blast | Gun)}
        self._carried.clear()
        self._near.clear()
        self._ended.clear()
        self._mission = Mission() if points is None else points.mission
        self._values = dict(self._mission.values)
        self._destroyed.clear()
        self._working.clear()

    def now(self, present: World) -> World:
        """Return the map with the charges as they are, for a player who joins."""
        changed = self._charges | self._others
        things = tuple(changed.get(thing.entity, thing) for thing in present.things)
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
        # What it hurts counts for who laid it; the scripts come later [CONFIRMED: experiment].
        self._fight.explode(laid.position, Explosive(laid.power, laid.radius), by)
        self._change(laid, ChargeState.EXPLODED, by)

    # --- Scripts -----------------------------------------------------------

    def thing_destroyed(self, entity: int, by: Peer | None) -> None:
        """Do what the script of a thing says about its end."""
        if entity not in self._destroyed:
            self._destroyed.add(entity)
            self._run(self._mission.deaths.get(entity, ()), by)
            self._watch(entity, _WHOLE, _GONE, by)

    def look(self) -> None:
        """Do what the scripts say about who has something now, and where, and about the cars."""
        for near in self._mission.nearing:
            car = self._fight.car(near.car)
            if car is None or dist(car.position, near.place) >= near.distance:
                self._near.discard(near)
            elif near not in self._near:
                self._near.add(near)
                self._follow(near.script, near.effects, None, is_last=near.is_last)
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

    def _set_state(self, entity: int, state: int, by: Peer | None) -> None:
        before, self._states[entity] = self._states[entity], state
        self._watch(entity, before, state, by)

    def _change(self, charge: Charge, state: ChargeState, by: Peer | None) -> None:
        self._charges[charge.entity] = replace(charge, state=state)
        self._watch(charge.entity, charge.state, state, by)

    def _watch(self, entity: int, before: int, after: int, by: Peer | None) -> None:
        for watch in self._mission.watches:
            if watch.entity == entity and watch.begins(before, after):
                self._follow(watch.script, watch.effects, by, is_last=watch.is_last)

    def _follow(
        self, script: str, effects: tuple[Effect, ...], by: Peer | None, *, is_last: bool
    ) -> None:
        if script not in self._ended:
            if is_last:
                self._ended.add(script)
            self._run(effects, by)

    def _run(self, effects: tuple[Effect, ...], by: Peer | None) -> None:
        for number, effect in enumerate(effects, 1):
            if isinstance(effect, Unless):
                if self._values.get(effect.value):
                    continue
                effect = effect.effect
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
                case SetOff(entity):
                    self._set_off(entity)
                case DestroyGun(entity):
                    if isinstance(gun := self._others[entity], Gun) and not gun.is_destroyed:
                        self._others[entity] = replace(gun, is_destroyed=True)
                        self._fight.broadcast(world.gun_destroyed(entity))
                case GiveZone(entity, side):
                    self._fight.occupation.give(entity, side)
                case Wait(seconds):
                    asyncio.get_running_loop().call_later(
                        seconds, self._go_on, effects[number:], by, self._fight.restarts
                    )
                    return
                case Signal():
                    self._answer(effect, by)

    def _go_on(self, effects: tuple[Effect, ...], by: Peer | None, restarts: int) -> None:
        if restarts == self._fight.restarts:
            self._run(effects, by)

    def _set_off(self, entity: int) -> None:
        blast = self._others[entity]
        if isinstance(blast, Blast) and not blast.is_on:
            self._others[entity] = replace(blast, is_on=True)
            self._fight.broadcast(world.blast_goes_off(entity))
            # [CONFIRMED: experiment] It hurts people; nobody gains or loses a point.
            self._fight.explode(blast.position, Explosive(blast.power, blast.radius), None)

    def _answer(self, signal: Signal, by: Peer | None) -> None:
        answer = self._mission.answers.get(signal)
        if (
            answer is not None
            and not any(self._values.get(number) for number in answer.values)
            and self._destroyed.issuperset(answer.things)
        ):
            self._run(answer.effects, by)
