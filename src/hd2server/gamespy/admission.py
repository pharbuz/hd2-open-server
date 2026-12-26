"""What a client of the internet list says before it connects, on UDP base + 2.

The exchange is in ``docs/protocol.md``, 2c [CONFIRMED: static, HD2DS.exe; the challenge also by
experiment]. The original has a CD key checked in it. This server cannot do that and lets
everybody in; without its "m" a client may not even try to connect [HYPOTHESIS].
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections import Counter
from dataclasses import dataclass
from string import ascii_lowercase
from time import monotonic

ADMISSION_PORT_OFFSET = 2
_LOG = logging.getLogger(__name__)
_MASK = 0xA0
_REPEAT = 0.2  # Seconds.
_PATIENCE = 15.0  # Seconds from the last greeting until somebody is forgotten.
_MOST = 100
_MOST_EACH = 8  # Local policy, for each address: the sender of a greeting can be forged.
_LETTERS = 8  # Of a challenge, as recorded.
_LONGEST = 256  # The original's buffer.
_AGREED = b"m"

type _Address = tuple[str, int]


def _checksum(wire: bytes) -> int:
    signed = (byte - 256 if byte > 127 else byte for byte in wire)
    return sum(byte << 16 | byte for byte in signed) & 0xFFFFFFFF


def encode(text: bytes) -> bytes:
    """Return the datagram for a text."""
    wire = bytes(byte ^ _MASK for byte in text)
    return wire + _checksum(wire).to_bytes(4, "little")


def decode(datagram: bytes) -> bytes | None:
    """Return the text of a datagram, or None if it is not one of these."""
    wire, checksum = datagram[:-4], datagram[-4:]
    if not wire or len(datagram) > _LONGEST:
        return None
    if _checksum(wire).to_bytes(4, "little") != checksum:
        return None
    return bytes(byte ^ _MASK for byte in wire)


@dataclass(slots=True)
class _Guest:
    answer: bytes  # Sent again and again.
    until: float


class Admission(asyncio.DatagramProtocol):
    """Greets clients and tells them that they may connect."""

    def __init__(self, host: str, port: int) -> None:
        self._bind_address = (host, port)
        self._guests: dict[tuple[_Address, bytes], _Guest] = {}
        self._transport: asyncio.DatagramTransport | None = None
        self._timer: asyncio.TimerHandle | None = None

    async def start(self) -> None:
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: self, local_addr=self._bind_address
        )
        self._transport = transport

    def close(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._transport is not None:
            self._transport.close()
            self._transport = None

    def datagram_received(self, data: bytes, addr: _Address) -> None:
        text = decode(data)
        match (text or b"").split(b"\0", 1)[0].split(b":", 2):
            case [b"c", *rest] if rest:
                self._greet((addr, b":".join(rest)))
            case [b"r", _, name]:
                guest = self._guests.get((addr, name))
                if guest is not None:
                    guest.answer = _AGREED
        if self._guests and self._timer is None:
            self._timer = asyncio.get_running_loop().call_later(_REPEAT, self._repeat)

    def _greet(self, key: tuple[_Address, bytes]) -> None:
        until = monotonic() + _PATIENCE
        if key in self._guests:
            self._guests[key].until = until
            return
        each = Counter(ip for (ip, _), _ in self._guests)
        if len(self._guests) >= _MOST or each[key[0][0]] >= _MOST_EACH:
            return
        letters = "".join(random.choices(ascii_lowercase, k=_LETTERS))
        self._guests[key] = _Guest(b"c:" + letters.encode("ascii") + b"\0", until)

    def _repeat(self) -> None:
        self._timer = None
        if self._transport is None:
            return
        now = monotonic()
        self._guests = {key: guest for key, guest in self._guests.items() if guest.until > now}
        for (address, _), guest in self._guests.items():
            self._transport.sendto(encode(guest.answer), address)
        if self._guests:
            self._timer = asyncio.get_running_loop().call_later(_REPEAT, self._repeat)

    def error_received(self, exc: Exception) -> None:
        _LOG.debug("a client before its connection is gone: %s", exc)
