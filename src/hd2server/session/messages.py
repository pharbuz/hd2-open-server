"""The server's reliable game-session messages about players and the round.

Every body is a bit stream: ``u5`` message type, for type 20 a ``u32`` subtype, the fields and
the closing ``u5`` 19. Numbering and layouts were read from the original server and checked
against recordings of it with one to nine clients; see
docs/reference/session-transport-31568.md, "Session messages". ``reports`` reads what clients say.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import asin, atan2
from struct import pack

from hd2server.bits import BitWriter
from hd2server.gamefiles import maplist
from hd2server.session import soldiers
from hd2server.session.explosions import Mine
from hd2server.session.loadout import Loadout
from hd2server.session.map_soldiers import MapSoldier
from hd2server.session.reports import (
    ACTION_PART,
    DROPPED_PART,
    END_OF_MESSAGES,
    END_OF_PARTS,
    ENTITY_MESSAGE,
    FALL,
    ITEM_MOVED,
    ITEMS_SWAPPED,
    LAY_MINE,
    PUT_DOWN,
    SESSION_MESSAGE,
    SUPPLIES_PART,
    TAKEN_PART,
    Chat,
    Handling,
    Riding,
    TakingSupplies,
)
from hd2server.session.script_calls import write_name
from hd2server.session.settings import MAP_PART, RULES_BITS, MapSettings
from hd2server.session.snapshot import Geometry, Vector
from hd2server.session.world import DELIVERED, HOW_WIRES_FALL, Ground, World, write_mine

AXIS, ALLIES = maplist.AXIS, maplist.ALLIES  # AUTO_TEAM, the next number, stands for no side.
# Places of the equipment. The original server moved a gun that was to go anywhere to the shoulder.
# IN_BAGS are the holsters; the backpack, 6, is a place of its own.
ANYWHERE = 7
_SETTINGS, _PLAYER_LEFT, _CLOCK, _PLAYER_JOINED, _ROUND_STARTED = 0, 2, 8, 9, 11
_TEAM_ASSIGNED, _MAP_READY, _ROSTER = 14, 20, 21
_NEXT_MAP, _ROUND_RESTART, _TEAMS, _ROUND_OVER = 6, 7, 12, 13
_RESPAWNED, _NO_START, _WAVE, _REMOVED = 3, 15, 16, 17
# Why a client has to leave.
ADMINISTRATOR, TEAM_KILLS, HIGH_PING, INACTIVITY = 0, 1, 2, 3
_NO_SLOT = 0xFFFFFFFF
# Who caused an explosion of the map, and the kind of its hits [CONFIRMED: static, experiment].
NOBODY, _BLAST_OF_MAP = 0xFFFF, 4
_CHAT, _OBJECTIVE, _NEW_RULES, _PASSWORD_ANSWER = 4, 10, 18, 19
_POINTS_BITS, _COUNT_BITS, _RANK_BITS = 11, 10, 5
_MAX_COUNT = 1023  # Of points, kills and deaths.
_POINTS_PER_RANK, _MAX_RANK = 10, 7
_SLOTS_END = 33  # Ends a list of slots, u6 each.
# Parts of an entity message, u5 each.
_HIT_PART, _RANK_PART, _VOICE_PART, _EQUIPMENT_PART, _HIDDEN_PART = 1, 16, 19, 20, 22
_HANDS_PART = 23
_ANIMATION_PART = 18
_PLAYER_APPEARS_PART = 0  # u2, of a message to a start position.
_BULLET, _EXPLOSION, _KNIFE = 1, 2, 3  # Kinds of hits, after FALL.
_CAR = 5  # Another one: a crash, the car around the player was destroyed, or a player ran him over.
_RUN_OVER = 13  # By a car that the server moves.
_SCENERY_MESSAGE = 7
_ITEM_ON_MAP, _NEW_ITEM = 12, 1  # A message, and what it is about; 0 is an item already there.
# Lines of the soldier's voice: "injury" and "short death" in the program's list, and what a soldier
# of the map says who sees somebody or whom a shot just misses.
INJURY_VOICE, DEATH_VOICE, SEEN_VOICE, MISSED_VOICE = 117, 115, 121, 122
# The place of a hit: metres from the player's position, 7 bits each that wrap around.
_OFFSET_BITS, _OFFSET_SCALE = 7, 63.5
# Two angles in 5 bits each; the second only when it is not small.
_ANGLE_BITS, _ANGLE_SCALE, _HALF_TURN, _SMALL_ANGLE = 5, 31 / 6.29, 3.145, 0.2
_HEADING_ZERO = (1.0, 0.0, 0.0)  # The direction of a player who has not turned yet.


@dataclass(frozen=True, slots=True)
class Spawn:
    """A start position of a map, in the map's quantized units."""

    x: int
    y: int | None  # None is a height of zero.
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
    items: Mapping[int, int]  # Item number of each object that the player has.
    worn: Mapping[int, int]  # The objects in the fixed places of the equipment.
    seat: tuple[int, int] | None = None  # The entity of a car or gun, and the place in it.
    backpack: Sequence[int] = ()  # The objects in it.


@dataclass(slots=True)
class Score:
    points: int = 0
    kills: int = 0
    deaths: int = 0
    ping: int = 0  # Milliseconds, one way.

    @property
    def rank(self) -> int:
        """What the client shows before the name, from private (0) to major (7)."""
        return min(max(self.points, 0) // _POINTS_PER_RANK, _MAX_RANK)

    def write(self, writer: BitWriter, *, ranked: bool = True) -> None:
        # Who dies by the own grenade loses a point, also below zero.
        points = max(-_MAX_COUNT, min(self.points, _MAX_COUNT))
        writer.add(points & (1 << _POINTS_BITS) - 1, _POINTS_BITS)
        writer.add(min(self.kills, _MAX_COUNT), _COUNT_BITS)
        writer.add(min(self.deaths, _MAX_COUNT), _COUNT_BITS)
        writer.add(min(self.ping, _MAX_COUNT), _COUNT_BITS)
        writer.add(self.rank if ranked else 0, _RANK_BITS)


@dataclass(frozen=True, slots=True)
class CoopLives:
    """The lives that were used in a cooperative game: one number, or those of the first slots."""

    used: tuple[int, ...]
    is_shared: bool = True

    def write(self, writer: BitWriter) -> None:
        for number in self.used:
            if self.is_shared:
                writer.add(number & 0xFFFF, 16)
            else:  # [CONFIRMED: static, 0x789B60] Also what is below zero.
                writer.add(number if 0 <= number <= 0x7F else 0x7E, 7)


@dataclass(frozen=True, slots=True)
class SideScores:
    """What the clock of an occupation tells of the Axis and the Allies, in this order."""

    scores: tuple[Score, Score]  # Of their fights.
    points: tuple[int, int]  # For holding zones.
    wins: tuple[int, int]  # Rounds on this map.
    lives: CoopLives | None = None  # Only in a cooperative game.


@dataclass(frozen=True, slots=True)
class Dropped:
    """Something that leaves a player and lies on the map from now on."""

    object: int
    yaw: int
    pitch: int | None
    force: int
    number: int  # Among the things on the map.


def _message(subtype: int) -> BitWriter:
    writer = BitWriter()
    writer.add(SESSION_MESSAGE, 5)
    writer.add(subtype, 32)
    return writer


def _finish(writer: BitWriter) -> bytes:
    writer.add(END_OF_MESSAGES, 5)
    return writer.to_bytes()


def settings(map_settings: MapSettings, players: Sequence[tuple[bytes, int, int]]) -> bytes:
    """Build record 0: the map's settings, then every player's name, side and rank.

    The side is that of the uniform, before that the chosen team or ``AUTO_TEAM``. With the
    rank it makes the client show "Pte." or "Stz." before the name.
    """
    writer = BitWriter()
    writer.add(SESSION_MESSAGE, 5)
    writer.add(map_settings.value, map_settings.width)
    writer.add(len(players), 8)
    for name, side, rank in players:
        writer.text(name)
        writer.add(side, 2)
        writer.add(rank, _RANK_BITS)
    return _finish(writer)


def player_joined(name: bytes) -> bytes:
    writer = _message(_PLAYER_JOINED)
    writer.text(name)
    return _finish(writer)


def chat(line: Chat) -> bytes:
    writer = _message(_CHAT)
    writer.add(line.slot, 32)
    writer.add(line.unused, 32)
    writer.add(int(line.to_team), 1)
    writer.text(line.text)
    return _finish(writer)


def player_left(dpnid: int) -> bytes:
    writer = _message(_PLAYER_LEFT)
    writer.add(dpnid, 32)
    return _finish(writer)


def removed(slot: int, reason: int) -> bytes:
    """Tell everybody that a player has to go. The client leaves by itself some seconds later."""
    writer = _message(_REMOVED)
    writer.add(reason, 32)
    writer.add(slot, 32)
    return _finish(writer)


def password_answer(accepted: bool) -> bytes:
    """Tell a player whether the administrator's password was right."""
    writer = _message(_PASSWORD_ANSWER)
    writer.add(int(accepted), 32)
    return _finish(writer)


def team_assigned(slot: int, team: int) -> bytes:
    writer = _message(_TEAM_ASSIGNED)
    writer.add(slot, 5)
    writer.add(team, 2)
    return _finish(writer)


def round_started() -> bytes:
    return _finish(_message(_ROUND_STARTED))


def round_over(winner: int = AXIS) -> bytes:
    """Build the message at which clients stop and show the scoreboard.

    They show the winner in team styles only.
    """
    writer = _message(_ROUND_OVER)
    writer.add(winner, 2)
    return _finish(writer)


def no_start(slot: int, *, first: bool) -> bytes:
    """Tell that a player cannot start in the zone of the choice; ``first`` before any life."""
    writer = _message(_NO_START)
    writer.add(slot, 5)
    writer.add(int(first), 1)
    return _finish(writer)


def wave() -> bytes:
    """Build the message at which the dead of a team style may start again."""
    return _finish(_message(_WAVE))


OPEN, DONE, FAILED = 0, 1, 2  # What is said of an objective.


def objective(number: int, status: int) -> bytes:
    """Build the message about an objective: 0 to be done, 1 done, 2 failed."""
    writer = _message(_OBJECTIVE)
    writer.add(number, 5)
    writer.add(status, 4)
    return _finish(writer)


def round_restart(ground: Ground | None = None) -> bytes:
    """Build the message at which clients begin the map again, with what lies there then."""
    writer = _message(_ROUND_RESTART)
    _add_things(writer, ground)
    return _finish(writer)


def next_map(map_settings: MapSettings) -> bytes:
    """Build the message at which clients load a map and choose their teams again.

    It has the map's part of the settings, the same bytes as in record 0.
    """
    writer = _message(_NEXT_MAP)
    writer.add(map_settings.value >> 8 * MAP_PART, map_settings.width - 8 * MAP_PART)
    return _finish(writer)


def new_rules(map_settings: MapSettings) -> bytes:
    """Build the message about rules that the administrator changed; it always has all of them."""
    writer = _message(_NEW_RULES)
    writer.add(map_settings.rules, RULES_BITS)
    return _finish(writer)


def map_ready(ground: Ground | None = None) -> bytes:
    """Build the list of what lies on a new map."""
    writer = _message(_MAP_READY)
    _add_things(writer, ground)
    return _finish(writer)


def _add_things(writer: BitWriter, ground: Ground | None) -> None:
    writer.add(0 if ground is None else ground.next_number, 16)
    if ground is not None:
        ground.write(writer)
    writer.add(0, 6)  # The kind that ends the list.


def teams(players: Sequence[tuple[int, int]]) -> bytes:
    """Build the list of slots and their teams that follows a restart."""
    writer = _message(_TEAMS)
    for slot, team in players:
        writer.add(slot, 6)
        writer.add(team, 2)
    writer.add(_SLOTS_END, 6)
    return _finish(writer)


def clock(
    round_ms: int,
    map_ms: int,
    scores: Sequence[tuple[int, Score]],
    sides: SideScores | None = None,
) -> bytes:
    """Build the clock update with the slot and score of every player in the game.

    ``sides`` only where there are some, not in a deathmatch.
    """
    writer = _message(_CLOCK)
    for slot, score in scores:
        writer.add(slot, 6)
        score.write(writer)
    writer.add(_SLOTS_END, 6)
    writer.add(round_ms & 0xFFFFFFFF, 32)
    writer.add(map_ms & 0xFFFFFFFF, 32)
    if sides is not None:
        if sides.lives is not None:
            sides.lives.write(writer)
        for score in sides.scores:
            score.write(writer, ranked=False)
        for number in sides.points:
            writer.add(min(number, _MAX_COUNT), 10)
        for number in sides.wins:
            writer.add(min(number, 0xFF), 8)
        return _finish(writer)
    # [CONFIRMED: experiment] The sum of all scores, whatever the teams, in a deathmatch.
    total = Score(
        sum(score.points for _, score in scores),
        sum(score.kills for _, score in scores),
        sum(score.deaths for _, score in scores),
    )
    total.write(writer, ranked=False)  # Rank 0 in the recordings, also with 25 points.
    Score().write(writer)
    writer.add(0, 36)  # The zones and the rounds won, of an occupation.
    return _finish(writer)


_NOBODY: tuple[int, bytes, Score, None] = (0, b"", Score(), None)


def roster(
    players: Mapping[int, tuple[int, bytes, Score, Soldier | None]],
    world: World,
    used: Collection[int] = (),
    ground: Ground | None = None,
) -> bytes:
    """Build the answer to a loaded map: the players (DPNID, name, ...) by slot, and the world.

    The client counts the entries and takes that for the slot, so an empty one stands for
    everybody who has left [CONFIRMED: experiment].
    """
    entries = [players.get(slot, _NOBODY) for slot in range(max(players, default=-1) + 1)]
    writer = _message(_ROSTER)
    writer.add(1, 1)  # The client has as many things on its map as the server.
    writer.add(len(entries), 8)
    for dpnid, name, score, soldier in entries:
        writer.add(dpnid, 32)
        writer.text(name)
        writer.add(_NO_SLOT if soldier is None else soldier.slot, 32)
        score.write(writer)
        if soldier is not None:
            for number in (*soldier.position, *_HEADING_ZERO):
                writer.add(int.from_bytes(pack("<f", number), "little"), 32)
            writer.add(
                *soldier.loadout.encode_present(
                    soldier.first_object,
                    soldier.health,
                    soldier.items,
                    soldier.worn,
                    soldier.backpack,
                )
            )
    seats = [soldier.seat for *_, soldier in entries if soldier is not None]
    world.write(writer, seats, used, ground)
    return writer.to_bytes()


def spawned(
    slot: int,
    dpnid: int,
    name: bytes,
    spawn: Spawn,
    loadout: Loadout,
    first_object: int,
    geometry: Geometry,
    first_start: int,
) -> bytes:
    """Build the record that puts a player on the map for the first time.

    Whatever start position a player gets, the message names the map's first one.
    """
    writer = BitWriter()
    writer.add(ENTITY_MESSAGE, 5)
    writer.add(first_start, 10)
    writer.add(_PLAYER_APPEARS_PART, 2)
    writer.add(slot, 8)
    writer.add(slot, 8)
    _add_spawn(writer, spawn, geometry)
    writer.add(0, 8)  # The number of the place among those that players can choose; none.
    writer.text(name)
    writer.add(dpnid, 32)
    _add_soldier(writer, loadout, first_object)
    return _finish(writer)


def respawned(
    slot: int, spawn: Spawn, loadout: Loadout, first_object: int, geometry: Geometry
) -> bytes:
    """Build the record that brings a dead player back, with new equipment."""
    writer = _message(_RESPAWNED)
    writer.add(slot, 32)
    _add_spawn(writer, spawn, geometry)
    _add_soldier(writer, loadout, first_object)
    return _finish(writer)


def _add_spawn(writer: BitWriter, spawn: Spawn, geometry: Geometry) -> None:
    geometry.write(writer, spawn.x, spawn.y, spawn.z)
    writer.add(spawn.heading, 8)
    writer.add(0, 1)  # Looks neither up nor down.


def _add_soldier(writer: BitWriter, loadout: Loadout, first_object: int) -> None:
    writer.add(*loadout.encode(first_object))
    soldiers.write(writer, loadout.person)


def _hit(
    slot: int, health: int, kind: int, part: int, by: int, lost: Sequence[Dropped]
) -> BitWriter:
    writer = BitWriter()
    writer.add(ENTITY_MESSAGE, 5)
    writer.add(slot, 10)
    for thing in lost:
        _add_dropped(writer, thing)
    writer.add(_HIT_PART, 5)
    writer.add(health, 10)
    writer.add(kind, 4)
    writer.add(part, 4)
    writer.add(by, 16)
    return writer


def _add_dropped(writer: BitWriter, what: Dropped) -> None:
    writer.add(DROPPED_PART, 5)
    writer.add(what.object, 16)
    writer.add(what.yaw, 8)
    writer.add(int(what.pitch is not None), 1)
    if what.pitch is not None:
        writer.add(what.pitch, 8)
    writer.add(what.force, 4)
    writer.add(1, 1)
    writer.add(what.number, 16)


def _cry(health: int, *, is_heard: bool) -> int | None:
    if not is_heard:
        return None
    return INJURY_VOICE if health else DEATH_VOICE


def _finish_hit(writer: BitWriter, voice: int | None, helmet: Dropped | None = None) -> bytes:
    if helmet is not None:
        _add_dropped(writer, helmet)
    if voice is not None:
        _add_voice(writer, voice)
    writer.add(END_OF_PARTS, 5)
    return _finish(writer)


def _add_voice(writer: BitWriter, line: int) -> None:
    writer.add(_VOICE_PART, 5)
    writer.add(line, 8)
    writer.add(0, 1)  # Heard near the soldier only.


def spoken(slot: int, line: int) -> bytes:
    """Build the record of what a soldier says."""
    writer = BitWriter()
    writer.add(ENTITY_MESSAGE, 5)
    writer.add(slot, 10)
    _add_voice(writer, line)
    writer.add(END_OF_PARTS, 5)
    return _finish(writer)


def hurt(
    slot: int,
    health: int,
    part: int,
    shooter: int,
    offset: Vector,
    direction: Vector,
    lost: Sequence[Dropped] = (),
    helmet: Dropped | None = None,
    *,
    is_heard: bool = True,
) -> bytes:
    """Build the record of a shot: the health that is left (0: dead), the place and who shot.

    ``lost`` is what a dead player drops, ``helmet`` what a shot at the head tears off.
    """
    writer = _hit(slot, health, _BULLET, part, shooter, lost)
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
    return _finish_hit(writer, _cry(health, is_heard=is_heard), helmet)


def stabbed(
    slot: int,
    health: int,
    part: int,
    by: int,
    lost: Sequence[Dropped] = (),
    helmet: Dropped | None = None,
    *,
    is_heard: bool = True,
) -> bytes:
    """Build the record of a knife's blow; it does not tell the place."""
    writer = _hit(slot, health, _KNIFE, part, by, lost)
    writer.add(0, 1)
    return _finish_hit(writer, _cry(health, is_heard=is_heard), helmet)


def fallen(
    slot: int, health: int, part: int, lost: Sequence[Dropped] = (), *, is_heard: bool = True
) -> bytes:
    """Build the record of a fall."""
    writer = _hit(slot, health, FALL, part, slot, lost)
    writer.add(0, 1)
    return _finish_hit(writer, _cry(health, is_heard=is_heard))


def blown_up(
    slot: int, health: int, by: int, lost: Sequence[Dropped] = (), *, is_heard: bool = True
) -> bytes:
    """Build the record of an explosion's damage."""
    writer = _hit(slot, health, _BLAST_OF_MAP if by == NOBODY else _EXPLOSION, 0, by, lost)
    writer.add(0, 1)
    return _finish_hit(writer, _cry(health, is_heard=is_heard))


def hurt_by_car(
    slot: int,
    health: int,
    by: int,
    lost: Sequence[Dropped] = (),
    *,
    is_heard: bool = True,
    by_soldier: bool = False,
) -> bytes:
    """Build the record of who is run over, hurt in a crash or dies in a car that is destroyed.

    [CONFIRMED: static; experiment] ``by_soldier``: a car that no player drives ran over somebody.
    """
    writer = _hit(slot, health, _RUN_OVER if by_soldier else _CAR, 0, by, lost)
    writer.add(0, 1)
    return _finish_hit(writer, _cry(health, is_heard=is_heard))


def hidden(who: Mapping[int, bool]) -> bytes:
    """Build the record that takes soldiers of the map away or shows them, by entity."""
    writer = BitWriter()
    for entity, is_hidden in who.items():
        writer.add(ENTITY_MESSAGE, 5)
        writer.add(entity, 10)
        writer.add(_HIDDEN_PART, 5)
        writer.add(int(is_hidden), 1)
        writer.add(END_OF_PARTS, 5)
    return _finish(writer)


def hands_raised(entity: int, *, is_raised: bool) -> bytes:
    """Build the record of a soldier of the map who surrenders, or does not any more."""
    writer = BitWriter()
    writer.add(ENTITY_MESSAGE, 5)
    writer.add(entity, 10)
    writer.add(_HANDS_PART, 5)
    writer.add(int(is_raised), 1)
    writer.add(END_OF_PARTS, 5)
    return _finish(writer)


@dataclass(frozen=True, slots=True)
class Animation:
    """What a soldier of the map plays, with the three numbers of ``HUMAN_SetAnim``."""

    name: str  # Empty for the end of the one before.
    times: tuple[int, int]  # Milliseconds, it seems [HYPOTHESIS].
    goes_on: bool


def animations(played: Iterable[tuple[int, Animation]]) -> bytes:
    """Build the record that lets soldiers of the map play something, by entity."""
    writer = BitWriter()
    for entity, animation in played:
        writer.add(ENTITY_MESSAGE, 5)
        writer.add(entity, 10)
        writer.add(_ANIMATION_PART, 5)
        writer.text(animation.name.encode("cp1250", "replace"))
        for time in animation.times:
            writer.add(time & 0xFFFF, 16)
        writer.add(int(animation.goes_on), 1)
        writer.add(END_OF_PARTS, 5)
    return _finish(writer)


def new_equipment(soldiers: Iterable[MapSoldier]) -> bytes:
    """Build the record with everything that soldiers of the map have when it begins again.

    [CONFIRMED: experiment] One message for all 81 of Libya1.
    """
    writer = BitWriter()
    for soldier in soldiers:
        writer.add(ENTITY_MESSAGE, 5)
        writer.add(soldier.entity, 10)
        writer.add(_EQUIPMENT_PART, 5)
        writer.add(soldier.entity, 16)
        soldier.write_things(writer)
        writer.add(END_OF_PARTS, 5)
    return _finish(writer)


def acted(slot: int, action: int, target: int, parameter: int) -> bytes:
    """Build the record that shows everybody what a player does."""
    writer = BitWriter()
    _add_action(writer, slot, action, target, parameter)
    return _finish(writer)


def _add_action(writer: BitWriter, slot: int, action: int, target: int, parameter: int) -> None:
    for value, width in (
        (ENTITY_MESSAGE, 5),
        (slot, 10),
        (ACTION_PART, 5),
        (action, 6),
        (target, 16),
        (parameter, 8),
        (END_OF_PARTS, 5),
    ):
        writer.add(value, width)


def delivered(place: int, slot: int, action: int, parameter: int) -> bytes:
    """Build the record of a player who brings something: the place's state, then the action."""
    writer = BitWriter()
    writer.add(ENTITY_MESSAGE, 5)
    writer.add(place, 10)
    writer.add(DELIVERED, 2)
    _add_action(writer, slot, action, place, parameter)
    return _finish(writer)


def put_down(place: int, slot: int, number: int) -> bytes:
    """Build the record of a player who has put the object ``number`` where it belongs."""
    writer = BitWriter()
    for value, width in ((ENTITY_MESSAGE, 5), (place, 10), (slot, 10), (number, 16)):
        writer.add(value, width)
    _add_action(writer, slot, PUT_DOWN, place, 0)
    return _finish(writer)


def laying_mine(slot: int) -> bytes:
    """Build the record that shows everybody that a player lays a mine."""
    return acted(slot, LAY_MINE, 0, 0)


def rode(slot: int, report: Riding) -> bytes:
    """Build the record of a player who gets in, changes the seat or gets out."""
    return acted(slot, report.action, report.target, report.seat)


def mine_laid(mine: Mine, geometry: Geometry) -> bytes:
    """Build the record that puts a mine on the ground."""
    writer = BitWriter()
    writer.add(_ITEM_ON_MAP, 5)
    writer.add(_NEW_ITEM, 2)
    writer.add(0, 2)  # The only kind there is.
    write_mine(writer, mine, geometry)
    return _finish(writer)


def promoted(slot: int, rank: int) -> bytes:
    """Build the record of a player's new rank, also of a lower one."""
    writer = BitWriter()
    for value, width in (
        (ENTITY_MESSAGE, 5),
        (slot, 10),
        (_RANK_PART, 5),
        (rank, 4),
        (END_OF_PARTS, 5),
    ):
        writer.add(value, width)
    return _finish(writer)


def destroyed(entity: int) -> bytes:
    """Build the record of a fuel tank or another scripted thing that is destroyed."""
    writer = BitWriter()
    writer.add(ENTITY_MESSAGE, 5)
    writer.add(entity, 10)
    writer.add(0, 1)
    return _finish(writer)


def broken(pieces: Iterable[tuple[int, int, int]]) -> bytes:
    """Build the records of scenery that broke: the group, the piece, and the version it shows now."""
    writer = BitWriter()
    for group, number, version in pieces:
        writer.add(_SCENERY_MESSAGE, 5)
        writer.add(group, 16)
        writer.add(number, 8)
        writer.add(version, 8)
    return _finish(writer)


def mine_gone(number: int) -> bytes:
    """Build the record of a mine that goes off."""
    writer = BitWriter()
    writer.add(_ITEM_ON_MAP, 5)
    writer.add(0, 2)
    writer.add(number, 10)
    writer.add(0, 2)
    return _finish(writer)


def mine_taken_away(number: int) -> bytes:
    """Build the record of a mine that is harmless now and gone [CONFIRMED: experiment on Brest]."""
    writer = BitWriter()
    writer.add(_ITEM_ON_MAP, 5)
    writer.add(0, 2)
    writer.add(number, 10)
    writer.add(1, 2)
    return _finish(writer)


def wire_cut(number: int) -> bytes:
    """Build the record of a wire that a player has cut."""
    writer = BitWriter()
    writer.add(_ITEM_ON_MAP, 5)
    writer.add(0, 2)
    writer.add(number, 10)
    writer.add(HOW_WIRES_FALL, 8)
    return _finish(writer)


def thing_gone(number: int) -> bytes:
    """Build the record of a dropped thing that vanishes; one bit longer than for a mine."""
    writer = BitWriter()
    writer.add(_ITEM_ON_MAP, 5)
    writer.add(0, 2)
    writer.add(number, 10)
    writer.add(0, 3)
    return _finish(writer)


def thing_moved(number: int, place: str) -> bytes:
    """Build the record of a thing that lies somewhere else now: at a named place of the map."""
    writer = BitWriter()
    writer.add(_ITEM_ON_MAP, 5)
    writer.add(0, 2)
    writer.add(number, 10)
    writer.add(3, 3)
    write_name(writer, place)
    return _finish(writer)


def dropped(slot: int, what: Dropped) -> bytes:
    """Build the record of something that a player drops."""
    writer = BitWriter()
    writer.add(ENTITY_MESSAGE, 5)
    writer.add(slot, 10)
    _add_dropped(writer, what)
    writer.add(END_OF_PARTS, 5)
    return _finish(writer)


def taken(slot: int, number: int, place: int) -> bytes:
    """Build the record of a player who takes a thing from the ground."""
    writer = BitWriter()
    for value, width in (
        (ENTITY_MESSAGE, 5),
        (slot, 10),
        (TAKEN_PART, 5),
        (number, 16),
        (place, 3),
        (END_OF_PARTS, 5),
    ):
        writer.add(value, width)
    return _finish(writer)


def took_supplies(slot: int, what: TakingSupplies, number: int, place: int) -> bytes:
    """Build the record of a player who gets the object ``number`` out of a box."""
    writer = BitWriter()
    for value, width in (
        (ENTITY_MESSAGE, 5),
        (slot, 10),
        (SUPPLIES_PART, 5),
        (what.box, 10),
        (what.index, 4),
        (1, 1),
        (number, 16),
        (place, 3),
        (END_OF_PARTS, 5),
    ):
        writer.add(value, width)
    return _finish(writer)


def handled(slot: int, report: Handling) -> bytes:
    """Build the record that shows everybody what a player did with the equipment."""
    writer = BitWriter()
    writer.add(ENTITY_MESSAGE, 5)
    writer.add(slot, 10)
    writer.add(ITEM_MOVED if report.other is None else ITEMS_SWAPPED, 5)
    writer.add(report.item, 16)
    if report.other is not None:
        writer.add(report.other, 16)
    writer.add(report.start, 3)
    writer.add(report.end, 3)
    if report.other is None:
        writer.add(report.index, 4)
    writer.add(int(report.owner is not None), 1)
    if report.owner is not None:
        writer.add(report.owner, 10)
    writer.add(END_OF_PARTS, 5)
    return _finish(writer)


def _angle(radians: float) -> int:
    return int((radians + _HALF_TURN) * _ANGLE_SCALE)
