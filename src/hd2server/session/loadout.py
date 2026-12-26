"""The player's equipment choice (client record 2) and its form in the spawn record.

Both messages are LSB-first bit streams that share this part, starting at the preset name:

* the soldier's name, NUL, the side (``u1``, 1 Allied; always 0 in a deathmatch), the soldier's
  number (``u8``), the zone to start in (``u10``), two flags, the second for the VIP, and the health
  (``u10``, only in the roster);
* five fixed slots (head gear, uniform, back, shoulder, hands), then a ``u8`` count and that many
  entries for the holsters;
* each entry is ``u16`` network object, ``u16`` item (``0xFFFF``: empty slot), ``u8`` count;
* a second list of the same form for the backpack, always empty, and a block of eight ``u32`` that
  the server only copies; it looks like the client's memory.

The client sends stacks without object numbers. The original server gives every item an object
number of its own and splits stacks: the extra pieces follow the list, last stack first.
Evidence: docs/reference/session-transport-31568.md, "Equipment".
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace

from hd2server.bits import BitReader, BitWriter
from hd2server.session import soldiers
from hd2server.session.soldiers import MEASURED, OTHER, Soldier

# u5 message type 20, u32 subtype 0 or, after the player's death, 1; then the u32 slot.
_SPAWN_REQUEST, _RESPAWN_REQUEST = 20, 20 | 1 << 5
_SLOT_BIT = 37
_NAME_BIT = 69
_SIDE_BITS, _SOLDIER_BITS, _ZONE_BITS, _FLAGS_BITS, _HEALTH_BITS = 1, 8, 10, 2, 10
_FIXED_SLOTS = 5
_ENTRY_BITS = 40
_NONE = 0xFFFF
_MAX_PRESET = 64  # Local policy; the longest name seen has 20 characters.
_MAX_ITEMS = 64  # Bounds the reply; the captured choices expand to 13 items.
_COPIED_BITS = 8 * 32
_END_OF_MESSAGES = 19
_UNIFORM = 1  # Index of a fixed slot; 0 is the head's.
# Numbers of places.
ON_HEAD, IN_BAGS, ON_SHOULDER, IN_HANDS, IN_UNIFORM, ON_BACK, IN_BACKPACK = range(7)
ONLY_WATCHES, IS_VIP = 1, 2  # The flags.
FIXED_PLACES = (ON_HEAD, IN_UNIFORM, ON_BACK, ON_SHOULDER, IN_HANDS)
# [CONFIRMED: experiment] By the item table, whose field at 0x90 is 0 for these; the original
# server agreed for 114, 119, 139, 143 and 157.
_ALLIED_UNIFORMS = frozenset({*range(114, 117), *range(118, 126), *range(167, 170)})


@dataclass(frozen=True, slots=True)
class Loadout:
    preset: bytes
    soldier: int
    zone: int
    flags: int
    health: int  # As the client wrote it; the server knows better.
    slots: tuple[int, ...]  # Item numbers of the fixed slots, _NONE when empty.
    stacks: tuple[tuple[int, int], ...]  # (item, count)
    copied: int  # The eight numbers after the lists.
    side: int = 0  # The player fights for the Allies (1); 0 for the Axis and in a deathmatch.
    person: Soldier = OTHER  # What the soldier with this number can do; ``parse_loadout`` sets it.

    @property
    def only_watches(self) -> bool:
        """The player looks on until the next round."""
        return bool(self.flags & ONLY_WATCHES)

    @property
    def is_vip(self) -> bool:
        return bool(self.flags & IS_VIP)

    def as_vip(self, uniform: int) -> Loadout:
        """Return the same soldier as the one whose life counts, in the uniform for that."""
        slots = (*self.slots[:_UNIFORM], uniform, *self.slots[_UNIFORM + 1 :])
        return replace(self, flags=self.flags | IS_VIP, slots=slots)

    @property
    def object_count(self) -> int:
        """Number of network objects the spawned player's equipment takes."""
        return sum(item != _NONE for item in self.slots) + sum(n for _, n in self.stacks)

    @property
    def is_allied(self) -> bool:
        """Whether the soldier wears an Allied uniform; one without any does not."""
        return self.slots[_UNIFORM] in _ALLIED_UNIFORMS

    def worn(self, first_object: int) -> dict[int, int]:
        """Return the objects in the fixed places at the start, by the number of the place."""
        slots = self._numbered(first_object)[0]
        return {p: n for p, n in zip(FIXED_PLACES, slots, strict=True) if n is not None}

    def emptied(self) -> Loadout:
        """Return the same soldier without equipment."""
        return replace(self, flags=0, slots=(_NONE,) * _FIXED_SLOTS, stacks=())

    def objects(self, first_object: int) -> dict[int, int]:
        """Return the item number of every network object."""
        slots, pieces = self._numbered(first_object)
        items = {n: item for n, item in zip(slots, self.slots, strict=True) if n is not None}
        for own, (item, _) in zip(pieces, self.stacks, strict=True):
            items |= dict.fromkeys(own, item)
        return items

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
        Loadout._write_pieces(writer, pieces)

    @staticmethod
    def write_things(
        writer: BitWriter,
        items: Mapping[int, int],
        worn: Mapping[int, int],
        backpack: Collection[int] = (),
        last: Collection[int] = (),
        *,
        has_hands: bool = True,
    ) -> None:
        """Write what somebody has now, by object, with the item numbers."""
        slots = [worn.get(place) for place in FIXED_PLACES]
        numbers = [_NONE if number is None else items[number] for number in slots]
        bags = [n for n in items if n not in worn.values() and n not in backpack]
        bags.sort(key=lambda number: number in last)
        if not has_hands:
            slots[-1], numbers[-1] = None, _NONE
        Loadout._write(writer, numbers, slots, [n | items[n] << 16 for n in bags])
        Loadout._write_pieces(writer, [n | items[n] << 16 for n in backpack])

    @staticmethod
    def _write_pieces(writer: BitWriter, pieces: Sequence[int]) -> None:
        writer.add(len(pieces), 8)
        for piece in pieces:
            writer.add(piece | 1 << 32, _ENTRY_BITS)

    def _write_soldier(self, writer: BitWriter, name: bytes, health: int) -> None:
        writer.text(name)
        writer.add(self.side, _SIDE_BITS)
        writer.add(self.soldier, _SOLDIER_BITS)
        writer.add(self.zone, _ZONE_BITS)
        writer.add(self.flags, _FLAGS_BITS)
        writer.add(health, _HEALTH_BITS)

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
        self._write_soldier(writer, self.preset, self.health)
        self._write(writer, self.slots, slots, firsts + extras)
        writer.add(0, 8)  # An empty backpack.
        writer.add(self.copied, _COPIED_BITS)
        return writer.value, writer.width

    def encode_present(
        self,
        first_object: int,
        health: int,
        items: Mapping[int, int],
        worn: Mapping[int, int],
        backpack: Collection[int] = (),
    ) -> tuple[int, int]:
        """Return the roster bits for a player who is already in the game, and their number.

        ``items`` are the objects that the player has now, with their item numbers, and ``worn``
        those in the fixed places. No player has anything in ``backpack``. A dead player has no
        health and has dropped what was in the hands.
        """
        # What was in a fixed place at the start and is not any more comes behind the rest.
        moved = self.worn(first_object).values()
        writer = BitWriter()
        self._write_soldier(writer, b"", health)
        self.write_things(writer, items, worn, backpack, moved, has_hands=bool(health))
        writer.add(0, _COPIED_BITS)
        return writer.value, writer.width


def parse_loadout(
    body: bytes, slot: int = 0, *, respawn: bool = False, people: Sequence[Soldier] = MEASURED
) -> Loadout | None:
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
        side = reader.take(_SIDE_BITS)
        soldier, zone, _, health = (
            reader.take(width) for width in (_SOLDIER_BITS, _ZONE_BITS, _FLAGS_BITS, _HEALTH_BITS)
        )
        slots = tuple(entry()[0] for _ in range(_FIXED_SLOTS))
        stacks = tuple(entry() for _ in range(reader.take(8)))
        if reader.take(8):  # No recorded client has filled the backpack.
            return None
        copied = reader.take(_COPIED_BITS)
        if reader.take(5) != _END_OF_MESSAGES:
            return None
    except EOFError:
        return None
    if not preset:
        return None
    # The flags are for the server alone to decide.
    person = soldiers.soldier(soldier, people)
    loadout = Loadout(bytes(preset), soldier, zone, 0, health, slots, stacks, copied, side, person)
    if reader.left >= 8 or any(item == _NONE or count == 0 for item, count in stacks):
        return None
    return loadout if loadout.object_count <= _MAX_ITEMS else None
