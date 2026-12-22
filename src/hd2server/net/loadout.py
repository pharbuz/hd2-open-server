"""The player's equipment choice (client record 2) and its form in the spawn record.

Both messages are LSB-first bit streams that share this part, starting at the preset name:

* the NUL-terminated preset name and 31 bits [UNKNOWN] whose lowest bit the server clears;
* five fixed slots, then a ``u8`` count and that many further entries;
* each entry is ``u16`` network object, ``u16`` item (``0xFFFF``: empty slot), ``u8`` count;
* fields [UNKNOWN] that the server copies.

The client sends stacks without object numbers. The original server gives every item an object
number of its own and splits stacks: the extra pieces follow the list, last stack first.
Evidence: docs/reference/session-transport-31568.md, "Equipment".
"""

from __future__ import annotations

from dataclasses import dataclass

from hd2server.net.bits import BitReader, BitWriter

_SPAWN_REQUEST = 20  # u5 message type 20, u32 subtype 0, then the player's u32 slot.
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
# The header of a player who is already in the game: the high ten bits are 585 instead of 0 in
# every recorded roster. [UNKNOWN]
_PRESENT_HEADER = 585 << 21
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

    def _write(self, writer: BitWriter, slots: list[int | None], pieces: list[int]) -> None:
        """Write the fixed slots and the pieces, which are ``number | item << 16``."""
        for number, item in zip(slots, self.slots, strict=True):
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
        self._write(writer, slots, firsts + extras)
        writer.add(self.copied, _COPIED_BITS)
        return writer.value, writer.width

    def encode_present(self, first_object: int) -> tuple[int, int]:
        """Return the roster bits for a player who is already in the game, and their number."""
        slots, numbers = self._numbered(first_object)
        pieces = [
            number | item << 16
            for own, (item, _) in zip(numbers, self.stacks, strict=True)
            for number in own
        ]
        writer = BitWriter()
        writer.text(b"")
        writer.add(self.header & 0x1FFFFE | _PRESENT_HEADER, _HEADER_BITS)
        self._write(writer, slots, pieces)
        writer.add(0, _PRESENT_TAIL_BITS)
        return writer.value, writer.width


def parse_loadout(body: bytes, slot: int = 0) -> Loadout | None:
    """Read the equipment choice of the client in a slot, or return None for anything else."""
    reader = BitReader(body)
    preset = bytearray()

    def entry() -> tuple[int, int]:
        field = reader.take(_ENTRY_BITS)
        return field >> 16 & 0xFFFF, field >> 32

    try:
        if reader.take(_NAME_BIT) != _SPAWN_REQUEST | slot << _SLOT_BIT:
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
