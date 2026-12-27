"""Snapshots: what players do, in unreliable tag-0 records.

A client sends states with an event, such as a shot, in reliable records of the same class.

A snapshot is one direction bit (1 from a client), then a ``u9`` object number and the state
of that object, repeated until object number 511. A player's object number is the player's
slot. The original server sends every client the states of all players; this server passes on
each client's own state unchanged except for the fields that only a client writes.

Evidence: docs/reference/session-transport-31568.md, "Player states".
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from math import asin, atan2, floor, isfinite, log2, pi
from struct import pack, unpack
from typing import NamedTuple

from hd2server.bits import BitReader, BitWriter

_FROM_CLIENT = 1
_OBJECT_BITS = 9
_END_OF_OBJECTS = 511
_RELATIVE_POSITION = (7, 7, 7)
# [CONFIRMED: experiment] A relative position is the way since the previous state, from -0.3 to
# 0.3 m; fitted to 141 stretches between absolute positions of real clients.
_STEP_RANGE = 0.3
_STEP = 2 * _STEP_RANGE / 127
_LONGEST_STEP, _NO_STEP = 126, 63
_VELOCITY = (8, 8, 8)
# [CONFIRMED: experiment] Metres a second at the end of the scale; 0.63 to 3.87 m/s of recorded
# soldiers fit 7.31 to 7.40.
_TOP_VELOCITY, _HALF_VELOCITY = 7.35, 127.5
_ABSOLUTE_DIRECTION = (10, 10, 10)
_RELATIVE_DIRECTION = (5, 5, 5)
_HALF_TURN = 511.5  # Of an absolute direction.
_NO_VELOCITY: tuple[int, None, int] = (127, None, 127)  # The middle: zero.
_NO_DIRECTION = (511, None, 511)
_APPEARED_MODE = 2
_AT_REST, _UNDER_WAY = 2, 1  # The mode of a car that stands and mostly of one that goes.
_FULL_LOCK = 63  # The steering of a car to the end of one side; 0 is that of the other.
_CAR_STEP_SHARES = (0.1, 0.05, 0.1)
_CAR_STEP_PRECISION = (0.01, 0.013, 0.01)  # Metres.
_CAR_VELOCITY = (8, 7, 8)
_GUN_SHOT, _GUN_STOPS, _GUN_VALUE, _GUN_MAGAZINE, _END_OF_GUN_EVENTS = range(5)
NO_MAGAZINE = 0xFFFF  # Nothing in the bags is used up for it [CONFIRMED: experiment].
_ITEM_BITS = 9
_STANCE_BITS = 2  # The lowest bits of the item.
_ACTION_EVENT, _PLAIN_EVENT, _FLAG_EVENT, _END_OF_EVENTS = range(4)
LOWERS, RAISES, SHOOTS, LOADED = 0, 1, 2, 5  # Actions of the hands.
_RELOAD = LOADED
_SHOT = 2  # The only action that recorded clients sent for firing a gun.
_QUICK_THROW, _THROW = 4, 6  # Of a grenade out of the bags, and of the one in the hands.
_STAB = 8  # A knife's blow, a quarter of a second after action 1, its start.
# Actions with a direction and the position of the muzzle: a client always writes them for 2-9 and 16, the
# original server only for these.
_SERVER_AIMED_ACTIONS = frozenset({4, 6, 7, 16})
_CLIENT_AIMED_ACTIONS = _SERVER_AIMED_ACTIONS | frozenset(range(2, 10))

type Vector = tuple[float, float, float]

# [CONFIRMED: static, experiment] The size of a map gives the scale of its positions.
_PRECISION: Vector = (0.01, 0.0013, 0.01)  # Metres; steps are at most this large.
_MARGIN = 0.05  # Metres around the map.


def _write_vector(
    writer: BitWriter, values: tuple[int, int | None, int], widths: tuple[int, int, int]
) -> None:
    """Write three numbers; the second one, the height, only if there is one."""
    x, y, z = values
    writer.add(x, widths[0])
    writer.add(int(y is not None), 1)
    if y is not None:
        writer.add(y, widths[1])
    writer.add(z, widths[2])


def single(value: float) -> float:
    """Round to a 32-bit number, with which the game calculates."""
    return float(unpack("<f", pack("<f", value))[0])


@dataclass(frozen=True, slots=True)
class Geometry:
    """How a map's positions are quantized; it follows the size of the map."""

    widths: tuple[int, int, int]
    origin: Vector
    step: Vector

    @classmethod
    def of_map(cls, low: Vector, high: Vector) -> Geometry:
        """Return the scale for a map between two corners."""
        origin = [single(value - _MARGIN) for value in low]
        sizes = [single(b + _MARGIN - a) for a, b in zip(origin, high, strict=True)]
        widths = [
            floor(log2(size / step)) + 1 for size, step in zip(sizes, _PRECISION, strict=True)
        ]
        steps = [size / ((1 << width) - 1) for size, width in zip(sizes, widths, strict=True)]
        return cls(
            (widths[0], widths[1], widths[2]),
            (origin[0], origin[1], origin[2]),
            (steps[0], steps[1], steps[2]),
        )

    @property
    def top(self) -> float:
        """The height of the map's upper corner."""
        return self.origin[1] + self.step[1] * ((1 << self.widths[1]) - 1) - _MARGIN

    def quantize(self, position: Vector) -> tuple[int, int | None, int]:
        """Return the numbers for a place on the map; a height of about zero is not sent."""
        x, y, z = (
            int((value - origin) / step)
            for value, origin, step in zip(position, self.origin, self.step, strict=True)
        )
        return x, None if abs(position[1]) < _PRECISION[1] else y, z

    def wrap(self, vector: Vector) -> tuple[int, int | None, int]:
        """Return the numbers for any vector: what does not fit the map loses its upper bits.

        [CONFIRMED: experiment] So the original writes how pieces fly off.
        """
        x, y, z = self.quantize(vector)
        a, b, c = ((1 << width) - 1 for width in self.widths)
        return x & a, None if y is None else y & b, z & c

    def holds(self, x: int, y: int | None, z: int) -> bool:
        """Tell whether the numbers of a place fit the messages."""
        return all(
            0 <= value < 1 << width
            for value, width in zip((x, y or 0, z), self.widths, strict=True)
        )

    def nearest(self, position: Vector) -> tuple[int, int | None, int]:
        """Return the numbers of a place, or of the nearest one on the map if it is outside.

        Players and cars get there step by step, because nothing limits what clients report.
        """
        x, y, z = self.quantize(position)
        a, b, c = ((1 << width) - 1 for width in self.widths)
        return max(0, min(a, x)), None if y is None else max(0, min(b, y)), max(0, min(c, z))

    def write(self, writer: BitWriter, x: int, y: int | None, z: int) -> None:
        _write_vector(writer, (x, y, z), self.widths)

    def position(self, x: int, y: int | None, z: int) -> Vector:
        """Return map coordinates; a height that is not sent is zero."""
        return (
            self.origin[0] + x * self.step[0],
            0.0 if y is None else self.origin[1] + y * self.step[1],
            self.origin[2] + z * self.step[2],
        )


@dataclass(frozen=True, slots=True)
class Shot:
    direction: Vector  # Of length one, with the weapon's spread.
    muzzle: Vector  # In map coordinates.
    stab: bool = False  # With a knife, from the eyes instead of a muzzle.
    tenths: int = 255  # Of a second since the last shot, as the client says; 255 is the most.


class Load(NamedTuple):
    """A weapon is loaded, as the client says."""

    magazine: int  # The object that is used up, 0xFFFF for none.
    rounds: int  # In the weapon then.


@dataclass(frozen=True, slots=True)
class Throw:
    direction: Vector  # Of length one.
    hand: Vector  # Where the grenade starts, in map coordinates.
    strength: int  # 0 to 15.
    quick: bool  # Taken out of the bags for this.


@dataclass(frozen=True, slots=True)
class PlayerState:
    bits: int  # As the server sends it.
    width: int
    position: Vector | None = None  # Set when the state carries an absolute position.
    step: Vector | None = None  # The way since the previous state, when it carries that.
    stance: int | None = None  # 0 stands, 1 lies, 2 crouches.
    shots: tuple[Shot, ...] = ()
    throws: tuple[Throw, ...] = ()
    loads: tuple[Load, ...] = ()
    # Radians; set when the state carries an absolute direction.
    yaw: float | None = None
    pitch: float | None = None  # Up is positive [CONFIRMED: experiment].
    is_active: bool = False  # The player walks, turns or does something.
    is_moving: bool = False  # It has a speed.


class Form(NamedTuple):
    """How the client of a player in a car or behind a gun writes its state."""

    entity: int
    seat: int
    magazines: frozenset[int]  # Object numbers.
    top_speed: float = 0.0  # The steps of a car's position follow it; a gun does not move.
    wheels: int = 0
    is_driver: bool = False  # Nobody else moves the car.
    barrels: frozenset[int] = frozenset()  # The seats with a gun.


@dataclass(frozen=True, slots=True)
class VehicleState:
    """What the client of somebody in a car or behind a gun says about it."""

    entity: int
    seat: int
    bits: int  # As the server sends it.
    width: int
    position: Vector | None = None
    step: Vector | None = None
    # Radians: where the axis of the rotation points, how steep, and the angle around it.
    turn: Vector | None = None
    shots: tuple[Shot, ...] = ()
    velocity: tuple[float, float] | None = None  # Along x and z, metres a second.


class _Copier:
    """Read fields and write them to the outgoing state."""

    def __init__(self, reader: BitReader) -> None:
        self.reader = reader
        self.writer = BitWriter()
        self.position: Vector | None = None
        self.step: Vector | None = None
        self.stance: int | None = None
        self.shots: list[Shot] = []
        self.throws: list[Throw] = []
        self.loads: list[Load] = []
        self.yaw: float | None = None
        self.pitch: float | None = None
        self.turn: Vector | None = None
        self.velocity: tuple[float, float] | None = None
        self.is_active = False
        self.is_moving = False

    def copy(self, width: int) -> int:
        value = self.reader.take(width)
        self.writer.add(value, width)
        return value

    def vector(self, widths: tuple[int, int, int]) -> tuple[int, int | None, int]:
        x = self.copy(widths[0])
        y = self.copy(widths[1]) if self.copy(1) else None
        return x, y, self.copy(widths[2])


def _copy_event(state: _Copier, kind: int, geometry: Geometry) -> None:
    if kind == _FLAG_EVENT:
        state.copy(1)
    elif kind == _ACTION_EVENT:
        action = state.copy(5)
        if action == _RELOAD:
            state.loads.append(Load(state.copy(16), state.copy(8)))
        if action in _CLIENT_AIMED_ACTIONS:
            # The original server leaves these fields out of the other actions.
            aimed = state if action in _SERVER_AIMED_ACTIONS else _Copier(state.reader)
            x, y, z = unpack("<3f", aimed.copy(96).to_bytes(12, "little"))
            if not all(map(isfinite, (x, y, z))):
                raise ValueError("an action has no valid direction")
            muzzle = geometry.position(*aimed.vector(geometry.widths))
            tenths = aimed.copy(8)
            if action in (_SHOT, _STAB):
                state.shots.append(Shot((x, y, z), muzzle, action == _STAB, tenths))
            strength = aimed.copy(4) if aimed.copy(1) else 0
            if action in (_QUICK_THROW, _THROW):
                state.throws.append(
                    Throw((x, y, z), muzzle, strength, quick=action == _QUICK_THROW)
                )


def _step(value: int | None) -> float:
    return 0.0 if value is None else (value + 0.5) * _STEP - _STEP_RANGE


def _copy_state(state: _Copier, geometry: Geometry) -> None:
    if state.copy(1):
        if state.copy(1):
            if state.copy(1):
                x, y, z = state.vector(_RELATIVE_POSITION)
                state.step = (_step(x), _step(y), _step(z))
            else:
                state.position = geometry.position(*state.vector(geometry.widths))
        if state.copy(1):
            state.is_moving = state.vector(_VELOCITY) != _NO_VELOCITY
        if state.copy(1):
            if state.copy(1):
                state.vector(_RELATIVE_DIRECTION)
                state.is_active = True
            else:
                yaw, pitch, _ = state.vector(_ABSOLUTE_DIRECTION)
                state.yaw = (yaw / _HALF_TURN - 1) * pi
                state.pitch = 0.0 if pitch is None else (pitch / _HALF_TURN - 1) * pi
        state.copy(2)
    if state.copy(1):
        while (kind := state.copy(2)) != _END_OF_EVENTS:
            _copy_event(state, kind, geometry)
            state.is_active = True
    if state.copy(1):
        state.stance = state.copy(_ITEM_BITS) & (1 << _STANCE_BITS) - 1


def _of_top(value: int) -> float:
    """Return the share of the top speed; the middle is exactly zero."""
    return 0.0 if value == _NO_VELOCITY[0] else (value + 0.5) / _HALF_VELOCITY - 1


def _copy_car_motion(state: _Copier, geometry: Geometry, top_speed: float) -> None:
    if not state.copy(1):
        return
    if state.copy(1):
        if state.copy(1):
            # [CONFIRMED: static, experiment] A tenth of the top speed, half as much for the
            # height, is the range of the way since the previous state.
            sizes = [top_speed * share for share in _CAR_STEP_SHARES]
            x, y, z = (
                floor(log2(size / step)) + 1
                for size, step in zip(sizes, _CAR_STEP_PRECISION, strict=True)
            )
            ways = zip(state.vector((x, y, z)), sizes, (x, y, z), strict=True)
            a, b, c = (
                0.0 if value is None else value * size / ((1 << width) - 1) - size / 2
                for value, size, width in ways
            )
            state.step = a, b, c
        else:
            state.position = geometry.position(*state.vector(geometry.widths))
    if state.copy(1):
        along, _, across = state.vector(_CAR_VELOCITY)
        state.velocity = _of_top(along) * top_speed, _of_top(across) * top_speed
    if state.copy(1):
        if state.copy(1):
            state.vector(_RELATIVE_DIRECTION)  # [UNKNOWN] its scale; an absolute one follows.
        else:
            a, b, c = (
                0.0 if value is None else (value / _HALF_TURN - 1) * pi
                for value in state.vector(_ABSOLUTE_DIRECTION)
            )
            state.turn = a, b, c
    state.copy(2)


def _copy_gun_events(state: _Copier, geometry: Geometry, form: Form) -> None:
    if not state.copy(1):
        return
    while (kind := state.copy(3)) != _END_OF_GUN_EVENTS:
        if kind == _GUN_SHOT:
            # [CONFIRMED: experiment] The number of the gun is that of its seat.
            if state.copy(3) != form.seat or form.seat not in form.barrels or state.copy(2):
                raise ValueError("somebody else's gun")
            # The server leaves out where the shot goes.
            aim = _Copier(state.reader)
            x, y, z = unpack("<3f", aim.copy(96).to_bytes(12, "little"))
            if not all(map(isfinite, (x, y, z))):
                raise ValueError("a shot has no valid direction")
            state.shots.append(Shot((x, y, z), geometry.position(*aim.vector(geometry.widths))))
        elif kind in (_GUN_STOPS, _GUN_VALUE):
            if state.copy(3) not in form.barrels:
                raise ValueError("no such gun")
            if kind == _GUN_VALUE:
                state.copy(10)
        elif kind == _GUN_MAGAZINE:
            if state.copy(16) not in form.magazines | {NO_MAGAZINE}:
                raise ValueError("not a magazine of this gun")
            state.copy(8)
        else:
            raise ValueError("unknown event of a gun")


def _copy_engine(state: _Copier, wheels: int) -> None:
    if not state.copy(1) or not state.copy(1):
        return
    for _ in range(2):
        while (wheel := state.copy(wheels.bit_length())) != wheels:
            if wheel > wheels:
                raise ValueError("no such wheel")
    state.copy(4)  # The gear, the wheel in the driver's hands and the speed of the engine.
    state.copy(6)
    state.copy(8)


def _read_vehicle(reader: BitReader, geometry: Geometry, form: Form) -> VehicleState:
    motion, events, engine = _Copier(reader), _Copier(reader), _Copier(reader)
    if form.top_speed:
        _copy_car_motion(motion, geometry, form.top_speed)
    elif motion.copy(1):
        raise ValueError("a mounted gun does not move")
    _copy_gun_events(events, geometry, form)
    if form.wheels:
        _copy_engine(engine, form.wheels)
    result = BitWriter()
    for part, counts in ((motion, form.is_driver), (events, True), (engine, form.is_driver)):
        if counts:
            result.add(part.writer.value, part.writer.width)
        elif part.writer.width:
            result.add(0, 1)  # Nothing new.
    state = VehicleState(form.entity, form.seat, result.value, result.width)
    if form.is_driver:
        state = replace(
            state,
            position=motion.position,
            step=motion.step,
            turn=motion.turn,
            velocity=motion.velocity,
        )
    return replace(state, shots=tuple(events.shots))


def _read_player(reader: BitReader, geometry: Geometry) -> PlayerState:
    state = _Copier(reader)
    _copy_state(state, geometry)
    return PlayerState(
        state.writer.value,
        state.writer.width,
        state.position,
        state.step,
        state.stance,
        tuple(state.shots),
        tuple(state.throws),
        tuple(state.loads),
        state.yaw,
        state.pitch,
        state.is_active or state.step is not None,
        state.is_moving,
    )


def parse_client_snapshot(
    body: bytes, slot: int, geometry: Geometry, form: Form | None = None
) -> tuple[PlayerState | None, VehicleState | None]:
    """Return the player's own state and that of the car or gun the player sits in, if any.

    Raises ``ValueError`` for anything else: the bytes go to other players' games, so every
    field must be understood.
    """
    reader = BitReader(body)
    player, vehicle = None, None
    try:
        if reader.take(1) != _FROM_CLIENT:
            raise ValueError("not a client snapshot")
        while (number := reader.take(_OBJECT_BITS)) != _END_OF_OBJECTS:
            if number == slot and player is None:
                player = _read_player(reader, geometry)
            elif form is not None and number == form.entity and vehicle is None:
                vehicle = _read_vehicle(reader, geometry, form)
            else:
                raise ValueError("a client may only report its own player and car")
    except EOFError:
        raise ValueError("truncated snapshot") from None
    if reader.left >= 8:
        raise ValueError("trailing bytes after a snapshot")
    return player, vehicle


def car_at_rest(
    entity: int, position: Vector, axis: Vector, angle: float, geometry: Geometry
) -> bytes:
    """Build a server snapshot with a car that stands still."""
    writer = BitWriter()
    _write_car(writer, position, axis, angle, _NO_VELOCITY, geometry)
    writer.add(_AT_REST, 2)
    writer.add(0, 2)  # No events, and nothing about the engine.
    return encode_snapshot(entity, writer.value, writer.width)


class Engine(NamedTuple):
    """What a state tells of a car that is driven."""

    wheels: int  # How many it has.
    gear: int  # -1 is backwards.
    steering: float  # From -1 to 1, which is to the side to where the yaw grows.
    speed: float  # From 0 to 1.


def car_under_way(
    entity: int,
    place: tuple[Vector, Vector, float],
    velocity: tuple[float, float],
    engine: Engine | None,
    geometry: Geometry,
) -> bytes:
    """Build a server snapshot with a car that a soldier of the map drives, or nobody: then without ``engine``.

    ``velocity`` is along x and z, in shares of the top speed. The original sends most of the time how far
    the car came since the state before; here it is always the whole place, which no lost state can spoil.
    """
    x, z = (max(0, min(255, int((part + 1) * _HALF_VELOCITY))) for part in velocity)
    writer = BitWriter()
    _write_car(writer, *place, (x, None, z), geometry)
    writer.add(_UNDER_WAY, 2)
    writer.add(0, 1)  # No events.
    if engine is None:
        writer.add(0, 1)
        return encode_snapshot(entity, writer.value, writer.width)
    writer.add(0b11, 2)
    for _ in range(2):
        writer.add(engine.wheels, engine.wheels.bit_length())  # Nothing about any wheel.
    writer.add(engine.gear + 1, 4)
    writer.add(round((1 - engine.steering) / 2 * _FULL_LOCK), 6)
    writer.add(min(255, int(engine.speed * 255)), 8)
    return encode_snapshot(entity, writer.value, writer.width)


def _write_car(
    writer: BitWriter,
    position: Vector,
    axis: Vector,
    angle: float,
    velocity: tuple[int, None, int],
    geometry: Geometry,
) -> None:
    x, y, z = axis
    turn = [
        int((value / pi + 1) * _HALF_TURN)
        for value in (atan2(z, x), asin(max(-1.0, min(1.0, y))), angle)
    ]
    writer.add(0b011, 3)  # It moved, to an absolute position.
    geometry.write(writer, *geometry.nearest(position))
    writer.add(1, 1)
    _write_vector(writer, velocity, _CAR_VELOCITY)
    writer.add(0b01, 2)
    _write_vector(writer, (turn[0], turn[1], turn[2]), _ABSOLUTE_DIRECTION)


def empty_snapshot() -> bytes:
    """Build the server snapshot without objects that keeps the connection alive."""
    writer = BitWriter()
    writer.add(0, 1)
    writer.add(_END_OF_OBJECTS, _OBJECT_BITS)
    return writer.to_bytes()


def appeared(place: tuple[int, int | None, int], geometry: Geometry) -> tuple[int, int]:
    """Return the state of a player who has just appeared, and its width."""
    writer = BitWriter()
    writer.add(1, 1)  # Moved:
    writer.add(1, 1)  # the position changed,
    writer.add(0, 1)  # and it is absolute.
    geometry.write(writer, *place)
    writer.add(1, 1)
    _write_vector(writer, _NO_VELOCITY, _VELOCITY)
    writer.add(1, 1)
    writer.add(0, 1)
    _write_vector(writer, _NO_DIRECTION, _ABSOLUTE_DIRECTION)
    writer.add(_APPEARED_MODE, 2)
    writer.add(0, 1)  # No events.
    writer.add(1, 1)
    writer.add(0, _ITEM_BITS)  # Stands, with nothing in the hands yet.
    return writer.value, writer.width


class Deed(NamedTuple):
    """Something that a soldier of the map does with the weapon in the hands."""

    action: int
    magazine: int = NO_MAGAZINE  # The object that is used up when the weapon is loaded,
    rounds: int = 0  # and how many shots it has then.


class Motion(NamedTuple):
    """What a state tells of a soldier's way: a step, or the whole place with the yaw in radians."""

    velocity: Vector = (0.0, 0.0, 0.0)  # Metres a second; the original sends no height.
    step: tuple[int, int | None, int] | None = None
    place: tuple[Geometry, Vector, float] | None = None
    pitch: float = 0.0  # Comes with the place; only somebody at a gun has one.


def step_between(old: Vector, new: Vector) -> tuple[tuple[int, int | None, int], Vector] | None:
    """Return a step and the place where the clients then see it; ``None`` if it is too long."""
    a, b, c = (
        int((after - before + _STEP_RANGE) / _STEP) for before, after in zip(old, new, strict=True)
    )
    if not all(0 <= value <= _LONGEST_STEP for value in (a, b, c)):
        return None
    step = (a, None if b == _NO_STEP else b, c)
    x, y, z = (before + _step(value) for before, value in zip(old, step, strict=True))
    return step, (x, y, z)


def _velocity(metres_a_second: float) -> int:
    return max(0, min(255, int((metres_a_second / _TOP_VELOCITY + 1) * _HALF_VELOCITY)))


def soldier_state(
    stance: int, gait: int = 3, motion: Motion | None = None, deeds: Sequence[Deed] = ()
) -> tuple[int, int]:
    """Return the state of a soldier of the map, and its width.

    The gait stays in it when somebody stands; before the first walk it is that of running.
    """
    writer = BitWriter()
    writer.add(1, 1)
    if motion is None:
        writer.add(0, 3)  # Neither a position nor a velocity nor a direction.
    else:
        writer.add(1, 1)
        writer.add(int(motion.place is None), 1)
        if motion.place is not None:
            geometry, position, _ = motion.place
            geometry.write(writer, *geometry.nearest(position))
        elif motion.step is not None:
            _write_vector(writer, motion.step, _RELATIVE_POSITION)
        writer.add(1, 1)
        x, _, z = motion.velocity
        _write_vector(writer, (_velocity(x), None, _velocity(z)), _VELOCITY)
        writer.add(int(motion.place is not None), 1)
        if motion.place is not None:
            writer.add(0, 1)
            angle = int((motion.place[2] / pi + 1) * _HALF_TURN)
            pitch = int((motion.pitch / pi + 1) * _HALF_TURN) if motion.pitch else None
            _write_vector(writer, (angle, pitch, _NO_DIRECTION[2]), _ABSOLUTE_DIRECTION)
    writer.add(_APPEARED_MODE, 2)
    writer.add(int(bool(deeds)), 1)
    for deed in deeds:
        writer.add(_ACTION_EVENT, 2)
        writer.add(deed.action, 5)
        if deed.action == LOADED:
            writer.add(deed.magazine, 16)
            writer.add(deed.rounds, 8)
    if deeds:
        writer.add(_END_OF_EVENTS, 2)
    writer.add(1, 1)
    writer.add(gait << _STANCE_BITS | stance, _ITEM_BITS)
    return writer.value, writer.width


@dataclass(frozen=True, slots=True)
class GunEvents:
    """What a gun did since the last state."""

    seat: int = 0
    shots: int = 0
    rounds: int | None = None
    is_empty: bool = False


def gun_state(*guns: GunEvents, is_on_car: bool = False) -> tuple[int, int]:
    """Return the state of a mounted gun, or of a car with guns, that soldiers of the map fire, and its width.

    [CONFIRMED: experiment] ``rounds`` is what is in the gun when he sits down. After the last shot it says
    that it is empty; that he loads it is not said.
    """
    writer = BitWriter()
    writer.add(0, 1)  # It stays where it is.
    writer.add(1, 1)
    for gun in guns:
        if gun.rounds is not None:
            writer.add(_GUN_VALUE, 3)
            writer.add(gun.seat, 3)
            writer.add(gun.rounds, 10)
        for _ in range(gun.shots):
            writer.add(_GUN_SHOT, 3)
            writer.add(gun.seat, 3)
            writer.add(0, 2)
        if gun.is_empty:
            writer.add(_GUN_STOPS, 3)
            writer.add(gun.seat, 3)
    writer.add(_END_OF_GUN_EVENTS, 3)
    if is_on_car:
        writer.add(0, 1)  # Nothing about the engine.
    return writer.value, writer.width


def lying_at(geometry: Geometry, position: Vector) -> tuple[int, int]:
    """Return a position alone, and its width."""
    writer = BitWriter()
    geometry.write(writer, *geometry.nearest(position))
    return writer.value, writer.width


def encode_snapshot(slot: int, bits: int, width: int) -> bytes:
    """Build a server snapshot with the state of one player."""
    return encode_snapshots([(slot, bits, width)])


def encode_snapshots(states: Iterable[tuple[int, int, int]]) -> bytes:
    """Build a server snapshot with the states of several, each with its number and width."""
    writer = BitWriter()
    writer.add(0, 1)
    for number, bits, width in states:
        writer.add(number, _OBJECT_BITS)
        writer.add(bits, width)
    writer.add(_END_OF_OBJECTS, _OBJECT_BITS)
    return writer.to_bytes()
