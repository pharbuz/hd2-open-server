"""The soldiers whom players can choose, read from ``tables\\HumanStore.def`` of the game copy.

Their order is their number in the messages. Health and abilities are what the original server
answers to players [CONFIRMED: experiment]: all 65 of the game without Sabre Squadron, and the eight
that it adds.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from struct import Struct

from hd2server.gamefiles.game_map import damage_reported
from hd2server.gamefiles.scene import CHUNK_HEADER, chunks, text

PATH = "tables\\HumanStore.def"
_PERSON, _FACE, _ABILITIES = 0x2328, 0x23F0, 0x26AD
# A number that is not read, the health, the strength, the stamina and the other abilities.
_NUMBERS = Struct("<4x9f")
_HIGHEST = 1023, *(127,) * 8  # What the messages have room for.
# The table names the picture x_f_012.bmp; the roster names the texture e_f012.bmp.
# [CONFIRMED: experiment] For the numbers 26, 28 and 35; [HYPOTHESIS] for the others.
_PICTURE, _TEXTURE = "x_f_", "e_f"


@dataclass(frozen=True, slots=True)
class Person:
    health: int
    face: str
    # Stamina, strength, reactions, shooting, morale, stealth, first aid and picking locks.
    abilities: tuple[int, ...]


def read_people(data: bytes) -> tuple[Person, ...]:
    with damage_reported(PATH):
        people = tuple(_people(data))
    if not people:
        raise ValueError("no soldiers in their table")
    return people


def _people(data: bytes) -> Iterator[Person]:
    for number, start, end in chunks(data, CHUNK_HEADER, len(data)):
        if number == _PERSON:
            fields = {part: data[a:b] for part, a, b in chunks(data, start, end)}
            if _FACE not in fields or len(fields.get(_ABILITIES, b"")) != _NUMBERS.size:
                raise ValueError("invalid table of soldiers")
            numbers = [int(value) for value in _NUMBERS.unpack(fields[_ABILITIES])]
            if any(not 0 <= n <= most for n, most in zip(numbers, _HIGHEST, strict=True)):
                raise ValueError("a soldier with an ability that no message can hold")
            health, strength, stamina, *others = numbers
            picture = text(fields[_FACE])
            face = picture.replace(_PICTURE, _TEXTURE, 1)
            yield Person(health, face, (stamina, strength, *others))
