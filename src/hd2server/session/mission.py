"""What the scripts of a map do on the server, with entities instead of names."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field

from hd2server.gamefiles.scripts import SAVE_VALUE, Call, Script
from hd2server.session.snapshot import Vector
from hd2server.session.world import (
    Animation,
    Blast,
    Car,
    Charge,
    ChargeState,
    Delivery,
    Gun,
    Photo,
    Thing,
    Zone,
)

OPEN, DONE, FAILED = 0, 1, 2  # What is said of an objective.
# [CONFIRMED: experiment] Scripts destroy a thing with either state, and a gun with the other.
_DESTROYED, _GUN_DESTROYED, _BLAST_ON = ("0", "1"), "2", "1"
_SET_STATE, _SET_OBJECTIVE = "setactorstate", "setobjectivestatus"
_SEND_SIGNAL, _LOAD_VALUE, _GET_STATE = "sendsignal", "_loadgamevalue", "_actor_getstate"
_GIVE_ZONE, _SIDES = "mp_enablespawnzone", ("0", "1")
_DELAY, _MILLISECONDS = "delay", 1000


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


@dataclass(frozen=True, slots=True)
class SetOff:
    """An explosion of the map."""

    entity: int


@dataclass(frozen=True, slots=True)
class DestroyGun:
    entity: int


@dataclass(frozen=True, slots=True)
class GiveZone:
    """Let only one side begin its lives in a zone."""

    entity: int
    side: int


@dataclass(frozen=True, slots=True)
class Wait:
    seconds: float  # What follows in the same block happens later.


type _Plain = (
    SetCharge | SetObjective | Destroy | SaveValue | Signal | SetOff | DestroyGun | GiveZone | Wait
)


@dataclass(frozen=True, slots=True)
class Unless:
    """Something that happens only while a saved value is 0."""

    value: int
    effect: _Plain


type Effect = _Plain | Unless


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
    script: str = ""  # Whose it is,
    is_last: bool = False  # and whether that one does nothing more afterwards.

    def _holds(self, state: int) -> bool:
        return (state == self.state) != self.is_other

    def begins(self, before: int, after: int) -> bool:
        return self._holds(after) and not self._holds(before)


@dataclass(frozen=True, slots=True)
class Nearing:
    """What happens when a car comes near a place."""

    car: int  # Its entity.
    place: Vector
    distance: float  # Metres; it has to be less.
    effects: tuple[Effect, ...]
    script: str = ""
    is_last: bool = False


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
    nearing: tuple[Nearing, ...] = ()
    answers: Mapping[Signal, Answer] = field(default_factory=dict)
    values: Mapping[int, int] = field(default_factory=dict)  # Saved when the map begins.

    @property
    def objectives(self) -> frozenset[int]:
        """The objectives that can be reached with these scripts."""
        effects = [
            *self.deaths.values(),
            *(watch.effects for watch in self.watches),
            *(carrying.effects for carrying in self.carrying),
            *(nearing.effects for nearing in self.nearing),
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
    changing = Delivery | Photo | Animation | Car
    watched = charges | {thing.entity for thing in things if isinstance(thing, changing)}
    animations = {thing.entity for thing in things if isinstance(thing, Animation)}
    blasts = {thing.entity for thing in things if isinstance(thing, Blast)}
    guns = {thing.entity for thing in things if isinstance(thing, Gun)}
    zones = {thing.entity for thing in things if isinstance(thing, Zone)}
    cars = {thing.entity for thing in things if isinstance(thing, Car)}

    def effect(call: Call) -> _Plain | None:
        match call.name, call.arguments:
            case name, (thing, state) if name == _SET_STATE:
                if entities.get(thing) in charges:
                    return SetCharge(entities[thing], ChargeState(int(state)))
                if entities.get(thing) in animations and state in _DESTROYED:
                    return Destroy(entities[thing])
                if entities.get(thing) in blasts and state == _BLAST_ON:
                    return SetOff(entities[thing])
                if entities.get(thing) in guns and state == _GUN_DESTROYED:
                    return DestroyGun(entities[thing])
            case name, (zone, side) if name == _GIVE_ZONE and side in _SIDES:
                if entities.get(zone.strip('"')) in zones:
                    return GiveZone(entities[zone.strip('"')], int(side))
            case name, (milliseconds,) if name == _DELAY:
                return Wait(int(milliseconds) / _MILLISECONDS)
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
                    yield found if call.unless is None else Unless(call.unless, found)

    def asked(calls: Sequence[Call], name: str) -> Iterator[str]:
        return (call.arguments[0] for call in calls if call.name == name)

    return Mission(
        {
            entities[script.thing]: found
            for script in scripts
            if script.thing in entities and (found := tuple(effects(script.on_death or ())))
        },
        tuple(
            StateWatch(
                entities[watch.thing],
                watch.state,
                watch.is_other,
                found,
                script.thing,
                watch.is_last,
            )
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
        tuple(
            Nearing(
                entities[near.thing],
                goals[script.thing],
                near.within,
                tuple(effects(near.calls)),
                script.thing,
                near.is_last,
            )
            for script in scripts
            for near in script.approaches
            if entities.get(near.thing) in cars and script.thing in goals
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
