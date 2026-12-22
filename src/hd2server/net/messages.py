"""Reliable game-session messages about players and the round.

Every body is a bit stream: ``u5`` message type, for type 20 a ``u32`` subtype, the fields and
the closing ``u5`` 19. Numbering and layouts were read from the original server and checked
against recordings of it with one to nine clients; see
docs/reference/session-transport-31568.md, "Session messages".
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import asin, atan2
from struct import pack

from hd2server.net import replay_records as replay
from hd2server.net import soldiers
from hd2server.net.bits import BitReader, BitWriter
from hd2server.net.loadout import Loadout
from hd2server.net.snapshot import Vector

AUTO_TEAM = 2
_ENTITY_MESSAGE, _SESSION_MESSAGE = 13, 20
_END_OF_MESSAGES = 19
_SETTINGS, _PLAYER_LEFT, _CLOCK, _PLAYER_JOINED, _ROUND_STARTED = 0, 2, 8, 9, 11
_TEAM_ASSIGNED, _ROSTER = 14, 21
_ROUND_RESTART, _TEAMS, _ROUND_OVER = 7, 12, 13
_RESPAWNED = 3
_TEAM_CHOICE, _MAP_LOADED = 5, 9
_IN_GAME, _NOT_SPAWNED = 1, 2
_NO_SLOT = 0xFFFFFFFF
_CHAT_FROM_CLIENT, _CHAT = 3, 4
_CHAT_HEADER_BITS = 33  # A u32 [UNKNOWN] and u1 "to the team"; copied by the server.
_MAX_CHAT = 99  # The longest line that the original client sends.
_POINTS_BITS, _KILLS_BITS, _DEATHS_BITS = 11, 10, 25  # Of the deaths, the end is [UNKNOWN].
_MAX_COUNT = 1023  # Of points, kills and deaths.
_SLOTS_END = 33  # Ends a list of slots, u6 each.
_CLOCK_TAIL_BITS = 82  # Zero in all recordings. [UNKNOWN]
# Parts of an entity message, u5 each.
_HIT_PART, _SOUND_PART, _END_OF_PARTS = 1, 19, 24
_BULLET = 1  # The kind of hit; the only one recorded.
_HURT_SOUND, _DEATH_SOUND = 117, 115  # In 187 of 235 and 15 of 29 recorded hits.
# The place of a hit: metres from the player's position, 7 bits each that wrap around.
_OFFSET_BITS, _OFFSET_SCALE = 7, 63.5
# Two angles in 5 bits each; the second only when it is not small.
_ANGLE_BITS, _ANGLE_SCALE, _HALF_TURN, _SMALL_ANGLE = 5, 31 / 6.29, 3.145, 0.2
_SOLDIER_BIT = 7  # Of the end of a spawn record.
_RESPAWN_TAIL_BITS = 99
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
    health: int


@dataclass(slots=True)
class Score:
    points: int = 0
    kills: int = 0
    deaths: int = 0

    def write(self, writer: BitWriter) -> None:
        writer.add(min(self.points, _MAX_COUNT), _POINTS_BITS)
        writer.add(min(self.kills, _MAX_COUNT), _KILLS_BITS)
        writer.add(min(self.deaths, _MAX_COUNT), _DEATHS_BITS)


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


def round_over() -> bytes:
    """Build the message at which clients stop and show the scoreboard."""
    writer = _message(_ROUND_OVER)
    writer.add(0, 2)  # Zero in six recorded rounds. [UNKNOWN]
    return _finish(writer)


def round_restart() -> bytes:
    """Build the message at which clients begin the map again."""
    writer = _message(_ROUND_RESTART)
    writer.add(0, 22)  # Zero in four recorded rounds. [UNKNOWN]
    return _finish(writer)


def teams(players: Sequence[tuple[int, int]]) -> bytes:
    """Build the list of slots and their teams that follows a restart."""
    writer = _message(_TEAMS)
    for slot, team in players:
        writer.add(slot, 6)
        writer.add(team, 2)
    writer.add(_SLOTS_END, 6)
    return _finish(writer)


def clock(round_ms: int, map_ms: int, scores: Sequence[tuple[int, Score]]) -> bytes:
    """Build the clock update with the slot and score of every player in the game."""
    writer = _message(_CLOCK)
    for slot, score in scores:
        writer.add(slot, 6)
        score.write(writer)
    writer.add(_SLOTS_END, 6)
    writer.add(round_ms & 0xFFFFFFFF, 32)
    writer.add(map_ms & 0xFFFFFFFF, 32)
    # [CONFIRMED: experiment] The sum of all scores, whatever the teams, in a deathmatch.
    total = Score(
        sum(score.points for _, score in scores),
        sum(score.kills for _, score in scores),
        sum(score.deaths for _, score in scores),
    )
    total.write(writer)
    writer.add(0, _CLOCK_TAIL_BITS)
    return _finish(writer)


def roster(players: Sequence[tuple[int, bytes, Score, Soldier | None]]) -> bytes:
    """Build the answer to a loaded map: all players (DPNID, name, ...) and the world."""
    writer = _message(_ROSTER)
    writer.add(1, 1)
    writer.add(len(players), 8)
    for dpnid, name, score, soldier in players:
        writer.add(dpnid, 32)
        writer.text(name)
        writer.add(_NO_SLOT if soldier is None else soldier.slot, 32)
        score.write(writer)
        if soldier is not None:
            for number in (*soldier.position, *_HEADING_ZERO):
                writer.add(int.from_bytes(pack("<f", number), "little"), 32)
            writer.add(*soldier.loadout.encode_present(soldier.first_object, soldier.health))
    world, flag_bit = replay.WORLD_STATE, replay.WORLD_STATE_SOLDIER_BIT
    writer.add(world & ((1 << flag_bit) - 1), flag_bit)
    for *_, soldier in players:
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
    _add_spawn(writer, spawn)
    writer.add(0, 9)
    writer.text(name)
    writer.add(dpnid, 32)
    writer.add(*loadout.encode(first_object))
    writer.add(_spawn_end(loadout), replay.SPAWN_TAIL_BITS)
    return writer.to_bytes()


def respawned(slot: int, spawn: Spawn, loadout: Loadout, first_object: int) -> bytes:
    """Build the record that brings a dead player back, with new equipment."""
    writer = _message(_RESPAWNED)
    writer.add(slot, 32)
    _add_spawn(writer, spawn)
    writer.add(0, 1)
    writer.add(*loadout.encode(first_object))
    writer.add(_spawn_end(loadout) & (1 << _RESPAWN_TAIL_BITS) - 1, _RESPAWN_TAIL_BITS)
    return writer.to_bytes()


def _add_spawn(writer: BitWriter, spawn: Spawn) -> None:
    writer.add(spawn.x, 16)
    writer.add(1, 1)
    writer.add(spawn.y, 15)
    writer.add(spawn.z, 16)
    writer.add(spawn.heading, 8)


def _spawn_end(loadout: Loadout) -> int:
    """Return the end of the captured spawn record with the abilities of the chosen soldier."""
    captured = int.from_bytes(replay.RECORD_SIX, "little")
    end = captured >> 8 * len(replay.RECORD_SIX) - replay.SPAWN_TAIL_BITS
    mask = (1 << soldiers.SOLDIER_BITS) - 1 << _SOLDIER_BIT
    return end & ~mask | soldiers.record(loadout.soldier) << _SOLDIER_BIT


def hurt(
    slot: int, health: int, part: int, shooter: int, offset: Vector, direction: Vector
) -> bytes:
    """Build the record of a hit: the health that is left (0: dead), the place and who shot.

    The original server also makes a dead player drop the weapon and a hit helmet fall off. That
    needs objects in the world that this server does not have.
    """
    writer = BitWriter()
    writer.add(_ENTITY_MESSAGE, 5)
    writer.add(slot, 10)
    writer.add(_HIT_PART, 5)
    writer.add(health, 10)
    writer.add(_BULLET, 4)
    writer.add(part, 4)
    writer.add(shooter, 16)
    writer.add(1, 1)
    x, y, z = (int((metres + 2) * _OFFSET_SCALE) % (1 << _OFFSET_BITS) for metres in offset)
    writer.add(x, _OFFSET_BITS)
    writer.add(1, 1)
    writer.add(y, _OFFSET_BITS)
    writer.add(z, _OFFSET_BITS)
    dx, dy, dz = direction
    writer.add(_angle(atan2(dz, dx)), _ANGLE_BITS)
    pitch = asin(max(-1.0, min(1.0, dy)))
    writer.add(int(abs(pitch) >= _SMALL_ANGLE), 1)
    if abs(pitch) >= _SMALL_ANGLE:
        writer.add(_angle(pitch), _ANGLE_BITS)
    writer.add(1, 8)  # The length of the direction.
    writer.add(_SOUND_PART, 5)
    writer.add(_HURT_SOUND if health else _DEATH_SOUND, 8)
    writer.add(0, 1)
    writer.add(_END_OF_PARTS, 5)
    return _finish(writer)


def _angle(radians: float) -> int:
    return int((radians + _HALF_TURN) * _ANGLE_SCALE)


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
    if not 0 < len(text) <= _MAX_CHAT or reader.take(5) != _END_OF_MESSAGES or reader.left >= 8:
        return None
    return Chat(slot, header, bytes(text))
