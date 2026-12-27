"""The weather that the scripts of a map set."""

from __future__ import annotations

from struct import pack

import pytest

from conftest import GAME_DIR
from hd2server.bits import BitWriter
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.script_language import read_code
from hd2server.gamefiles.scripts import load_sources
from hd2server.session.weather import Weather, read_weather

_BREST = """Block {
WEATHER_SetCount(5000);
WEATHER_SetColorOut(48, 48, 48, 00);
WEATHER_SetColorIn(26, 26, 26, 120);
WEATHER_SetSpeed(40000);
WEATHER_SetSize(200, 20);
WEATHER_SetDir(-2, -4, -1);
WEATHER_SetSpace(10, 5);
WEATHER_SetMode(0);
WEATHER_SetOn(1);
}"""


def _roster(weather: Weather) -> bytes:
    writer = BitWriter()
    weather.write(writer)
    return writer.to_bytes()


def _recorded(speed: float, size: tuple[float, float], space: tuple[float, float]) -> bytes:
    return pack("<5f", speed, *size, *space)


def _read(source: str) -> Weather | None:
    return read_weather([read_code(source)])


def test_rain_of_brest_is_as_in_the_roster_of_the_original() -> None:
    """From ten rosters of 2026-12-26, every number to its last bit."""
    weather = _read(_BREST)
    assert weather is not None
    assert _roster(weather) == (
        pack("<2I", 2, 4)
        + bytes((26, 26, 26, 120, 48, 48, 48, 0))
        + _recorded(40.000003814697266, (0.20000000298023224, 0.020000001415610313), (10, 5))
        + pack("<I3f", 5000, -0.4364357590675354, -0.8728715181350708, -0.2182178795337677)
        + b"\0"
    )


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_rain_of_burma1_is_as_in_the_roster_of_the_original() -> None:
    with GameFiles(GAME_DIR) as files:
        sources = load_sources(MapModels(files, "burma1_mp"))
    weather = read_weather(read_code(source) for source in sources.values())
    assert weather is not None
    assert _roster(weather) == (
        pack("<2I", 2, 4)
        + bytes((37, 37, 37, 128, 41, 48, 44, 0))
        + _recorded(20.000001907348633, (1.2000000476837158, 0.04000000283122063), (25, 12))
        + pack("<I3f", 2000, 0.19866932928562164, -0.9800665974617004, 0.0)
        + b"\0"
    )


def test_a_new_round_is_told_everything_that_the_script_says() -> None:
    weather, less = _read(_BREST), _read(_BREST.replace("WEATHER_SetMode(0);", ""))
    assert weather is not None
    assert less is not None
    long, short = BitWriter(), BitWriter()
    weather.write_calls(long)
    less.write_calls(short)
    call = 5 + 9  # The kind of the message and the number of the call.
    assert long.width == 9 * call + 32 + 2 * 32 + 32 + 2 * 32 + 3 * 32 + 2 * 32 + 1 + 1
    assert long.width - short.width == call + 1


def test_weather_that_is_not_switched_on_is_none() -> None:
    """As on Normandy: the clients of the original get no weather in the roster."""
    assert _read(_BREST.replace("WEATHER_SetOn(1);", "")) is None
    assert _read(_BREST.replace("WEATHER_SetOn(1)", "WEATHER_SetOn(0)")) is None
    assert _read("Delay(1);") is None


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("WEATHER_SetCount(5000);", ""),
        ("WEATHER_SetSpeed(40000)", "WEATHER_SetSpeed(speed)"),
        ("WEATHER_SetDir(-2, -4, -1)", "WEATHER_SetDir(0, 0, 0)"),
        ("WEATHER_SetSize(200, 20)", "WEATHER_SetSize(200)"),
        ("48, 48, 48, 00", "48, 48, 48"),
    ],
)
def test_weather_that_cannot_be_read_is_an_error(old: str, new: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        _read(_BREST.replace(old, new))
