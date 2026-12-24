"""The packets of the game session: checksum, mask, records, acknowledgements and probes.

The layout is in ``docs/reference/message-fields.md``, "Envelope". What the records hold is in
``messages.py`` and ``snapshot.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from struct import Struct

# The channel of a record: player states may get lost, messages are acknowledged.
STATE_TAG, RELIABLE_TAG = 0, 2
STATE_CLASS, MESSAGE_CLASS = 4, 8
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
PROBE_SIZE = 11
_PROBE_CLASS = 2
_PROBE_REST = 0x20
# The original server splits larger datagrams. Decoded, a fragment is the checksum, 0x80 with
# the fragment's index, an LE32 packet number whose top bit marks the last fragment, and up to
# 500 bytes of the datagram without its checksum.
_FRAGMENT_FLAG = 0x80
LAST_FRAGMENT = 1 << 31
_FRAGMENT_SIZE = 500
_FRAGMENT_HEADER = Struct("<3sBI")
_MIN_SIZE = 8  # A fragment header.

# Decoded 12-byte envelope: checksum + class + connection + magic + ack(LE24) + count.
_HEADER = Struct("<3sBB3s3sB")
# Decoded 6-byte record header: tag and length, class, number and round.
_RECORD_HEADER = Struct("<HB3s")
# Decoded probe fields at offset 3: class + connection + probe id + tick + state.
_PROBE_FIELDS = Struct("<BBBIB")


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


def question(number: int, milliseconds: int, connection: int) -> Probe:
    """Ask for an answer with the same number and time.

    [CONFIRMED: static, 0x7A8AB0] One bit tells an answer, 8 are the number and 32 the time, so
    the bytes of a probe hold parts of them. The last 7 bits were always the same in recordings.
    """
    value = (number & 0xFF) << 1 | (milliseconds & 0xFFFFFFFF) << 9 | _PROBE_REST << 41
    return Probe(value & 0xFF, value >> 8 & 0xFFFFFFFF, value >> 40, connection)


def encode_probe(probe: Probe) -> bytes:
    """Encode a probe or echo to its 11-byte wire form."""
    fields = _PROBE_FIELDS.pack(
        _PROBE_CLASS, probe.connection, probe.probe_id, probe.tick, probe.state
    )
    return encode(b"\0" * 3 + fields)


def decode_probe(wire: bytes) -> Probe:
    """Validate and unpack an 11-byte wire probe or echo."""
    if len(wire) != PROBE_SIZE:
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
    return encode(build_datagram(ack, records, connection))


def build_datagram(ack: int, records: tuple[Record, ...], connection: int) -> bytes:
    """Build a decoded datagram: 12-byte header and records. ``encode`` adds the checksum."""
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
                packet | (LAST_FRAGMENT if index == len(parts) - 1 else 0),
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
