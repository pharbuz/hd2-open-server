"""What the scripts of a map do on the server, with entities instead of names."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field

from hd2server.gamefiles.scripts import SAVE_VALUE, Call, Script
from hd2server.session.snapshot import Vector
from hd2server.session.world import Animation, Charge, ChargeState, Delivery, Photo, Thing

OPEN, DONE, FAILED = 0, 1, 2  # What is said of an objective.
_DESTROYED = "0"  # The state of a thing that explosions can destroy.
_SET_STATE, _SET_OBJECTIVE = "setactorstate", "setobjectivestatus"
_SEND_SIGNAL, _LOAD_VALUE, _GET_STATE = "sendsignal", "_loadgamevalue", "_actor_getstate"


@dataclass(frozen=True, slots=True)
class SetCharge:
    entity: int
    state: ChargeState


@dataclass(frozen=True, slots=True)
class SetObjective:
    number: int  # From 1 on.
    status: int


@dataclass(frozen=True, slots=True)
class Destroy:
    entity: int


@dataclass(frozen=True, slots=True)
class SaveValue:
    number: int
    value: int


@dataclass(frozen=True, slots=True)
class Signal:
    receiver: str  # Often a thing without an entity.
    number: int


type Effect = SetCharge | SetObjective | Destroy | SaveValue | Signal


@dataclass(frozen=True, slots=True)
class Answer:
    """What a script does at a signal, if all these values are 0 and all these things destroyed."""

    values: tuple[int, ...]
    things: tuple[int, ...]  # Entities.
    effects: tuple[Effect, ...]


@dataclass(frozen=True, slots=True)
class StateWatch:
    """What happens when a thing gets a state."""

    entity: int
    state: int
    is_other: bool  # Every state but this one.
    effects: tuple[Effect, ...]

    def _holds(self, state: int) -> bool:
        return (state == self.state) != self.is_other

    def begins(self, before: int, after: int) -> bool:
        return self._holds(after) and not self._holds(before)


@dataclass(frozen=True, slots=True)
class Carrying:
    """What happens when a player of a side has an item, perhaps only near a place."""

    side: int
    item: int
    effects: tuple[Effect, ...]
    place: Vector | None = None
    distance: float = 0.0  # Metres; it has to be less.
    value: int | None = None  # The number of a saved value that must not be 0.


@dataclass(frozen=True, slots=True)
class Mission:
    deaths: Mapping[int, tuple[Effect, ...]] = field(default_factory=dict)  # By entity.
    watches: tuple[StateWatch, ...] = ()
    carrying: tuple[Carrying, ...] = ()
    answers: Mapping[Signal, Answer] = field(default_factory=dict)
    values: Mapping[int, int] = field(default_factory=dict)  # Saved when the map begins.

    @property
    def objectives(self) -> frozenset[int]:
        """The objectives that can be reached with these scripts."""
        effects = [
            *self.deaths.values(),
            *(watch.effects for watch in self.watches),
            *(carrying.effects for carrying in self.carrying),
        ]
        sent = {effect for some in effects for effect in some if isinstance(effect, Signal)}
        effects += [answer.effects for signal, answer in self.answers.items() if signal in sent]
        return frozenset(
            effect.number
            for some in effects
            for effect in some
            if isinstance(effect, SetObjective) and effect.status == DONE
        )


def read_mission(
    scripts: Sequence[Script],
    entities: Mapping[str, int],
    things: Sequence[Thing],
    goals: Mapping[str, Vector],
) -> Mission:
    """Take what this server knows how to do out of the scripts."""
    charges = {thing.entity for thing in things if isinstance(thing, Charge)}
    watched = charges | {thing.entity for thing in things if isinstance(thing, Delivery | Photo)}
    animations = {thing.entity for thing in things if isinstance(thing, Animation)}

    def effect(call: Call) -> Effect | None:
        match call.name, call.arguments:
            case name, (thing, state) if name == _SET_STATE:
                if entities.get(thing) in charges:
                    return SetCharge(entities[thing], ChargeState(int(state)))
                if entities.get(thing) in animations and state == _DESTROYED:
                    return Destroy(entities[thing])
            case name, (number, status) if name == _SET_OBJECTIVE:
                return SetObjective(int(number), int(status))
            case name, (number, value) if name == SAVE_VALUE:
                return SaveValue(int(number), int(value))
            case name, (receiver, number) if name == _SEND_SIGNAL:
                return Signal(receiver, int(number))
        return None

    def effects(calls: Sequence[Call]) -> Iterator[Effect]:
        for call in calls:
            with suppress(ValueError):  # Not a plain number: only the script could tell its value.
                if (found := effect(call)) is not None:
                    yield found

    def asked(calls: Sequence[Call], name: str) -> Iterator[str]:
        return (call.arguments[0] for call in calls if call.name == name)

    return Mission(
        {
            entities[script.thing]: found
            for script in scripts
            if script.thing in entities and (found := tuple(effects(script.on_death or ())))
        },
        tuple(
            StateWatch(entities[watch.thing], watch.state, watch.is_other, found)
            for script in scripts
            for watch in script.watches
            if entities.get(watch.thing) in watched and (found := tuple(effects(watch.calls)))
        ),
        tuple(
            Carrying(
                carried.side,
                carried.item,
                tuple(effects(carried.calls)),
                None if carried.within is None else goals[script.thing],
                carried.within or 0.0,
                carried.value,
            )
            for script in scripts
            for carried in script.carried
            if carried.within is None or script.thing in goals
        ),
        {
            Signal(script.thing, answer.signal): Answer(
                tuple(int(number) for number in asked(answer.unless, _LOAD_VALUE)),
                tuple(entities[thing] for thing in asked(answer.unless, _GET_STATE)),
                tuple(effects(answer.calls)),
            )
            for script in scripts
            for answer in script.answers
            if entities.keys() >= set(asked(answer.unless, _GET_STATE))
        },
        {
            effect.number: effect.value
            for script in scripts
            for effect in effects(script.at_start)
            if isinstance(effect, SaveValue)
        },
    )
