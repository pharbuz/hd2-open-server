"""The game's table of items, ``TABLES\\items.sav``: what somebody can carry, and where.

A ``u32`` 0 is an unused number, 1 is followed by 504 bytes. The number of an item in the
messages is its place in the table. Bytes 0xCD fill the rest of the file. Fields: docs/reverse-engineering.md, 10.2.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from struct import unpack_from

ITEM_TABLE = "tables\\items.sav"
_FLAG, _RECORD = 4, 504
_FILLING = 0xCDCDCDCD
_WEIGHT, _SIZE, _KIND = 0x6C, 0x70, 0x84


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


@dataclass(frozen=True, slots=True)
class Item:
    weight: float  # Kilograms.
    size: int  # 0 to 2.
    kind: int  # A ``Kind``, or a number without a name.

    @property
    def volume(self) -> int:
        """Return the room it takes in the holsters."""
        return 2 * self.size or 1


def read_items(data: bytes) -> dict[int, Item]:
    """Read the table; the numbers that are not used are left out."""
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
            items[number] = Item(
                unpack_from("<f", record, _WEIGHT)[0],
                unpack_from("<I", record, _SIZE)[0],
                unpack_from("<I", record, _KIND)[0],
            )
            at += _RECORD
        at += _FLAG
        number += 1
    return items
