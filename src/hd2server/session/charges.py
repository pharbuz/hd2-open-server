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
    Program,
    Question,
    SavedValue,
    SaveValue,
    SetCharge,
    SetObjective,
    SetOff,
    Signal,
    StateWatch,
    Waiting,
)
from hd2server.session.peer import Peer
from hd2server.session.reports import DEFUSE, LAY_CHARGE, USE
from hd2server.session.script_runs import ScriptRuns
from hd2server.session.world import (
    DELIVERED,
    DELIVERY_WAITS,
    PHOTO_WAITS,
    PHOTOGRAPHED,
    Blast,
    Charge,
    ChargeState,
    Delivery,
    Deposit,
    Gun,
    Photo,
    Switch,
    World,
)

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

# From the request to the end of the work [CONFIRMED: experiment, both within 0.1 s].
_WORK_TIMES = {LAY_CHARGE: 3.0, DEFUSE: 4.0, USE: 2.0}  # Seconds; the last one a picture.
_WHOLE, _GONE = 1, 0  # What a script is told about a car, or a thing with an animation.
_GOES_OFF, _GUN_READY, _GUN_DESTROYED = 1, 1, 2  # What scripts say of an explosion and a gun.
_ONLY_BURNS = 666  # A thing with an animation; what follows is not known here.
_CAMERA = 229  # [CONFIRMED: static, 0x58CBF0; experiment]

_Other = Blast | Gun | Deposit | Switch  # What has a state and is no place for a charge.


class Charges:
    """The places of one map where something can be done; most maps have none."""

    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._charges: dict[int, Charge] = {}  # By entity.
        self._places: dict[int, Delivery | Photo] = {}
        self._states: dict[int, int] = {}  # Of these places.
        self._others: dict[int, _Other] = {}
        self._animations: frozenset[int] = frozenset()
        self._mission = Mission()
        self._due: dict[StateWatch, Peer | None] = {}  # What has become so, and by whom.
        self._fired: set[Waiting] = set()
        self.runs = ScriptRuns(self._perform, self._ask, self._event)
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
        self._others = {thing.entity: thing for thing in things if isinstance(thing, _Other)}
        self._animations = frozenset(t.entity for t in things if isinstance(t, world.Animation))
        self._due.clear()
        self._fired.clear()
        self._mission = Mission() if points is None else points.mission
        self._values = dict(self._mission.values)
        self.runs.begin(self._mission.scripts)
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
        if action == USE and isinstance(switch := self._others.get(entity), Switch):
            if peer.health:
                self._others[entity] = switch.turned()
                self._fight.broadcast(messages.acted(peer.number, action, entity, parameter))
                self._fight.scripts.happen(entity, "onuse")
            return True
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

    def put_down(self, peer: Peer, entity: int) -> None:
        """[CONFIRMED: static, 0x638010; experiment] Without the thing nobody sees anything."""
        place = self._others.get(entity)
        if not isinstance(place, Deposit) or place.is_filled or not peer.health:
            return
        number = next((n for n, item in peer.items.items() if item == place.item), None)
        if number is not None:
            peer.use_up(number)
            self._others[entity] = replace(place, is_filled=True)
            self._fight.broadcast(messages.put_down(entity, peer.number, number))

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
                if charge.fuse:  # Otherwise it stays there [CONFIRMED: experiment].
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
            self._fight.scripts.happen(entity, "ondeath")
            name = self._mission.names.get(entity, "")
            self.runs.start(name, self._mission.deaths.get(entity, ()), by)
            self._watch(entity, _WHOLE, _GONE, by)

    def _event(self, script: str) -> tuple[Program, Peer | None] | None:
        """Return what a script does now that something is as it was waiting for."""
        found: tuple[Program, Peer | None] | None = None
        mission = self._mission
        waiting: tuple[Waiting, ...] = (*mission.watches, *mission.nearing, *mission.carrying)
        for wait in reversed(waiting):
            if wait.script != script or wait in self._fired:
                continue
            if isinstance(wait, StateWatch):
                found = (wait.program, self._due[wait]) if wait in self._due else None
            elif isinstance(wait, Nearing):
                car = self._fight.car(wait.car)
                is_near = car is not None and dist(car.position, wait.place) < wait.distance
                found = (wait.program, None) if is_near else None
            else:
                peers = self._fight.peers.values()
                carrier = next((peer for peer in peers if self._is_so(wait, peer)), None)
                found = None if carrier is None else (wait.program, carrier)
            if found is not None:
                self._fired.add(wait)  # The others wait until the next look.
                return found
        return None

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
                self._due.setdefault(watch, by)

    def _ask(self, question: Question) -> bool:
        if isinstance(question, SavedValue):
            return bool(self._values.get(question.number))
        return question.entity not in self._destroyed

    def _perform(self, effect: Effect, by: Peer | None) -> None:
        match effect:
            case SetCharge(entity, state):
                self.set_state(entity, state, by)
            case SetObjective(number, status):
                self._fight.occupation.set_objective(number, status)
            case Destroy(entity):
                self.destroy(entity, by)
            case SaveValue(number, value):
                self._values[number] = value
            case SetOff(entity):
                self.set_state(entity, _GOES_OFF, by)
            case DestroyGun(entity):
                self.set_state(entity, _GUN_DESTROYED, by)
            case GiveZone(entity, side):
                self._fight.occupation.give(entity, side)
            case Signal(receiver):
                self.runs.start(receiver, self._mission.answers.get(effect, ()), by)

    def state(self, entity: int) -> int | None:
        """Return what a script is told about a thing; ``None`` if that is not known here."""
        if (charge := self._charges.get(entity)) is not None:
            return charge.state
        if entity in self._states:
            return self._states[entity]
        match self._others.get(entity):
            case Blast(is_on=is_on):
                return int(is_on)
            case Gun(is_destroyed=is_destroyed):
                return _GUN_DESTROYED if is_destroyed else _GUN_READY
            case Deposit(is_filled=is_filled):
                return int(is_filled)
            case Switch(state=state):
                return state
        return int(entity not in self._destroyed) if entity in self._animations else None

    def set_state(self, entity: int, state: int, by: Peer | None = None) -> None:
        """Follow a script that gives a thing a state."""
        if (charge := self._charges.get(entity)) is not None:
            if charge.state != state and state in tuple(ChargeState):
                self._fight.broadcast(world.charge_state(entity, ChargeState(state)))
                self._change(charge, ChargeState(state), by)
        elif isinstance(other := self._others.get(entity), Gun):
            if state == _GUN_DESTROYED and not other.is_destroyed:
                self._others[entity] = replace(other, is_destroyed=True)
                self._fight.broadcast(world.gun_destroyed(entity))
        elif isinstance(other, Switch):  # No client is told [CONFIRMED: static, 0x63DAC0].
            self._others[entity] = other.at(state)
            self._fight.scripts.happen(entity, "onuse")
        elif isinstance(other, Blast | Deposit):
            if isinstance(other, Blast) and state == _GOES_OFF:
                self._set_off(entity)
        elif state != _ONLY_BURNS:
            self.destroy(entity, by)

    def destroy(self, entity: int, by: Peer | None = None) -> None:
        """Destroy a thing that has an animation for that."""
        if entity in self._animations and entity not in self._destroyed:
            self._fight.destroy(entity)
            self.thing_destroyed(entity, by)

    def _set_off(self, entity: int) -> None:
        blast = self._others[entity]
        if isinstance(blast, Blast) and not blast.is_on:
            self._others[entity] = replace(blast, is_on=True)
            self._fight.broadcast(world.blast_goes_off(entity))
            # [CONFIRMED: experiment] It hurts people; nobody gains or loses a point.
            self._fight.explode(blast.position, Explosive(blast.power, blast.radius), None)
