"""DirectPlay 8 Protocol: Reliable ([MC-DPL8R]) — frame encoding + handshake.

Implements the frame-level protocol HD2 uses for the game session (confirmed to be
standard Microsoft DirectPlay 8 — see ``docs/reverse-engineering.md`` §3.5).

Covered here (normative spec sections):

* ``CONNECT`` / ``CONNECTED`` / ``HARD_DISCONNECT`` command frames (CFRAMEs),
  16-byte header.
* ``SACK`` command frames (12-byte layout).
* ``DFRAME`` data frames (variable header + payload).
* The unsigned CONNECT→CONNECTED handshake state machine.

Not yet implemented: processing SACK acknowledgments, ``CONNECTED_SIGNED`` +
packet signing, coalesced payloads (§2.2.3), and the retry/keepalive timers (§3.1.2).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum, IntFlag, nonmember

PROTOCOL_VERSION = 0x00010006  # major 1, minor 6 (coalescence + signing support)
CFRAME = 0x80  # command frame marker only when the DATA bit is clear


class CommandFlag(IntFlag):
    """``bCommand`` bits."""

    DATA = 0x01
    RELIABLE = 0x02
    SEQUENTIAL = 0x04
    POLL = 0x08
    NEW_MSG = 0x10
    END_MSG = 0x20
    USER_1 = 0x40
    USER_2 = 0x80

    CFRAME = nonmember(CFRAME)  # legacy attribute, not a USER_2 enum alias


class ControlFlag(IntFlag):
    """``bControl`` bits confirmed from the original game capture."""

    RETRY = 0x01
    KEEPALIVE_OR_CORRELATE = 0x02  # keepalive (v>=1.5) / ACK request (v<1.5)
    COALESCE = 0x04
    END_STREAM = 0x08
    SACK1 = 0x10  # low 32 bits of SACK mask present
    SACK2 = 0x20  # high 32 bits of SACK mask present
    SEND1 = 0x40  # low 32 bits of cancel-send mask present
    SEND2 = 0x80  # high 32 bits of cancel-send mask present


class ExOpCode(IntEnum):
    """CFRAME extended opcodes (second byte)."""

    CONNECT = 0x01
    CONNECTED = 0x02
    CONNECTED_SIGNED = 0x03
    HARD_DISCONNECT = 0x04
    SACK = 0x06


@dataclass(frozen=True)
class CFrame:
    """A 16-byte command frame (CONNECT/CONNECTED/HARD_DISCONNECT)."""

    opcode: int  # ExOpCode
    msg_id: int
    response_id: int
    session_id: int
    timestamp: int
    version: int = PROTOCOL_VERSION
    poll: bool = True

    def encode(self) -> bytes:
        command = CFRAME | CommandFlag.POLL if self.poll else CFRAME
        return struct.pack(
            "<BBBBIII",
            command,
            self.opcode,
            self.msg_id & 0xFF,
            self.response_id & 0xFF,
            self.version,
            self.session_id,
            self.timestamp,
        )

    @classmethod
    def decode(cls, data: bytes) -> CFrame:
        if len(data) < 16:
            raise ValueError("CFRAME too short")
        command, opcode, msg_id, response_id, version, session_id, timestamp = struct.unpack(
            "<BBBBIII", data[:16]
        )
        if not (command & CFRAME) or command & CommandFlag.DATA:
            raise ValueError("Invalid CFRAME command")
        return cls(
            opcode=opcode,
            msg_id=msg_id,
            response_id=response_id,
            session_id=session_id,
            timestamp=timestamp,
            version=version,
            poll=bool(command & CommandFlag.POLL),
        )


_SACK_HEADER = struct.Struct("<6B2xI")


@dataclass(frozen=True)
class SackFrame:
    """The 12-byte selective acknowledgment command frame."""

    opcode: int
    flags: int
    retry: int
    nseq: int
    nrcv: int
    timestamp: int

    def encode(self) -> bytes:
        if self.opcode != ExOpCode.SACK:
            raise ValueError("Invalid SACK opcode")
        return _SACK_HEADER.pack(
            CFRAME, self.opcode, self.flags, self.retry, self.nseq, self.nrcv, self.timestamp
        )

    @classmethod
    def decode(cls, data: bytes) -> SackFrame:
        if len(data) != _SACK_HEADER.size:
            raise ValueError("Invalid SACK frame length")
        command, opcode, flags, retry, nseq, nrcv, timestamp = _SACK_HEADER.unpack(data)
        if command != CFRAME or opcode != ExOpCode.SACK:
            raise ValueError("Invalid SACK command or opcode")
        return cls(
            opcode=opcode, flags=flags, retry=retry, nseq=nseq, nrcv=nrcv, timestamp=timestamp
        )


@dataclass(frozen=True)
class DataFrame:
    """A data frame carrying application payload."""

    seq: int
    next_receive: int
    payload: bytes = b""
    command: int = CommandFlag.DATA | CommandFlag.NEW_MSG | CommandFlag.END_MSG
    control: int = 0
    sack_mask1: int = 0
    sack_mask2: int = 0
    send_mask1: int = 0
    send_mask2: int = 0
    signature: bytes = b""
    session_id: int | None = None  # present on KeepAlive frames

    def encode(self) -> bytes:
        command = self.command | CommandFlag.DATA
        control = self.control
        out = bytearray(
            struct.pack("<BBBB", command, control, self.seq & 0xFF, self.next_receive & 0xFF)
        )
        if control & ControlFlag.SACK1:
            out += struct.pack("<I", self.sack_mask1)
        if control & ControlFlag.SACK2:
            out += struct.pack("<I", self.sack_mask2)
        if control & ControlFlag.SEND1:
            out += struct.pack("<I", self.send_mask1)
        if control & ControlFlag.SEND2:
            out += struct.pack("<I", self.send_mask2)
        if self.signature:
            out += self.signature  # 8 bytes, present when signing is enabled
        if self.session_id is not None:
            out += struct.pack("<I", self.session_id)
        out += self.payload
        return bytes(out)

    @classmethod
    def decode(cls, data: bytes) -> DataFrame:
        if len(data) < 4:
            raise ValueError("DFRAME too short")
        command, control, seq, next_receive = struct.unpack_from("<BBBB", data, 0)
        offset = 4
        sack_mask1 = sack_mask2 = send_mask1 = send_mask2 = 0
        if control & ControlFlag.SACK1:
            (sack_mask1,) = struct.unpack_from("<I", data, offset)
            offset += 4
        if control & ControlFlag.SACK2:
            (sack_mask2,) = struct.unpack_from("<I", data, offset)
            offset += 4
        if control & ControlFlag.SEND1:
            (send_mask1,) = struct.unpack_from("<I", data, offset)
            offset += 4
        if control & ControlFlag.SEND2:
            (send_mask2,) = struct.unpack_from("<I", data, offset)
            offset += 4
        # Signature (8 bytes) presence is connection-state dependent, not derivable
        # from this frame alone; callers that negotiated signing must strip it first.
        session_id = None
        if control & ControlFlag.KEEPALIVE_OR_CORRELATE:
            if len(data) < offset + 4:
                raise ValueError("DFRAME missing keepalive session ID")
            (session_id,) = struct.unpack_from("<I", data, offset)
            offset += 4
        payload = data[offset:]
        return cls(
            seq=seq,
            next_receive=next_receive,
            payload=payload,
            command=command,
            control=control,
            sack_mask1=sack_mask1,
            sack_mask2=sack_mask2,
            send_mask1=send_mask1,
            send_mask2=send_mask2,
            session_id=session_id,
        )


@dataclass
class ReliableConnection:
    """Unsigned CONNECT→CONNECTED handshake state for one side of a connection."""

    session_id: int
    state: str = "idle"
    next_send: int = 0
    next_receive: int = 0
    msg_id: int = 0

    def connect(self, timestamp: int) -> bytes:
        """As connector: emit the CONNECT packet and move to ``connecting``."""
        self.state = "connecting"
        return CFrame(
            opcode=ExOpCode.CONNECT,
            msg_id=self.msg_id,
            response_id=0,
            session_id=self.session_id,
            timestamp=timestamp,
            poll=True,
        ).encode()

    def handle(self, data: bytes, timestamp: int) -> bytes | None:
        """Process an inbound frame; returns an outbound frame or ``None``."""
        if not data:
            return None
        command = data[0]
        if command & CommandFlag.DATA:
            return self._handle_dframe(data)
        if command & CFRAME:
            if len(data) >= 2 and data[1] == ExOpCode.SACK:
                # Validate the frame; handshake state does not consume SACKs.
                SackFrame.decode(data)
                return None
            return self._handle_cframe(CFrame.decode(data), timestamp)
        return None

    def _handle_cframe(self, frame: CFrame, timestamp: int) -> bytes | None:
        if frame.session_id != self.session_id:
            return None
        if frame.opcode == ExOpCode.CONNECT and self.state == "idle":
            # Listener: accept with CONNECTED (poll set).
            self.state = "connected"
            return CFrame(
                opcode=ExOpCode.CONNECTED,
                msg_id=self.msg_id,
                response_id=frame.msg_id,
                session_id=self.session_id,
                timestamp=timestamp,
                poll=True,
            ).encode()
        if frame.opcode == ExOpCode.CONNECTED and self.state == "connecting":
            # Connector: confirm with a final CONNECTED (poll NOT set).
            self.state = "connected"
            return CFrame(
                opcode=ExOpCode.CONNECTED,
                msg_id=self.msg_id,
                response_id=frame.msg_id,
                session_id=self.session_id,
                timestamp=timestamp,
                poll=False,
            ).encode()
        if frame.opcode == ExOpCode.HARD_DISCONNECT:
            self.state = "disconnected"
            return None
        return None

    def _handle_dframe(self, data: bytes) -> bytes | None:
        frame = DataFrame.decode(data)
        if frame.next_receive != self.next_send:
            return None
        self.next_receive = frame.seq + 1
        return None
