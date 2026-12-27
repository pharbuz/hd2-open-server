"""The table of the voices, made up and that of the game."""

from __future__ import annotations

from struct import pack

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles
from hd2server.gamefiles.voices import PATH, read_voices


def _chunk(number: int, data: bytes) -> bytes:
    return pack("<HI", number, len(data) + 6) + data


def test_metres_are_two_digits_of_the_number_of_a_recording() -> None:
    line = _chunk(117, _chunk(0, pack("<I", 91_301_253)) + _chunk(1, pack("<I", 91_301_257)))
    sets = _chunk(0, _chunk(0, b"\0\0\0\0")) + _chunk(5, _chunk(2, line + _chunk(121, b"")))
    assert read_voices(_chunk(1000, sets)) == ({}, {117: 30.0})


@pytest.mark.parametrize("data", [b"\0" * 9, _chunk(1000, _chunk(5, _chunk(2, b"\1\0\1")))])
def test_damaged_table_is_an_error(data: bytes) -> None:
    with pytest.raises(ValueError):
        read_voices(data)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="needs the game")
def test_voices_of_the_game() -> None:
    with GameFiles(GAME_DIR) as files:
        voices = read_voices(files.read(PATH))
    assert len(voices) == 16 and not voices[0]
    assert all(voice[115] == voice[117] == 15 for voice in voices[1:5])
    assert all(voice[115] == voice[117] == voice[121] == 30 for voice in voices[5:13])
