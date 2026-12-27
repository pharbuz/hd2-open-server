"""How far the noises of the game can be heard, and how long its spoken lines take: ``Tables\\IngameSounds.def``.

Chunks as in the files of a map: the file has categories, these have groups, and a group has its sounds.
A noise is known by the places of its category and group in the file, and the first sound of a group says
how far it is heard. Evidence: docs/reference/soldiers.md, "Hearing".
"""

from __future__ import annotations

from collections.abc import Iterator
from struct import iter_unpack, unpack

from hd2server.gamefiles.game_map import GameFiles, damage_reported
from hd2server.gamefiles.scene import CHUNK_HEADER, chunks

SOUNDS = "tables\\ingamesounds.def"
SHOTS = 2  # The place of the category "Weapon Shooting".
_LENGTHS = 1050  # The chunk with the lengths of the spoken lines.
_SHORTEST, NO_SPEECH_LENGTH = 100, 2.0
_FILE, _CATEGORY, _GROUP, _SOUND, _FAR = 1000, 1100, 1200, 1300, 1430


def read_ranges(data: bytes, category: int = SHOTS) -> tuple[float, ...]:
    """Return the metres at which each group of a category is still heard, 0 without a sound."""
    with damage_reported(SOUNDS):
        categories = [part for file in _inner(data, _FILE) for part in _inner(file, _CATEGORY)]
        if category >= len(categories):
            raise ValueError("a category of sounds is missing")
        return tuple(_range(group) for group in _inner(categories[category], _GROUP))


def _range(group: bytes) -> float:
    sound = next(_inner(group, _SOUND), b"")
    return next((float(unpack("<f", far)[0]) for far in _inner(sound, _FAR)), 0.0)


def _inner(data: bytes, wanted: int) -> Iterator[bytes]:
    for number, start, end in chunks(data, 0, len(data)):
        if number == wanted:
            yield data[start:end]


def load_speech_lengths(files: GameFiles) -> dict[int, float]:
    """Return the seconds of every spoken line by its number."""
    data = files.read(SOUNDS)
    lengths = {}
    for number, start, end in chunks(data, CHUNK_HEADER, len(data)):
        if number == _LENGTHS:
            for line, milliseconds in iter_unpack("<II", data[start:end]):
                if milliseconds >= _SHORTEST:
                    lengths[line] = milliseconds / 1000
    return lengths
