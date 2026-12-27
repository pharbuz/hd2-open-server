"""How far the voices of the soldiers can be heard: ``Tables\\speech.set``.

The file has sets of voices, each with a chunk for every line. A line has the numbers of its recordings,
and two digits of such a number are the metres [CONFIRMED: static, 0x5C0EB0]. Evidence:
docs/reference/soldiers.md, "Voices".
"""

from __future__ import annotations

from collections.abc import Iterator
from struct import unpack_from

from hd2server.gamefiles.game_map import damage_reported
from hd2server.gamefiles.scene import CHUNK_HEADER, chunks

PATH = "tables\\speech.set"
_LINES = 2  # The chunk of a set that has them.
_METRES_AT = 10_000  # The place of the two digits.

type VoiceSets = tuple[dict[int, float], ...]  # By set: the metres of each line that it has.


def read_voices(data: bytes) -> VoiceSets:
    """Read the table; a damaged one makes the game copy unfit for the missions, like any other file."""
    with damage_reported(PATH):
        return tuple(
            dict(_lines(data[start:end])) for _, start, end in chunks(data, CHUNK_HEADER, len(data))
        )


def _lines(voices: bytes) -> Iterator[tuple[int, float]]:
    for part, start, end in chunks(voices, 0, len(voices)):
        if part != _LINES:
            continue
        for line, first, last in chunks(voices, start, end):
            for _, at, _ in chunks(voices, first, last):
                recording = unpack_from("<I", voices, at)[0]
                yield line, float(recording // _METRES_AT % 100)
                break  # The other recordings of a line are heard as far, but for some orders.
