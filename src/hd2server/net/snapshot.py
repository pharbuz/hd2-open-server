"""Snapshots: what players do, in unreliable tag-0 records.

A client sends states with an event, such as a shot, in reliable records of the same class.

A snapshot is one direction bit (1 from a client), then a ``u9`` object number and the state
of that object, repeated until object number 511. A player's object number is the player's
slot. The original server sends every client the states of all players; this server passes on
each client's own state unchanged except for the fields that only a client writes.

Evidence: docs/reference/session-transport-31568.md, "Player states".
"""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from struct import unpack

from hd2server.net.bits import BitReader, BitWriter

_FROM_CLIENT = 1
_OBJECT_BITS = 9
_END_OF_OBJECTS = 511
_RELATIVE_POSITION = (7, 7, 7)
# [CONFIRMED: experiment] A relative position is the way since the previous state, from -0.3 to
# 0.3 m; fitted to 141 stretches between absolute positions of real clients.
_STEP_RANGE = 0.3
_STEP = 2 * _STEP_RANGE / 127
_VELOCITY = (8, 8, 8)
_ABSOLUTE_DIRECTION = (10, 10, 10)
_RELATIVE_DIRECTION = (5, 5, 5)
_ITEM_BITS = 9
_STANCE_BITS = 2  # The lowest bits of the item.
_ACTION_EVENT, _PLAIN_EVENT, _FLAG_EVENT, _END_OF_EVENTS = range(4)
_ACTION_WITH_VALUES = 5
_SHOT = 2  # The only action that recorded clients sent for firing a gun.
# Actions with a direction and the position of the muzzle: a client always writes them for 2-9 and 16, the
# original server only for these.
_SERVER_AIMED_ACTIONS = frozenset({4, 6, 7, 16})
_CLIENT_AIMED_ACTIONS = _SERVER_AIMED_ACTIONS | frozenset(range(2, 10))

type Vector = tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class Geometry:
    """How a map's positions are quantized; it follows the size of the map."""

    widths: tuple[int, int, int]
    origin: Vector
    step: Vector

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


@dataclass(frozen=True, slots=True)
class PlayerState:
    bits: int  # As the server sends it.
    width: int
    position: Vector | None = None  # Set when the state carries an absolute position.
    step: Vector | None = None  # The way since the previous state, when it carries that.
    stance: int | None = None  # 0 stands, 1 lies, 2 crouches.
    shots: tuple[Shot, ...] = ()


class _Copier:
    """Read fields and write them to the outgoing state."""

    def __init__(self, reader: BitReader) -> None:
        self.reader = reader
        self.writer = BitWriter()
        self.position: Vector | None = None
        self.step: Vector | None = None
        self.stance: int | None = None
        self.shots: list[Shot] = []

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
        if action == _ACTION_WITH_VALUES:
            state.copy(16)
            state.copy(8)
        if action in _CLIENT_AIMED_ACTIONS:
            # The original server leaves these fields out of the other actions.
            aimed = state if action in _SERVER_AIMED_ACTIONS else _Copier(state.reader)
            x, y, z = unpack("<3f", aimed.copy(96).to_bytes(12, "little"))
            if not all(map(isfinite, (x, y, z))):
                raise ValueError("an action has no valid direction")
            muzzle = geometry.position(*aimed.vector(geometry.widths))
            if action == _SHOT:
                state.shots.append(Shot((x, y, z), muzzle))
            aimed.copy(8)
            if aimed.copy(1):
                aimed.copy(4)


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
            state.vector(_VELOCITY)
        if state.copy(1):
            state.vector(_RELATIVE_DIRECTION if state.copy(1) else _ABSOLUTE_DIRECTION)
        state.copy(2)
    if state.copy(1):
        while (kind := state.copy(2)) != _END_OF_EVENTS:
            _copy_event(state, kind, geometry)
    if state.copy(1):
        state.stance = state.copy(_ITEM_BITS) & (1 << _STANCE_BITS) - 1


def parse_client_snapshot(body: bytes, slot: int, geometry: Geometry) -> PlayerState | None:
    """Return the player's own state, or None for an empty snapshot.

    Raises ``ValueError`` for anything else: the bytes go to other players' games, so every
    field must be understood.
    """
    reader = BitReader(body)
    try:
        if reader.take(1) != _FROM_CLIENT:
            raise ValueError("not a client snapshot")
        number = reader.take(_OBJECT_BITS)
        if number == _END_OF_OBJECTS:
            result = None
        else:
            if number != slot:
                raise ValueError("a client may only report its own player")
            state = _Copier(reader)
            _copy_state(state, geometry)
            result = PlayerState(
                state.writer.value,
                state.writer.width,
                state.position,
                state.step,
                state.stance,
                tuple(state.shots),
            )
            if reader.take(_OBJECT_BITS) != _END_OF_OBJECTS:
                raise ValueError("more than one object in a client snapshot")
    except EOFError:
        raise ValueError("truncated snapshot") from None
    if reader.left >= 8:
        raise ValueError("trailing bytes after a snapshot")
    return result


def encode_snapshot(slot: int, bits: int, width: int) -> bytes:
    """Build a server snapshot with the state of one player."""
    writer = BitWriter()
    writer.add(0, 1)
    writer.add(slot, _OBJECT_BITS)
    writer.add(bits, width)
    writer.add(_END_OF_OBJECTS, _OBJECT_BITS)
    return writer.to_bytes()
