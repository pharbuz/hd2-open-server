"""The things on a map that change during a game, as the messages describe them.

Every thing has an entity number: 0-31 are the players, then follow the things in the order of
the map's files (``map_objects``). The roster tells a joining client the state of each; the reset
after a round fills the guns again. Layout: docs/reference/map-objects.md.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import IntEnum
from math import asin, atan2, cos, pi, sin

from hd2server.bits import BitWriter
from hd2server.gamefiles.cars import CarModel
from hd2server.gamefiles.map_objects import ZoneArea
from hd2server.gamefiles.scene import Place, rotate
from hd2server.gamefiles.turrets import Mount
from hd2server.session.explosions import Mine
from hd2server.session.map_soldiers import MapSoldier
from hd2server.session.script_calls import (
    Function,
    write_call,
    write_float,
    write_name,
)
from hd2server.session.snapshot import Geometry, Vector
from hd2server.session.weather import Weather

FIRST_ENTITY = 32  # Smaller numbers are the players' slots.
_ENTITY_MESSAGE, _END_OF_MESSAGES = 13, 19
_END_OF_ITEMS = 0xFFFF
_END_OF_FALLEN = 0xFFFF
_MINE, _DROPPED_THING, _WIRE = 2, 11, 35  # Kinds of things that change; a wire can be cut.
_WHOLE = 100.0  # The condition of a car.
HOW_WIRES_FALL = 0x7F  # The direction, the same for all recorded ones.
FUEL_SCALE = 65535 / 5000
_NO_GROUPS = -32  # The end of the list of groups, less one for each group on the map.
GONE = 0xFF  # The version of a piece of scenery that nothing changes any more.
_END_OF_PIECES = 0xFFFF
_CLOSED, _OPEN, _STAYS, _UNLOCKED, _LOCKED, _WRONG_KEY = 1, 0, 2, 3, 4, 5  # What happens to a door.
_ACTION_BITS = 60  # Of a player's message with one action, to its end.
NO_KEY = -1  # Everybody can lock and unlock the door.
_GUN_READY, _GUN_DESTROYED = 1, 2  # [CONFIRMED: experiment]
_BARRIER_UP, _BARRIER_DOWN = 0, 1
_MOST_POSITIONS = 3  # Of a switch.
_BOX_CONDITION, _NO_TIME = 6000, 0xFFFFFFFF
_NOTHING_MOVES = 5  # Of a supply box.
# States of a place where something is brought and of what can be photographed.
DELIVERY_WAITS, DELIVERED = 1, 2
PHOTO_WAITS, PHOTOGRAPHED = 0, 1
_CHUTE_HEIGHT = 3.0  # Metres from a supply box up to its parachute.
_ITEMS_PART, _STATE_PART = 0, 1
# Parts of a message to a car.
_CAR_GLASS, _CAR_PIECE, _CAR_WHEEL_OFF, _CAR_TYRE, _CAR_WRECKED, _CAR_BURNS = range(6)
_CAR_PUSHED = 11
_CAR_ITEMS_PART, _CAR_FUEL = 7, 10
_FINE_HALF_TURN, _LEVEL = 127.5, 127  # Of an angle in 8 bits; a level pitch is not sent.
_ANGLE_STEP = 6.29 / 255  # Radians, of an angle in 8 bits.
_WHEEL_HEALTH = 100  # With less the wheel would also tell how it flies away.


@dataclass(frozen=True, slots=True)
class Door:
    entity: int
    locked: bool = False
    is_open: bool = False  # When the map begins.
    other_wing: int | None = None  # Of a double door: its entity.
    key: int = NO_KEY  # The item that locks and unlocks it.
    # How long it moves; not known without the game's files.
    seconds: float = field(default=0.0, compare=False)
    closes: bool = field(default=False, compare=False)  # By itself, some time after it opened.
    # The height of the axis that it turns around: 1 or -1, which says to which side it opens.
    axis: float = field(default=0.0, compare=False)

    def comes_to(self, place: Vector, hinge: Vector, middle: Vector) -> bool:
        """Tell whether it opens to the side of a place; the middle is that of the closed leaf.

        [CONFIRMED: experiment, four doors of Burgundy3] Which way each axis turns.
        """
        x, z = middle[0] - hinge[0], middle[2] - hinge[2]
        return self.axis * ((place[2] - hinge[2]) * x - (place[0] - hinge[0]) * z) > 0

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        """Write the state. ``used`` has the doors that are not as when the map began."""
        is_open = self.is_open != (self.entity in used)
        writer.add(int(self.locked), 1)
        writer.add(_OPEN if is_open else _CLOSED, 3)


@dataclass(frozen=True, slots=True)
class Gun:
    """A machine gun or cannon that stands on the map."""

    entity: int
    item: int  # What its magazines are.
    magazines: tuple[int, ...]  # Their object numbers.
    # Where who fires it sits. Without the game's files it is not known and nobody can.
    seats: tuple[tuple[int, Vector], ...] = field(default=(), compare=False)
    is_destroyed: bool = False
    # How who fires it holds the body: the stance and the yaw.
    posture: tuple[int, float] | None = field(default=None, compare=False)
    weapon: int | None = field(default=None, compare=False)  # Which item it is.
    mount: Mount | None = field(default=None, compare=False)
    seat: int = 0  # Of who fires it; a car has several guns.
    is_on_car: bool = False

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        writer.add(_GUN_DESTROYED if self.is_destroyed else _GUN_READY, 2)
        self.write_items(writer)

    def write_items(self, writer: BitWriter) -> None:
        for number in self.magazines:
            writer.add(number, 16)
            writer.add(self.item, 8)
        writer.add(_END_OF_ITEMS, 16)


@dataclass(frozen=True, slots=True)
class Animation:
    """Something with a script, such as a fuel tank that explodes."""

    entity: int

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        writer.add(int(self.entity in used), 1)  # Destroyed [CONFIRMED: experiment].


@dataclass(frozen=True, slots=True)
class Blast:
    """An explosion that a script sets off."""

    entity: int
    position: Vector
    power: float
    radius: float
    is_on: bool = False

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        writer.add(int(self.is_on), 1)


@dataclass(frozen=True, slots=True)
class Switch:
    """What a player can turn, such as the lever of an alarm; only scripts do something then."""

    entity: int
    state: int
    positions: int = 0

    def turned(self) -> Switch:
        """[CONFIRMED: static, 0x63D9D0]"""
        return self.at(1 if self.state == self.positions else self.state + 1)

    def at(self, state: int) -> Switch:
        """[CONFIRMED: static, 0x63DAC0]"""
        return replace(self, state=state if 1 <= state <= _MOST_POSITIONS else 1)

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        writer.add(self.state, 8)


@dataclass(frozen=True, slots=True)
class Car:
    entity: int
    model: CarModel
    position: tuple[float, float, float]
    axis: tuple[float, float, float]
    angle: float  # Radians, around the axis.
    items: tuple[tuple[int, int], ...] = ()  # Object and item numbers of its magazines.
    is_wrecked: bool = False
    wheels_lost: frozenset[int] = frozenset()
    used_fuel: float = 0.0  # Litres.

    @property
    def fuel(self) -> float:
        return self.model.fuel - self.used_fuel

    @property
    def place(self) -> Place:
        """The step from the car's coordinates to the map's."""
        turn = -self.angle / 2  # The files store the inverse of a rotation.
        x, y, z = (part * sin(turn) for part in self.axis)
        return Place(self.position, (x, y, z, cos(turn)), (1.0, 1.0, 1.0))

    @property
    def heading(self) -> float:
        """To where its front looks, as the yaw of soldiers."""
        x, _, z = rotate(self.place.rotation, (0.0, 0.0, 1.0))
        return atan2(z, x)

    def locate(self, place: Vector) -> Vector:
        """Return where a place in the car is on the map."""
        return self.place.apply(place)

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        for value in (*self.position, *self.axis, self.angle):
            write_float(writer, value)
        self.write_items(writer)
        # [CONFIRMED: experiment] A wreck has no condition and no fuel.
        write_float(writer, 0.0 if self.is_wrecked else _WHOLE)
        writer.add(int(self.is_wrecked), 1)
        writer.add(sum(1 << wheel for wheel in self.wheels_lost), self.model.wheels)
        writer.add(0 if self.is_wrecked else _fuel_units(self.fuel), 16)

    def write_items(self, writer: BitWriter) -> None:
        for number, item in self.items:
            writer.add(number, 16)
            writer.add(item, 8)
        writer.add(_END_OF_ITEMS, 16)


@dataclass(frozen=True, slots=True)
class Barrier:
    """A turnpike, which only scripts move: that of Burgundy1 has one, that of Czech4 none."""

    entity: int

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        writer.add(_BARRIER_UP if self.entity in used else _BARRIER_DOWN, 2)

    def moved(self, *, is_up: bool) -> bytes:
        """[CONFIRMED: experiment] Shorter than the answer to a player's use, ``World.end_of_use``."""
        writer = BitWriter()
        writer.add(_ENTITY_MESSAGE, 5)
        writer.add(self.entity, 10)
        writer.add(_BARRIER_UP if is_up else _BARRIER_DOWN, 2)
        return _finish(writer)


@dataclass(frozen=True, slots=True)
class BoxStand:
    """What a supply box does: 0 is standing open, for the rest see ``supplies.py``.

    In the first second on a map the original has other numbers for a box that stands open.
    """

    phase: int = 0
    left: float | None = None  # Seconds to the next phase, if that is known.
    moved: float = 1.0  # Seconds since something began to move, until it stopped.
    moves: int = _NOTHING_MOVES
    engine: bool = False  # The aeroplane that brings the next box is heard.
    height: float | None = None  # Metres above its place, on a parachute.


@dataclass(frozen=True, slots=True)
class SupplyBox:
    """A box with ammunition or grenades."""

    entity: int
    flags: int
    supplies: int  # How many are left.
    position: Vector
    geometry: Geometry
    seconds: int = 0  # Until the next box drops; if not above 0, none does.
    # What the Axis and the Allies find, -1 for nothing; None: ammunition for the weapon in the hands.
    items: tuple[tuple[int, ...], tuple[int, ...]] | None = None
    stand: BoxStand = BoxStand()

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        stand = self.stand
        for value, width in (
            (self.flags, 6),
            (self.supplies, 32),
            (_BOX_CONDITION, 32),
            (int(stand.engine), 1),
            (0, 64),  # [UNKNOWN], always 0 in the recordings.
            (stand.moves, 4),
            (stand.phase, 4),
            (_NO_TIME if stand.left is None else _tenths(stand.left), 32),
        ):
            writer.add(value, width)
        x, y, z = self.position
        if stand.height is None:
            # The middle of the map, or the height of its floor if that is above it.
            places = self.position, (0.0, max(0.0, self.geometry.origin[1]), 0.0)
        else:
            y += stand.height
            places = (x, y + _CHUTE_HEIGHT, z), (x, y, z)
        for place in places:
            self.geometry.write(writer, *self.geometry.nearest(place))
        writer.add(_tenths(stand.moved), 32)


def _tenths(seconds: float) -> int:
    """Return milliseconds in the steps of the original's clock."""
    return round(10 * seconds) * 100


@dataclass(frozen=True, slots=True)
class Zone:
    """A part of the map that the sides of an occupation fight for."""

    entity: int
    owner: int  # 0 Axis, 1 Allied, 2 nobody.
    area: ZoneArea

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        writer.add(self.owner, 2)


class ZoneNews(IntEnum):
    """What the messages about a zone say."""

    TAKING = 0
    STOPPED = 1
    OWNER = 2


def door_locked(entity: int, *, is_locked: bool, action: bytes = b"") -> bytes:
    """Build the record of a door that is locked or unlocked, and by which action of a player."""
    return _door_news(entity, _LOCKED if is_locked else _UNLOCKED, action)


def door_wrong_key(entity: int, action: bytes) -> bytes:
    return _door_news(entity, _WRONG_KEY, action)


def _door_news(entity: int, what: int, action: bytes) -> bytes:
    writer = BitWriter()
    writer.add(_ENTITY_MESSAGE, 5)
    writer.add(entity, 10)
    writer.add(what, 3)
    if not action:
        return _finish(writer)
    # The original puts both into one record; the end of the action is that of the record.
    writer.add(int.from_bytes(action, "little") & (1 << _ACTION_BITS) - 1, _ACTION_BITS)
    return writer.to_bytes()


def zones_changed(news: Iterable[tuple[ZoneNews, Zone]]) -> bytes:
    """Build the record of what happened to some zones."""
    writer = BitWriter()
    for what, zone in news:
        writer.add(_ENTITY_MESSAGE, 5)
        writer.add(zone.entity, 10)
        writer.add(what, 2)
        if what is ZoneNews.OWNER:
            writer.add(zone.owner, 2)
    return _finish(writer)


def _fuel_units(litres: float) -> int:
    """Round down as the original, but not what floating point numbers only just miss."""
    return int(litres * FUEL_SCALE + 1e-6)


def car_fuel(entity: int, litres: float) -> bytes:
    """Build the record of what is in the tank: when somebody gets in, or the driver out."""
    writer = BitWriter()
    _add_car_part(writer, entity, _CAR_FUEL)
    writer.add(_fuel_units(litres), 16)
    return _finish(writer)


def _add_car_part(writer: BitWriter, entity: int, part: int) -> None:
    writer.add(_ENTITY_MESSAGE, 5)
    writer.add(entity, 10)
    writer.add(part, 4)


def car_glass(entity: int, number: int, health: int, direction: Vector) -> bytes:
    """Build the record of a window that a shot hit."""
    writer = BitWriter()
    _add_car_part(writer, entity, _CAR_GLASS)
    writer.add(number, 10)
    writer.add(health, 10)
    x, y, z = direction
    yaw, pitch = fine_angle(atan2(z, x)), fine_angle(asin(max(-1.0, min(1.0, y))))
    writer.add(yaw, 8)
    writer.add(int(pitch != _LEVEL), 1)
    if pitch != _LEVEL:
        writer.add(pitch, 8)
    return _finish(writer)


def fine_angle(radians: float) -> int:
    return int((radians / pi + 1) * _FINE_HALF_TURN)


def quantize_angle(radians: float) -> int:
    return int((radians + 3.145) / _ANGLE_STEP)


def lying_angles(ahead: Vector) -> tuple[int, int | None]:
    """Return the yaw and the pitch of a thing on the ground from where its front points.

    [HYPOTHESIS] How small a tilt is not sent: a step of the angle, as in the records of hits.
    One of 1.1 degrees is not, one of 65.7 is.
    """
    x, y, z = ahead
    tilt = asin(max(-1.0, min(1.0, y)))
    pitch = quantize_angle(tilt) if abs(tilt) >= _ANGLE_STEP else None
    return fine_angle(atan2(z, x)), pitch


def car_piece(entity: int, number: int, health: int, push: Vector, geometry: Geometry) -> bytes:
    """Build the record of a part that a shot hit; without health it flies off."""
    writer = BitWriter()
    _add_car_part(writer, entity, _CAR_PIECE)
    writer.add(number, 10)
    writer.add(health, 10)
    if not health:
        for vector in ((0.0, 0.0, 0.0), push):  # Where from, always this.
            geometry.write(writer, *geometry.wrap(vector))
    return _finish(writer)


def car_tyre(entity: int, wheel: int) -> bytes:
    """Build the record of a tyre that a shot hit."""
    writer = BitWriter()
    _add_car_part(writer, entity, _CAR_TYRE)
    writer.add(wheel, 8)
    return _finish(writer)


def car_pushed(
    entity: int, by: int, place: tuple[int, int | None, int], geometry: Geometry
) -> bytes:
    """Build the record with which the client of its driver lets a car be pushed by another one."""
    writer = BitWriter()
    _add_car_part(writer, entity, _CAR_PUSHED)
    geometry.write(writer, *place)
    writer.add(by, 10)
    return _finish(writer)


def car_burns(entity: int, charge: int) -> bytes:
    """Build the record of a car whose fuel or ammunition burns, ``charge`` counted from 0."""
    writer = BitWriter()
    _add_car_part(writer, entity, _CAR_BURNS)
    writer.add(charge, 4)
    return _finish(writer)


def car_wrecked(entity: int, wheels: Iterable[int]) -> bytes:
    """Build the record of a car that is destroyed, with the wheels that fly off."""
    writer = BitWriter()
    _add_car_part(writer, entity, _CAR_WRECKED)
    for wheel in wheels:
        _add_car_part(writer, entity, _CAR_WHEEL_OFF)
        writer.add(wheel, 8)
        writer.add(_WHEEL_HEALTH, 10)
    return _finish(writer)


@dataclass(frozen=True, slots=True)
class Lying:
    """Something that a player dropped, where it left the hand, or that lies there from the start.

    The angles have 8 bits.
    """

    number: int  # Among the things on the map.
    item: int
    object: int
    position: Vector
    yaw: int
    pitch: int | None  # None: level.
    inside: Mapping[int, int] = field(default_factory=dict)  # In a backpack, the item by object.


@dataclass(frozen=True, slots=True)
class Ground:
    """What lies on the map during a game."""

    next_number: int
    things: Collection[Lying]
    geometry: Geometry
    mines: Collection[Mine] = ()
    wires: int = 0
    cut: Collection[int] = ()  # Those of the wires that players have cut.

    def write(self, writer: BitWriter) -> None:
        _write_wires(writer, self.wires, self.cut)
        everything: list[Lying | Mine] = [*self.things, *self.mines]
        for thing in sorted(everything, key=lambda thing: thing.number):
            if isinstance(thing, Mine):
                writer.add(_MINE, 6)
                write_mine(writer, thing, self.geometry)
                continue
            writer.add(_DROPPED_THING, 6)
            for value in (thing.number, thing.item, thing.object):
                writer.add(value, 16)
            self.geometry.write(writer, *self.geometry.nearest(thing.position))
            writer.add(thing.yaw, 8)
            writer.add(int(thing.pitch is not None), 1)
            if thing.pitch is not None:
                writer.add(thing.pitch, 8)


def _write_wires(writer: BitWriter, count: int, cut: Collection[int] = ()) -> None:
    for number in range(count):
        writer.add(_WIRE, 6)
        writer.add(number, 16)
        writer.add(int(number in cut), 1)
        if number in cut:
            writer.add(HOW_WIRES_FALL, 8)


def write_mine(writer: BitWriter, mine: Mine, geometry: Geometry) -> None:
    """Write a mine as the original does, for everybody when it is laid and for who joins later."""
    for value in (mine.number, mine.owner, mine.item):
        writer.add(value, 16)
    geometry.write(writer, *geometry.quantize(mine.position))
    x, y, z = mine.normal
    writer.add(fine_angle(atan2(z, x)), 8)
    writer.add(1, 1)
    writer.add(fine_angle(asin(max(-1.0, min(1.0, y)))), 8)


class ChargeState(IntEnum):
    """What is at a place for a charge [CONFIRMED: static, 0x6363A0]."""

    FREE = 0
    LAID = 1
    EXPLODED = 2
    HIDDEN = 3  # By a script, when what it was for is destroyed.


@dataclass(frozen=True, slots=True)
class Charge:
    """A place where a player can lay a charge that destroys something."""

    entity: int
    position: Vector
    item: int  # What the player has to have.
    fuse: float  # Seconds.
    power: int
    radius: int  # Metres.
    state: ChargeState = ChargeState.FREE

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        writer.add(self.state, 2)


@dataclass(frozen=True, slots=True)
class Delivery:
    """Where something has to be brought, such as documents to a radio set."""

    entity: int
    item: int | None  # What the player has to have.
    side: int | None  # Who can bring it; None: anybody.

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        """[CONFIRMED: experiment] The roster does not tell its state."""


@dataclass(frozen=True, slots=True)
class Photo:
    """Something to take a picture of."""

    entity: int

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        """[CONFIRMED: experiment] The roster does not tell its state."""


@dataclass(frozen=True, slots=True)
class Deposit:
    """Where a player puts a thing down for good, such as the radio on Brest."""

    entity: int
    item: int
    is_filled: bool = False

    def write(self, writer: BitWriter, used: Collection[int]) -> None:
        writer.add(int(self.is_filled), 2)


def _charge_news(entity: int, *fields: tuple[int, int]) -> bytes:
    writer = BitWriter()
    writer.add(_ENTITY_MESSAGE, 5)
    writer.add(entity, 10)
    for value, width in fields:
        writer.add(value, width)
    return _finish(writer)


def blast_goes_off(entity: int) -> bytes:
    return _charge_news(entity)


def gun_destroyed(entity: int) -> bytes:
    return _charge_news(entity, (_STATE_PART, 2), (_GUN_DESTROYED, 2))


def charge_explodes(entity: int) -> bytes:
    return _charge_news(entity, (0, 2))


def charge_taken_away(entity: int) -> bytes:
    return _charge_news(entity, (1, 2))


def charge_laid(entity: int, slot: int, item: int) -> bytes:
    """Build the record of a charge at its place, which leaves the equipment of a player."""
    return _charge_news(entity, (2, 2), (slot, 10), (item, 16))


def charge_state(entity: int, state: ChargeState) -> bytes:
    """Build the record of a state that a script gives to the place."""
    return _charge_news(entity, (3, 2), (state, 2))


type Thing = (
    Door
    | Gun
    | Animation
    | Blast
    | Switch
    | Car
    | Barrier
    | SupplyBox
    | Zone
    | Charge
    | Delivery
    | Photo
    | MapSoldier
    | Deposit
)


@dataclass(frozen=True, slots=True)
class World:
    things: tuple[Thing, ...]  # By entity number; only those that have a state.
    first_start: int  # The entity of the map's first start position.
    groups: int = 0  # Things that break.
    falling: int = 0  # Objects of the map that can fall over, the wires among them.
    wires: int = 0  # Wires that can be cut; their numbers begin at 0.
    weather: Weather | None = None
    sounds: tuple[str, ...] = ()  # Names of the sounds that a script starts.
    lying: tuple[Lying, ...] = ()  # From the start, with the numbers after the wires.
    object_count: int = 0  # Objects that somebody or something has before anybody plays.
    objectives: tuple[int, ...] = ()  # What became of each: 0 to be done, 1 done, 2 failed.
    versions: tuple[
        tuple[int, ...], ...
    ] = ()  # Of the pieces of what breaks; empty: all are whole.

    @property
    def usable(self) -> frozenset[int]:
        """What a player can use: doors and barriers, also those that do not move."""
        return frozenset(thing.entity for thing in self.things if isinstance(thing, Door | Barrier))

    def moved_by(self, entity: int) -> tuple[Door, ...]:
        """Return the doors that move when this one is used, in the order of the message."""
        return tuple(door for door in self.wings(entity) if not door.locked)

    def wings(self, entity: int) -> tuple[Door, ...]:
        """Return a door after its other wing. Each obeys its own lock [CONFIRMED: static]."""
        doors = {thing.entity: thing for thing in self.things if isinstance(thing, Door)}
        door = doors.get(entity)
        if door is None:
            return ()
        other = None if door.other_wing is None else doors.get(door.other_wing)
        return (door,) if other is None else (other, door)

    def end_of_use(self, entity: int, *, opening: bool) -> bytes:
        """Build the message for when the player's hand has moved.

        It names both wings, each with its own result. A locked door and the barrier stay as
        they are when somebody opens them, and are called closed otherwise [CONFIRMED:
        experiment; static for a pair with one lock].
        """
        writer = BitWriter()
        wings = [(door.entity, door.locked) for door in self.wings(entity)]
        for number, stays in wings or [(entity, True)]:
            writer.add(_ENTITY_MESSAGE, 5)
            writer.add(number, 10)
            writer.add(_CLOSED if not opening else _STAYS if stays else _OPEN, 3)
        return _finish(writer)

    @property
    def zones(self) -> tuple[Zone, ...]:
        return tuple(thing for thing in self.things if isinstance(thing, Zone))

    @property
    def own_things(self) -> int:
        """How many numbers of things on the ground the map takes for itself."""
        return self.wires + len(self.lying)

    def write(
        self,
        writer: BitWriter,
        seats: Sequence[tuple[int, int] | None],
        used: Collection[int] = (),
        ground: Ground | None = None,
    ) -> None:
        """Write the end of the roster.

        ``seats`` has the car and the place in it for every player on the map, ``used`` are
        doors that are not as at the start, and destroyed tanks.
        """
        if self.falling:
            # Every wire that is cut has a new number, and the last one comes first; nothing else
            # falls here [CONFIRMED: experiment on Brest].
            for number in reversed(range(0 if ground is None else len(ground.cut))):
                writer.add(self.falling + number, 16)
                writer.add(HOW_WIRES_FALL, 8)
            writer.add(_END_OF_FALLEN, 16)
        writer.add(int(self.weather is not None), 1)
        if self.weather is not None:
            self.weather.write(writer)
        writer.add(len(self.sounds), 16)
        for sound in self.sounds:
            write_name(writer, sound)
            writer.add(0, 1)  # Silent.
        self._write_versions(writer)
        # What lies on the map: the number of the next thing, then each with its kind.
        writer.add(self.wires if ground is None else ground.next_number, 16)
        if ground is None:
            _write_wires(writer, self.wires)
        else:
            ground.write(writer)
        writer.add(0, 6)  # The end of the things that change.
        for seat in seats:
            writer.add(int(seat is not None), 1)
            if seat is not None:
                writer.add(seat[0], 10)
                writer.add(seat[1], 5)
        for thing in self.things:
            thing.write(writer, used)
        for status in self.objectives:
            writer.add(status, 4)
        writer.add(_END_OF_MESSAGES, 5)

    def _write_versions(self, writer: BitWriter) -> None:
        """Write what is broken [CONFIRMED: static, 0x45F3E0; experiment for a thing that is gone]."""
        for group, versions in enumerate(self.versions):
            if all(version == GONE for version in versions):
                writer.add(-1 - group & 0xFFFF, 16)
            elif any(versions):
                writer.add(group, 16)
                for number, version in enumerate(versions):
                    if version:
                        writer.add(number, 16)
                        writer.add(version, 8)
                writer.add(_END_OF_PIECES, 16)
        writer.add(_NO_GROUPS - self.groups & 0xFFFF, 16)

    def reset(self) -> bytes | None:
        """Build the message that fills guns and cars when a round begins again.

        Nothing on a map without any: the original sends no empty record there [CONFIRMED:
        experiment], and it may be what a client once hung on (B28).
        """
        writer = BitWriter()
        for thing in self.things:
            if isinstance(thing, Gun):
                writer.add(_ENTITY_MESSAGE, 5)
                writer.add(thing.entity, 10)
                writer.add(_ITEMS_PART, 2)
                thing.write_items(writer)
            elif isinstance(thing, Car):
                writer.add(_ENTITY_MESSAGE, 5)
                writer.add(thing.entity, 10)
                writer.add(_CAR_ITEMS_PART, 4)
                thing.write_items(writer)
        return _finish(writer) if writer.width else None

    def open_doors(self) -> bytes | None:
        """Build the message about the doors that stand open when the map begins again."""
        writer = BitWriter()
        self._write_open_doors(writer)
        return _finish(writer) if writer.width else None

    def _write_open_doors(self, writer: BitWriter) -> None:
        for thing in self.things:
            if isinstance(thing, Door) and thing.is_open:
                writer.add(_ENTITY_MESSAGE, 5)
                writer.add(thing.entity, 10)
                writer.add(_OPEN, 3)

    def script_state(self, *, new_map: bool) -> bytes | None:
        """Build the message about what the scripts did first; on a new map with the open doors."""
        writer = BitWriter()
        if new_map:
            self._write_open_doors(writer)
        for sound in reversed(self.sounds):  # The order of the scripts.
            write_call(writer, Function.FRM_SET_ON)
            write_name(writer, sound)
            writer.add(0, 1)
        return _finish(writer) if writer.width else None

    def weather_state(self) -> bytes | None:
        """Build the message at which it begins to rain."""
        if self.weather is None:
            return None
        writer = BitWriter()
        self.weather.write_calls(writer)
        return _finish(writer)


def _finish(writer: BitWriter) -> bytes:
    writer.add(_END_OF_MESSAGES, 5)
    return writer.to_bytes()
