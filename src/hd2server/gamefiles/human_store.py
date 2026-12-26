"""The soldiers whom players can choose, read from ``tables\\HumanStore.def`` of the game copy.

Their order is their number in the messages. The health is that of the original server's answers to
players [CONFIRMED: experiment] for the 65 of the game without Sabre Squadron, which adds eight.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from struct import unpack_from

from hd2server.gamefiles.game_map import CHUNK_HEADER, chunks, text

PATH = "tables\\HumanStore.def"
_PERSON, _FACE, _ABILITIES = 0x2328, 0x23F0, 0x26AD
_HEALTH_AT = 4  # Among the abilities, a float.
# The table names the picture x_f_012.bmp; the roster names the texture e_f012.bmp.
# [CONFIRMED: experiment] For the numbers 26, 28 and 35; [HYPOTHESIS] for the others.
_PICTURE, _TEXTURE = "x_f_", "e_f"


@dataclass(frozen=True, slots=True)
class Person:
    health: int
    face: str


def read_people(data: bytes) -> tuple[Person, ...]:
    return tuple(_people(data))


def _people(data: bytes) -> Iterator[Person]:
    for number, start, end in chunks(data, CHUNK_HEADER, len(data)):
        if number == _PERSON:
            fields = {part: data[a:b] for part, a, b in chunks(data, start, end)}
            (health,) = unpack_from("<f", fields[_ABILITIES], _HEALTH_AT)
            picture = text(fields[_FACE])
            yield Person(int(health), picture.replace(_PICTURE, _TEXTURE, 1))
