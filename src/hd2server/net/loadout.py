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

_NAME_BIT = 69
_HEADER_BITS = 31
_FIXED_SLOTS = 5
_ENTRY_BITS = 40
_NONE = 0xFFFF
_MAX_ITEMS = 64  # Bounds the reply; the captured choices expand to 13 items.
_COPIED_BITS = 257  # The same in all seven captured choices.
_END_BITS = 19  # The end of the choice, which the server replaces. [UNKNOWN]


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

    def encode(self, first_object: int) -> tuple[int, int]:
        """Return the spawn-record bits from the preset name on, and their number."""
        pieces = [item for item, _ in self.stacks]
        for item, count in reversed(self.stacks):
            pieces += [item] * (count - 1)
        name = self.preset + b"\0"
        fields = [(int.from_bytes(name, "little"), 8 * len(name))]
        fields.append((self.header & ~1, _HEADER_BITS))
        number = first_object
        for index, item in enumerate((*self.slots, *pieces)):
            if index == _FIXED_SLOTS:
                fields.append((len(pieces), 8))
            if item == _NONE:
                fields.append((_NONE | item << 16, _ENTRY_BITS))
            else:
                fields.append((number | item << 16 | 1 << 32, _ENTRY_BITS))
                number += 1
        if not pieces:
            fields.append((0, 8))
        fields.append((self.copied, _COPIED_BITS))
        value = width = 0
        for field, bits in fields:
            value |= field << width
            width += bits
        return value, width


def parse_loadout(body: bytes) -> Loadout | None:
    """Read a client's team/equipment choice, or return None for any other message."""
    if len(body) < 10 or body[:4] != b"\x14\x00\x00\x00":
        return None
    value = int.from_bytes(body, "little") >> _NAME_BIT
    left = 8 * len(body) - _NAME_BIT
    preset, separator, _ = value.to_bytes(len(body), "little")[: left // 8].partition(b"\0")
    if not separator or not preset:
        return None

    def take(bits: int) -> int:
        nonlocal value, left
        if bits > left:
            raise EOFError
        field = value & ((1 << bits) - 1)
        value >>= bits
        left -= bits
        return field

    def entry() -> tuple[int, int]:
        field = take(_ENTRY_BITS)
        return field >> 16 & 0xFFFF, field >> 32

    try:
        take(8 * len(preset) + 8)
        header = take(_HEADER_BITS)
        slots = tuple(entry()[0] for _ in range(_FIXED_SLOTS))
        stacks = tuple(entry() for _ in range(take(8)))
        copied = take(_COPIED_BITS)
        take(_END_BITS)
    except EOFError:
        return None
    loadout = Loadout(preset, header, slots, stacks, copied)
    if left or any(item == _NONE or count == 0 for item, count in stacks):
        return None
    return loadout if loadout.object_count <= _MAX_ITEMS else None
