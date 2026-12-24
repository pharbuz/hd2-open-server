"""HD2's GameSpy QR2 registration and query socket."""

from __future__ import annotations

import asyncio
import logging
import socket
from base64 import b64encode
from collections import Counter
from math import isfinite
from secrets import token_bytes
from time import monotonic

from hd2server.gamespy.query import GAME_VERSION, ServerInfo, build_response, is_query

MASTER_ADDRESS = ("78.47.255.224", 27900)
HEARTBEAT_INTERVAL = 60.0
QUERY_PORT_OFFSET = 3
_GAME_KEY = b"sK8pQ9"
_CHALLENGE_HEADER = b"\xfe\xfd\x01"
_MAX_CHALLENGE = 64  # GameSpy SDK qr2.c
_LOG = logging.getLogger(__name__)


def gs_encrypt(data: bytes, key: bytes) -> bytes:
    """Encrypt with the SDK's 256-byte QR2 challenge cipher."""
    if not key:
        raise ValueError("GameSpy key must not be empty")
    state = bytearray(range(256))
    y = 0
    for i in range(256):
        y = (y + state[i] + key[i % len(key)]) & 0xFF
        state[i], state[y] = state[y], state[i]

    x = y = 0
    result = bytearray()
    for value in data:
        # Unlike RC4, the next state depends on the plaintext byte.
        x = (x + value + 1) & 0xFF
        y = (y + state[x]) & 0xFF
        state[x], state[y] = state[y], state[x]
        result.append(value ^ state[(state[x] + state[y]) & 0xFF])
    return bytes(result)


def gs_encode(data: bytes) -> bytes:
    """Encode with the SDK's Base64 alphabet and zero-filled final triplet."""
    return b64encode(data + b"\0" * (-len(data) % 3))


def build_heartbeat(
    instance_id: bytes,
    info: ServerInfo,
    local_ips: tuple[str, ...],
    *,
    statechanged: int = 0,
) -> bytes:
    """Serialize QR2 server keys and empty player/team sections (SDK qr2.c)."""
    if len(instance_id) != 4:
        raise ValueError("QR2 instance ID must be exactly four bytes")
    fields: list[tuple[str, str | int]] = [(f"localip{i}", ip) for i, ip in enumerate(local_ips)]
    fields.extend((("localport", info.host_port + QUERY_PORT_OFFSET), ("natneg", 0)))
    if statechanged:
        fields.append(("statechanged", statechanged))
    fields.append(("gamename", "hd2"))
    if statechanged != 2:
        fields.extend(
            (
                ("hostname", info.hostname),
                ("mapname", info.mapname),
                ("numplayers", info.numplayers),
                ("maxplayers", info.maxplayers),
                ("gametype", info.gametype),
                ("hostport", info.host_port),
                ("isdedicated", int(info.dedicated)),
                ("gamever", GAME_VERSION),
                ("password", int(info.password)),
                ("voicechat", int(info.voicechat)),
                ("expansion", info.expansion),
            )
        )

    packet = bytearray(b"\x03" + instance_id)
    for key, value in fields:
        packet.extend(key.encode("ascii") + b"\0")
        text = str(value).replace("\0", "?")
        packet.extend(text.encode("latin-1", errors="replace") + b"\0")
    packet.append(0)  # End of server keys.
    if statechanged != 2:
        # Each empty player/team section has a uint16 count and a key terminator.
        packet.extend(b"\0" * 6)
    return bytes(packet)


def build_challenge_response(packet: bytes, instance_id: bytes) -> bytes | None:
    """Answer only a well-formed master challenge for this server instance."""
    if len(instance_id) != 4 or not packet.startswith(_CHALLENGE_HEADER + instance_id):
        return None
    if not packet.endswith(b"\0"):
        return None
    challenge = packet[7:-1]
    if not 1 <= len(challenge) <= _MAX_CHALLENGE or not challenge.isascii() or b"\0" in challenge:
        return None
    return b"\x01" + instance_id + gs_encode(gs_encrypt(challenge, _GAME_KEY)) + b"\0"


# Local policy, in answers per second to one address and to all: an answer is up to 200 times as
# long as the request, whose sender can be forged. No limit was seen in the original.
_ANSWERS_EACH, _ANSWERS = 5, 50


class GameSpyMaster(asyncio.DatagramProtocol):
    """Register and serve full GameSpy queries on the same UDP port.

    With ``master_address=None`` only queries are answered; nothing is sent to a master.
    ``info`` is read for every packet, so callers may update its counts and map name.
    """

    def __init__(
        self,
        host: str,
        info: ServerInfo,
        *,
        master_address: tuple[str, int] | None = MASTER_ADDRESS,
        heartbeat_interval: float = HEARTBEAT_INTERVAL,
    ) -> None:
        if not isfinite(heartbeat_interval) or heartbeat_interval <= 0:
            raise ValueError("heartbeat_interval must be finite and positive")
        self._bind_address = (host, info.host_port + QUERY_PORT_OFFSET)
        self._info = info
        self._master_address = master_address
        self._interval = heartbeat_interval
        self._instance_id = token_bytes(4)
        self._second = 0  # In which the answers were counted.
        self._answered: Counter[str] = Counter()  # By address.
        self._local_ips: tuple[str, ...] = ()
        self._transport: asyncio.DatagramTransport | None = None
        self._timer: asyncio.TimerHandle | None = None

    async def start(self) -> None:
        """Bind the query socket and announce a new server instance."""
        if self._transport is not None:
            raise RuntimeError("GameSpy query socket is already listening")
        loop = asyncio.get_running_loop()
        self._local_ips = await self._discover_local_ips()
        transport, _ = await loop.create_datagram_endpoint(
            lambda: self, local_addr=self._bind_address, family=socket.AF_INET
        )
        self._transport = transport
        self._send_heartbeat(3)
        self._timer = loop.call_later(self._interval, self._tick)

    async def _discover_local_ips(self) -> tuple[str, ...]:
        host = self._bind_address[0]
        if host != "0.0.0.0":
            return (host,)
        if self._master_address is None:
            return ()
        addresses: dict[str, None] = {}
        # UDP connect chooses the route's local interface without sending data.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            try:
                route.connect(self._master_address)
                addresses[route.getsockname()[0]] = None
            except OSError:
                pass  # The host may be temporarily offline.
        try:
            results = await asyncio.get_running_loop().getaddrinfo(
                socket.gethostname(), None, family=socket.AF_INET, type=socket.SOCK_DGRAM
            )
        except OSError:
            results = []
        for _, _, _, _, address in results:
            ip = address[0]
            if isinstance(ip, str) and ip != "0.0.0.0" and not ip.startswith("127."):
                addresses[ip] = None
        return tuple(addresses)[:2]

    def _send_heartbeat(self, statechanged: int) -> None:
        if self._transport is not None and self._master_address is not None:
            packet = build_heartbeat(
                self._instance_id, self._info, self._local_ips, statechanged=statechanged
            )
            self._transport.sendto(packet, self._master_address)

    def _tick(self) -> None:
        self._send_heartbeat(0)
        self._timer = asyncio.get_running_loop().call_later(self._interval, self._tick)

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if self._transport is None:
            return
        response = build_response(data, self._info) if self._may_answer(data, addr[0]) else None
        if response is None and self._master_address is not None and addr == self._master_address:
            response = build_challenge_response(data, self._instance_id)
        if response is not None:
            self._transport.sendto(response, addr)

    def _may_answer(self, data: bytes, ip: str) -> bool:
        """Keep forged requests from flooding whoever they name as their sender."""
        if not is_query(data):
            return False
        if (second := int(monotonic())) != self._second:
            self._second = second
            self._answered.clear()
        if self._answered[ip] >= _ANSWERS_EACH or self._answered.total() >= _ANSWERS:
            return False
        self._answered[ip] += 1
        return True

    def error_received(self, exc: Exception) -> None:
        _LOG.warning("GameSpy UDP error: %s", exc)

    def close(self) -> None:
        """Stop the timer and send the shutdown heartbeat before closing."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._transport is not None:
            try:
                self._send_heartbeat(2)
            finally:
                self._transport.close()
                self._transport = None
