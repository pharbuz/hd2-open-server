"""The player's equipment choice (client record 2) and its form in the spawn record.

Both messages are LSB-first bit streams that share this part, starting at the preset name:

* the soldier's name, NUL and 31 bits: one [UNKNOWN] that the server clears, the soldier's
  number (``u7``), 13 bits [UNKNOWN] and, only in the roster, the health (``u10``);
* five fixed slots (the first is the head gear, the last the weapon in the hands), then a ``u8``
  count and that many further entries;
* each entry is ``u16`` network object, ``u16`` item (``0xFFFF``: empty slot), ``u8`` count;
* fields [UNKNOWN] that the server copies.

The client sends stacks without object numbers. The original server gives every item an object
number of its own and splits stacks: the extra pieces follow the list, last stack first.
Evidence: docs/reference/session-transport-31568.md, "Equipment".
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from hd2server.net.bits import BitReader, BitWriter

# u5 message type 20, u32 subtype 0 or, after the player's death, 1; then the u32 slot.
_SPAWN_REQUEST, _RESPAWN_REQUEST = 20, 20 | 1 << 5
_SLOT_BIT = 37
_NAME_BIT = 69
_HEADER_BITS = 31
_FIXED_SLOTS = 5
_ENTRY_BITS = 40
_NONE = 0xFFFF
_MAX_PRESET = 64  # Local policy; the longest name seen has 20 characters.
_MAX_ITEMS = 64  # Bounds the reply; the captured choices expand to 13 items.
_COPIED_BITS = 257  # The same in all seven captured choices.
_END_BITS = 19  # The end of the choice, which the server replaces. [UNKNOWN]
_HEALTH_BIT = 21
_HEAD, _HANDS = 0, 4  # Indices of fixed slots.
_PRESENT_TAIL_BITS = 264  # An empty second list, then zeros.


@dataclass(frozen=True, slots=True)
class Loadout:
    preset: bytes
    header: int
    slots: tuple[int, ...]  # Item numbers of the fixed slots, _NONE when empty.
    stacks: tuple[tuple[int, int], ...]  # (item, count)
    copied: int

    @property
    def object_count(self) -> int:
        """Number of network objects the spawned player's equipment takes."""
        return sum(item != _NONE for item in self.slots) + sum(n for _, n in self.stacks)

    @property
    def soldier(self) -> int:
        return self.header >> 1 & 0x7F

    @property
    def head_gear(self) -> int:
        return self.slots[_HEAD]

    @property
    def weapon(self) -> int:
        """The item in the hands."""
        return self.slots[_HANDS]

    def emptied(self) -> Loadout:
        """Return the same soldier without equipment."""
        return replace(self, slots=(_NONE,) * _FIXED_SLOTS, stacks=())

    def _numbered(self, first_object: int) -> tuple[list[int | None], list[list[int]]]:
        """Return the object numbers of the fixed slots and of every stack's pieces."""
        number = first_object
        slots: list[int | None] = []
        for item in self.slots:
            slots.append(None if item == _NONE else number)
            number += item != _NONE
        pieces = [[number + index] for index in range(len(self.stacks))]
        number += len(self.stacks)
        for index in reversed(range(len(self.stacks))):
            extra = self.stacks[index][1] - 1
            pieces[index] += range(number, number + extra)
            number += extra
        return slots, pieces

    @staticmethod
    def _write(
        writer: BitWriter, items: Sequence[int], slots: list[int | None], pieces: list[int]
    ) -> None:
        """Write the fixed slots and the pieces, which are ``number | item << 16``."""
        for number, item in zip(slots, items, strict=True):
            entry = _NONE | item << 16 if number is None else number | item << 16 | 1 << 32
            writer.add(entry, _ENTRY_BITS)
        writer.add(len(pieces), 8)
        for piece in pieces:
            writer.add(piece | 1 << 32, _ENTRY_BITS)

    def encode(self, first_object: int) -> tuple[int, int]:
        """Return the spawn-record bits from the preset name on, and their number."""
        slots, numbers = self._numbered(first_object)
        firsts = [own[0] | item << 16 for own, (item, _) in zip(numbers, self.stacks, strict=True)]
        extras = [
            number | item << 16
            for own, (item, _) in reversed(list(zip(numbers, self.stacks, strict=True)))
            for number in own[1:]
        ]
        writer = BitWriter()
        writer.text(self.preset)
        writer.add(self.header & ~1, _HEADER_BITS)
        self._write(writer, self.slots, slots, firsts + extras)
        writer.add(self.copied, _COPIED_BITS)
        return writer.value, writer.width

    def encode_present(self, first_object: int, health: int) -> tuple[int, int]:
        """Return the roster bits for a player who is already in the game, and their number.

        A dead player has no health and nothing in the hands.
        """
        slots, numbers = self._numbered(first_object)
        items = list(self.slots)
        if not health:
            slots[_HANDS], items[_HANDS] = None, _NONE
        pieces = [
            number | item << 16
            for own, (item, _) in zip(numbers, self.stacks, strict=True)
            for number in own
        ]
        writer = BitWriter()
        writer.text(b"")
        writer.add(self.header & 0x1FFFFE | health << _HEALTH_BIT, _HEADER_BITS)
        self._write(writer, items, slots, pieces)
        writer.add(0, _PRESENT_TAIL_BITS)
        return writer.value, writer.width


def parse_loadout(body: bytes, slot: int = 0, *, respawn: bool = False) -> Loadout | None:
    """Read the equipment choice of the client in a slot, or return None for anything else.

    A dead player asks for the next life with the same choice under another subtype.
    """
    request = _RESPAWN_REQUEST if respawn else _SPAWN_REQUEST
    reader = BitReader(body)
    preset = bytearray()

    def entry() -> tuple[int, int]:
        field = reader.take(_ENTRY_BITS)
        return field >> 16 & 0xFFFF, field >> 32

    try:
        if reader.take(_NAME_BIT) != request | slot << _SLOT_BIT:
            return None
        while char := reader.take(8):
            preset.append(char)
            if len(preset) > _MAX_PRESET:
                return None
        header = reader.take(_HEADER_BITS)
        slots = tuple(entry()[0] for _ in range(_FIXED_SLOTS))
        stacks = tuple(entry() for _ in range(reader.take(8)))
        copied = reader.take(_COPIED_BITS)
        reader.take(_END_BITS)
    except EOFError:
        return None
    if not preset:
        return None
    loadout = Loadout(bytes(preset), header, slots, stacks, copied)
    if reader.left or any(item == _NONE or count == 0 for item, count in stacks):
        return None
    return loadout if loadout.object_count <= _MAX_ITEMS else None
