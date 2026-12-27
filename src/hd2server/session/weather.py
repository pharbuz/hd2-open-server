"""Rain or snow as the scripts of a map set it when the map begins.

[CONFIRMED: experiment] The rosters of Burma1 and Brest, and the calls of Burma1 at a new round.
No script of the game changes the weather later. Evidence: docs/reference/map-objects.md, "Weather".
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import cos, hypot, sin
from struct import pack, unpack

from hd2server.bits import BitWriter
from hd2server.gamefiles.script_language import Code, Expression, Operation
from hd2server.session.script_calls import Function, write_call, write_float


def _single(value: float) -> float:
    """Return the number as the game keeps it, in 32 bits."""
    return float(unpack("<f", pack("<f", value))[0])


_THOUSANDTH = _single(0.001)  # Speed and size are in thousandths in the scripts.
_SETTINGS = (2, 4)  # Numbers 1 and 2 of the weather in both rosters. [UNKNOWN] what they do.
# What Burma1 has, whose script does not name them.
_SPACE = (25.0, 12.0)
_DIRECTION = (sin(0.2), -cos(0.2), 0.0)


@dataclass(frozen=True, slots=True)
class Weather:
    """Rain or snow. The names of the fields follow the calls in the game's scripts."""

    count: int
    outer_color: tuple[int, ...]
    inner_color: tuple[int, ...]
    speed: float
    size: tuple[float, float]
    # Only what the script names is told at a new round.
    direction: tuple[float, float, float] | None = None
    space: tuple[float, float] | None = None
    snow: bool | None = None

    def write(self, writer: BitWriter) -> None:
        """Write it into the roster."""
        for number in _SETTINGS:
            writer.add(number, 32)
        for color in (self.inner_color, self.outer_color):
            for part in color:
                writer.add(part, 8)
        # The game keeps the speed by the millisecond, which shows in the last bit.
        write_float(writer, _single(self.speed * _THOUSANDTH) * 1000)
        for value in (*self.size, *(self.space or _SPACE)):
            write_float(writer, value)
        writer.add(self.count, 32)
        for value in self.direction or _DIRECTION:
            write_float(writer, value)
        writer.add(int(bool(self.snow)), 1)

    def write_calls(self, writer: BitWriter) -> None:
        """Write the calls of the script, in the order that both scripts of the game have."""
        write_call(writer, Function.WEATHER_SET_COUNT)
        writer.add(self.count, 32)
        for function, color in (
            (Function.WEATHER_SET_COLOR_OUT, self.outer_color),
            (Function.WEATHER_SET_COLOR_IN, self.inner_color),
        ):
            write_call(writer, function)
            for part in color:
                writer.add(part, 8)
        for function, values in (
            (Function.WEATHER_SET_SPEED, (self.speed,)),
            (Function.WEATHER_SET_SIZE, self.size),
            (Function.WEATHER_SET_DIR, self.direction),
            (Function.WEATHER_SET_SPACE, self.space),
        ):
            if values is not None:
                write_call(writer, function)
                for value in values:
                    write_float(writer, value)
        if self.snow is not None:
            write_call(writer, Function.WEATHER_SET_MODE)
            writer.add(int(self.snow), 1)
        write_call(writer, Function.WEATHER_SET_ON)
        writer.add(1, 1)


def read_weather(programs: Iterable[Code]) -> Weather | None:
    """Return the weather that a script switches on, if one does."""
    for program in programs:
        calls = {
            call.name: tuple(_number(argument) for argument in call.arguments)
            for call in program.calls()
            if call.name.startswith("weather_")
        }
        if any(calls.get("weather_seton", ())):
            return _weather(calls)
    return None


def _weather(calls: dict[str, tuple[int, ...]]) -> Weather:
    try:
        (count,), (speed,) = calls["weather_setcount"], calls["weather_setspeed"]
        width, height = calls["weather_setsize"]
        outer, inner = calls["weather_setcolorout"], calls["weather_setcolorin"]
        direction = space = snow = None
        if "weather_setdir" in calls:
            x, y, z = calls["weather_setdir"]
            whole = _single(1 / _single(hypot(x, y, z)))
            direction = (x * whole, y * whole, z * whole)
        if "weather_setspace" in calls:
            across, along = calls["weather_setspace"]
            space = (float(across), float(along))
        if "weather_setmode" in calls:
            snow = any(calls["weather_setmode"])
    except (KeyError, ZeroDivisionError) as error:
        raise ValueError(f"weather that is not set as on the known maps: {error}") from error
    if len(outer) != 4 or len(inner) != 4:
        raise ValueError("a colour of the weather does not have four parts")
    size = (width * _THOUSANDTH, height * _THOUSANDTH)
    return Weather(count, outer, inner, speed * _THOUSANDTH, size, direction, space, snow)


def _number(value: Expression) -> int:
    match value:
        case int():
            return value
        case Operation("-", 0, int() as number):  # So the reader gives a negative number.
            return -number
    raise ValueError("the weather is set to something else than a number")
