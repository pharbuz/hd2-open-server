"""What the scripts of a map do on the server, with entities instead of names."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from hd2server.gamefiles.scripts import Call, Script
from hd2server.session.world import Charge, ChargeState, Thing

OPEN, DONE, FAILED = 0, 1, 2  # What is said of an objective.
_SET_STATE, _SET_OBJECTIVE = "setactorstate", "setobjectivestatus"


@dataclass(frozen=True, slots=True)
class SetCharge:
    entity: int
    state: ChargeState


@dataclass(frozen=True, slots=True)
class SetObjective:
    number: int  # From 1 on.
    status: int


type Effect = SetCharge | SetObjective


@dataclass(frozen=True, slots=True)
class ChargeWatch:
    """What happens when a charge gets a state."""

    entity: int
    state: int
    is_other: bool  # Every state but this one.
    effects: tuple[Effect, ...]

    def _holds(self, state: int) -> bool:
        return (state == self.state) != self.is_other

    def begins(self, before: int, after: int) -> bool:
        return self._holds(after) and not self._holds(before)


@dataclass(frozen=True, slots=True)
class Mission:
    deaths: Mapping[int, tuple[Effect, ...]] = field(default_factory=dict)  # By entity.
    watches: tuple[ChargeWatch, ...] = ()

    @property
    def objectives(self) -> frozenset[int]:
        """The objectives that can be reached with these scripts."""
        effects = [*self.deaths.values(), *(watch.effects for watch in self.watches)]
        return frozenset(
            effect.number
            for some in effects
            for effect in some
            if isinstance(effect, SetObjective) and effect.status == DONE
        )


def read_mission(
    scripts: Sequence[Script], entities: Mapping[str, int], things: Sequence[Thing]
) -> Mission:
    """Take what this server knows how to do out of the scripts."""
    charges = {thing.entity for thing in things if isinstance(thing, Charge)}

    def effects(calls: Sequence[Call]) -> Iterator[Effect]:
        for call in calls:
            if call.name == _SET_STATE:
                thing, state = call.arguments
                if entities.get(thing) in charges:
                    yield SetCharge(entities[thing], ChargeState(int(state)))
            elif call.name == _SET_OBJECTIVE:
                number, status = call.arguments
                yield SetObjective(int(number), int(status))

    return Mission(
        {
            entities[script.thing]: found
            for script in scripts
            if script.thing in entities and (found := tuple(effects(script.on_death or ())))
        },
        tuple(
            ChargeWatch(entities[watch.thing], watch.state, watch.is_other, found)
            for script in scripts
            for watch in script.watches
            if entities.get(watch.thing) in charges and (found := tuple(effects(watch.calls)))
        ),
    )
