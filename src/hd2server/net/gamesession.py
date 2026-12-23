"""HD2's UDP game-session transport, separate from the DirectPlay 8 handshake."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from enum import Enum, auto
from math import isfinite
from random import Random
from struct import Struct
from time import monotonic
from typing import cast

from hd2server.game_map import GameMap
from hd2server.net import combat, explosions, messages, soldiers
from hd2server.net.loadout import Loadout, parse_loadout
from hd2server.net.maps import AFRICA1, SpawnPoints
from hd2server.net.snapshot import (
    Shot,
    Throw,
    Vector,
    appeared,
    empty_snapshot,
    encode_snapshot,
    parse_client_snapshot,
)
from hd2server.net.world import FIRST_ENTITY

_ACK_RECORD_CLASS = 1
_HEADER_SIZE = 12
_ACK_BASE = 0x400000
_CHECKSUM_MASK = 0xFFFFFF
# Every channel acknowledges in the header of a datagram: a u23 number and u1. The other channel
# never carried a record, so this is always "nothing received", -1 in the notation of the ACK.
_ACK_MAGIC = (_ACK_BASE - 1).to_bytes(3, "little")
_RECORD_HEADER_SIZE = 6
# A record has a u23 number, which begins at the same base as the ACK, and a u1 for the round: both
# sides change it whenever a round begins again, so that nothing from the old round counts in the
# new one [CONFIRMED: static]. After 0x7FFFFF comes 0: the reader takes the number that is nearest
# to the last one, as the program does [CONFIRMED: static] 0x7450c0.
_NUMBER_MASK = 0x7FFFFF
_OTHER_ROUND = 1 << 23
_RELIABLE_TAG = 2
_STATE_CLASS = 4  # Record class of player states; other messages have 8.
_PROBE_SIZE = 11
_PROBE_CLASS = 2
# The original server splits larger datagrams. Decoded, a fragment is the checksum, 0x80 with
# the fragment's index, an LE32 packet number whose top bit marks the last fragment, and up to
# 500 bytes of the datagram without its checksum.
_FRAGMENT_FLAG = 0x80
_LAST_FRAGMENT = 1 << 31
_FRAGMENT_SIZE = 500
_FRAGMENT_HEADER = Struct("<3sBI")
_MIN_SIZE = 8  # A fragment header.

# Decoded 12-byte envelope: checksum + class + connection + magic + ack(LE24) + count.
_HEADER = Struct("<3sBB3s3sB")
# Decoded 6-byte record header: tag and length, class, number and round.
_RECORD_HEADER = Struct("<HB3s")
# Decoded probe fields at offset 3: class + connection + probe id + tick + state.
_PROBE_FIELDS = Struct("<BBBIB")

type _Address = tuple[str, int] | tuple[str, int, int, int]

_PERIODIC_INTERVAL = 5.05  # seconds between clock updates, as recorded
_HEARTBEAT_INTERVAL = 0.05
# The clock of the whole map runs ahead of the round's by the original server's warm-up.
_WARM_UP = 10.1  # seconds
# From the end of a round to the restart, and from there to the start of the next round. The
# original server took 5.0 to 5.1 s (7.9 s in one recording) and 10.2 s.
_BREAK = 5.1  # seconds
_RESTART_WARM_UP = 10.2  # seconds
_PEER_IDLE_TIMEOUT = 30.0
# Using a door (docs/reference/session-transport-31568.md, "Player action requests").
_ENTITY_MESSAGE_TYPE = 13
_ACTION_KIND = 3
_END_KIND = 24  # Ends the list of parts; alone it reports a finished action.
_USE_DOOR_ACTION = 27
_DOOR_REQUEST_SIZE = 8
_MESSAGE_END = 19
# The original server had given its clients item numbers up to 1941 when a recording ended.
_MAX_OBJECTS = 1942
# Limits for input, local policy: the recorded clients stay below 146 and 27 bytes.
_MAX_DATAGRAM = 1500
# Local policy, per player and second: doors and chat lines, and states with an event. Unused
# allowance adds up to one burst, because a repeated datagram brings several records at once.
_MESSAGE_RATE, _MESSAGE_BURST = 10, 5
_EVENT_RATE, _EVENT_BURST = 40, 40
_MAX_STATE = 128
_NO_NEWS = empty_snapshot()
_SPAWN_PROTECTION = 5.0  # seconds; the setting in the session configuration
_MINE_NUMBERS = 1 << 10
# Local policy. Every mine is one record for whoever joins, and those may not pile up.
_MAX_MINES = 64
_MAX_FLYING = 8  # Grenades of one player.
# Metres between a shooter and the muzzle: the weapon's height and length, and what the last
# known position may be behind.
_MAX_MUZZLE_DISTANCE = 4.0
_MAX_STAB_DISTANCE = 2.5  # From the feet to the eyes, and the same for the last position.
_DOOR_MOVE_TIME = 0.75  # seconds; 0.71 to 0.78 in the four captured uses
# The original server repeats an unacknowledged reliable record behind a fresh update record
# (frames 214, 218 and 223). The timing here is local policy; the delay doubles up to the maximum.
_RESEND_DELAY = 0.25
_MAX_RESEND_DELAY = 2.0
# A peer that stays active but acknowledges nothing cannot recover and must not grow the queue.
# A client that loads the next map acknowledges nothing for that time, while others may play.
_MAX_UNACKED = 1024
# Players on maps without known spawn positions; they stop before the spawn record.
_UNSPAWNED_PLAYERS = 2
_CONNECTION_NUMBERS = 32  # The number is also the player's slot, a u5 in some messages.
_MAX_NAME = 31  # Local policy; the client reads names into a 50-byte buffer.
_LOG = logging.getLogger(__name__)


class DecodeError(ValueError):
    """Raised when a game-session datagram, record or probe is malformed."""


def _xor(payload: bytes) -> bytes:
    size = len(payload)
    if size >= _MIN_SIZE:
        x = 8 * (size - _HEADER_SIZE) + 5
        key = bytes((x & 0xFF, ((0xBC - (x >> 8)) ^ 0xFF) & 0xFF, 0x17, 0xCD))
    else:
        raise DecodeError("game-session datagram is too short")
    # Only whole four-byte words are masked; the one to three bytes left over stay plain.
    end = size - (size - 3) % 4
    masked = bytes(payload[i] ^ key[i % 4] for i in range(3, end))
    return payload[:3] + masked + payload[end:]


def _checksum(decoded: bytes) -> bytes:
    total = sum(int.from_bytes(decoded[i : i + 4], "little") for i in range(3, len(decoded) - 3, 4))
    return (total & _CHECKSUM_MASK).to_bytes(3, "little")


def decode(wire: bytes) -> bytes:
    """Undo the wire XOR, retaining the validated checksum at offsets 0–2."""
    decoded = _xor(wire)
    if decoded[:3] != _checksum(decoded):
        raise DecodeError("invalid game-session checksum")
    return decoded


def encode(decoded: bytes) -> bytes:
    """Apply the wire XOR and replace offsets 0–2 with the computed checksum."""
    return _checksum(decoded) + _xor(decoded)[3:]


@dataclass(frozen=True, slots=True)
class Probe:
    probe_id: int
    tick: int
    state: int
    connection: int = 0


def encode_probe(probe: Probe) -> bytes:
    """Encode a probe or echo to its 11-byte wire form."""
    fields = _PROBE_FIELDS.pack(
        _PROBE_CLASS, probe.connection, probe.probe_id, probe.tick, probe.state
    )
    return encode(b"\0" * 3 + fields)


def decode_probe(wire: bytes) -> Probe:
    """Validate and unpack an 11-byte wire probe or echo."""
    if len(wire) != _PROBE_SIZE:
        raise DecodeError("invalid probe size")
    decoded = decode(wire)
    kind, connection, probe_id, tick, state = _PROBE_FIELDS.unpack_from(decoded, 3)
    if kind != _PROBE_CLASS:
        raise DecodeError("invalid probe class")
    return Probe(probe_id, tick, state, connection)


@dataclass(frozen=True, slots=True)
class Record:
    tag: int
    record_class: int
    sequence: int
    body: bytes
    other_round: bool = False


def _wire_number(sequence: int) -> int:
    return sequence + _ACK_BASE & _NUMBER_MASK


def unwrap(sequence: int, last: int) -> int:
    """Return the full number nearest to ``last`` of one read from a datagram."""
    return last + (sequence - last + _ACK_BASE & _NUMBER_MASK) - _ACK_BASE


def encode_record(record: Record) -> bytes:
    """Build one decoded record (six-byte header and body, no datagram envelope)."""
    if not 0 <= record.tag <= 3 or len(record.body) > 0x3FFF:
        raise DecodeError("invalid record tag or body length")
    if not 0 <= record.record_class <= 0xFF or record.sequence < 0:
        raise DecodeError("invalid record class or sequence")
    length_tag = (len(record.body) << 2) | record.tag
    number = _wire_number(record.sequence) | (_OTHER_ROUND if record.other_round else 0)
    return (
        _RECORD_HEADER.pack(length_tag, record.record_class, number.to_bytes(3, "little"))
        + record.body
    )


def encode_datagram(ack: int, records: tuple[Record, ...], connection: int = 0) -> bytes:
    """Encode a record-bearing datagram: 12-byte header, records, then wire XOR."""
    return encode(_build_datagram(ack, records, connection))


def _build_datagram(ack: int, records: tuple[Record, ...], connection: int) -> bytes:
    header = _HEADER.pack(
        b"\0" * 3,
        _ACK_RECORD_CLASS,
        connection,
        _ACK_MAGIC,
        _wire_number(ack).to_bytes(3, "little"),
        len(records),
    )
    return header + b"".join(encode_record(record) for record in records)


def split_datagram(decoded: bytes, packet: int) -> tuple[bytes, ...]:
    """Encode a datagram, in pieces if it is too large for one, like the original server."""
    content = decoded[3:]
    if len(content) <= _FRAGMENT_SIZE:
        return (encode(decoded),)
    parts = [content[i : i + _FRAGMENT_SIZE] for i in range(0, len(content), _FRAGMENT_SIZE)]
    return tuple(
        encode(
            _FRAGMENT_HEADER.pack(
                b"\0" * 3,
                _FRAGMENT_FLAG | index,
                packet | (_LAST_FRAGMENT if index == len(parts) - 1 else 0),
            )
            + part
        )
        for index, part in enumerate(parts)
    )


def _check_header(decoded: bytes) -> None:
    if len(decoded) < _HEADER_SIZE:
        raise DecodeError("invalid ACK/record header")
    _, record_class, _, magic, _, _ = _HEADER.unpack_from(decoded)
    if record_class != _ACK_RECORD_CLASS or magic != _ACK_MAGIC:
        raise DecodeError("invalid ACK/record header")


def extract_ack(decoded: bytes) -> int:
    """Read the ACK from a decoded datagram, as it is on the wire (see ``unwrap``)."""
    _check_header(decoded)
    _, _, _, _, ack, _ = _HEADER.unpack_from(decoded)
    return (int.from_bytes(ack, "little") & _NUMBER_MASK) - _ACK_BASE


def extract_connection(decoded: bytes) -> int:
    """Read the connection number that the host assigned to the client."""
    _check_header(decoded)
    return decoded[4]


def encode_ack(ack: int, connection: int = 0) -> bytes:
    """Encode an ACK-only datagram: a header that announces no records."""
    if ack < -1:
        raise DecodeError("ACK out of range")
    return encode_datagram(ack, (), connection)


def parse_records(decoded: bytes) -> tuple[Record, ...]:
    """Parse all records in a decoded datagram; an ACK-only frame has none.

    Their numbers are as on the wire: see ``unwrap``.
    """
    _check_header(decoded)
    _, _, _, _, _, count = _HEADER.unpack_from(decoded)
    records = []
    offset = _HEADER_SIZE
    for _ in range(count):
        if offset + _RECORD_HEADER_SIZE > len(decoded):
            raise DecodeError("invalid record header")
        length_tag, record_class, raw = _RECORD_HEADER.unpack_from(decoded, offset)
        number = int.from_bytes(raw, "little")
        sequence = (number & _NUMBER_MASK) - _ACK_BASE
        end = offset + _RECORD_HEADER_SIZE + (length_tag >> 2)
        if end > len(decoded):
            raise DecodeError("truncated record body")
        records.append(
            Record(
                length_tag & 3,
                record_class,
                sequence,
                decoded[offset + _RECORD_HEADER_SIZE : end],
                bool(number & _OTHER_ROUND),
            )
        )
        offset = end
    if offset != len(decoded):
        raise DecodeError("trailing bytes after game-session records")
    return tuple(records)


def _used_door(body: bytes, slot: int) -> int | None:
    """Return the object number if the player in this slot asks to use a door."""
    if len(body) != _DOOR_REQUEST_SIZE:
        return None
    value = int.from_bytes(body, "little")
    kind = (value & 0x1F, value >> 5 & 0x3FF, value >> 15 & 0x1F, value >> 20 & 0x3F)
    if kind != (_ENTITY_MESSAGE_TYPE, slot, _ACTION_KIND, _USE_DOOR_ACTION):
        return None
    # The parameter was 0 in every recorded request; after it come the ends of list and message.
    if value >> 42 != _END_KIND << 8 | _MESSAGE_END << 13:
        return None
    door = value >> 26 & 0xFFFF
    return door if FIRST_ENTITY <= door < 1 << 10 else None


def _encode_action_finished(entity: int) -> bytes:
    value = _ENTITY_MESSAGE_TYPE | entity << 5 | _END_KIND << 15
    return value.to_bytes(3, "little")


class _Phase(Enum):
    PLAYING = auto()
    OVER = auto()  # The clients show the scoreboard.
    WARM_UP = auto()  # The clients count down to the next round.


@dataclass(slots=True)
class _Unacked:
    """A reliable record kept until the peer acknowledges it."""

    number: int
    record: Record
    update: bytes
    sent_at: float
    delay: float


@dataclass(slots=True)
class _Allowance:
    """Limit how often one player can make the server write to all the others."""

    rate: float
    burst: float
    left: float = field(init=False)
    checked_at: float = field(init=False)

    def __post_init__(self) -> None:
        self.left, self.checked_at = self.burst, monotonic()

    def take(self) -> bool:
        now = monotonic()
        self.left = min(self.burst, self.left + (now - self.checked_at) * self.rate)
        self.checked_at = now
        if self.left < 1:
            return False
        self.left -= 1
        return True


@dataclass(slots=True)
class _Peer:
    """One player, from the DirectPlay connection until it ends."""

    number: int  # Connection number and player slot.
    dpnid: int
    name: bytes
    ip: str
    last_seen: float
    address: _Address | None = None  # Unknown until the first game-session datagram.
    record_zero: bytes | None = None  # Built once; a repetition must not change it.
    record_zero_sent_at: float = 0.0
    last_received: int = -1
    last_sent: int = 0  # Reliable record 0 opens the session.
    acked: int = -1
    other_round: bool = False  # The bit of this peer's present round.
    changed_map: bool = False  # The present round is the first one on a map.
    missed_map: bool = False  # Was still loading a map when the next one came.
    loaded: bool = False  # The client has the map and the roster is on its way.
    team: int | None = None
    spawn: messages.Spawn | None = None
    loadout: Loadout | None = None
    first_object: int = 0
    items: dict[int, int] = field(default_factory=dict)  # Item number of each object.
    held: int | None = None  # The object in the hands.
    shouldered: int | None = None
    quick_throws: int = 0  # Grenades from the bags; which ones is not known.
    flying: int = 0  # Thrown grenades that did not go off yet.
    laying: int | None = None  # The mine that the player is laying.
    yaw: float = 0.0  # Radians.
    position: Vector = (0.0, 0.0, 0.0)
    stance: int = 0
    health: int = 0  # A dead player has none.
    has_helmet: bool = False
    awaits_round: bool = False  # Has no life in this warm-up because the round began again.
    protected_until: float = 0.0
    score: messages.Score = field(default_factory=messages.Score)
    next_update_seq: int = 0
    message_allowance: _Allowance = field(
        default_factory=lambda: _Allowance(_MESSAGE_RATE, _MESSAGE_BURST)
    )
    event_allowance: _Allowance = field(
        default_factory=lambda: _Allowance(_EVENT_RATE, _EVENT_BURST)
    )
    last_state: int = -1  # Sequence of the newest state from the client.
    unacked: deque[_Unacked] = field(default_factory=deque)
    # The reliable record that announces each player in the game to this peer, by slot.
    announced: dict[int, int] = field(default_factory=dict)

    def begin_round(self, *, new_map: bool) -> None:
        """Forget what belongs to the round that is over; the client does the same."""
        if self.loaded:
            self.other_round = not self.other_round
        self.changed_map = new_map
        if self.loadout is not None:
            # The client asks for a new life when the round starts.
            self.health, self.awaits_round = 0, True
            self.loadout, self.first_object = self.loadout.emptied(), 0
            self.items, self.held, self.shouldered = {}, None, None
            self.quick_throws, self.laying = 0, None
        if new_map:
            # The client chooses its team and equipment as if it had just joined.
            self.spawn, self.loadout, self.awaits_round = None, None, False
            self.announced.clear()
            self.missed_map = not self.loaded and self.record_zero is not None

    @property
    def in_game(self) -> bool:
        """Tell whether the player has appeared, alive or not."""
        return self.spawn is not None

    @property
    def side(self) -> int:
        """The side of the uniform, before that the chosen team [CONFIRMED: experiment]."""
        if self.loadout is not None:
            return messages.ALLIES if self.loadout.is_allied else messages.AXIS
        return messages.AUTO_TEAM if self.team is None else self.team

    @property
    def knows_life(self) -> bool:
        """Tell whether the client has seen its latest spawn; older states are from before."""
        return self.acked >= self.announced.get(self.number, 0)

    def soldier(self) -> messages.Soldier | None:
        if self.loadout is None:
            return None
        # The original server does not show the players of the last round as dead.
        health = soldiers.health(self.loadout.soldier) if self.awaits_round else self.health
        return messages.Soldier(
            self.number,
            self.position,
            self.loadout,
            self.first_object,
            health,
            self.held,
            self.shouldered,
            frozenset(self.loadout.objects(self.first_object).keys() - self.items.keys())
            | frozenset(self.bagged_grenades()[-self.quick_throws or len(self.items) :]),
        )

    def bagged_grenades(self) -> list[int]:
        """Return the grenades outside the hands, the ones thrown with the quick key too."""
        return [
            number
            for number, item in self.items.items()
            if item in explosions.GRENADES and number != self.held
        ]

    @property
    def held_item(self) -> int | None:
        """Return the item number of what is in the hands."""
        return None if self.held is None else self.items[self.held]

    def use_up(self, number: int) -> None:
        """Take a thrown grenade or a laid mine out of the equipment."""
        del self.items[number]
        self.held = None if self.held == number else self.held
        self.shouldered = None if self.shouldered == number else self.shouldered

    def is_newer_state(self, sequence: int) -> bool:
        """Tell late and repeated states from new ones, and remember the newest."""
        sequence = unwrap(sequence, self.last_state)
        if sequence <= self.last_state:
            return False
        self.last_state = sequence
        return True


class GameSessionHost(asyncio.DatagramProtocol):
    """Serve the separate UDP game session for the players that DirectPlay admitted."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 31568,
        *,
        retry_interval: float = 0.1,
        periodic_interval: float = _PERIODIC_INTERVAL,
    ) -> None:
        if not isfinite(retry_interval) or retry_interval < 0:
            raise ValueError("retry_interval must be finite and nonnegative")
        if not isfinite(periodic_interval) or periodic_interval <= 0:
            raise ValueError("periodic_interval must be finite and positive")
        self._bind_address = (host, port)
        self._retry_interval = retry_interval
        self._periodic_interval = periodic_interval
        self._transport: asyncio.DatagramTransport | None = None
        self._peers: dict[int, _Peer] = {}  # By connection number, in the order of joining.
        self._next_number = 0
        self._next_packet = 0
        self._next_object = 0
        self._round_started_at: float | None = None
        self._restarts = 0  # How often everything on the map was put back.
        self._phase = _Phase.PLAYING
        self._phase_ends_at = 0.0  # Unless playing.
        self._final_time = 0.0  # Of the round that is over, in seconds.
        self._periodic_task: asyncio.Task[None] | None = None
        self._heartbeat_task: asyncio.Task[None] | None = None
        # Called after a player joins the game session and after players leave.
        self.on_peers_changed: Callable[[], None] | None = None
        # Called with the DPNID of a player this host removed on its own.
        self.on_dropped: Callable[[int], None] | None = None
        self._map_settings = b""
        self._spawn_points: SpawnPoints | None = None
        self._walls: GameMap | None = None
        self._used: set[int] = set()  # Opened doors and destroyed tanks, by entity.
        self._targets: list[explosions.Target] = []
        self._mines: list[tuple[explosions.Mine, _Peer]] = []  # With their owners.
        self._next_mine = 0
        self._round_limit = 0
        self._point_limit = 0
        self._round_count = 0
        self._rounds = 0  # How many ended on this map.
        # Called after the last round on the map, until it selects the next map.
        self.on_map_over: Callable[[], None] | None = None
        self._random = Random()  # Start positions and helmets.

    def set_map(
        self,
        map_settings: bytes,
        spawn_points: SpawnPoints | None,
        round_limit: int = 0,
        point_limit: int = 0,
        walls: GameMap | None = None,
        round_count: int = 0,
    ) -> None:
        """Select the map and what ends a round: minutes and one player's points (0: nothing).

        Without ``walls`` shots go through everything. After ``round_count`` rounds (0: never)
        ``on_map_over`` is called. Connected players go to the new map at once.
        """
        self._map_settings = map_settings
        self._spawn_points = spawn_points
        self._round_limit = round_limit
        self._point_limit = point_limit
        self._walls = walls
        self._round_count, self._rounds = round_count, 0
        self._next_object = self._first_object
        self._clear_map()
        if self._round_started_at is not None:
            self._move_players(monotonic())

    @property
    def _first_object(self) -> int:
        """The first object number after those of the map's own items."""
        return 0 if self._spawn_points is None else self._spawn_points.world.object_count

    @property
    def capacity(self) -> int:
        """Number of players the current map has room for."""
        points = self._spawn_points
        limit = _UNSPAWNED_PLAYERS if points is None else len(points.spawns)
        return min(limit, _CONNECTION_NUMBERS)

    @property
    def peer_count(self) -> int:
        """Number of admitted players, including those still joining."""
        return len(self._peers)

    @property
    def player_count(self) -> int:
        """Number of players who loaded the map."""
        return sum(peer.loaded for peer in self._peers.values())

    @property
    def round_elapsed(self) -> float | None:
        """Return the round clock in seconds, or None while nobody has joined."""
        if self._round_started_at is None:
            return None
        return self._round_time(monotonic())

    def _round_time(self, now: float) -> float:
        if self._phase is _Phase.OVER:
            return self._final_time
        if self._phase is _Phase.WARM_UP or self._round_started_at is None:
            return 0.0
        elapsed = now - self._round_started_at
        return min(elapsed, 60.0 * self._round_limit) if self._round_limit else elapsed

    def _peers_changed(self) -> None:
        if self.on_peers_changed is not None:
            self.on_peers_changed()

    # --- Players -----------------------------------------------------------

    def admit(self, name: str, dpnid: int, ip: str) -> int | None:
        """Take a DirectPlay client in and return its connection number, or None when full."""
        if len(self._peers) >= self.capacity:
            _LOG.warning("server full", extra={"peer": ip})
            return None
        if not self._peers:
            self._next_object = self._first_object
        # Like the original server, do not reuse the number of a player who has just left: that
        # client's late datagrams would pass for the new player's.
        number = self._next_number
        while number in self._peers:
            number = (number + 1) % _CONNECTION_NUMBERS
        self._next_number = (number + 1) % _CONNECTION_NUMBERS
        text = "".join(char for char in name if char.isprintable())[:_MAX_NAME] or "Player"
        peer = _Peer(number, dpnid, text.encode("latin-1", "replace"), ip, monotonic())
        self._broadcast(messages.player_joined(peer.name))
        self._peers[number] = peer
        _LOG.info("player admitted", extra={"peer": ip, "slot": number, "dpnid": dpnid})
        return number

    def release(self, dpnid: int) -> None:
        """Forget a player whose DirectPlay connection ended."""
        gone = [peer for peer in self._peers.values() if peer.dpnid == dpnid]
        if gone:
            self._remove(gone, "player left")

    def _clear_map(self) -> None:
        """Restore the map; what was timed for flying grenades and mines does nothing."""
        self._restarts += 1
        self._used.clear()
        self._mines.clear()
        bombs = () if self._spawn_points is None else self._spawn_points.bombs
        self._targets = [explosions.Target(bomb) for bomb in bombs]

    def _remove(self, gone: list[_Peer], reason: str) -> None:
        for peer in gone:
            del self._peers[peer.number]
            _LOG.info(reason, extra={"peer": peer.address or peer.ip, "slot": peer.number})
        for peer in gone:
            for other in self._peers.values():
                other.announced.pop(peer.number, None)
            self._broadcast(messages.player_left(peer.dpnid))
            # Local policy: the next player with this number must not own these.
            for entry in [entry for entry in self._mines if entry[1] is peer]:
                self._mines.remove(entry)
                self._broadcast(messages.mine_gone(entry[0].number))
        if not self._peers:
            self._round_started_at = None
            self._phase = _Phase.PLAYING
            self._rounds = 0
            self._clear_map()
        self._peers_changed()

    def _drop(self, peers: list[_Peer], reason: str) -> None:
        """Remove players on this host's own account and forget their DirectPlay connections."""
        self._remove(peers, reason)
        if self.on_dropped is not None:
            for peer in peers:
                self.on_dropped(peer.dpnid)

    # --- Life cycle --------------------------------------------------------

    async def start(self) -> None:
        """Bind on the running event loop, independently of the DP8 listener."""
        if self._transport is not None:
            raise RuntimeError("GameSessionHost is already listening")
        loop = asyncio.get_running_loop()
        await loop.create_datagram_endpoint(lambda: self, local_addr=self._bind_address)
        self._periodic_task = loop.create_task(self._periodic_loop())
        self._heartbeat_task = loop.create_task(self._heartbeat_loop())

    @property
    def address(self) -> _Address:
        """Return the bound socket address, including the assigned port for port 0."""
        if self._transport is None:
            raise RuntimeError("GameSessionHost is not listening")
        return cast("_Address", self._transport.get_extra_info("sockname"))

    def close(self) -> None:
        """Stop listening and discard peer and round state."""
        for task in (self._periodic_task, self._heartbeat_task):
            if task is not None:
                task.cancel()
        self._periodic_task = None
        self._heartbeat_task = None
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        self._peers.clear()
        self._clear_map()
        self._round_started_at = None
        self._phase = _Phase.PLAYING

    # --- Sending -----------------------------------------------------------

    def _send(self, peer: _Peer, records: tuple[Record, ...]) -> None:
        if self._transport is None or peer.address is None:
            return
        records = tuple(replace(record, other_round=peer.other_round) for record in records)
        decoded = _build_datagram(peer.last_received, records, peer.number)
        packets = split_datagram(decoded, self._next_packet)
        if len(packets) > 1:
            self._next_packet = (self._next_packet + 1) % _LAST_FRAGMENT
        for packet in packets:
            self._transport.sendto(packet, peer.address)

    @staticmethod
    def _next_update(peer: _Peer, body: bytes = _NO_NEWS) -> Record:
        sequence = peer.next_update_seq
        peer.next_update_seq = sequence + 1
        return Record(0, 4, sequence, body)

    def _send_reliable(self, peer: _Peer, body: bytes, update: bytes = _NO_NEWS) -> None:
        """Send the next reliable record and keep it until the peer acknowledges it."""
        record = Record(_RELIABLE_TAG, 8, peer.last_sent + 1, body)
        encode_record(record)  # Fail before the queue holds a record that cannot be sent.
        peer.last_sent += 1
        item = _Unacked(peer.last_sent, record, update, monotonic(), _RESEND_DELAY)
        peer.unacked.append(item)
        self._transmit(peer, item)

    def _transmit(self, peer: _Peer, item: _Unacked) -> None:
        """Send a reliable record behind an update record, as every captured one is."""
        self._send(peer, (self._next_update(peer, item.update), item.record))

    def _resend_oldest(self, peer: _Peer, now: float) -> None:
        """Repeat the first missing record; the peer accepts later ones only after it."""
        if not peer.unacked:
            return
        item = peer.unacked[0]
        if now - item.sent_at >= item.delay:
            item.sent_at = now
            item.delay = min(2 * item.delay, _MAX_RESEND_DELAY)
            self._transmit(peer, item)
            _LOG.debug("record repeated", extra={"slot": peer.number, "sequence": item.number})

    def _loaded_peers(self) -> Iterator[_Peer]:
        return (peer for peer in self._peers.values() if peer.loaded)

    def _broadcast(self, body: bytes, update: bytes = _NO_NEWS) -> None:
        """Send a reliable record to everybody who has the roster."""
        for peer in self._loaded_peers():
            self._send_reliable(peer, body, update)

    def _clock_body(self, now: float) -> bytes:
        started = now if self._round_started_at is None else self._round_started_at
        return messages.clock(
            int(1000 * self._round_time(now)),
            int(1000 * (now - started + _WARM_UP)),
            [(peer.number, peer.score) for peer in self._peers.values() if peer.in_game],
        )

    async def _periodic_loop(self) -> None:
        """Send the clock to everybody who has the roster."""
        while True:
            await asyncio.sleep(self._periodic_interval)
            if self._phase is not _Phase.WARM_UP:
                self._broadcast(self._clock_body(monotonic()))

    # --- Rounds ------------------------------------------------------------

    def _advance_round(self, now: float) -> None:
        """End the round at its limits, begin the map again and start the next round."""
        if self._round_started_at is None or self._spawn_points is None:
            return  # Nobody plays, or nobody can on this map.
        if self._phase is _Phase.PLAYING:
            best = max((peer.score.points for peer in self._peers.values()), default=0)
            by_time = 0 < 60 * self._round_limit <= now - self._round_started_at
            if by_time or 0 < self._point_limit <= best:
                self._end_round(now)
        elif now >= self._phase_ends_at:
            if self._phase is _Phase.WARM_UP:
                self._start_round(now)
            elif self.on_map_over is not None and 0 < self._round_count <= self._rounds:
                self.on_map_over()  # Nothing changes while it still reads the map.
            else:
                self._restart_map(now)

    def _end_round(self, now: float) -> None:
        self._final_time = self._round_time(now)
        self._rounds += 1
        self._phase, self._phase_ends_at = _Phase.OVER, now + _BREAK
        self._broadcast(self._clock_body(now))
        self._broadcast(messages.round_over())
        _LOG.info("round over", extra={"seconds": round(self._final_time)})

    def _restart_map(self, now: float) -> None:
        self._phase, self._phase_ends_at = _Phase.WARM_UP, now + _RESTART_WARM_UP
        world = None if self._spawn_points is None else self._spawn_points.world
        if world is not None:
            self._broadcast_if(world.open_doors())
        self._broadcast(messages.round_restart())
        for peer in self._peers.values():
            peer.begin_round(new_map=False)
        self._next_object = self._first_object
        if world is not None:
            self._broadcast_if(world.script_state(new_map=False))
            self._broadcast(world.reset())
        self._clear_map()
        self._send_teams()
        if world is not None:
            self._broadcast_if(world.weather_state())

    def _send_teams(self) -> None:
        teams = [(p.number, p.team) for p in self._peers.values() if p.team is not None]
        self._broadcast(messages.teams(teams))

    def _move_players(self, now: float) -> None:
        """Let the clients load the map just selected; they choose team and equipment again."""
        self._phase, self._phase_ends_at = _Phase.WARM_UP, now + _RESTART_WARM_UP
        self._broadcast(messages.next_map(self._map_settings))
        for peer in self._peers.values():
            peer.begin_round(new_map=True)
        world = None if self._spawn_points is None else self._spawn_points.world
        if world is not None:
            self._broadcast_if(world.script_state(new_map=True))
            self._broadcast(world.reset())
        self._broadcast(messages.map_ready())
        self._send_teams()
        if world is not None:
            self._broadcast_if(world.weather_state())

    def _broadcast_if(self, body: bytes | None) -> None:
        if body is not None:
            self._broadcast(body)

    def _start_round(self, now: float) -> None:
        self._phase, self._round_started_at = _Phase.PLAYING, now
        for peer in self._peers.values():
            peer.score = messages.Score()
            peer.awaits_round = False
        self._broadcast(messages.round_started())
        _LOG.info("round started")

    async def _heartbeat_loop(self) -> None:
        """Send empty snapshots, repeat lost records and remove players who went silent."""
        while True:
            await asyncio.sleep(_HEARTBEAT_INTERVAL)
            try:
                self._heartbeat(monotonic())
            except Exception:  # One bad peer must not end the task that serves all others.
                _LOG.exception("heartbeat failed")

    def _heartbeat(self, now: float) -> None:
        silent = [
            peer
            for peer in self._peers.values()
            if now - peer.last_seen >= _PEER_IDLE_TIMEOUT or len(peer.unacked) > _MAX_UNACKED
        ]
        if silent:
            self._drop(silent, "player timed out")
        self._advance_round(now)
        for peer in self._loaded_peers():
            self._send(peer, (self._next_update(peer),))
            self._resend_oldest(peer, now)

    # --- Joining -----------------------------------------------------------

    def _send_record_zero(self, peer: _Peer, now: float) -> None:
        if peer.record_zero is None:
            players = [
                (other.name, other.side, other.score.rank)
                for other in self._peers.values()
                if other is peer or other.record_zero is not None
            ]
            peer.record_zero = messages.settings(self._map_settings, players)
        peer.record_zero_sent_at = now
        # The first record travels alone and acknowledges nothing.
        self._send(peer, (Record(_RELIABLE_TAG, 8, 0, peer.record_zero),))

    def _send_roster(self, peer: _Peer) -> None:
        """Answer a loaded map with all players and, for the first one, start the round."""
        players = [(p.dpnid, p.name, p.score, p.soldier()) for p in self._peers.values()]
        points = self._spawn_points or AFRICA1  # Without a known map nobody can play anyway.
        world = points.world
        peer.loaded = True
        self._send_reliable(peer, messages.roster(players, world, self._used))
        for other in self._peers.values():
            if other.in_game:
                peer.announced[other.number] = peer.last_sent
        for mine, _ in self._mines:
            self._send_reliable(peer, self._mine_body(mine))
        _LOG.info("player joined", extra={"peer": peer.address, "slot": peer.number})
        if self._round_started_at is None:
            # Like joining the original server after its warm-up.
            self._round_started_at = monotonic()
            self._send_reliable(peer, messages.round_started())
        self._peers_changed()

    def _assign_team(self, peer: _Peer, wanted: int) -> None:
        if wanted == messages.AUTO_TEAM:
            # The original server gave its first nine clients the teams 1, 0, 1, 0, ...
            teams = [other.team for other in self._peers.values() if other is not peer]
            wanted = int(teams.count(1) <= teams.count(0))
        peer.team = wanted
        self._broadcast(messages.team_assigned(peer.number, wanted))

    def _free_objects(self, count: int) -> int | None:
        """Return the first of that many free object numbers, or None if there are none.

        Numbers of players who left come back only after all higher ones were used.
        """
        used = [
            (peer.first_object, peer.first_object + peer.loadout.object_count)
            for peer in self._peers.values()
            if peer.loadout is not None and peer.loadout.object_count
        ]
        for first in (self._next_object, self._first_object, *(end for _, end in sorted(used))):
            end = first + count
            if end <= _MAX_OBJECTS and all(end <= a or b <= first for a, b in used):
                return first
        return None

    def _spawn(self, peer: _Peer, loadout: Loadout) -> None:
        """Put a player on the map: for the first time or with a new life."""
        points = self._spawn_points
        if points is None:
            return
        first_object = self._free_objects(loadout.object_count)
        if first_object is None:
            _LOG.warning("no object numbers left", extra={"slot": peer.number})
            return
        taken = {other.spawn for other in self._peers.values() if other is not peer}
        free = [spawn for spawn in points.spawns if spawn not in taken]
        # The next map can have fewer start positions than there are players.
        spawn = self._random.choice(free or points.spawns)
        if peer.in_game:
            body = messages.respawned(peer.number, spawn, loadout, first_object, points.geometry)
        else:
            body = messages.spawned(
                peer.number,
                peer.dpnid,
                peer.name,
                spawn,
                loadout,
                first_object,
                points.geometry,
                points.world.first_start,
            )
        peer.spawn = spawn
        peer.loadout = loadout
        peer.position = points.geometry.position(spawn.x, spawn.y, spawn.z)
        peer.first_object = first_object
        peer.items = loadout.objects(first_object)
        peer.held = loadout.first_held(first_object)
        peer.shouldered = loadout.first_shouldered(first_object)
        peer.quick_throws, peer.laying = 0, None
        peer.yaw = 0.0
        peer.stance = 0
        peer.awaits_round = False
        peer.health = soldiers.health(loadout.soldier)
        peer.has_helmet = loadout.head_gear in combat.HELMETS
        peer.protected_until = monotonic() + _SPAWN_PROTECTION
        self._next_object = first_object + loadout.object_count
        state = appeared((spawn.x, spawn.y, spawn.z), points.geometry)
        self._broadcast(body, encode_snapshot(peer.number, *state))
        for other in self._loaded_peers():
            other.announced[peer.number] = other.last_sent
        _LOG.info(
            "player spawned",
            extra={"slot": peer.number, "preset": loadout.preset.decode("latin-1")},
        )

    # --- Receiving ---------------------------------------------------------

    def _handle_reliable(self, peer: _Peer, body: bytes, *, old_round: bool) -> None:
        message = messages.parse_client_message(body)
        if isinstance(message, messages.Chat):
            if peer.loaded and message.slot == peer.number and peer.message_allowance.take():
                self._broadcast(messages.chat(message))
            return
        if old_round and peer.changed_map:
            return  # It was meant for the map before.
        if peer.in_game:
            # Like the original server, do not insist that the player is dead: only the client
            # knows of deaths that this server does not handle.
            again = parse_loadout(body, peer.number, respawn=True)
            if old_round:
                return  # The client asks for its life once more when the new round starts.
            if again is None:
                reports = messages.parse_reports(body, peer.number)
                if not reports:
                    self._use_door(peer, body)
                for report in reports:
                    if peer.health and peer.event_allowance.take():
                        self._handle_report(peer, report)
            elif peer.message_allowance.take():
                self._spawn(peer, again)
            return
        if isinstance(message, messages.MapLoaded):
            if peer.loaded or message.slot != peer.number:
                return
            if peer.missed_map:
                # The original server never answers, and the client waits forever.
                self._drop([peer], "player loaded the map before")
            else:
                self._send_roster(peer)
        elif isinstance(message, messages.TeamChoice):
            if peer.loaded and message.slot == peer.number:
                self._assign_team(peer, message.team)
        elif peer.loaded:
            # A first choice counts also when the round began again on its way: players may
            # spawn in the warm-up.
            loadout = parse_loadout(body, peer.number)
            if loadout is not None:
                self._spawn(peer, loadout)

    def _handle_report(self, peer: _Peer, report: messages.Report) -> None:
        if isinstance(report, messages.Fall):
            factor = combat.PART_FACTORS.get(report.part)
            if factor is None or monotonic() < peer.protected_until:
                return
            lost = combat.truncated(report.damage * factor)
            if lost:
                peer.health = max(0, peer.health - lost)
                # The original server does not count such a death.
                self._broadcast(messages.fallen(peer.number, peer.health, report.part))
        elif isinstance(report, messages.LayingMine):
            if peer.held_item in explosions.MINES and peer.laying is None:
                peer.laying = peer.held
                self._broadcast(messages.laying_mine(peer.number))
                asyncio.get_running_loop().call_later(
                    explosions.MINE_LAID_AFTER, self._lay_mine, peer, peer.held, self._restarts
                )
        elif report.item in peer.items and (report.other is None or report.other in peer.items):
            # The hands count in any case, but other clients only get what real ones are known to
            # send.
            moved = {peer.items[n] for n in (report.item, report.other) if n is not None}
            fits_shoulder = moved <= combat.WEAPONS.keys() - combat.PISTOLS
            if report.end == messages.ANYWHERE and fits_shoulder:
                report = replace(report, end=messages.ON_SHOULDER)
            peer.held = report.after(messages.IN_HANDS, peer.held)
            if peer.held != peer.laying:
                peer.laying = None
            peer.shouldered = report.after(messages.ON_SHOULDER, peer.shouldered)
            if peer.loadout is not None and report.item == peer.first_object:
                peer.has_helmet &= peer.items[report.item] != peer.loadout.head_gear
            uses_shoulder = messages.ON_SHOULDER in (report.start, report.end)
            if report.is_known and (fits_shoulder or not uses_shoulder):
                self._broadcast(messages.handled(peer.number, report))
            else:
                _LOG.debug("move not shown", extra={"slot": peer.number, "move": str(report)})

    def _use_door(self, peer: _Peer, body: bytes) -> None:
        """Show everybody the use of a door, then the end of its movement."""
        door = _used_door(body, peer.number)
        if door is None:
            _LOG.debug("in-game record ignored", extra={"slot": peer.number, "body": body.hex()})
            return
        if self._spawn_points is None or door not in self._spawn_points.world.doors:
            _LOG.debug("not a door", extra={"slot": peer.number, "door": door})
            return
        if not peer.message_allowance.take():
            return
        self._used.add(door)
        _LOG.info("door used", extra={"slot": peer.number, "door": door})
        self._broadcast(body)
        asyncio.get_running_loop().call_later(
            _DOOR_MOVE_TIME, self._finish_door, door, self._restarts
        )

    def _finish_door(self, door: int, restarts: int) -> None:
        if restarts == self._restarts:  # A restart puts the doors back.
            self._broadcast(_encode_action_finished(door))

    def _relay_state(self, peer: _Peer, body: bytes, *, newest: bool = True) -> None:
        """Pass what a living player does on to everybody who knows that player."""
        if self._spawn_points is None or not peer.health or not peer.knows_life:
            return
        try:
            state = parse_client_snapshot(body, peer.number, self._spawn_points.geometry)
        except ValueError:
            _LOG.debug("snapshot ignored", extra={"slot": peer.number, "body": body.hex()})
            return
        if state is None:
            return
        if newest:
            if state.position is not None:
                peer.position = state.position
            elif state.step is not None:
                x, y, z = (a + b for a, b in zip(peer.position, state.step, strict=True))
                peer.position = (x, y, z)
            if state.stance is not None:
                peer.stance = state.stance
            if state.yaw is not None:
                peer.yaw = state.yaw
        snapshot = encode_snapshot(peer.number, state.bits, state.width)
        for other in self._loaded_peers():
            # Announcements are reliable but snapshots are not: they could overtake one.
            announced = other.announced.get(peer.number)
            if other is not peer and announced is not None and other.acked >= announced:
                self._send(other, (self._next_update(other, snapshot),))
        # Real clients report shots in reliable states only, and only those count against the
        # event allowance. A state has at most one shot.
        if not newest:
            for shot in state.shots[:1]:
                self._shoot(peer, shot)
            for throw in state.throws[:1]:
                self._throw(peer, throw)
        elif state.position is not None or state.step is not None:
            self._step_on_mine(peer)

    def _shoot(self, shooter: _Peer, shot: Shot) -> None:
        """Let a shot or a knife hurt the first living player in its way."""
        item = shooter.held_item
        weapon = None if item is None or shot.stab else combat.WEAPONS.get(item)
        blow = combat.KNIVES.get(item) if item is not None and shot.stab else None
        if (weapon is None and blow is None) or not combat.is_plausible(
            shot, shooter.position, _MAX_STAB_DISTANCE if shot.stab else _MAX_MUZZLE_DISTANCE
        ):
            return
        hits = [
            (hit, other)
            for other in self._peers.values()
            if other is not shooter
            and other.health
            and (hit := combat.trace(shot, other.position, other.stance)) is not None
        ]
        if not hits:
            return
        hit, victim = min(hits, key=lambda found: found[0].reached)
        if monotonic() < victim.protected_until:
            return
        absorbed = (
            0.0
            if self._walls is None
            else self._walls.power_lost(shot.muzzle, shot.direction, hit.reached)
        )
        if weapon is not None:
            self._hit_by_shot(shooter, victim, shot, hit, weapon.damage(hit.distance) - absorbed)
        # That anything in the way stops a knife is local policy.
        elif blow is not None and hit.reached <= combat.STAB_REACH and not absorbed:
            if hit.part.number == combat.HEAD:
                victim.has_helmet = False
            lost = combat.truncated(blow * hit.part.factor)
            victim.health = max(0, victim.health - lost)
            self._broadcast(
                messages.stabbed(victim.number, victim.health, hit.part.number, shooter.number)
            )
            self._count_death(shooter, victim)

    def _hit_by_shot(
        self, shooter: _Peer, victim: _Peer, shot: Shot, hit: combat.Hit, damage: float
    ) -> None:
        if damage <= 0:
            return
        if (
            hit.part.number == combat.HEAD
            and victim.has_helmet
            and self._random.random() < combat.HELMET_CHANCE
        ):
            victim.has_helmet = False
            lost = combat.through_helmet(damage)
        else:
            lost = combat.truncated(damage * hit.part.factor)
        if not lost:
            return
        victim.health = max(0, victim.health - lost)
        self._broadcast(
            messages.hurt(
                victim.number,
                victim.health,
                hit.part.number,
                shooter.number,
                hit.offset,
                shot.direction,
            )
        )
        self._count_death(shooter, victim)

    # --- Explosions --------------------------------------------------------

    def _throw(self, peer: _Peer, throw: Throw) -> None:
        """Let a grenade fly that the player really has."""
        bagged = peer.bagged_grenades()
        if throw.quick:
            # Which one the client takes is not known, so none leaves the list: a wrong guess
            # would make the server ignore the client's next move of that one.
            left = bagged[: len(bagged) - peer.quick_throws]
            number = left[-1] if left else None
        else:
            number = peer.held if peer.held_item in explosions.GRENADES else None
        start = Shot(throw.direction, throw.hand)
        if (
            number is None
            or peer.flying >= _MAX_FLYING
            or not combat.is_plausible(start, peer.position, _MAX_MUZZLE_DISTANCE)
        ):
            return
        explosive = explosions.GRENADES[peer.items[number]]
        if throw.quick:
            peer.quick_throws += 1
        else:
            peer.use_up(number)
        peer.flying += 1
        grenade = explosions.Grenade.thrown(explosive, throw.hand, throw.direction, throw.strength)
        now = asyncio.get_running_loop().time()
        self._fly_later(grenade, peer, self._restarts, now)

    def _fly_later(
        self, grenade: explosions.Grenade, thrower: _Peer, restarts: int, now: float
    ) -> None:
        asyncio.get_running_loop().call_at(
            now + explosions.THROW_STEP, self._fly, grenade, thrower, restarts, now
        )

    def _fly(
        self, grenade: explosions.Grenade, thrower: _Peer, restarts: int, before: float
    ) -> None:
        if (
            restarts != self._restarts
            or self._peers.get(thrower.number) is not thrower  # Nobody to name as the cause.
            or grenade.is_lost
        ):
            thrower.flying -= 1
            return
        touched = grenade.explosive.fuse is None and self._touches_player(grenade, thrower)
        if touched or grenade.advance(self._walls):
            thrower.flying -= 1
            self._explode(grenade.position, grenade.explosive, thrower)
        else:
            self._fly_later(grenade, thrower, restarts, before + explosions.THROW_STEP)

    def _touches_player(self, grenade: explosions.Grenade, thrower: _Peer) -> bool:
        """Stop a grenade without a fuse at the first player in its next step."""
        direction, length = grenade.way(explosions.THROW_STEP)
        start = Shot(direction, grenade.position)
        if self._walls is not None:
            surface = self._walls.first_surface(grenade.position, direction, length)
            length = length if surface is None else surface.distance
        reached = [
            hit.reached
            for other in self._peers.values()
            if other.health
            and (other is not thrower or grenade.age >= explosions.LEAVES_THROWER_AFTER)
            and (hit := combat.trace(start, other.position, other.stance)) is not None
            and hit.reached <= length
        ]
        if reached:
            grenade.go(direction, min(reached))
        return bool(reached)

    def _explode(self, place: Vector, explosive: explosions.Explosive, by: _Peer) -> None:
        """Hurt everybody near an explosion, the one who caused it too, and what can explode.

        Without the one who caused it, who has left, only other things explode.
        """
        near = [
            (peer, explosions.distance_squared(place, peer.position, peer.yaw, peer.held_item))
            for peer in self._peers.values()
            if peer.health and explosions.is_within(place, peer.position, explosive.radius)
        ]
        things = [
            (target, squares)
            for target in self._targets
            if (squares := target.squares(place, explosive.radius))
        ]
        reached = [
            (target, square)
            for target, squares in things
            if (square := target.nearest(self._walls, place, squares)) is not None
        ]
        doors = () if self._spawn_points is None else self._spawn_points.doors
        losses = explosions.damages(
            explosive,
            [square for _, square in (*near, *reached)],
            [
                *(square for _, squares in things for square in squares),
                *(
                    door.distance_squared(place)
                    for door in doors
                    if door.is_near(place, explosive.radius)
                ),
            ],
        )
        self._damage_targets(
            [
                (target, loss)
                for (target, _), loss in zip(reached, losses[len(near) :], strict=True)
            ],
            by,
        )
        if self._peers.get(by.number) is not by:
            return
        now = monotonic()
        for (victim, _), damage in zip(near, losses[: len(near)], strict=True):
            lost = combat.truncated(damage)
            if (
                lost <= 0
                or now < victim.protected_until
                or not explosions.is_open(self._walls, place, victim.position)
            ):
                continue
            victim.health = max(0, victim.health - lost)
            self._broadcast(messages.blown_up(victim.number, victim.health, by.number))
            self._count_death(by, victim)

    def _damage_targets(self, hits: list[tuple[explosions.Target, float]], by: _Peer) -> None:
        loop = asyncio.get_running_loop()
        for target, loss in hits:
            target.lost += loss
            if target.is_gone:
                entity = FIRST_ENTITY + target.bomb.index
                if target.is_announced:
                    self._used.add(entity)
                    self._broadcast(messages.destroyed(entity))
                loop.call_later(target.delay, self._blow_up, target, by, self._restarts)

    def _blow_up(self, target: explosions.Target, by: _Peer, restarts: int) -> None:
        """Let a destroyed tank or barrel explode; it counts for the one who destroyed it."""
        if restarts == self._restarts:
            self._explode(target.bomb.position, target.explosive, by)

    def _mine_body(self, mine: explosions.Mine) -> bytes:
        geometry = (self._spawn_points or AFRICA1).geometry
        return messages.mine_laid(
            mine.number, mine.owner, mine.item, mine.position, mine.normal, geometry
        )

    def _lay_mine(self, peer: _Peer, number: int | None, restarts: int) -> None:
        """Put the mine from the player's hands on the ground."""
        if (
            restarts != self._restarts
            or self._peers.get(peer.number) is not peer
            or not peer.health
            or number is None
            or not number == peer.laying == peer.held
            or self._spawn_points is None
        ):
            return
        peer.laying = None
        position, normal = explosions.mine_place(self._walls, peer.position, peer.yaw)
        geometry = self._spawn_points.geometry
        if not geometry.holds(*geometry.quantize(position)) or len(self._mines) >= _MAX_MINES:
            return
        mine = explosions.Mine(
            self._next_mine,
            peer.number,
            peer.items[number],
            position,
            normal,
            monotonic() + explosions.MINE_ARMED_AFTER,
        )
        self._next_mine = (self._next_mine + 1) % _MINE_NUMBERS
        peer.use_up(number)
        self._mines.append((mine, peer))
        self._broadcast(self._mine_body(mine))

    def _step_on_mine(self, peer: _Peer) -> None:
        now = monotonic()
        for entry in self._mines:
            mine, owner = entry
            if (
                mine.item == explosions.PLAYER_MINE
                and owner is not peer
                and now >= mine.armed_at
                and mine.is_touched(peer.position)
            ):
                self._mines.remove(entry)
                self._broadcast(messages.mine_gone(mine.number))
                self._explode(mine.blast, explosions.MINE, owner)
                return

    def _count_death(self, shooter: _Peer, victim: _Peer) -> None:
        if not victim.health and self._phase is _Phase.PLAYING:
            rank = shooter.score.rank
            victim.score.deaths += 1
            if shooter is victim:
                victim.score.points -= 1
            else:
                shooter.score.kills += 1
                shooter.score.points += 1
            if shooter.score.rank != rank:
                self._broadcast(messages.promoted(shooter.number, shooter.score.rank))
            _LOG.info("player killed", extra={"slot": victim.number, "by": shooter.number})

    def _find_peer(self, number: int, addr: _Address) -> _Peer | None:
        """Return the player with this connection number.

        The original server believes the number from any address. This one also requires the IP
        address of the DirectPlay connection, so nobody else can take the player over.
        """
        peer = self._peers.get(number)
        return peer if peer is not None and peer.ip == addr[0] else None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._transport = cast("asyncio.DatagramTransport", transport)

    def datagram_received(self, data: bytes, addr: _Address) -> None:
        transport = self._transport
        if transport is None or len(data) > _MAX_DATAGRAM:
            return
        if all(peer.ip != addr[0] for peer in self._peers.values()):
            return
        try:
            if len(data) == _PROBE_SIZE:
                probe = decode_probe(data)
                prober = self._find_peer(probe.connection, addr)
                if prober is not None:
                    prober.last_seen = monotonic()  # A client that loads a map only probes.
                    if probe.probe_id % 2 == 0:
                        reply = Probe(probe.probe_id + 1, probe.tick, probe.state, prober.number)
                        transport.sendto(encode_probe(reply), addr)
                return
            decoded = decode(data)
            ack = extract_ack(decoded)
            records = parse_records(decoded)
        except ValueError:
            return
        peer = self._find_peer(extract_connection(decoded), addr)
        if peer is None:
            return
        now = monotonic()
        if not records and ack == -1:
            # A poll for record 0. A client that acknowledged it has no reason to poll again.
            if peer.acked < 0:
                peer.last_seen = now
                peer.address = addr
                if peer.record_zero is None or (
                    now - peer.record_zero_sent_at >= self._retry_interval
                ):
                    self._send_record_zero(peer, now)
            return
        if peer.record_zero is None:
            return
        peer.last_seen = now
        peer.address = addr
        ack = unwrap(ack, peer.acked)
        if peer.acked < ack <= peer.last_sent:
            peer.acked = ack
            while peer.unacked and peer.unacked[0].number <= ack:
                peer.unacked.popleft()

        accepted = []
        state: Record | None = None
        for record in records:
            if record.tag == _RELIABLE_TAG:
                # Only contiguous reliable input can advance application state.
                if unwrap(record.sequence, peer.last_received) == peer.last_received + 1:
                    peer.last_received += 1
                    accepted.append(record)
            elif record.tag == 0 and state is None:  # The client sends one per datagram.
                state = record
        if (
            state is not None
            and len(state.body) <= _MAX_STATE
            and state.other_round == peer.other_round
            and peer.is_newer_state(state.sequence)
            and peer.in_game
        ):
            self._relay_state(peer, state.body)
        if any(record.tag == _RELIABLE_TAG for record in records):
            transport.sendto(encode_ack(peer.last_received, peer.number), addr)
        for record in accepted:
            if self._peers.get(peer.number) is not peer:
                return  # Dropped because of the record before.
            old_round = record.other_round != peer.other_round
            if record.record_class != _STATE_CLASS:
                self._handle_reliable(peer, record.body, old_round=old_round)
            elif (
                not old_round
                and peer.in_game
                and len(record.body) <= _MAX_STATE
                and peer.event_allowance.take()
            ):
                # Shots, reloading and changing weapons. The original server also passes them
                # on in ordinary unreliable snapshots.
                # A repeated one can be older than the last ordinary state.
                self._relay_state(peer, record.body, newest=False)
