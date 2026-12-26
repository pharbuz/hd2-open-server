"""What scripts of the map call and every client has to do too, by the original's numbers.

[CONFIRMED: static, 0x446F00] Message 4 has the number of the call in 9 bits and what it needs. The names
are those of the scripts. Evidence: docs/reference/cooperative.md, "Calls that the clients get".
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from struct import pack, unpack

from hd2server.bits import BitWriter

_SCRIPT_MESSAGE, _END_OF_MESSAGES = 4, 19
_FUNCTION_BITS = 9


class Function(IntEnum):
    """What a script of the map called, by the numbers in the messages; names as in the scripts."""

    FRM_SET_ON = 95
    FRM_MORPH_SPEECH = 108
    FRM_MORPH_SPEECH_DELAYED = 115
    FRM_SET_LIGHT_MAP = 126
    FRM_CREATE_PARTICLE = 127
    FRM_SET_GROUP_LIGHT_MAP = 131
    WEATHER_SET_ON = 184
    WEATHER_SET_COUNT = 185
    WEATHER_SET_SPEED = 186
    WEATHER_SET_SIZE = 189
    WEATHER_SET_COLOR_IN = 190
    WEATHER_SET_COLOR_OUT = 191
    THUNDERSTORM_MP = 188
    SUBTITLES_SET_ON = 250
    SUBTITLES_SET_TEXT = 251


@dataclass(frozen=True, slots=True)
class Weather:
    """Rain or snow. The names of the fields follow the calls in the game's scripts."""

    settings: tuple[int, int]  # Numbers 1 and 2 of the weather. [UNKNOWN] what they do.
    inner_color: tuple[int, int, int, int]
    outer_color: tuple[int, int, int, int]
    speed: float
    size: tuple[float, float]
    space: tuple[float, float]
    count: int
    direction: tuple[float, float, float]
    snow: bool = False

    def write(self, writer: BitWriter) -> None:
        for number in self.settings:
            writer.add(number, 32)
        for color in (self.inner_color, self.outer_color):
            for part in color:
                writer.add(part, 8)
        for value in (self.speed, *self.size, *self.space):
            write_float(writer, value)
        writer.add(self.count, 32)
        for value in self.direction:
            write_float(writer, value)
        writer.add(int(self.snow), 1)

    def write_calls(self, writer: BitWriter) -> None:
        """Write the calls of the script that let it rain."""
        write_call(writer, Function.WEATHER_SET_COUNT)
        writer.add(self.count, 32)
        for function, color in (
            (Function.WEATHER_SET_COLOR_OUT, self.outer_color),
            (Function.WEATHER_SET_COLOR_IN, self.inner_color),
        ):
            write_call(writer, function)
            for part in color:
                writer.add(part, 8)
        write_call(writer, Function.WEATHER_SET_SPEED)
        write_float(writer, round(self.speed, 3))  # As in the script, unlike in the roster.
        write_call(writer, Function.WEATHER_SET_SIZE)
        for value in self.size:
            write_float(writer, value)
        write_call(writer, Function.WEATHER_SET_ON)
        writer.add(1, 1)


def write_call(writer: BitWriter, function: Function) -> None:
    writer.add(_SCRIPT_MESSAGE, 5)
    writer.add(function, _FUNCTION_BITS)


def write_name(writer: BitWriter, name: str) -> None:
    for byte in name.encode("ascii") + b"\0":
        writer.add(byte, 8)


def write_float(writer: BitWriter, value: float) -> None:
    writer.add(int(unpack("<I", pack("<f", value))[0]), 32)


def frame_on(name: str, *, is_on: bool) -> bytes:
    """Build the message that shows a thing or lets a sound be heard, or that ends it."""
    writer = BitWriter()
    write_call(writer, Function.FRM_SET_ON)
    write_name(writer, name)
    writer.add(int(is_on), 1)
    return _finish(writer)


def speech(name: str, line: int, how: tuple[int, int], *, is_awaited: bool) -> bytes:
    """Build the message that lets somebody speak a line. [UNKNOWN] what the last two numbers do."""
    writer = BitWriter()
    write_call(
        writer, Function.FRM_MORPH_SPEECH_DELAYED if is_awaited else Function.FRM_MORPH_SPEECH
    )
    write_name(writer, name)
    writer.add(line % (1 << 32), 32)
    for number in how:
        writer.add(number % (1 << 8), 8)
    return _finish(writer)


def light_map(name: str, number: int) -> bytes:
    """Build the message with the other light of a thing, such as a lamp that is off."""
    return _light(Function.FRM_SET_LIGHT_MAP, name, number)


def group_light_map(group: str, number: int) -> bytes:
    """Build the message with the light around a door that is open or closed now."""
    return _light(Function.FRM_SET_GROUP_LIGHT_MAP, group, number)


def _light(function: Function, name: str, number: int) -> bytes:
    writer = BitWriter()
    write_call(writer, function)
    write_name(writer, name)
    writer.add(number % (1 << 8), 8)
    return _finish(writer)


def particle(number: int, name: str) -> bytes:
    """Build the message that lets smoke, fire or the like begin at a thing."""
    writer = BitWriter()
    write_call(writer, Function.FRM_CREATE_PARTICLE)
    writer.add(number % (1 << 8), 8)
    write_name(writer, name)
    return _finish(writer)


def lightning(milliseconds: int) -> bytes:
    writer = BitWriter()
    write_call(writer, Function.THUNDERSTORM_MP)
    writer.add(milliseconds % (1 << 16), 16)
    return _finish(writer)


def subtitles_on(*, is_on: bool) -> bytes:
    writer = BitWriter()
    write_call(writer, Function.SUBTITLES_SET_ON)
    writer.add(int(is_on), 1)
    return _finish(writer)


def subtitles_text(number: int) -> bytes:
    """Build the message with the number of a text in the clients' own files."""
    writer = BitWriter()
    write_call(writer, Function.SUBTITLES_SET_TEXT)
    writer.add(number % (1 << 32), 32)
    return _finish(writer)


def _finish(writer: BitWriter) -> bytes:
    writer.add(_END_OF_MESSAGES, 5)
    return writer.to_bytes()
