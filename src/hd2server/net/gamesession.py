"""HD2's UDP game-session transport, separate from the DirectPlay 8 handshake."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from math import isfinite
from time import monotonic
from typing import cast

_ACK_RECORD_CLASS = 1
_HEADER_SIZE = 12
_ACK_BASE = 0x400000
_CHECKSUM_MASK = 0xFFFFFF
_ACK_PREFIX = bytes.fromhex("0100ffff3f")
_ACK_TERMINATOR = 0xCD  # Decoded value of the literal 00 at wire offset 11.
_RECORD_HEADER_SIZE = 6
_RECORD_MARKER = 0x40
_RELIABLE_TAG = 2
_PROBE_SIZE = 11
_PROBE_PREFIX = b"\x02\x00"
_PROBE_KEY = bytes.fromhex("fd4217cd")

type _Address = tuple[str, int] | tuple[str, int, int, int]

# Verbatim UDP payload from frame 190 of captures/hd2_v4_loopback.pcapng:
# reliable record 0, containing the Africa1 deathmatch configuration.
_RECORD_ZERO = bytes.fromhex(
    "153b36cc4dade8f2b2ad28ccc3551fcd4d1203cd4d5257a1089815cd4d5217cd4d5697cf4d5277cd"
    "0d53b7cd6d5217cd4d5217cded5297c16d5237cd6d5237cd4d5277cdadad28cd4d5237cd0d5417cd"
    "cd773705017c7ae161543705017c7ae161b4bcc043b2e832b24df73212769f4060ff9bc1a9fed900"
    "e01e59c909761fe2205cf361839fba81035653e9c5df3a60c15e7303605fb981035653e9457d7ac3"
    "299c3ac0e31e59c909769f4060ff9bc1097cda41e0fe3a01005653e9457d7ac3097cda41e0fe3a01"
    "005653e9c5df3a60c15e1360619e39c2a9fed900e01e59c909761fe2205c1360619e39c2a9fed900"
    "e01e59c909769f4060ff9bc1693e79e3e1dc9ac3a9fed900e01e59c909761fe2205c33a1237cbb43"
    "c05cf361839fba810356178d4b52378d6c52378d0c52374d2f52378dcc52374def52378d8c52374d"
    "af52374d4f53374d6f53372d1253374d2f53374dcf53374def53374d8f53374daf53374d4f50374d"
    "6f50374d0f50374d2f50374dcf50374def50374d8f50374daf50378d4c51374d6f51374d0f51374d"
    "cf51374def51374daf51374def54372d9254b72d5255372d7255372dd255b72df255b72d9255b72d"
    "b255b72d925a572d725e372d325e372d125c37edad5c37edcd5d37ed2d4337edcd4337eded4337ed"
    "ad4337eded4137edcd4e372d72d2bda1c35c573001"
)

# Reliable record bodies and the small update that follow record 0 in the
# original server flow (frames 214/232/356 of hd2_v4_loopback.pcapng).
_RECORD_ONE = bytes.fromhex(
    "b40200006080ea33630455d91c1dc0ffffff3f0000000000000060f51f00001811111191"
    "0000b00300b00500b00700b00900b00b00b00d00b04b00b0ffff810e00b01100b01300b0"
    "1500b01700b01900b04d00b0ffff6b00c07600c07e00c08600c08e00c09600c03e01c0fe"
    "ff6f02009b0200bb0200db0200fb02001b03001b0500fbffbf0c006c0d00ec0d006c0e00"
    "ec0e006c0f00ec1400ecffff3e00b04100b04300b04500b04700b04900b05500b032eaee"
)
_RECORD_TWO = bytes.fromhex("d401000000f9c0")
_RECORD_THREE = bytes.fromhex("140100002024560700c09108000000000000000000000000000000000055")
_SMALL_UPDATE = bytes.fromhex("febb")
_RECORD_FOUR = bytes.fromhex("140100002064f20700002e09000000000000000000000000000000000055")
_RECORD_FIVE = bytes.fromhex("1401000020a48e080040ca09000000000000000000000000000000000055")
_RECORD_SIX = bytes.fromhex(
    "4d05000012d79639567dff005095cdd101a83e334628bda1b981a04cb5a5d1a1e5a5801cb195"
    "cd89e50108f81f0056008a00025800e40002feffffff01feffffff015a003a0002145c007800"
    "025e008c01026000020002620056010264006c000266008c010268008c01026a008c01026c00"
    "8c01026e007800020032000000def9628300000000000000000000000000000000b2c89681"
    "18000000926c65aac7e0731491410113"
)
_RECORD_SIX_UPDATE = bytes.fromhex("002c716d9963d5f79fbffef39f02f83f")

# Periodic 37-byte game-state records (type 0x0114). The recurring form here
# starts from frame 1235 (seq 8); its two clock-like fields advance by 2500.
# Neither field has been established as the round clock shown on the HUD.
_PERIODIC_RECORD_TYPE = b"\x14\x01"
_PERIODIC_CNT = b"\x00\x08"  # big-endian 2-byte field, byte-exact from the capture
_PERIODIC_CONST = b"\x00\x42"
_PERIODIC_X0 = 40050
_PERIODIC_Y0 = 45100
_PERIODIC_STEP = 2500
_PERIODIC_TAIL = bytes.fromhex("8074")
_PERIODIC_INTERVAL = 5.0  # seconds; the client flags a stall after ~60 s

# Fast heartbeat: a 2-byte tag-0 update (body fe76) sent every ~50 ms. The
# client treats its absence as a connection problem, independent of the
# reliable tick records. Byte-exact from frame 215 of hd2_v4_loopback.pcapng.
_HEARTBEAT_BODY = bytes.fromhex("fe76")
_HEARTBEAT_INTERVAL = 0.05
# Record bodies are LSB-first. These unaligned DPNIDs both match DirectPlay
# frame 185. Preserve the observed ID in slot zero for byte-exact compatibility.
_CAPTURED_DPNID = 0x118CCFAA
_JOIN_DPNID_BIT = 46
_SPAWN_DPNID_BIT = 138
_SPAWN_TRANSFORM_BIT = 32
_UPDATE_TRANSFORM_BIT = 12
_TRANSFORM_BITS = 56
# Africa1: original spawn (frame 951) and a distinct stationary position
# observed in the original player's updates (e.g. frames 7516 and 19984).
_SPAWN_TRANSFORMS = (0xFF7D563996D712, 0xFF7866345AC3BE)
_JOIN_BODIES = (_RECORD_ONE, _RECORD_TWO, _RECORD_THREE, _RECORD_FOUR, _RECORD_FIVE, _RECORD_SIX)
_JOIN_UPDATE_SEQUENCES = (0, 12, 70, 170, 270, 352)
_SPAWN_SEQUENCE = len(_JOIN_BODIES)
_MIN_ROUND_PLAYERS = 2
_PEER_IDLE_TIMEOUT = 30.0


def _xor(payload: bytes) -> bytes:
    size = len(payload)
    if size == _PROBE_SIZE:
        key = _PROBE_KEY
    elif size >= _HEADER_SIZE:
        x = 8 * (size - _HEADER_SIZE) + 5
        key = bytes((x & 0xFF, ((0xBC - (x >> 8)) ^ 0xFF) & 0xFF, 0x17, 0xCD))
    else:
        raise ValueError("game-session datagram is too short")
    return payload[:3] + bytes(payload[i] ^ key[i % 4] for i in range(3, size))


def _checksum(decoded: bytes) -> bytes:
    total = sum(int.from_bytes(decoded[i : i + 4], "little") for i in range(3, len(decoded) - 3, 4))
    return (total & _CHECKSUM_MASK).to_bytes(3, "little")


def decode(wire: bytes) -> bytes:
    """Undo the wire XOR, retaining the validated checksum at offsets 0–2."""
    decoded = _xor(wire)
    if decoded[:3] != _checksum(decoded):
        raise ValueError("invalid game-session checksum")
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
    fields = bytes((probe.probe_id,)) + probe.tick.to_bytes(4, "little") + bytes((probe.state,))
    return encode(b"\0" * 3 + _PROBE_PREFIX + fields)


def decode_probe(wire: bytes) -> Probe:
    """Validate and unpack an 11-byte wire probe or echo."""
    if len(wire) != _PROBE_SIZE:
        raise ValueError("invalid probe size")
    decoded = decode(wire)
    if decoded[3:5] != _PROBE_PREFIX:
        raise ValueError("invalid probe prefix")
    return Probe(decoded[5], int.from_bytes(decoded[6:10], "little"), decoded[10])


@dataclass(frozen=True, slots=True)
class Record:
    tag: int
    record_class: int
    sequence: int
    body: bytes


def encode_record(record: Record) -> bytes:
    """Build one decoded record (six-byte header and body, no datagram envelope)."""
    if not 0 <= record.tag <= 3 or len(record.body) > 0x3FFF:
        raise ValueError("invalid record tag or body length")
    length_tag = (len(record.body) << 2) | record.tag
    return (
        length_tag.to_bytes(2, "little")
        + bytes((record.record_class,))
        + record.sequence.to_bytes(2, "little")
        + bytes((_RECORD_MARKER,))
        + record.body
    )


def encode_datagram(ack: int, records: tuple[Record, ...]) -> bytes:
    """Encode a record-bearing datagram: 12-byte header, records, then wire XOR."""
    body = (
        b"\0" * 3 + _ACK_PREFIX + (ack + _ACK_BASE).to_bytes(3, "little") + bytes((len(records),))
    )
    for record in records:
        body += encode_record(record)
    return encode(body)


def _check_header(decoded: bytes) -> None:
    if len(decoded) < _HEADER_SIZE or decoded[3] != _ACK_RECORD_CLASS:
        raise ValueError("invalid ACK/record header")


def extract_ack(decoded: bytes) -> int:
    """Read the ACK from a decoded ACK-only or record-bearing datagram."""
    _check_header(decoded)
    return int.from_bytes(decoded[8:11], "little") - _ACK_BASE


def encode_ack(ack: int) -> bytes:
    """Encode an ACK-only datagram, including its literal wire terminator."""
    if not -1 <= ack <= _CHECKSUM_MASK - _ACK_BASE:
        raise ValueError("ACK out of range")
    return encode(
        b"\0" * 3
        + _ACK_PREFIX
        + (ack + _ACK_BASE).to_bytes(3, "little")
        + bytes((_ACK_TERMINATOR,))
    )


def parse_records(decoded: bytes) -> tuple[Record, ...]:
    """Parse all records in a decoded datagram; an ACK-only frame has none."""
    _check_header(decoded)
    if len(decoded) == _HEADER_SIZE:
        if decoded[11] != _ACK_TERMINATOR:
            raise ValueError("invalid ACK terminator")
        return ()

    records = []
    offset = _HEADER_SIZE
    for _ in range(decoded[11]):
        body_start = offset + _RECORD_HEADER_SIZE
        if body_start > len(decoded) or decoded[offset + 5] != _RECORD_MARKER:
            raise ValueError("invalid record header")
        length_tag = int.from_bytes(decoded[offset : offset + 2], "little")
        end = body_start + (length_tag >> 2)
        if end > len(decoded):
            raise ValueError("truncated record body")
        records.append(
            Record(
                length_tag & 3,
                decoded[offset + 2],
                int.from_bytes(decoded[offset + 3 : offset + 5], "little"),
                decoded[body_start:end],
            )
        )
        offset = end
    if offset != len(decoded):
        raise ValueError("trailing bytes after game-session records")
    return tuple(records)


def _replace_bits(body: bytes, offset: int, width: int, value: int) -> bytes:
    mask = ((1 << width) - 1) << offset
    return ((int.from_bytes(body, "little") & ~mask) | (value << offset)).to_bytes(
        len(body), "little"
    )


def _selected_preset(body: bytes) -> bytes | None:
    # The first NUL-terminated preset name starts at bit 69. The rest of the
    # request is a variable-length loadout, not a byte-aligned team number.
    if len(body) < 10 or body[:4] != b"\x14\x00\x00\x00":
        return None
    shifted = (int.from_bytes(body[8:], "little") >> 5).to_bytes(len(body) - 8, "little")
    name, separator, _ = shifted[:-1].partition(b"\0")  # Drop the partial last byte.
    return name if separator and name else None


@dataclass(frozen=True, slots=True)
class _Player:
    dpnid: int  # Game-session identity; not inferred from a different UDP port.
    transform: int

    def join_records(self, sequence: int) -> tuple[Record, Record]:
        body = _JOIN_BODIES[sequence - 1]
        update = _SMALL_UPDATE
        if sequence == 1:
            body = _replace_bits(body, _JOIN_DPNID_BIT, 32, self.dpnid)
        elif sequence == _SPAWN_SEQUENCE:
            body = _replace_bits(body, _SPAWN_DPNID_BIT, 32, self.dpnid)
            body = _replace_bits(body, _SPAWN_TRANSFORM_BIT, _TRANSFORM_BITS, self.transform)
            update = _replace_bits(
                _RECORD_SIX_UPDATE, _UPDATE_TRANSFORM_BIT, _TRANSFORM_BITS, self.transform
            )
        return (
            Record(0, 4, _JOIN_UPDATE_SEQUENCES[sequence - 1], update),
            Record(2, 8, sequence, body),
        )


@dataclass(slots=True)
class _Peer:
    record_zero_sent_at: float
    last_seen: float
    record_zero_acked: bool = False
    last_received: int = -1
    join_sent: int = 0
    player: _Player | None = None
    preset: bytes | None = None
    spawn_acked: bool = False
    periodic_ticks: int = 0
    next_heartbeat_seq: int = _JOIN_UPDATE_SEQUENCES[-1] + 1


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
        for slot, transform in enumerate(_SPAWN_TRANSFORMS):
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
    def _encode_periodic_record(tick: int) -> Record:
        """Build a 37-byte clock update in the peer's own sequence space."""
        x = (_PERIODIC_X0 + tick * _PERIODIC_STEP) & 0xFFFFFFFF
        y = (_PERIODIC_Y0 + tick * _PERIODIC_STEP) & 0xFFFFFFFF
        body = (
            _PERIODIC_RECORD_TYPE
            + b"\x00" * 6
            + _PERIODIC_CNT
            + _PERIODIC_CONST
            + x.to_bytes(4, "little")
            + y.to_bytes(4, "little")
            + b"\x00" * 15
            + _PERIODIC_TAIL
        )
        return Record(2, 8, (_SPAWN_SEQUENCE + 1 + tick) & 0xFFFF, body)

    async def _periodic_loop(self) -> None:
        """Send clock updates to in-game peers without skipping reliable sequences."""
        while True:
            await asyncio.sleep(self._periodic_interval)
            transport = self._transport
            if transport is None:
                continue
            for addr, peer in self._peers.items():
                if peer.join_sent == _SPAWN_SEQUENCE:
                    record = self._encode_periodic_record(peer.periodic_ticks)
                    peer.periodic_ticks += 1
                    transport.sendto(encode_datagram(peer.last_received, (record,)), addr)

    async def _heartbeat_loop(self) -> None:
        """Send a fast tag-0 heartbeat and release slots for silent peers."""
        while True:
            await asyncio.sleep(_HEARTBEAT_INTERVAL)
            transport = self._transport
            if transport is None:
                continue
            now = monotonic()
            for addr, peer in list(self._peers.items()):
                if now - peer.last_seen >= _PEER_IDLE_TIMEOUT:
                    del self._peers[addr]
                    self._update_round(now)
                elif peer.join_sent == _SPAWN_SEQUENCE:
                    seq = peer.next_heartbeat_seq
                    peer.next_heartbeat_seq = (seq + 1) & 0xFFFF
                    transport.sendto(
                        encode_datagram(peer.last_received, (Record(0, 4, seq, _HEARTBEAT_BODY),)),
                        addr,
                    )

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
        if peer is not None:
            peer.last_seen = now
        if not records and ack == -1:
            if peer is None:
                transport.sendto(_RECORD_ZERO, addr)
                self._peers[addr] = _Peer(record_zero_sent_at=now, last_seen=now)
            elif (
                not peer.record_zero_acked
                and now - peer.record_zero_sent_at >= self._retry_interval
            ):
                # Retry on client polls only, not on an unsolicited periodic timer.
                transport.sendto(_RECORD_ZERO, addr)
                peer.record_zero_sent_at = now
            return
        if peer is None:
            return
        if 0 <= ack <= peer.join_sent + peer.periodic_ticks:
            peer.record_zero_acked = True

        # Only contiguous reliable input can advance application state.
        has_reliable = False
        for record in records:
            if record.tag == _RELIABLE_TAG:
                has_reliable = True
                if record.sequence == (peer.last_received + 1) & 0xFFFF:
                    peer.last_received = record.sequence
                    if peer.join_sent < _SPAWN_SEQUENCE:
                        preset = _selected_preset(record.body)
                        if preset is not None:
                            peer.preset = preset
        if has_reliable:
            transport.sendto(encode_ack(peer.last_received), addr)

        sent = peer.join_sent
        if sent == _SPAWN_SEQUENCE:
            if not peer.spawn_acked and sent <= ack <= sent + peer.periodic_ticks:
                peer.spawn_acked = True
                self._update_round(now)
            return
        if ack != sent or (sent == 0 and peer.last_received < 0):
            return
        if sent == _SPAWN_SEQUENCE - 1 and peer.preset is None:
            return
        if peer.player is None:
            peer.player = self._allocate_player()
        if peer.player is not None:
            peer.join_sent = sent + 1
            transport.sendto(
                encode_datagram(peer.last_received, peer.player.join_records(peer.join_sent)), addr
            )
