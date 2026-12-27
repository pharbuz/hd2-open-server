"""The game's table of items, ``TABLES\\items.sav``: what somebody can carry, and where.

A ``u32`` 0 is an unused number, 1 is followed by 504 bytes. The number of an item in the
messages is its place in the table. Bytes 0xCD fill the rest of the file. Fields: docs/reverse-engineering.md, 10.2.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum
from math import isfinite
from struct import unpack_from

ITEM_TABLE = "tables\\items.sav"
_FLAG, _RECORD = 4, 504
_FILLING = 0xCDCDCDCD
_WEIGHT, _SIZE, _KIND = 0x6C, 0x70, 0x84
_MODEL, _MODEL_SIZE = 0x2C, 20
_NOISE = 0x98  # Of a weapon: the group of its shot in the table of sounds.
_INTERVAL, _LOADING, _SCATTER = 0x9C, 0xB4, 0xC4
_CANNON_LOADING = 0xB8
_POWER, _REACH, _FALLOFF = 0x94, 0xBC, 0xC0  # Of a weapon, a knife, a mine.
_BLAST, _FUSE = 0xE0, 0xD0  # Of a grenade or what a cannon fires: power and radius; milliseconds.
_MINE_RADIUS = 0xAC
_BAG, _BAG_LIMITS = 0x90, 0x94  # Of what is worn on the back: 0 if it holds things, and how many.
_LAUNCHER = 5  # The form of what is no grenade.
_FIXED = 4  # The size of what nobody carries.
_MOST_ROUNDS = 255  # 8 bits in the messages.
_ROUNDS = 0xAC  # Of ammunition: how many fit into the weapon at once.
_CLASSES = {0: 0x130, 5: 0x140}  # Where the class of a firearm is, by the same number as below.
_HOLD = 0x13C  # Of a weapon; pistols do not have it.
_HOLDS = range(1, 7)  # The classes; there is a table 0 too, for grenades.
# A weapon's record: a number that tells where the item is with which it is loaded.
_WEAPON_FORM = {3: 0x110, 4: 0x108}  # By the kind.
_AMMUNITION = {0: 0x30, 5: 0x40}  # From there, by that number.


class Kind(IntEnum):
    """What an item is, one more than the program's own number."""

    OTHER = 0  # Such as ammunition.
    KNIFE = 1
    MINE = 2
    GRENADE = 3
    WEAPON = 4
    UNIFORM = 6
    MEDICAL_KIT = 7
    BACK = 8  # Worn on the back: backpacks and radios.
    HEAD_GEAR = 9
    MISSION = 10  # What objectives are about: charges, documents.


class FirearmClass(IntEnum):
    """How soldiers of the map use a firearm; the names are ours."""

    PISTOL = 2
    SUBMACHINE_GUN = 3  # The shotgun too.
    RIFLE = 4
    MACHINE_GUN = 5
    MOUNTED = 8  # A machine gun on a stand.
    AUTOMATIC_RIFLE = 12  # MP 44 and BAR.
    CANNON = 0x100  # Our own number: the program tells them by the form of the item.


@dataclass(frozen=True, slots=True)
class Firearm:
    """What the table says about a weapon that somebody shoots from the hands."""

    kind: int  # A ``FirearmClass``.
    interval: float  # Seconds between two shots, and those that it takes
    loading: float  # to load it.
    scatter: float  # Degrees.


@dataclass(frozen=True, slots=True)
class Item:
    weight: float  # Kilograms.
    size: int  # 0 to 2.
    kind: int  # A ``Kind``, or a number without a name.
    ammunition: int | None = None  # The number of the item with which it is loaded.
    model: str = ""  # The name of the model that others see.
    hold: int | None = None  # The class of a weapon by which the arms hold it.
    heard: float = 0.0  # Metres at which soldiers of the map still hear a shot of it.
    firearm: Firearm | None = None
    rounds: int = 0  # Of ammunition: how many there are in one magazine or clip.
    pause: float = 0.0  # Seconds between two shots of a weapon.
    # Of a hit: the power, the metres without loss and the loss for every metre after that.
    damage: tuple[float, float, float] | None = None
    blast: tuple[float, float, float] | None = None  # Power, radius, and seconds until it goes off.
    # Of what fires shells: metres a second, and the power with which they go through things.
    launch: tuple[float, float] | None = None
    # Of a backpack: the kilograms and the volume of what fits in, and the largest size.
    room: tuple[float, float, int] | None = None

    @property
    def volume(self) -> int:
        """Return the room it takes in the holsters or a backpack."""
        return 2 * self.size or 1


def read_items(data: bytes, shots: Sequence[float] = ()) -> dict[int, Item]:
    """Read the table; the numbers that are not used are left out.

    ``shots`` has how far each group of the table of sounds is heard; without it nobody hears anything.
    """
    items = {}
    at = number = 0
    while at < len(data):
        if len(data) - at < _FLAG:
            raise ValueError("invalid table of items")
        flag = unpack_from("<I", data, at)[0]
        if flag == _FILLING:
            break
        if flag:
            record = data[at + _FLAG : at + _FLAG + _RECORD]
            if len(record) < _RECORD:
                raise ValueError("invalid table of items")
            kind = unpack_from("<I", record, _KIND)[0]
            items[number] = Item(
                unpack_from("<f", record, _WEIGHT)[0],
                unpack_from("<I", record, _SIZE)[0],
                kind,
                _ammunition(record, kind),
                record[_MODEL : _MODEL + _MODEL_SIZE].split(b"\0")[0].decode("cp1250", "replace"),
                _hold(record, kind),
                _heard(record, kind, shots),
                _firearm(record, kind),
                _rounds(record, kind),
                max(0.0, _real(record, _INTERVAL)) / 1000 if kind in _WEAPON_FORM else 0.0,
                _damage(record, kind),
                _blast(record, kind),
                _launch(record, kind),
                _room(record, kind),
            )
            at += _RECORD
        at += _FLAG
        number += 1
    return items


def _ammunition(record: bytes, kind: int) -> int | None:
    form = _WEAPON_FORM.get(kind)
    if form is None:
        return None
    after = _AMMUNITION.get(unpack_from("<I", record, form)[0])
    if after is None:
        return None
    item = int(unpack_from("<i", record, form + after)[0])
    return item if item >= 0 else None


def _hold(record: bytes, kind: int) -> int | None:
    number = int(unpack_from("<I", record, _HOLD)[0])
    return number if kind == Kind.WEAPON and number in _HOLDS else None


def _real(record: bytes, at: int) -> float:
    number = float(unpack_from("<f", record, at)[0])
    if not isfinite(number):
        raise ValueError("a number of an item is not finite")
    return number


def _rounds(record: bytes, kind: int) -> int:
    """Return the shots in one magazine; 0 for what is none and for what no message can tell."""
    rounds = _real(record, _ROUNDS) if kind == Kind.OTHER else 0
    return int(rounds) if 1 <= rounds <= _MOST_ROUNDS else 0


def _damage(record: bytes, kind: int) -> tuple[float, float, float] | None:
    if kind not in (Kind.KNIFE, Kind.WEAPON):
        return None
    power = _real(record, _POWER)
    reach, loss = (_real(record, at) if kind == Kind.WEAPON else 0.0 for at in (_REACH, _FALLOFF))
    # The bytes of what is not set make a negative number.
    return (power, reach, loss) if min(power, reach, loss) >= 0 else None


def _blast(record: bytes, kind: int) -> tuple[float, float, float] | None:
    if kind not in (Kind.MINE, Kind.GRENADE):
        return None
    places = (_POWER, _MINE_RADIUS) if kind == Kind.MINE else (_BLAST, _BLAST + 4)
    power, radius = (_real(record, at) for at in places)
    fuse = unpack_from("<i", record, _FUSE)[0] / 1000 if kind == Kind.GRENADE else 0
    return (power, radius, max(0.0, fuse)) if power >= 0 and radius > 0 else None


def _launch(record: bytes, kind: int) -> tuple[float, float] | None:
    if kind != Kind.GRENADE:
        return None
    is_fixed = unpack_from("<I", record, _SIZE)[0] == _FIXED
    if not is_fixed and unpack_from("<I", record, _WEAPON_FORM[kind])[0] != _LAUNCHER:
        return None
    speed, power = _real(record, _REACH), _real(record, _POWER)
    return (speed, power) if speed > 0 and power >= 0 else None


def _room(record: bytes, kind: int) -> tuple[float, float, int] | None:
    if kind != Kind.BACK or unpack_from("<I", record, _BAG)[0]:
        return None  # A radio, say, holds nothing.
    kilograms, volume = _real(record, _BAG_LIMITS), _real(record, _BAG_LIMITS + 4)
    return kilograms, volume, int(unpack_from("<I", record, _BAG_LIMITS + 8)[0])


def _firearm(record: bytes, kind: int) -> Firearm | None:
    # Cannons, grenades and bazookas are of one kind.
    if kind == Kind.GRENADE and unpack_from("<I", record, _SIZE)[0] == _FIXED:
        interval, loading = (_real(record, at) / 1000 for at in (_INTERVAL, _CANNON_LOADING))
        return Firearm(FirearmClass.CANNON, interval, loading, 0.0)
    if kind != Kind.WEAPON:
        return None
    after = _CLASSES.get(unpack_from("<I", record, _WEAPON_FORM[kind])[0])
    if after is None:
        return None
    interval, loading = (_real(record, at) / 1000 for at in (_INTERVAL, _LOADING))
    kind = unpack_from("<I", record, after)[0]
    return Firearm(kind, interval, loading, _real(record, _SCATTER))


def _heard(record: bytes, kind: int, shots: Sequence[float]) -> float:
    if kind not in _WEAPON_FORM:
        return 0.0
    group = int(unpack_from("<i", record, _NOISE)[0])
    return shots[group] if 0 <= group < len(shots) else 0.0
