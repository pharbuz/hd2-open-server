"""Reliable game-session messages about players and the round.

Every body is a bit stream: ``u5`` message type, for type 20 a ``u32`` subtype, the fields and
the closing ``u5`` 19. Numbering and layouts were read from the original server and checked
against recordings of it with one to nine clients; see
docs/reference/session-transport-31568.md, "Session messages".
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from math import asin, atan2
from struct import pack

from hd2server.bits import BitReader, BitWriter
from hd2server.session import soldiers
from hd2server.session.explosions import Mine
from hd2server.session.loadout import (
    IN_BAGS,
    IN_HANDS,
    ON_SHOULDER,
    Loadout,
)
from hd2server.session.settings import MAP_PART
from hd2server.session.snapshot import Geometry, Vector
from hd2server.session.world import FIRST_ENTITY, FUEL_SCALE, Ground, World, write_mine

AXIS, ALLIES, AUTO_TEAM = range(3)
# Places of the equipment. The original server moved a gun that was to go anywhere to the shoulder.
# IN_BAGS are the holsters; the backpack, 6, is a place of its own that no player has used yet.
ANYWHERE = 7
_ENTITY_MESSAGE, _SESSION_MESSAGE = 13, 20
_END_OF_MESSAGES = 19
_SETTINGS, _PLAYER_LEFT, _CLOCK, _PLAYER_JOINED, _ROUND_STARTED = 0, 2, 8, 9, 11
_TEAM_ASSIGNED, _MAP_READY, _ROSTER = 14, 20, 21
_NEXT_MAP, _ROUND_RESTART, _TEAMS, _ROUND_OVER = 6, 7, 12, 13
_RESPAWNED, _NO_START, _WAVE, _REMOVED = 3, 15, 16, 17
# Why a client has to leave. The program also knows 0, the administrator.
TEAM_KILLS, HIGH_PING, INACTIVITY = 1, 2, 3
_TEAM_CHOICE, _MAP_LOADED = 5, 9
_NO_SLOT = 0xFFFFFFFF
_CHAT_FROM_CLIENT, _CHAT = 3, 4
_MAX_CHAT = 99  # The longest line that the original client sends.
_POINTS_BITS, _COUNT_BITS, _RANK_BITS = 11, 10, 5
_MAX_COUNT = 1023  # Of points, kills and deaths.
_POINTS_PER_RANK, _MAX_RANK = 10, 7
_SLOTS_END = 33  # Ends a list of slots, u6 each.
# Parts of an entity message, u5 each.
_CAR_LOST_PART, _CAR_FUEL_PART = 8, 10  # The parts of cars have numbers of their own, in 4 bits.
_HIT_PART, _RANK_PART, _VOICE_PART, _END_OF_PARTS = 1, 16, 19, 24
_PLAYER_APPEARS_PART = 0  # u2, of a message to a start position.
_FALL, _BULLET, _EXPLOSION, _KNIFE = range(4)  # Kinds of hits.
_WRECKED_CAR = 5  # Another one: the car around the player was destroyed.
_ACTION_PART, _ITEM_MOVED, _ITEMS_SWAPPED, _DAMAGE_REPORT = 3, 7, 8, 17  # From clients.
_TAKEN_PART, _DROPPED_PART, _SUPPLIES_PART = 9, 10, 11
GET_IN, CHANGE_SEAT, GET_OUT = 3, 4, 5  # Numbers of actions. The second one moves nobody.
_LAY_MINE, _USE_DOOR_ACTION = 17, 27
_DOOR_REQUEST_SIZE = 8  # See session-transport-31568.md, "Player action requests".
_ITEM_ON_MAP, _NEW_ITEM = 12, 1  # A message, and what it is about; 0 is an item already there.
# Lines of the soldier's voice: "injury" and "short death" in the program's list. The original
# server let them be heard at 187 of 235 and 15 of 29 recorded hits.
_INJURY_VOICE, _DEATH_VOICE = 117, 115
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
class SideScores:
    """What the clock of an occupation tells of the Axis and the Allies, in this order."""

    scores: tuple[Score, Score]  # Of their fights.
    points: tuple[int, int]  # For holding zones.
    wins: tuple[int, int]  # Rounds on this map.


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
    unused: int  # The client leaves it as it is and the server copies it [CONFIRMED: static].
    to_team: bool
    text: bytes


@dataclass(frozen=True, slots=True)
class Fall:
    """The client's report that its player fell; the client works out the damage."""

    damage: int
    part: int


@dataclass(frozen=True, slots=True)
class Handling:
    """An item that a player moves from one place of the equipment to another.

    When ``other`` is there, it comes back from ``end`` to ``start`` in exchange.
    """

    item: int  # Network object.
    other: int | None
    start: int
    end: int
    index: int  # Which item of the place; 0 in all recordings.
    owner: int | None  # Of the place at the end, if that is not the player; never recorded.

    @property
    def is_known(self) -> bool:
        """Whether the original server is known to show this to the others."""
        return (
            {self.start, self.end} in ({IN_BAGS, IN_HANDS}, {ON_SHOULDER, IN_HANDS})
            and self.item != self.other
            and self.index == 0
            and self.owner is None
        )

    def after(self, place: int, there: int | None) -> int | None:
        """Return the object in a place after this; ``there`` is the one before."""
        if self.start == place:
            return self.other
        return self.item if self.end == place else there


@dataclass(frozen=True, slots=True)
class LayingMine:
    """The client's report that its player begins to lay the mine in the hands."""


@dataclass(frozen=True, slots=True)
class Dropping:
    """The client's wish to drop something; angles in 8 bits."""

    object: int
    yaw: int
    pitch: int | None
    force: int  # 0 to 15.


@dataclass(frozen=True, slots=True)
class Taking:
    """The client's wish to take a thing from the ground. The server chooses the place."""

    number: int


@dataclass(frozen=True, slots=True)
class Dropped:
    """Something that leaves a player and lies on the map from now on."""

    object: int
    yaw: int
    pitch: int | None
    force: int
    number: int  # Among the things on the map.


@dataclass(frozen=True, slots=True)
class Riding:
    """The client gets into a car or behind a mounted gun, changes the seat or gets out."""

    action: int  # GET_IN, CHANGE_SEAT or GET_OUT.
    target: int  # The entity; 0 also when getting out.
    seat: int


@dataclass(frozen=True, slots=True)
class LostCar:
    """A car touched ground that destroys it."""

    entity: int


@dataclass(frozen=True, slots=True)
class FuelLeft:
    """The driver's client says what is in the tank."""

    entity: int
    litres: float


@dataclass(frozen=True, slots=True)
class TakingSupplies:
    """The client's wish to take something out of a box."""

    box: int
    index: int  # What of the things in it.


type Report = (
    Riding | Fall | Handling | LayingMine | Dropping | Taking | TakingSupplies | LostCar | FuelLeft
)


def _message(subtype: int) -> BitWriter:
    writer = BitWriter()
    writer.add(_SESSION_MESSAGE, 5)
    writer.add(subtype, 32)
    return writer


def _finish(writer: BitWriter) -> bytes:
    writer.add(_END_OF_MESSAGES, 5)
    return writer.to_bytes()


def settings(map_settings: bytes, players: Sequence[tuple[bytes, int, int]]) -> bytes:
    """Build record 0: the map's settings, then every player's name, side and rank.

    The side is that of the uniform, before that the chosen team or ``AUTO_TEAM``. With the
    rank it makes the client show "Pte." or "Stz." before the name.
    """
    writer = BitWriter()
    writer.add(_SESSION_MESSAGE, 5)
    writer.add(int.from_bytes(map_settings, "little"), 8 * len(map_settings))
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


def round_restart(ground: Ground | None = None) -> bytes:
    """Build the message at which clients begin the map again, with what lies there then."""
    writer = _message(_ROUND_RESTART)
    _add_things(writer, ground)
    return _finish(writer)


def next_map(map_settings: bytes) -> bytes:
    """Build the message at which clients load a map and choose their teams again.

    It has the map's part of the settings, the same bytes as in record 0.
    """
    writer = _message(_NEXT_MAP)
    part = map_settings[MAP_PART:]
    writer.add(int.from_bytes(part, "little"), 8 * len(part))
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

    ``sides`` only in an occupation.
    """
    writer = _message(_CLOCK)
    for slot, score in scores:
        writer.add(slot, 6)
        score.write(writer)
    writer.add(_SLOTS_END, 6)
    writer.add(round_ms & 0xFFFFFFFF, 32)
    writer.add(map_ms & 0xFFFFFFFF, 32)
    if sides is not None:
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


def roster(
    players: Sequence[tuple[int, bytes, Score, Soldier | None]],
    world: World,
    used: Collection[int] = (),
    ground: Ground | None = None,
) -> bytes:
    """Build the answer to a loaded map: all players (DPNID, name, ...) and the world."""
    writer = _message(_ROSTER)
    writer.add(1, 1)  # The client has as many things on its map as the server.
    writer.add(len(players), 8)
    for dpnid, name, score, soldier in players:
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
                )
            )
    seats = [soldier.seat for *_, soldier in players if soldier is not None]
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
    writer.add(_ENTITY_MESSAGE, 5)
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
    soldiers.write(writer, loadout.soldier)


def _hit(
    slot: int, health: int, kind: int, part: int, by: int, weapon: Dropped | None
) -> BitWriter:
    writer = BitWriter()
    writer.add(_ENTITY_MESSAGE, 5)
    writer.add(slot, 10)
    if weapon is not None:
        _add_dropped(writer, weapon)
    writer.add(_HIT_PART, 5)
    writer.add(health, 10)
    writer.add(kind, 4)
    writer.add(part, 4)
    writer.add(by, 16)
    return writer


def _add_dropped(writer: BitWriter, what: Dropped) -> None:
    writer.add(_DROPPED_PART, 5)
    writer.add(what.object, 16)
    writer.add(what.yaw, 8)
    writer.add(int(what.pitch is not None), 1)
    if what.pitch is not None:
        writer.add(what.pitch, 8)
    writer.add(what.force, 4)
    writer.add(1, 1)
    writer.add(what.number, 16)


def _finish_hit(writer: BitWriter, voice: int | None, helmet: Dropped | None = None) -> bytes:
    if helmet is not None:
        _add_dropped(writer, helmet)
    if voice is not None:
        writer.add(_VOICE_PART, 5)
        writer.add(voice, 8)
        writer.add(0, 1)  # Heard near the soldier only.
    writer.add(_END_OF_PARTS, 5)
    return _finish(writer)


def hurt(
    slot: int,
    health: int,
    part: int,
    shooter: int,
    offset: Vector,
    direction: Vector,
    weapon: Dropped | None = None,
    helmet: Dropped | None = None,
) -> bytes:
    """Build the record of a shot: the health that is left (0: dead), the place and who shot.

    ``weapon`` is what a dead player loses, ``helmet`` what a shot at the head tears off.
    """
    writer = _hit(slot, health, _BULLET, part, shooter, weapon)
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
    return _finish_hit(writer, _INJURY_VOICE if health else _DEATH_VOICE, helmet)


def stabbed(
    slot: int,
    health: int,
    part: int,
    by: int,
    weapon: Dropped | None = None,
    helmet: Dropped | None = None,
) -> bytes:
    """Build the record of a knife's blow; it does not tell the place."""
    writer = _hit(slot, health, _KNIFE, part, by, weapon)
    writer.add(0, 1)
    return _finish_hit(writer, _INJURY_VOICE if health else _DEATH_VOICE, helmet)


def fallen(slot: int, health: int, part: int, weapon: Dropped | None = None) -> bytes:
    """Build the record of a fall; the original server gives no sound for a deadly one."""
    writer = _hit(slot, health, _FALL, part, slot, weapon)
    writer.add(0, 1)
    return _finish_hit(writer, _INJURY_VOICE if health else None)


def blown_up(slot: int, health: int, by: int, weapon: Dropped | None = None) -> bytes:
    """Build the record of an explosion's damage."""
    writer = _hit(slot, health, _EXPLOSION, 0, by, weapon)
    writer.add(0, 1)
    return _finish_hit(writer, _INJURY_VOICE if health else _DEATH_VOICE)


def killed_in_wreck(slot: int, by: int) -> bytes:
    """Build the record of who dies in a car that is destroyed."""
    writer = _hit(slot, 0, _WRECKED_CAR, 0, by, None)
    writer.add(0, 1)
    return _finish_hit(writer, _DEATH_VOICE)


def _acted(slot: int, action: int, target: int, parameter: int) -> bytes:
    writer = BitWriter()
    for value, width in (
        (_ENTITY_MESSAGE, 5),
        (slot, 10),
        (_ACTION_PART, 5),
        (action, 6),
        (target, 16),
        (parameter, 8),
        (_END_OF_PARTS, 5),
    ):
        writer.add(value, width)
    return _finish(writer)


def laying_mine(slot: int) -> bytes:
    """Build the record that shows everybody that a player lays a mine."""
    return _acted(slot, _LAY_MINE, 0, 0)


def rode(slot: int, report: Riding) -> bytes:
    """Build the record of a player who gets in, changes the seat or gets out."""
    return _acted(slot, report.action, report.target, report.seat)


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
        (_ENTITY_MESSAGE, 5),
        (slot, 10),
        (_RANK_PART, 5),
        (rank, 4),
        (_END_OF_PARTS, 5),
    ):
        writer.add(value, width)
    return _finish(writer)


def destroyed(entity: int) -> bytes:
    """Build the record of a fuel tank or another scripted thing that is destroyed."""
    writer = BitWriter()
    writer.add(_ENTITY_MESSAGE, 5)
    writer.add(entity, 10)
    writer.add(0, 1)
    return _finish(writer)


def mine_gone(number: int) -> bytes:
    """Build the record of a mine that goes off."""
    writer = BitWriter()
    writer.add(_ITEM_ON_MAP, 5)
    writer.add(0, 2)
    writer.add(number, 10)
    writer.add(0, 2)
    return _finish(writer)


def thing_gone(number: int) -> bytes:
    """Build the record of a dropped thing that vanishes; one bit longer than for a mine."""
    writer = BitWriter()
    writer.add(_ITEM_ON_MAP, 5)
    writer.add(0, 2)
    writer.add(number, 10)
    writer.add(0, 3)
    return _finish(writer)


def dropped(slot: int, what: Dropped) -> bytes:
    """Build the record of something that a player drops."""
    writer = BitWriter()
    writer.add(_ENTITY_MESSAGE, 5)
    writer.add(slot, 10)
    _add_dropped(writer, what)
    writer.add(_END_OF_PARTS, 5)
    return _finish(writer)


def taken(slot: int, number: int, place: int) -> bytes:
    """Build the record of a player who takes a thing from the ground."""
    writer = BitWriter()
    for value, width in (
        (_ENTITY_MESSAGE, 5),
        (slot, 10),
        (_TAKEN_PART, 5),
        (number, 16),
        (place, 3),
        (_END_OF_PARTS, 5),
    ):
        writer.add(value, width)
    return _finish(writer)


def took_supplies(slot: int, what: TakingSupplies, number: int, place: int) -> bytes:
    """Build the record of a player who gets the object ``number`` out of a box."""
    writer = BitWriter()
    for value, width in (
        (_ENTITY_MESSAGE, 5),
        (slot, 10),
        (_SUPPLIES_PART, 5),
        (what.box, 10),
        (what.index, 4),
        (1, 1),
        (number, 16),
        (place, 3),
        (_END_OF_PARTS, 5),
    ):
        writer.add(value, width)
    return _finish(writer)


def used_door(body: bytes, slot: int) -> int | None:
    """Return the object number if the player in this slot asks to use a door."""
    if len(body) != _DOOR_REQUEST_SIZE:
        return None
    value = int.from_bytes(body, "little")
    kind = (value & 0x1F, value >> 5 & 0x3FF, value >> 15 & 0x1F, value >> 20 & 0x3F)
    if kind != (_ENTITY_MESSAGE, slot, _ACTION_PART, _USE_DOOR_ACTION):
        return None
    # The parameter was 0 in every recorded request; after it come the ends of list and message.
    if value >> 42 != _END_OF_PARTS << 8 | _END_OF_MESSAGES << 13:
        return None
    door = value >> 26 & 0xFFFF
    return door if FIRST_ENTITY <= door < 1 << 10 else None


def action_finished(entity: int) -> bytes:
    """Tell that a door has stopped moving: a list of parts with nothing but its end."""
    value = _ENTITY_MESSAGE | entity << 5 | _END_OF_PARTS << 15
    return value.to_bytes(3, "little")


def parse_reports(body: bytes, slot: int) -> tuple[Report, ...]:
    """Read what a client tells about its own player, and which car the ground destroyed.

    A record holds one message or several. Anything not understood ends the reading; what came
    before it counts.
    """
    reader = BitReader(body)
    reports: list[Report] = []
    try:
        kind = reader.take(5)
        while kind == _ENTITY_MESSAGE:
            found: list[Report] = []
            entity = reader.take(10)
            if entity >= FIRST_ENTITY:
                part = reader.take(4)
                if part == _CAR_LOST_PART:
                    found.append(LostCar(entity))
                elif part == _CAR_FUEL_PART:
                    found.append(FuelLeft(entity, reader.take(16) / FUEL_SCALE))
                else:
                    break
            elif entity != slot:
                break
            while entity == slot and (part := reader.take(5)) != _END_OF_PARTS:
                report = _read_part(reader, part, slot)
                if report is None:
                    return tuple(reports)
                found.append(report)
            kind = reader.take(5)
            if kind == _END_OF_MESSAGES and reader.left >= 8:
                break
            reports += found
    except EOFError:
        pass
    return tuple(reports)


def _read_part(reader: BitReader, part: int, slot: int) -> Report | None:
    if part == _DAMAGE_REPORT:
        damage, cause, where, by = (reader.take(width) for width in (10, 4, 4, 10))
        return Fall(damage, where) if (cause, by) == (_FALL, slot) else None
    if part in (_ITEM_MOVED, _ITEMS_SWAPPED):
        item = reader.take(16)
        other = reader.take(16) if part == _ITEMS_SWAPPED else None
        start, end = reader.take(3), reader.take(3)
        index = reader.take(4) if part == _ITEM_MOVED else 0
        owner = reader.take(10) if reader.take(1) else None
        return Handling(item, other, start, end, index, owner)
    if part == _DROPPED_PART:
        item, yaw = reader.take(16), reader.take(8)
        pitch = reader.take(8) if reader.take(1) else None
        force = reader.take(4)
        # A client does not know the number of the thing.
        return None if reader.take(1) else Dropping(item, yaw, pitch, force)
    if part == _TAKEN_PART:
        number = reader.take(16)
        reader.take(3)  # The place that the client would like.
        return Taking(number)
    if part == _SUPPLIES_PART:
        box, index = reader.take(10), reader.take(4)
        # A client does not know the number of the object.
        return None if reader.take(1) else TakingSupplies(box, index)
    if part == _ACTION_PART:
        action, target, parameter = reader.take(6), reader.take(16), reader.take(8)
        if action in (GET_IN, CHANGE_SEAT, GET_OUT):
            return Riding(action, target, parameter)
        if (action, target, parameter) == (_LAY_MINE, 0, 0):
            return LayingMine()
    return None


def handled(slot: int, report: Handling) -> bytes:
    """Build the record that shows everybody what a player did with the equipment."""
    writer = BitWriter()
    writer.add(_ENTITY_MESSAGE, 5)
    writer.add(slot, 10)
    writer.add(_ITEM_MOVED if report.other is None else _ITEMS_SWAPPED, 5)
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
    writer.add(_END_OF_PARTS, 5)
    return _finish(writer)


def _angle(radians: float) -> int:
    return int((radians + _HALF_TURN) * _ANGLE_SCALE)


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
    slot, unused, to_team = reader.take(32), reader.take(32), bool(reader.take(1))
    text = bytearray()
    while char := reader.take(8):
        if char < 0x20:  # Cannot be typed.
            return None
        text.append(char)
    if not 0 < len(text) <= _MAX_CHAT or reader.take(5) != _END_OF_MESSAGES or reader.left >= 8:
        return None
    return Chat(slot, unused, to_team, bytes(text))
