"""HD2's UDP game-session transport, separate from the DirectPlay 8 handshake."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from math import isfinite
from struct import Struct
from time import monotonic
from typing import cast

from hd2server.net.loadout import Loadout, parse_loadout
from hd2server.net.replay_records import CAPTURED_DPNID as _CAPTURED_DPNID
from hd2server.net.replay_records import JOIN_BODIES as _JOIN_BODIES
from hd2server.net.replay_records import JOIN_DPNID_BIT as _JOIN_DPNID_BIT
from hd2server.net.replay_records import JOIN_UPDATE_SEQUENCES as _JOIN_UPDATE_SEQUENCES
from hd2server.net.replay_records import PERIODIC_CNT as _PERIODIC_CNT
from hd2server.net.replay_records import PERIODIC_CONST as _PERIODIC_CONST
from hd2server.net.replay_records import PERIODIC_RECORD_TYPE as _PERIODIC_RECORD_TYPE
from hd2server.net.replay_records import PERIODIC_TAIL as _PERIODIC_TAIL
from hd2server.net.replay_records import POSITION_BITS as _POSITION_BITS
from hd2server.net.replay_records import RECORD_SIX_UPDATE as _RECORD_SIX_UPDATE
from hd2server.net.replay_records import RECORD_ZERO as _RECORD_ZERO
from hd2server.net.replay_records import SMALL_UPDATE as _SMALL_UPDATE
from hd2server.net.replay_records import SPAWN_DPNID_BIT as _SPAWN_DPNID_BIT
from hd2server.net.replay_records import SPAWN_LOADOUT_BIT as _SPAWN_LOADOUT_BIT
from hd2server.net.replay_records import SPAWN_SEQUENCE as _SPAWN_SEQUENCE
from hd2server.net.replay_records import SPAWN_TAIL_BITS as _SPAWN_TAIL_BITS
from hd2server.net.replay_records import SPAWN_TRANSFORM_BIT as _SPAWN_TRANSFORM_BIT
from hd2server.net.replay_records import SPAWN_TRANSFORMS as _SPAWN_TRANSFORMS
from hd2server.net.replay_records import TRANSFORM_BITS as _TRANSFORM_BITS
from hd2server.net.replay_records import UPDATE_TRANSFORM_BIT as _UPDATE_TRANSFORM_BIT

_ACK_RECORD_CLASS = 1
_HEADER_SIZE = 12
_ACK_BASE = 0x400000
_CHECKSUM_MASK = 0xFFFFFF
# Decoded bytes 4-7 of the 12-byte header (after the class byte). Meaning
# [UNKNOWN]; confirmed constant across all captured frames.
_ACK_MAGIC = bytes.fromhex("00ffff3f")
_RECORD_HEADER_SIZE = 6
_RECORD_MARKER = 0x40
_RELIABLE_TAG = 2
_PROBE_SIZE = 11
_PROBE_PREFIX = b"\x02\x00"
_PROBE_KEY = bytes.fromhex("fd4217cd")

# Decoded 12-byte datagram envelope: checksum + class + magic + ack(LE24) + count.
_HEADER = Struct("<3sB4s3sB")
# Decoded 6-byte record header: length/tag + class + sequence + marker.
_RECORD_HEADER = Struct("<HBHB")
# Decoded probe fields at offset 5: probe id + tick + state.
_PROBE_FIELDS = Struct("<BIB")

type _Address = tuple[str, int] | tuple[str, int, int, int]

# Derived periodic-record and liveness constants. The verbatim record bytes live
# in hd2server.net.replay_records (with provenance and confidence labels); the two
# clock-like fields below advance by _PERIODIC_STEP each tick and are not
# established as the HUD round clock.
_PERIODIC_X0 = 40050
_PERIODIC_Y0 = 45100
_PERIODIC_STEP = 2500
_PERIODIC_INTERVAL = 5.0  # seconds; the client flags a stall after ~60 s
_HEARTBEAT_INTERVAL = 0.05
_MIN_ROUND_PLAYERS = 2
_PEER_IDLE_TIMEOUT = 30.0
# Using a door (docs/reference/session-transport-31568.md, "Player action requests").
_ENTITY_MESSAGE_TYPE = 13
_ACTION_KIND = 3
_END_KIND = 24  # Ends the list of parts; alone it reports a finished action.
_USE_DOOR_ACTION = 27
# First object number of a player's equipment in the capture that records 1-6 come from.
_FIRST_ITEM_OBJECT = 43
_FIRST_WORLD_OBJECT = 32  # Smaller numbers are player slots.
_DOOR_MOVE_TIME = 0.75  # seconds; 0.71 to 0.78 in the four captured uses
# The original server repeats an unacknowledged reliable record behind a fresh update record
# (frames 214, 218 and 223). The timing here is local policy; the delay doubles up to the maximum.
_RESEND_DELAY = 0.25
_MAX_RESEND_DELAY = 2.0
# A peer that stays active but acknowledges nothing cannot recover and must not grow the queue.
_MAX_UNACKED = 256
# Slots on maps without known spawn positions; those peers stop before the spawn record.
_UNSPAWNED_SLOTS = 2
# Any address can create a peer with one datagram, so the table is bounded.
_MAX_PEERS = 64
_LOG = logging.getLogger(__name__)


class DecodeError(ValueError):
    """Raised when a game-session datagram, record or probe is malformed."""


def _xor(payload: bytes) -> bytes:
    size = len(payload)
    if size == _PROBE_SIZE:
        key = _PROBE_KEY
    elif size >= _HEADER_SIZE:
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


def encode_probe(probe: Probe) -> bytes:
    """Encode a probe or echo to its 11-byte wire form."""
    fields = _PROBE_FIELDS.pack(probe.probe_id, probe.tick, probe.state)
    return encode(b"\0" * 3 + _PROBE_PREFIX + fields)


def decode_probe(wire: bytes) -> Probe:
    """Validate and unpack an 11-byte wire probe or echo."""
    if len(wire) != _PROBE_SIZE:
        raise DecodeError("invalid probe size")
    decoded = decode(wire)
    if decoded[3:5] != _PROBE_PREFIX:
        raise DecodeError("invalid probe prefix")
    probe_id, tick, state = _PROBE_FIELDS.unpack_from(decoded, 5)
    return Probe(probe_id, tick, state)


@dataclass(frozen=True, slots=True)
class Record:
    tag: int
    record_class: int
    sequence: int
    body: bytes


def encode_record(record: Record) -> bytes:
    """Build one decoded record (six-byte header and body, no datagram envelope)."""
    if not 0 <= record.tag <= 3 or len(record.body) > 0x3FFF:
        raise DecodeError("invalid record tag or body length")
    if not 0 <= record.record_class <= 0xFF or not 0 <= record.sequence <= 0xFFFF:
        raise DecodeError("invalid record class or sequence")
    length_tag = (len(record.body) << 2) | record.tag
    return (
        _RECORD_HEADER.pack(length_tag, record.record_class, record.sequence, _RECORD_MARKER)
        + record.body
    )


def encode_datagram(ack: int, records: tuple[Record, ...]) -> bytes:
    """Encode a record-bearing datagram: 12-byte header, records, then wire XOR."""
    header = _HEADER.pack(
        b"\0" * 3,
        _ACK_RECORD_CLASS,
        _ACK_MAGIC,
        (ack + _ACK_BASE).to_bytes(3, "little"),
        len(records),
    )
    return encode(header + b"".join(encode_record(record) for record in records))


def _check_header(decoded: bytes) -> None:
    if len(decoded) < _HEADER_SIZE:
        raise DecodeError("invalid ACK/record header")
    _, record_class, magic, _, _ = _HEADER.unpack_from(decoded)
    if record_class != _ACK_RECORD_CLASS or magic != _ACK_MAGIC:
        raise DecodeError("invalid ACK/record header")


def extract_ack(decoded: bytes) -> int:
    """Read the ACK from a decoded ACK-only or record-bearing datagram."""
    _check_header(decoded)
    _, _, _, ack, _ = _HEADER.unpack_from(decoded)
    return int.from_bytes(ack, "little") - _ACK_BASE


def encode_ack(ack: int) -> bytes:
    """Encode an ACK-only datagram: a header that announces no records."""
    if not -1 <= ack <= _CHECKSUM_MASK - _ACK_BASE:
        raise DecodeError("ACK out of range")
    return encode_datagram(ack, ())


def parse_records(decoded: bytes) -> tuple[Record, ...]:
    """Parse all records in a decoded datagram; an ACK-only frame has none."""
    _check_header(decoded)
    _, _, _, _, count = _HEADER.unpack_from(decoded)
    records = []
    offset = _HEADER_SIZE
    for _ in range(count):
        if offset + _RECORD_HEADER_SIZE > len(decoded):
            raise DecodeError("invalid record header")
        length_tag, record_class, sequence, marker = _RECORD_HEADER.unpack_from(decoded, offset)
        if marker != _RECORD_MARKER:
            raise DecodeError("invalid record header")
        end = offset + _RECORD_HEADER_SIZE + (length_tag >> 2)
        if end > len(decoded):
            raise DecodeError("truncated record body")
        records.append(
            Record(
                length_tag & 3,
                record_class,
                sequence,
                decoded[offset + _RECORD_HEADER_SIZE : end],
            )
        )
        offset = end
    if offset != len(decoded):
        raise DecodeError("trailing bytes after game-session records")
    return tuple(records)


def _replace_bits(body: bytes, offset: int, width: int, value: int) -> bytes:
    mask = ((1 << width) - 1) << offset
    return ((int.from_bytes(body, "little") & ~mask) | (value << offset)).to_bytes(
        len(body), "little"
    )


def _used_door(body: bytes) -> int | None:
    """Return the object number if a client record asks to use a door."""
    if len(body) < 7:
        return None
    value = int.from_bytes(body, "little")
    kind = (value & 0x1F, value >> 15 & 0x1F, value >> 20 & 0x3F)
    if kind != (_ENTITY_MESSAGE_TYPE, _ACTION_KIND, _USE_DOOR_ACTION):
        return None
    door = value >> 26 & 0xFFFF
    return door if _FIRST_WORLD_OBJECT <= door < 1 << 10 else None


def _encode_action_finished(entity: int) -> bytes:
    value = _ENTITY_MESSAGE_TYPE | entity << 5 | _END_KIND << 15
    return value.to_bytes(3, "little")


@dataclass(frozen=True, slots=True)
class _Player:
    dpnid: int  # Game-session identity; not inferred from a different UDP port.
    transform: int | None  # None: the map has no known spawn position.

    def spawn_body(self, loadout: Loadout, first_object: int) -> bytes:
        """Put the identity, the position and the chosen equipment into the captured record."""
        if self.transform is None:
            raise ValueError("no spawn position is known for this map")
        body = _replace_bits(_JOIN_BODIES[-1], _SPAWN_DPNID_BIT, 32, self.dpnid)
        body = _replace_bits(body, _SPAWN_TRANSFORM_BIT, _TRANSFORM_BITS, self.transform)
        captured = int.from_bytes(body, "little")
        equipment, width = loadout.encode(first_object)
        end = _SPAWN_LOADOUT_BIT + width
        value = captured & ((1 << _SPAWN_LOADOUT_BIT) - 1) | equipment << _SPAWN_LOADOUT_BIT
        value |= captured >> (8 * len(body) - _SPAWN_TAIL_BITS) << end
        return value.to_bytes((end + _SPAWN_TAIL_BITS + 7) // 8, "little")

    def join_bodies(self, sequence: int, spawn_body: bytes = b"") -> tuple[bytes, bytes]:
        """Return the update body and the reliable body of a join step."""
        body = _JOIN_BODIES[sequence - 1]
        update = _SMALL_UPDATE
        if sequence == 1:
            body = _replace_bits(body, _JOIN_DPNID_BIT, 32, self.dpnid)
        elif sequence == _SPAWN_SEQUENCE:
            if self.transform is None:
                raise ValueError("no spawn position is known for this map")
            body = spawn_body
            update = _replace_bits(
                _RECORD_SIX_UPDATE,
                _UPDATE_TRANSFORM_BIT,
                _POSITION_BITS,
                self.transform & ((1 << _POSITION_BITS) - 1),
            )
        return update, body


@dataclass(slots=True)
class _Unacked:
    """A reliable record kept until the peer acknowledges it."""

    number: int  # Not wrapped to 16 bits, like the acknowledgement on the wire.
    record: Record
    update: bytes
    sent_at: float
    delay: float


@dataclass(slots=True)
class _Peer:
    record_zero_sent_at: float
    last_seen: float
    record_zero_acked: bool = False
    last_received: int = -1
    join_sent: int = 0
    player: _Player | None = None
    loadout: Loadout | None = None
    spawn_acked: bool = False
    periodic_ticks: int = 0
    in_game_sent: int = 0  # Reliable records sent after the spawn record.
    next_update_seq: int = 0
    unacked: deque[_Unacked] = field(default_factory=deque)


class GameSessionHost(asyncio.DatagramProtocol):
    """Serve the separate UDP game session, including peer startup and liveness."""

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
        self._peers: dict[_Address, _Peer] = {}
        self._round_started_at: float | None = None
        self._periodic_task: asyncio.Task[None] | None = None
        self._heartbeat_task: asyncio.Task[None] | None = None
        # Called after a player slot is taken and after silent peers are dropped.
        self.on_peers_changed: Callable[[], None] | None = None
        self._record_zero = _RECORD_ZERO
        self._next_object = _FIRST_ITEM_OBJECT
        self._spawn_transforms: tuple[int, ...] = _SPAWN_TRANSFORMS

    def set_map(self, record_zero: bytes, spawn_transforms: tuple[int, ...]) -> None:
        """Select the map for new peers.

        The message that moves connected clients to another map is not decoded, so the map
        can only change while nobody is connected.
        """
        if self._peers:
            raise RuntimeError("cannot change the map while peers are connected")
        self._record_zero = record_zero
        self._spawn_transforms = spawn_transforms

    @property
    def peer_count(self) -> int:
        """Number of game-transport peers, including those still joining."""
        return len(self._peers)

    @property
    def player_count(self) -> int:
        """Number of peers that hold a player slot."""
        return sum(peer.player is not None for peer in self._peers.values())

    def _evict_joining_peer(self) -> bool:
        """Drop the longest-silent peer without a player slot to make room for a new one."""
        joining = [addr for addr, peer in self._peers.items() if peer.player is None]
        if not joining:
            return False
        del self._peers[min(joining, key=lambda addr: self._peers[addr].last_seen)]
        return True

    def _peers_changed(self) -> None:
        if self.on_peers_changed is not None:
            self.on_peers_changed()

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

    def is_record_zero_acked(self, address: _Address) -> bool:
        """Return whether the given UDP peer has acknowledged our record 0."""
        peer = self._peers.get(address)
        return peer is not None and peer.record_zero_acked

    @property
    def round_elapsed(self) -> float | None:
        """Return the server-side round clock, or None while waiting for players."""
        if self._round_started_at is None:
            return None
        return monotonic() - self._round_started_at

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
        self._round_started_at = None

    def _allocate_player(self) -> _Player | None:
        occupied = {peer.player.dpnid for peer in self._peers.values() if peer.player is not None}
        slots = self._spawn_transforms or (None,) * _UNSPAWNED_SLOTS
        for slot, transform in enumerate(slots):
            dpnid = _CAPTURED_DPNID + slot
            if dpnid not in occupied:
                return _Player(dpnid, transform)
        return None

    def _update_round(self, now: float) -> None:
        if sum(peer.spawn_acked for peer in self._peers.values()) < _MIN_ROUND_PLAYERS:
            self._round_started_at = None
        elif self._round_started_at is None:
            # Local round policy only. The stock client's HUD transition is not decoded.
            self._round_started_at = now

    @staticmethod
    def _encode_periodic_body(tick: int) -> bytes:
        """Build a 37-byte clock update."""
        x = (_PERIODIC_X0 + tick * _PERIODIC_STEP) & 0xFFFFFFFF
        y = (_PERIODIC_Y0 + tick * _PERIODIC_STEP) & 0xFFFFFFFF
        return (
            _PERIODIC_RECORD_TYPE
            + b"\x00" * 6
            + _PERIODIC_CNT
            + _PERIODIC_CONST
            + x.to_bytes(4, "little")
            + y.to_bytes(4, "little")
            + b"\x00" * 15
            + _PERIODIC_TAIL
        )

    @staticmethod
    def _next_update(peer: _Peer, body: bytes = _SMALL_UPDATE) -> Record:
        sequence = peer.next_update_seq
        peer.next_update_seq = (sequence + 1) & 0xFFFF
        return Record(0, 4, sequence, body)

    def _send_reliable(
        self, peer: _Peer, addr: _Address, number: int, body: bytes, update: bytes = _SMALL_UPDATE
    ) -> None:
        """Send a reliable record and keep it for repetition until it is acknowledged."""
        record = Record(_RELIABLE_TAG, 8, number & 0xFFFF, body)
        item = _Unacked(number, record, update, monotonic(), _RESEND_DELAY)
        peer.unacked.append(item)
        self._transmit(peer, addr, item)

    def _transmit(self, peer: _Peer, addr: _Address, item: _Unacked) -> None:
        """Send a reliable record behind an update record, as every captured one is."""
        if self._transport is not None:
            records = (self._next_update(peer, item.update), item.record)
            self._transport.sendto(encode_datagram(peer.last_received, records), addr)

    def _resend_oldest(self, peer: _Peer, addr: _Address, now: float) -> None:
        """Repeat the first missing record; the peer accepts later ones only after it."""
        if not peer.unacked:
            return
        item = peer.unacked[0]
        if now - item.sent_at >= item.delay:
            item.sent_at = now
            item.delay = min(2 * item.delay, _MAX_RESEND_DELAY)
            self._transmit(peer, addr, item)
            _LOG.debug("record repeated", extra={"peer": addr, "sequence": item.number})

    def _send_in_game(self, peer: _Peer, addr: _Address, body: bytes) -> None:
        """Send the next in-game record; clock updates and replies share the sequence space."""
        if self._peers.get(addr) is peer:
            peer.in_game_sent += 1
            self._send_reliable(peer, addr, _SPAWN_SEQUENCE + peer.in_game_sent, body)

    def _handle_in_game_record(self, peer: _Peer, record: Record, addr: _Address) -> None:
        """Confirm the use of a door, then report the end of its movement."""
        door = _used_door(record.body)
        if door is None:
            _LOG.debug("in-game record ignored", extra={"peer": addr, "body": record.body.hex()})
            return
        _LOG.info("door used", extra={"peer": addr, "door": door})
        self._send_in_game(peer, addr, record.body)
        asyncio.get_running_loop().call_later(
            _DOOR_MOVE_TIME, self._send_in_game, peer, addr, _encode_action_finished(door)
        )

    async def _periodic_loop(self) -> None:
        """Send clock updates to in-game peers without skipping reliable sequences."""
        while True:
            await asyncio.sleep(self._periodic_interval)
            for addr, peer in self._peers.items():
                if peer.join_sent == _SPAWN_SEQUENCE:
                    body = self._encode_periodic_body(peer.periodic_ticks)
                    peer.periodic_ticks += 1
                    self._send_in_game(peer, addr, body)

    async def _heartbeat_loop(self) -> None:
        """Send a fast tag-0 heartbeat, repeat lost records and release slots of lost peers."""
        while True:
            await asyncio.sleep(_HEARTBEAT_INTERVAL)
            transport = self._transport
            if transport is None:
                continue
            now = monotonic()
            expired = [
                addr
                for addr, peer in self._peers.items()
                if now - peer.last_seen >= _PEER_IDLE_TIMEOUT or len(peer.unacked) > _MAX_UNACKED
            ]
            if expired:
                for addr in expired:
                    if self._peers.pop(addr).player is not None:
                        _LOG.info("player timed out", extra={"peer": addr})
                self._update_round(now)
                self._peers_changed()
            for addr, peer in self._peers.items():
                if peer.join_sent == _SPAWN_SEQUENCE:
                    records = (self._next_update(peer),)
                    transport.sendto(encode_datagram(peer.last_received, records), addr)
                self._resend_oldest(peer, addr, now)

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._transport = cast("asyncio.DatagramTransport", transport)

    def datagram_received(self, data: bytes, addr: _Address) -> None:
        transport = self._transport
        if transport is None:
            return
        try:
            if len(data) == _PROBE_SIZE:
                probe = decode_probe(data)
                if probe.probe_id % 2 == 0:
                    transport.sendto(
                        encode_probe(Probe(probe.probe_id + 1, probe.tick, probe.state)), addr
                    )
                return
            decoded = decode(data)
            ack = extract_ack(decoded)
            records = parse_records(decoded)
        except ValueError:
            return

        peer = self._peers.get(addr)
        now = monotonic()
        # An acknowledged peer has no reason to poll again: this is a restarted client on the
        # same address, and its polls must not keep the stale session alive.
        if peer is not None and (records or ack != -1 or not peer.record_zero_acked):
            peer.last_seen = now
        if not records and ack == -1:
            if peer is None:
                if len(self._peers) >= _MAX_PEERS and not self._evict_joining_peer():
                    return
                if not self._peers:
                    self._next_object = _FIRST_ITEM_OBJECT
                transport.sendto(self._record_zero, addr)
                self._peers[addr] = _Peer(record_zero_sent_at=now, last_seen=now)
                _LOG.debug("peer connecting", extra={"peer": addr})
            elif (
                not peer.record_zero_acked
                and now - peer.record_zero_sent_at >= self._retry_interval
            ):
                # Retry on client polls only, not on an unsolicited periodic timer.
                transport.sendto(self._record_zero, addr)
                peer.record_zero_sent_at = now
            return
        if peer is None:
            return
        if 0 <= ack <= peer.join_sent + peer.in_game_sent:
            peer.record_zero_acked = True
            while peer.unacked and peer.unacked[0].number <= ack:
                peer.unacked.popleft()

        # Only contiguous reliable input can advance application state.
        has_reliable = False
        for record in records:
            if record.tag == _RELIABLE_TAG:
                has_reliable = True
                if record.sequence == (peer.last_received + 1) & 0xFFFF:
                    peer.last_received = record.sequence
                    if peer.join_sent < _SPAWN_SEQUENCE:
                        loadout = parse_loadout(record.body)
                        if loadout is not None:
                            peer.loadout = loadout
                    elif peer.spawn_acked:
                        self._handle_in_game_record(peer, record, addr)
        if has_reliable:
            transport.sendto(encode_ack(peer.last_received), addr)

        sent = peer.join_sent
        if sent == _SPAWN_SEQUENCE:
            if not peer.spawn_acked and sent <= ack <= sent + peer.in_game_sent:
                peer.spawn_acked = True
                _LOG.info("player spawned", extra={"peer": addr})
                self._update_round(now)
            return
        if ack != sent or (sent == 0 and peer.last_received < 0):
            return
        if sent == _SPAWN_SEQUENCE - 1 and (peer.loadout is None or not self._spawn_transforms):
            return
        if peer.player is None:
            peer.player = self._allocate_player()
            if peer.player is not None:
                _LOG.info("player joined", extra={"peer": addr, "dpnid": peer.player.dpnid})
                self._peers_changed()
        if peer.player is not None:
            peer.join_sent = sent + 1
            spawn_body = b""
            if peer.join_sent == _SPAWN_SEQUENCE and peer.loadout is not None:
                spawn_body = peer.player.spawn_body(peer.loadout, self._next_object)
                self._next_object += peer.loadout.object_count
                _LOG.info(
                    "player equipped",
                    extra={"peer": addr, "preset": peer.loadout.preset.decode("latin-1")},
                )
            update, body = peer.player.join_bodies(peer.join_sent, spawn_body)
            # The captured numbering, unless repeated records already went past it.
            peer.next_update_seq = max(
                peer.next_update_seq, _JOIN_UPDATE_SEQUENCES[peer.join_sent - 1]
            )
            self._send_reliable(peer, addr, peer.join_sent, body, update)
