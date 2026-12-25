"""Charges that players lay on the map, and what its scripts do when something is destroyed.

The rules are those of the original server; docs/reference/objectives.md has them with their
evidence.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING

from hd2server.session import messages, world
from hd2server.session.explosions import Explosive
from hd2server.session.mission import (
    Destroy,
    Effect,
    Mission,
    SaveValue,
    SetCharge,
    SetObjective,
    Signal,
)
from hd2server.session.peer import Peer
from hd2server.session.reports import DEFUSE, LAY_CHARGE
from hd2server.session.world import Charge, ChargeState, World

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

# From the request to the end of the work [CONFIRMED: experiment, both within 0.1 s].
_WORK_TIMES = {LAY_CHARGE: 3.0, DEFUSE: 4.0}  # Seconds.


class Charges:
    """The places for charges of one map; most maps have none."""

    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._charges: dict[int, Charge] = {}  # By entity.
        self._mission = Mission()
        self._values: dict[int, int] = {}  # What the scripts have saved.
        self._destroyed: set[int] = set()
        self._working: dict[int, object] = {}  # What each player, by number, is doing now.

    def clear(self) -> None:
        """Put everything back as the map begins; what was timed before does nothing."""
        points = self._fight.points
        things = () if points is None else points.world.things
        self._charges = {thing.entity: thing for thing in things if isinstance(thing, Charge)}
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

    def work(self, peer: Peer, action: int, entity: int) -> bool:
        """Begin to lay or to defuse a charge; False if there is no place for one.

        The original server shows the work also when nothing can come of it, and looks at the
        charge only at the end. Like it, this one does not ask how far away the player is.
        """
        if entity not in self._charges or action not in _WORK_TIMES:
            return False
        work = self._working[peer.number] = object()
        self._fight.broadcast(messages.acted(peer.number, action, entity, 0))
        asyncio.get_running_loop().call_later(
            _WORK_TIMES[action], self._finish, peer, peer.spawn, work, action, entity
        )
        return True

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

    def _change(self, charge: Charge, state: ChargeState, by: Peer) -> None:
        self._charges[charge.entity] = replace(charge, state=state)
        for watch in self._mission.watches:
            if watch.entity == charge.entity and watch.begins(charge.state, state):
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
