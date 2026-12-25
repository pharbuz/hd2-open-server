"""Async UDP host for DirectPlay 8 LAN discovery and the unsigned session handshake."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from math import isfinite
from secrets import randbits
from struct import Struct
from struct import error as StructError
from time import monotonic, monotonic_ns
from typing import cast
from uuid import UUID, uuid4

from hd2server.bits import BitWriter
from hd2server.directplay.core import (
    ACK_CONNECT_INFO,
    DN_MSG_INTERNAL_ACK_CONNECT_INFO,
    DN_MSG_INTERNAL_PLAYER_CONNECT_INFO,
    DPNSESSION_CLIENT_SERVER,
    ConnectInfo,
    NameTableEntry,
    SendConnectInfo,
    connect_failed,
    decode_packet_type,
)
from hd2server.directplay.reliable import (
    CFRAME,
    PROTOCOL_VERSION,
    CFrame,
    CommandFlag,
    ControlFlag,
    DataFrame,
    ExOpCode,
    ReliableConnection,
    SackFrame,
)
from hd2server.udp import Address

_LOG = logging.getLogger(__name__)

_APPLICATION_GUID = UUID("2ae5b082-cfa0-11d4-9e1d-0050fc213de6").bytes_le
_KEEPALIVE_COMMAND = (
    CommandFlag.DATA
    | CommandFlag.RELIABLE
    | CommandFlag.SEQUENTIAL
    | CommandFlag.POLL
    | CommandFlag.NEW_MSG
    | CommandFlag.END_MSG
)
_CORE_COMMAND = _KEEPALIVE_COMMAND | CommandFlag.USER_1
_SERVER_ID = 1
_SACK_RESPONSE = 0x01

_ENUM_QUERY = b"\x00\x02"
_ENUM_RESPONSE = b"\x00\x03"
_ENUM_QUERY_WITH_GUID = 0x01
_ENUM_QUERY_WITHOUT_GUID = 0x02
_ENUM_RESPONSE_HEADER = Struct("<2s2s14I16s16s")
_APPLICATION_DESC_SIZE = 0x50  # [MC-DPLHP] ApplicationDesc structure size
# A live client answers every KeepAlive poll, so several unanswered ones mean it is gone.
_CLIENT_IDLE_TIMEOUT = 30.0
_MISSED_KEEPALIVES = 4
_MAX_PLAYERS = 0  # matches the capture (0 = unspecified)
# The ApplicationData of an enumeration answer, what the client's LAN list shows: two zero bits,
# the map's name with its NUL, then the fields of _listing [CONFIRMED: static].
_LISTING = 0
_VERSION = 1, 12
_LISTED_MAX = 63
# The port that the original server names here in LAN mode, whatever its own is.
_LISTED_PORT = 31567
# Which program it is: the base game or Sabre Squadron.
BASE_GAME, SABRE_SQUADRON = 1, 2
# Why the host declines a client [CONFIRMED: static, 0x77E020]; 4 is a wrong password.
_FULL, _OTHER_VERSION = 3, 7
# The client tells its version and edition in its connect data: 84 bytes, three numbers from 20 on.
_CONNECT_DATA_SIZE = 0x54
_CONNECT_VERSION = Struct("<20x3I")


@dataclass(slots=True)
class _Client:
    connection: ReliableConnection
    player_id: int  # Assigned by the host.
    last_seen: float
    connect_info: bytes = b""  # The Core reply, repeated if the client asks again.


def _listing(
    map_name: str, players: int, capacity: int, style: int = 0, edition: int = BASE_GAME
) -> bytes:
    """Return the application data of an enumeration answer."""
    if (players, capacity) == (0, 16):
        # The client shows exactly this pair as "0 / 33" and refuses to join, also with the
        # original server.
        capacity = 15
    major, minor = _VERSION
    writer = BitWriter()
    writer.add(_LISTING, 2)
    writer.text(map_name.encode("cp1250", "replace"))
    for value, width in (
        (minor, 8),
        (major, 8),
        (style, 3),
        (1, 1),  # A dedicated server.
        (min(capacity, _LISTED_MAX), 6),
        (min(players, _LISTED_MAX), 6),
        (0, 1),  # No password.
        (_LISTED_PORT, 16),
        (0, 1),  # No voice chat.
        (edition, 2),
    ):
        writer.add(value, width)
    return writer.to_bytes() + b"\0"  # The original sends one byte more than it fills.


class DP8Host(asyncio.DatagramProtocol):
    """Listen for DP8 discovery and session handshakes on the same UDP socket."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 31567,
        *,
        session_name: str = "HD2 Server",
        keepalive_interval: float = 3.0,
    ) -> None:
        if not isfinite(keepalive_interval) or keepalive_interval <= 0:
            raise ValueError("keepalive_interval must be finite and positive")
        self._bind_address = (host, port)
        self._session_name = session_name
        self._instance_guid = uuid4().bytes_le
        self._keepalive_interval = keepalive_interval
        self._clients: dict[Address, _Client] = {}
        self._transport: asyncio.DatagramTransport | None = None
        self._keepalive_timer: asyncio.TimerHandle | None = None
        # The game session: admits a named client (name, DPNID, IP address) and returns its
        # connection number, or None when it is full; and learns that a client is gone.
        self.admit: Callable[[str, int, str], int | None] = lambda name, dpnid, ip: 0
        self.release: Callable[[int], None] = lambda dpnid: None
        self.capacity = 32  # Shown in the client's LAN list.
        self.map_name = ""  # Also shown there,
        self.style = 0  # like the style of the game, by its number in the settings.
        self.edition = BASE_GAME

    async def start(self) -> None:
        """Bind the UDP listener on the running event loop."""
        if self._transport is not None:
            raise RuntimeError("DP8Host is already listening")
        loop = asyncio.get_running_loop()
        await loop.create_datagram_endpoint(lambda: self, local_addr=self._bind_address)
        self._schedule_keepalive()

    @property
    def address(self) -> Address:
        """The bound socket address, including the actual port if configured with 0."""
        if self._transport is None:
            raise RuntimeError("DP8Host is not listening")
        return cast("Address", self._transport.get_extra_info("sockname"))

    def is_established(self, address: Address) -> bool:
        """Return whether the client at this UDP address completed the Core handshake."""
        client = self._clients.get(address)
        return client is not None and client.connection.state == "established"

    def close(self) -> None:
        """Stop the listener and discard all connections."""
        if self._keepalive_timer is not None:
            self._keepalive_timer.cancel()
            self._keepalive_timer = None
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        self._clients.clear()

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._transport = cast("asyncio.DatagramTransport", transport)

    def datagram_received(self, data: bytes, addr: Address) -> None:
        if not data or self._transport is None:
            return
        try:
            if data.startswith(_ENUM_QUERY):
                self._handle_enum_query(data, addr)
            elif data[0] & CommandFlag.DATA:
                self._handle_data(data, addr)
            elif data[0] & CFRAME:
                self._handle_command(data, addr)
        except ValueError, StructError:
            # Some codecs signal truncation with struct.error rather than ValueError.
            return

    def _handle_enum_query(self, data: bytes, addr: Address) -> None:
        if len(data) < 5:
            return
        if data[4] == _ENUM_QUERY_WITH_GUID:
            if data[5:21] != _APPLICATION_GUID:
                return
        elif data[4] != _ENUM_QUERY_WITHOUT_GUID:
            return

        name = (self._session_name + "\0").encode("utf-16le")
        # [MC-DPLHP] §2.2.2: offsets start after the lead, command, and enum token.
        name_offset = _ENUM_RESPONSE_HEADER.size - 4
        players = sum(c.connection.state == "established" for c in self._clients.values())
        listing = _listing(self.map_name, players, self.capacity, self.style, self.edition)
        header = _ENUM_RESPONSE_HEADER.pack(
            _ENUM_RESPONSE,
            data[2:4],  # Echo the query token unchanged.
            name_offset + len(name),  # ReplyOffset
            len(listing),  # ResponseSize
            _APPLICATION_DESC_SIZE,
            DPNSESSION_CLIENT_SERVER,
            _MAX_PLAYERS,
            1 + players,  # The host counts itself.
            name_offset,
            len(name),
            0,  # PasswordOffset
            0,  # PasswordSize
            0,  # ReservedDataOffset
            0,  # ReservedDataSize
            0,  # ApplicationReservedDataOffset
            0,  # ApplicationReservedDataSize
            self._instance_guid,
            _APPLICATION_GUID,
        )
        self._send(header + name + listing, addr)

    def _handle_command(self, data: bytes, addr: Address) -> None:
        client = self._clients.get(addr)
        if len(data) >= 2 and data[1] == ExOpCode.SACK:
            sack = SackFrame.decode(data)
            if client is not None:
                client.last_seen = monotonic()
                connection = client.connection
                if connection.state == "closing" and sack.nrcv == connection.next_send:
                    self._forget(addr)
            return

        frame = CFrame.decode(data)
        if frame.opcode == ExOpCode.CONNECT:
            # KeepAlive session-ID fields require Reliable v1.5 or later.
            if frame.version >> 16 != PROTOCOL_VERSION >> 16 or frame.version & 0xFFFF < 5:
                return
            if not frame.session_id:
                return
            self._connect(data, frame, addr)
        elif client is not None and frame.session_id == client.connection.session_id:
            connection = client.connection
            client.last_seen = monotonic()
            if frame.opcode == ExOpCode.HARD_DISCONNECT:
                self._forget(addr)
            elif (
                frame.opcode == ExOpCode.CONNECTED
                and not frame.poll
                and frame.response_id == connection.msg_id
                and connection.state == "connected"
                and connection.next_send == 0
            ):
                # The original peer expects the initial seq=0 KeepAlive before Core data.
                self._send_keepalive(addr, connection)

    def _connect(self, data: bytes, frame: CFrame, addr: Address) -> None:
        """Open a connection, or repeat the answer to a client that asks again."""
        client = self._clients.get(addr)
        if client is None or client.connection.session_id != frame.session_id:
            self._forget(addr)
            # dwSessID is client-selected and MUST be echoed (MS-DPL8R §2.2.1.1).
            # Generate a separate host ID for this connection's Core player entry.
            connection = ReliableConnection(session_id=frame.session_id)
            player_ids = {client.player_id for client in self._clients.values()}
            while (player_id := randbits(32)) in player_ids or player_id <= _SERVER_ID:
                pass
            self._clients[addr] = _Client(connection, player_id, monotonic())
        else:
            connection = client.connection
            client.last_seen = monotonic()

        timestamp = self._timestamp()
        if connection.state == "idle":
            reply = connection.handle(data, timestamp)
            if reply is not None:
                self._send(reply, addr)
        elif connection.state == "connected":
            self._send(
                CFrame(
                    opcode=ExOpCode.CONNECTED,
                    msg_id=connection.msg_id,
                    response_id=frame.msg_id,
                    session_id=connection.session_id,
                    timestamp=timestamp,
                ).encode(),
                addr,
            )

    def _handle_data(self, data: bytes, addr: Address) -> None:
        client = self._clients.get(addr)
        if client is None:
            return
        connection = client.connection
        frame = DataFrame.decode(data)
        if frame.session_id is not None:
            if frame.session_id != connection.session_id:
                return
            client.last_seen = monotonic()
            if connection.state == "connected" and connection.next_send == 0 and frame.seq == 0:
                # A KeepAlive can arrive even if the client's final CONNECTED was lost.
                self._send_keepalive(addr, connection)
            if frame.seq == connection.next_receive:
                connection.next_receive = (frame.seq + 1) & 0xFF
            if connection.state == "established" and frame.command & CommandFlag.POLL:
                self._send_ack(addr, connection)
            return

        client.last_seen = monotonic()
        if frame.control & ControlFlag.END_STREAM:
            self._end_stream(addr, client, frame.seq)
            return
        packet_type = decode_packet_type(frame.payload)
        if packet_type == DN_MSG_INTERNAL_PLAYER_CONNECT_INFO and connection.state == "connected":
            self._answer_connect_info(addr, client, frame)
        elif (
            packet_type == DN_MSG_INTERNAL_PLAYER_CONNECT_INFO
            and connection.state in ("awaiting_ack", "refused")
            and frame.seq == (connection.next_receive - 1) & 0xFF
        ):
            # The client repeats its request because our reply was lost: repeat the same frame.
            self._send(
                DataFrame(
                    seq=(connection.next_send - 1) & 0xFF,
                    next_receive=connection.next_receive,
                    payload=client.connect_info,
                    command=_CORE_COMMAND,
                    control=ControlFlag.RETRY,
                ).encode(),
                addr,
            )
        elif (
            packet_type == DN_MSG_INTERNAL_ACK_CONNECT_INFO
            and frame.payload == ACK_CONNECT_INFO
            and connection.state == "awaiting_ack"
            and frame.seq == connection.next_receive
            and frame.next_receive == connection.next_send
        ):
            connection.next_receive = (frame.seq + 1) & 0xFF
            connection.state = "established"
            self._send_ack(addr, connection)

    def _answer_connect_info(self, addr: Address, client: _Client, frame: DataFrame) -> None:
        """Let the player into the game session and tell the client its number."""
        connection, player_id = client.connection, client.player_id
        info = ConnectInfo.decode(frame.payload)
        data = info.connect_data
        if data and not self._can_play(data):
            self._refuse(addr, client, frame, _OTHER_VERSION)
            return
        number = self.admit(info.name, player_id, addr[0])
        if number is None:
            self._refuse(addr, client, frame, _FULL)
            return
        response = SendConnectInfo(
            current_players=2,
            guid_instance=self._instance_guid,
            guid_application=_APPLICATION_GUID,
            session_name=self._session_name,
            dpnid=player_id,
            version=3,
            # The client puts this connection number into every game-session datagram.
            reply=bytes((number,)),
            entries=(
                NameTableEntry(
                    dpnid=_SERVER_ID, flags=0x402, version=2, dnet_version=info.dnet_version
                ),
                NameTableEntry(
                    dpnid=player_id,
                    flags=0x200,
                    version=3,
                    dnet_version=info.dnet_version,
                    name=info.name,
                ),
            ),
        ).encode()
        self._reply(addr, client, frame, response)
        connection.state = "awaiting_ack"

    def _can_play(self, data: bytes) -> bool:
        """Tell whether the client has this version of the game, and what this server plays."""
        if len(data) != _CONNECT_DATA_SIZE:
            return False
        *version, edition = _CONNECT_VERSION.unpack_from(data)
        # [CONFIRMED: experiment] The base game's server also takes clients of Sabre Squadron.
        return tuple(version) == _VERSION and (edition == self.edition or self.edition == BASE_GAME)

    def _refuse(self, addr: Address, client: _Client, frame: DataFrame, reason: int) -> None:
        """Tell the client why it cannot play. It ends the connection itself, or goes silent."""
        self._reply(addr, client, frame, connect_failed(bytes((reason,))))
        client.connection.state = "refused"
        _LOG.info("client refused", extra={"peer": addr, "reason": reason})

    def _reply(self, addr: Address, client: _Client, frame: DataFrame, payload: bytes) -> None:
        connection = client.connection
        connection.next_receive = (frame.seq + 1) & 0xFF
        # A client can proceed directly to Core without exchanging seq=0 KeepAlives.
        connection.next_send = 1
        client.connect_info = payload
        self._send_data(addr, connection, _CORE_COMMAND, payload=payload)

    def _end_stream(self, addr: Address, client: _Client, seq: int) -> None:
        """Answer a client that leaves; it waits for this before it returns to its menu."""
        connection = client.connection
        control = ControlFlag.END_STREAM
        if connection.state != "closing" and seq == connection.next_receive:
            connection.next_receive = (seq + 1) & 0xFF
            if connection.state != "refused":
                self.release(client.player_id)
            connection.state = "closing"
        elif connection.state == "closing" and seq == (connection.next_receive - 1) & 0xFF:
            # The client repeats its frame because our answer was lost: repeat that, too.
            connection.next_send = (connection.next_send - 1) & 0xFF
            control |= ControlFlag.RETRY
        else:
            return
        self._send_ack(addr, connection)
        self._send_data(addr, connection, _KEEPALIVE_COMMAND, control=control)

    def _send_ack(self, addr: Address, connection: ReliableConnection) -> None:
        self._send(
            SackFrame(
                opcode=ExOpCode.SACK,
                flags=_SACK_RESPONSE,
                retry=0,
                nseq=connection.next_send,
                nrcv=connection.next_receive,
                timestamp=self._timestamp(),
            ).encode(),
            addr,
        )

    @staticmethod
    def _timestamp() -> int:
        return (monotonic_ns() // 1_000_000) & 0xFFFFFFFF

    def _send(self, data: bytes, addr: Address) -> None:
        if self._transport is not None:
            self._transport.sendto(data, addr)

    def _send_data(
        self,
        addr: Address,
        connection: ReliableConnection,
        command: int,
        *,
        payload: bytes = b"",
        control: int = 0,
        session_id: int | None = None,
    ) -> None:
        self._send(
            DataFrame(
                seq=connection.next_send,
                next_receive=connection.next_receive,
                payload=payload,
                command=command,
                control=control,
                session_id=session_id,
            ).encode(),
            addr,
        )
        connection.next_send = (connection.next_send + 1) & 0xFF

    def _send_keepalive(self, addr: Address, connection: ReliableConnection) -> None:
        self._send_data(
            addr,
            connection,
            _KEEPALIVE_COMMAND,
            control=ControlFlag.KEEPALIVE_OR_CORRELATE,
            session_id=connection.session_id,
        )

    def _schedule_keepalive(self) -> None:
        self._keepalive_timer = asyncio.get_running_loop().call_later(
            self._keepalive_interval, self._keepalive_tick
        )

    def drop(self, player_id: int) -> None:
        """Forget a client that the game session has removed."""
        for addr, client in list(self._clients.items()):
            if client.player_id == player_id:
                self._forget(addr)

    def _forget(self, addr: Address) -> None:
        client = self._clients.pop(addr, None)
        if client is not None and client.connection.state not in ("closing", "refused"):
            self.release(client.player_id)

    def _drop_silent_clients(self) -> None:
        now = monotonic()
        limit = max(_CLIENT_IDLE_TIMEOUT, _MISSED_KEEPALIVES * self._keepalive_interval)
        silent = [addr for addr, c in self._clients.items() if now - c.last_seen >= limit]
        for addr in silent:
            self._forget(addr)
            _LOG.info("DirectPlay client timed out", extra={"peer": addr})

    def _keepalive_tick(self) -> None:
        self._drop_silent_clients()
        for addr, client in self._clients.items():
            if client.connection.state == "established":
                self._send_keepalive(addr, client.connection)
        self._schedule_keepalive()
