"""Reliable game-session messages about players and the round.

Every body is a bit stream: ``u5`` message type, for type 20 a ``u32`` subtype, the fields and
the closing ``u5`` 19. Numbering and layouts were read from the original server and checked
against recordings of it with one to nine clients; see
docs/reference/session-transport-31568.md, "Session messages".
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from struct import pack

from hd2server.net import replay_records as replay
from hd2server.net.bits import BitReader, BitWriter
from hd2server.net.loadout import Loadout
from hd2server.net.snapshot import Vector

AUTO_TEAM = 2
_SESSION_MESSAGE = 20
_END_OF_MESSAGES = 19
_SETTINGS, _PLAYER_LEFT, _CLOCK, _PLAYER_JOINED, _ROUND_STARTED = 0, 2, 8, 9, 11
_TEAM_ASSIGNED, _ROSTER = 14, 21
_TEAM_CHOICE, _MAP_LOADED = 5, 9
_IN_GAME, _NOT_SPAWNED = 1, 2
_NO_SLOT = 0xFFFFFFFF
_CHAT_FROM_CLIENT, _CHAT = 3, 4
_CHAT_HEADER_BITS = 33  # Between the slot and the text; copied by the server. [UNKNOWN]
_MAX_CHAT = 99  # The longest line that the original client sends.
_SCORE_BITS = 46  # Zero for a player without score; the fields are [UNKNOWN].
_CLOCK_END = 33  # Ends the clock's list of slots.
_CLOCK_TAIL_BITS = 128  # Zero in all recordings. [UNKNOWN]
_HEADING_ZERO = (1.0, 0.0, 0.0)  # The direction of a player who has not turned yet.


@dataclass(frozen=True, slots=True)
class Spawn:
    """A captured start position of a map, in the map's quantized units."""

    x: int
    y: int
    z: int
    heading: int


@dataclass(frozen=True, slots=True)
class Soldier:
    """What other players need to draw a player who is already in the game."""

    slot: int
    position: Vector
    loadout: Loadout
    first_object: int


@dataclass(frozen=True, slots=True)
class MapLoaded:
    slot: int


@dataclass(frozen=True, slots=True)
class TeamChoice:
    slot: int
    team: int


@dataclass(frozen=True, slots=True)
class Chat:
    slot: int
    header: int
    text: bytes


def _message(subtype: int) -> BitWriter:
    writer = BitWriter()
    writer.add(_SESSION_MESSAGE, 5)
    writer.add(subtype, 32)
    return writer


def _finish(writer: BitWriter) -> bytes:
    writer.add(_END_OF_MESSAGES, 5)
    return writer.to_bytes()


def settings(map_settings: bytes, players: Sequence[tuple[bytes, bool]]) -> bytes:
    """Build record 0: the map's settings, then every player's name and whether they play."""
    writer = BitWriter()
    writer.add(_SESSION_MESSAGE, 5)
    writer.add(int.from_bytes(map_settings, "little"), 8 * len(map_settings))
    writer.add(len(players), 8)
    for name, in_game in players:
        writer.text(name)
        writer.add(_IN_GAME if in_game else _NOT_SPAWNED, 7)
    return _finish(writer)


def player_joined(name: bytes) -> bytes:
    writer = _message(_PLAYER_JOINED)
    writer.text(name)
    return _finish(writer)


def chat(line: Chat) -> bytes:
    writer = _message(_CHAT)
    writer.add(line.slot, 32)
    writer.add(line.header, _CHAT_HEADER_BITS)
    writer.text(line.text)
    return _finish(writer)


def player_left(dpnid: int) -> bytes:
    writer = _message(_PLAYER_LEFT)
    writer.add(dpnid, 32)
    return _finish(writer)


def team_assigned(slot: int, team: int) -> bytes:
    writer = _message(_TEAM_ASSIGNED)
    writer.add(slot, 5)
    writer.add(team, 2)
    return _finish(writer)


def round_started() -> bytes:
    return _finish(_message(_ROUND_STARTED))


def clock(round_ms: int, map_ms: int, slots: Sequence[int]) -> bytes:
    """Build the clock update with an empty score for every player in the game."""
    writer = _message(_CLOCK)
    for slot in slots:
        writer.add(slot, 6)
        writer.add(0, _SCORE_BITS)
    writer.add(_CLOCK_END, 6)
    writer.add(round_ms & 0xFFFFFFFF, 32)
    writer.add(map_ms & 0xFFFFFFFF, 32)
    writer.add(0, _CLOCK_TAIL_BITS)
    return _finish(writer)


def roster(players: Sequence[tuple[int, bytes, Soldier | None]]) -> bytes:
    """Build the answer to a loaded map: all players (DPNID, name, soldier) and the world."""
    writer = _message(_ROSTER)
    writer.add(1, 1)
    writer.add(len(players), 8)
    for dpnid, name, soldier in players:
        writer.add(dpnid, 32)
        writer.text(name)
        writer.add(_NO_SLOT if soldier is None else soldier.slot, 32)
        writer.add(0, _SCORE_BITS)
        if soldier is not None:
            for number in (*soldier.position, *_HEADING_ZERO):
                writer.add(int.from_bytes(pack("<f", number), "little"), 32)
            writer.add(*soldier.loadout.encode_present(soldier.first_object))
    world, flag_bit = replay.WORLD_STATE, replay.WORLD_STATE_SOLDIER_BIT
    writer.add(world & ((1 << flag_bit) - 1), flag_bit)
    for _, _, soldier in players:
        if soldier is not None:
            writer.add(0, 1)
    writer.add(world >> flag_bit, replay.WORLD_STATE_BITS - flag_bit)
    return writer.to_bytes()


def spawned(
    slot: int, dpnid: int, name: bytes, spawn: Spawn, loadout: Loadout, first_object: int
) -> bytes:
    """Put the player, the position and the chosen equipment into the captured record."""
    captured = int.from_bytes(replay.RECORD_SIX, "little")
    writer = BitWriter()
    writer.add(captured & 0x1FFFF, 17)
    writer.add(slot, 8)
    writer.add(slot, 8)
    writer.add(spawn.x, 16)
    writer.add(1, 1)
    writer.add(spawn.y, 15)
    writer.add(spawn.z, 16)
    writer.add(spawn.heading, 8)
    writer.add(0, 9)
    writer.text(name)
    writer.add(dpnid, 32)
    writer.add(*loadout.encode(first_object))
    tail = 8 * len(replay.RECORD_SIX) - replay.SPAWN_TAIL_BITS
    writer.add(captured >> tail, replay.SPAWN_TAIL_BITS)
    return writer.to_bytes()


def spawn_state(spawn: Spawn) -> tuple[int, int]:
    """Return the snapshot state that accompanies a spawn record, and its width."""
    position = spawn.x | 1 << 16 | spawn.y << 17 | spawn.z << 32
    mask = ((1 << 48) - 1) << replay.SPAWN_STATE_POSITION_BIT
    state = replay.SPAWN_STATE & ~mask | position << replay.SPAWN_STATE_POSITION_BIT
    return state, replay.SPAWN_STATE_BITS


def parse_client_message(body: bytes) -> MapLoaded | TeamChoice | Chat | None:
    """Read a client's message; None for anything else."""
    reader = BitReader(body)
    try:
        if reader.take(5) != _SESSION_MESSAGE:
            return None
        subtype = reader.take(32)
        if subtype == _MAP_LOADED:
            slot = reader.take(5)
            reader.take(16)  # The number of objects of the map.
            return MapLoaded(slot)
        if subtype == _TEAM_CHOICE:
            choice = TeamChoice(reader.take(32), reader.take(32))
            return choice if choice.team <= AUTO_TEAM else None
        if subtype == _CHAT_FROM_CLIENT:
            return _read_chat(reader)
    except EOFError:
        pass
    return None


def _read_chat(reader: BitReader) -> Chat | None:
    slot, header = reader.take(32), reader.take(_CHAT_HEADER_BITS)
    text = bytearray()
    while char := reader.take(8):
        if char < 0x20:  # Cannot be typed.
            return None
        text.append(char)
    # The original server drops an empty line, too.
    if not 0 < len(text) <= _MAX_CHAT or reader.take(5) != _END_OF_MESSAGES or reader.left >= 8:
        return None
    return Chat(slot, header, bytes(text))
