"""What the clients tell in reliable game-session messages: the wishes and news of one player.

The messages are laid out as in ``messages``, which builds the server's answers.
"""

from __future__ import annotations

from dataclasses import dataclass

from hd2server.bits import BitReader
from hd2server.session.loadout import IN_BAGS, IN_HANDS, ON_SHOULDER
from hd2server.session.world import FIRST_ENTITY, FUEL_SCALE

# Types of messages, and the numbers of what clients say in them. ``messages`` shares some.
ENTITY_MESSAGE, SESSION_MESSAGE = 13, 20
END_OF_MESSAGES = 19
_CHAT_FROM_CLIENT, _TEAM_CHOICE, _MAP_LOADED = 3, 5, 9
_PASSWORD, _COMMAND = 7, 8
AUTO_TEAM = 2  # The wish to be put on a side by the server.
MAX_CHAT = 99  # The longest line that the original client sends.
_MAX_COMMAND = 127  # Also of a password: the program has 128 bytes for each.
# Parts of an entity message, u5 each.
ACTION_PART, ITEM_MOVED, ITEMS_SWAPPED, _DAMAGE_REPORT = 3, 7, 8, 17
TAKEN_PART, DROPPED_PART, SUPPLIES_PART, END_OF_PARTS = 9, 10, 11, 24
# The parts of cars have numbers of their own, in 4 bits.
_CAR_LOST_PART, _CAR_HURTS_PART, _CAR_FUEL_PART, _CAR_PUSHED_PART = 8, 9, 10, 11
_EVERYBODY_INSIDE = 0xFFFF
_WHATEVER_IS_LEFT = 0xFFFF  # As a damage.
FALL = 0  # A kind of hit.
USE = 3  # What it does depends on the target; a car is entered.
GET_IN, CHANGE_SEAT, GET_OUT = USE, 4, 5  # Numbers of actions. The second one moves nobody.
LAY_CHARGE = CHANGE_SEAT  # The same number, at a place for a charge.
LOCK_DOOR, UNLOCK_DOOR, PICK_LOCK, OPEN_DOOR, CLOSE_DOOR = 0, 1, 14, 27, 28
_DOOR_ACTIONS = frozenset({LOCK_DOOR, UNLOCK_DOOR, PICK_LOCK, OPEN_DOOR, CLOSE_DOOR})
LAY_MINE, PUT_DOWN, DEFUSE = 17, 34, 38
DISARM, CUT_WIRE = 2, 16  # The target of both is the number of a thing on the map.
_DOOR_REQUEST_SIZE = 8  # See session-transport-31568.md, "Player action requests".


@dataclass(frozen=True, slots=True)
class MapLoaded:
    slot: int
    things: int  # How many the map has that the client loaded.


@dataclass(frozen=True, slots=True)
class TeamChoice:
    slot: int
    team: int


@dataclass(frozen=True, slots=True)
class Chat:
    slot: int
    unused: int  # The client leaves it as it is and the server copies it [CONFIRMED: static].
    to_team: bool
    text: bytes


@dataclass(frozen=True, slots=True)
class Password:
    """The player wants to be the administrator."""

    slot: int
    text: bytes


@dataclass(frozen=True, slots=True)
class Command:
    """A line for the server's console. It does not tell whose it is."""

    text: bytes


@dataclass(frozen=True, slots=True)
class Fall:
    """The client's report that its player fell; the client works out the damage."""

    damage: int
    part: int


@dataclass(frozen=True, slots=True)
class Handling:
    """An item that a player moves from one place of the equipment to another.

    When ``other`` is there, it comes back from ``end`` to ``start`` in exchange.
    """

    item: int  # Network object.
    other: int | None
    start: int
    end: int
    index: int  # Which item of the place; 0 in all recordings.
    owner: int | None  # From whom it is taken, if it is not the player's own.

    @property
    def is_known(self) -> bool:
        """Whether the original server is known to show this to the others."""
        return (
            {self.start, self.end} in ({IN_BAGS, IN_HANDS}, {ON_SHOULDER, IN_HANDS})
            and self.item != self.other
            and self.index == 0
            and self.owner is None
        )

    def after(self, place: int, there: int | None) -> int | None:
        """Return the object in a place after this; ``there`` is the one before."""
        if self.start == place:
            return self.other
        return self.item if self.end == place else there


@dataclass(frozen=True, slots=True)
class LayingMine:
    """The client's report that its player begins to lay the mine in the hands."""


@dataclass(frozen=True, slots=True)
class Dropping:
    """The client's wish to drop something; angles in 8 bits."""

    object: int
    yaw: int
    pitch: int | None
    force: int  # 0 to 15.


@dataclass(frozen=True, slots=True)
class Taking:
    """The client's wish to take a thing from the ground. The server chooses the place."""

    number: int


@dataclass(frozen=True, slots=True)
class Riding:
    """The client gets into a car or behind a mounted gun, changes the seat or gets out."""

    action: int  # GET_IN, CHANGE_SEAT or GET_OUT.
    target: int  # The entity; 0 also when getting out.
    seat: int


@dataclass(frozen=True, slots=True)
class Disarming:
    mine: int
    parameter: int  # The real client sends 2; [UNKNOWN] what it says.


@dataclass(frozen=True, slots=True)
class CuttingWire:
    wire: int


@dataclass(frozen=True, slots=True)
class Defusing:
    """The client's report that its player begins to take a charge away."""

    target: int  # The entity of the place.
    parameter: int  # The real client sends 22; [UNKNOWN] what it says.


@dataclass(frozen=True, slots=True)
class PuttingDown:
    """The client's wish to put a thing where it belongs."""

    target: int  # The entity of the place.


@dataclass(frozen=True, slots=True)
class LostCar:
    """A car touched ground that destroys it."""

    entity: int


@dataclass(frozen=True, slots=True)
class CarHurts:
    """A car has run into somebody, or into something hard."""

    entity: int
    victim: int | None  # None: everybody inside.
    damage: int | None  # None: whatever is left.


@dataclass(frozen=True, slots=True)
class CarPushed:
    """A car has run into another one."""

    entity: int  # The other one.
    by: int
    place: tuple[int, int | None, int]  # In the scale of the map.


@dataclass(frozen=True, slots=True)
class FuelLeft:
    """The driver's client says what is in the tank."""

    entity: int
    litres: float


@dataclass(frozen=True, slots=True)
class TakingSupplies:
    """The client's wish to take something out of a box."""

    box: int
    index: int  # What of the things in it.


type Report = (
    Riding
    | Defusing
    | Disarming
    | CuttingWire
    | PuttingDown
    | Fall
    | Handling
    | LayingMine
    | Dropping
    | Taking
    | TakingSupplies
    | LostCar
    | CarHurts
    | CarPushed
    | FuelLeft
)


def put_into(body: bytes, slot: int) -> tuple[int, Handling] | None:
    """Return into whose equipment the player in this slot puts something, and what."""
    reader = BitReader(body)
    try:
        if reader.take(5) != ENTITY_MESSAGE:
            return None
        entity = reader.take(10)
        part = reader.take(5)
        if entity == slot or part not in (ITEM_MOVED, ITEMS_SWAPPED):
            return None
        move = _read_part(reader, part, slot)
        if reader.take(5) != END_OF_PARTS or reader.take(5) != END_OF_MESSAGES:
            return None
    except EOFError:
        return None
    return (entity, move) if isinstance(move, Handling) and move.owner == slot else None


def used_door(body: bytes, slot: int) -> tuple[int, int] | None:
    """Return the door for which the player in this slot asks something, and the action."""
    if len(body) != _DOOR_REQUEST_SIZE:
        return None
    value = int.from_bytes(body, "little")
    kind, action = (value & 0x1F, value >> 5 & 0x3FF, value >> 15 & 0x1F), value >> 20 & 0x3F
    if kind != (ENTITY_MESSAGE, slot, ACTION_PART) or action not in _DOOR_ACTIONS:
        return None
    # The parameter was 0 in every recorded request; after it come the ends of list and message.
    if value >> 42 != END_OF_PARTS << 8 | END_OF_MESSAGES << 13:
        return None
    door = value >> 26 & 0xFFFF
    return (door, action) if FIRST_ENTITY <= door < 1 << 10 else None


def parse_reports(
    body: bytes, slot: int, widths: tuple[int, int, int] | None = None
) -> tuple[Report, ...]:
    """Read what a client tells about its own player, and which car the ground destroyed.

    A record holds one message or several. Anything not understood ends the reading; what came
    before it counts. ``widths`` are those of a place on the map.
    """
    reader = BitReader(body)
    reports: list[Report] = []
    try:
        kind = reader.take(5)
        while kind == ENTITY_MESSAGE:
            found: list[Report] = []
            entity = reader.take(10)
            if entity >= FIRST_ENTITY:
                part = reader.take(4)
                if part == _CAR_LOST_PART:
                    found.append(LostCar(entity))
                elif part == _CAR_HURTS_PART:
                    found.append(_read_car_hurts(reader, entity))
                elif part == _CAR_PUSHED_PART and widths is not None:
                    found.append(_read_push(reader, entity, widths))
                elif part == _CAR_FUEL_PART:
                    found.append(FuelLeft(entity, reader.take(16) / FUEL_SCALE))
                else:
                    break
            elif entity != slot:
                break
            while entity == slot and (part := reader.take(5)) != END_OF_PARTS:
                report = _read_part(reader, part, slot)
                if report is None:
                    return tuple(reports)
                found.append(report)
            kind = reader.take(5)
            if kind == END_OF_MESSAGES and reader.left >= 8:
                break
            reports += found
    except EOFError:
        pass
    return tuple(reports)


def _read_car_hurts(reader: BitReader, entity: int) -> CarHurts:
    """[CONFIRMED: static, 0x4CF5B0; experiment; real client]"""
    victim, damage = reader.take(16), reader.take(16)
    for _ in range(6):
        reader.take(32)  # The push and its place; nobody is told.
    return CarHurts(
        entity,
        None if victim == _EVERYBODY_INSIDE else victim,
        None if damage == _WHATEVER_IS_LEFT else damage,
    )


def _read_push(reader: BitReader, entity: int, widths: tuple[int, int, int]) -> CarPushed:
    """[CONFIRMED: static, 0x4CFE50; experiment]"""
    x = reader.take(widths[0])
    y = reader.take(widths[1]) if reader.take(1) else None
    place = x, y, reader.take(widths[2])
    return CarPushed(entity, reader.take(10), place)


def _read_part(reader: BitReader, part: int, slot: int) -> Report | None:
    if part == _DAMAGE_REPORT:
        damage, cause, where, by = (reader.take(width) for width in (10, 4, 4, 10))
        return Fall(damage, where) if (cause, by) == (FALL, slot) else None
    if part in (ITEM_MOVED, ITEMS_SWAPPED):
        item = reader.take(16)
        other = reader.take(16) if part == ITEMS_SWAPPED else None
        start, end = reader.take(3), reader.take(3)
        index = reader.take(4) if part == ITEM_MOVED else 0
        owner = reader.take(10) if reader.take(1) else None
        return Handling(item, other, start, end, index, owner)
    if part == DROPPED_PART:
        item, yaw = reader.take(16), reader.take(8)
        pitch = reader.take(8) if reader.take(1) else None
        force = reader.take(4)
        # A client does not know the number of the thing.
        return None if reader.take(1) else Dropping(item, yaw, pitch, force)
    if part == TAKEN_PART:
        number = reader.take(16)
        reader.take(3)  # The place that the client would like.
        return Taking(number)
    if part == SUPPLIES_PART:
        box, index = reader.take(10), reader.take(4)
        # A client does not know the number of the object.
        return None if reader.take(1) else TakingSupplies(box, index)
    if part == ACTION_PART:
        action, target, parameter = reader.take(6), reader.take(16), reader.take(8)
        if action in (GET_IN, CHANGE_SEAT, GET_OUT):
            return Riding(action, target, parameter)
        if action == DEFUSE:
            return Defusing(target, parameter)
        if action == DISARM:
            return Disarming(target, parameter)
        if (action, parameter) == (CUT_WIRE, 0):
            return CuttingWire(target)
        if (action, parameter) == (PUT_DOWN, 0):
            return PuttingDown(target)
        if (action, target, parameter) == (LAY_MINE, 0, 0):
            return LayingMine()
    return None


def parse_client_message(
    body: bytes,
) -> MapLoaded | TeamChoice | Chat | Password | Command | None:
    """Read a client's message; None for anything else."""
    reader = BitReader(body)
    try:
        if reader.take(5) != SESSION_MESSAGE:
            return None
        subtype = reader.take(32)
        if subtype == _MAP_LOADED:
            return MapLoaded(reader.take(5), reader.take(16))
        if subtype == _TEAM_CHOICE:
            choice = TeamChoice(reader.take(32), reader.take(32))
            return choice if choice.team <= AUTO_TEAM else None
        if subtype == _CHAT_FROM_CLIENT:
            return _read_chat(reader)
        if subtype == _PASSWORD:
            slot, line = reader.take(5), _read_text(reader, _MAX_COMMAND)
            return None if line is None else Password(slot, line)
        if subtype == _COMMAND:
            line = _read_text(reader, _MAX_COMMAND)
            return None if line is None else Command(line)
    except EOFError:
        pass
    return None


def _read_chat(reader: BitReader) -> Chat | None:
    slot, unused, to_team = reader.take(32), reader.take(32), bool(reader.take(1))
    text = _read_text(reader, MAX_CHAT)
    return None if text is None else Chat(slot, unused, to_team, text)


def _read_text(reader: BitReader, longest: int) -> bytes | None:
    """Read the text at the end of a message; None if nobody could have typed it."""
    text = bytearray()
    while char := reader.take(8):
        if char < 0x20:
            return None
        text.append(char)
    if not 0 < len(text) <= longest or reader.take(5) != END_OF_MESSAGES or reader.left >= 8:
        return None
    return bytes(text)
