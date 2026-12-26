"""What a client of the internet list says before it connects, on UDP base + 2.

The exchange is in ``docs/protocol.md``, 2c [CONFIRMED: static, HD2DS.exe; the challenge also by
experiment]. The original has a CD key checked in it. This server cannot do that and lets
everybody in; without its "m" a client may not even try to connect [HYPOTHESIS].
"""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass
from string import ascii_lowercase
from time import monotonic

ADMISSION_PORT_OFFSET = 2
_LOG = logging.getLogger(__name__)
_MASK = 0xA0
_REPEAT = 0.2  # Seconds.
_OFTEN = 5  # Challenges at that pace, then one a second; the original keeps the pace. Local policy.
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
    name: bytes
    answer: bytes  # Sent again and again.
    until: float
    rounds: int = 0  # Of repetitions.

    @property
    def is_agreed(self) -> bool:
        return self.answer == _AGREED

    def wants(self, now: float) -> bool:
        """Tell whether it is time to send the answer again."""
        self.rounds += 1
        often = self.is_agreed or self.rounds <= _OFTEN
        return now < self.until and (often or self.rounds % _OFTEN == 0)


class Admission(asyncio.DatagramProtocol):
    """Greets clients and tells them that they may connect.

    Local policy, because the sender of a greeting can be forged: who never answers is ignored for
    a while after the challenges end. Without that two such servers would take the challenges of
    each other for greetings and never stop.
    """

    def __init__(self, host: str, port: int) -> None:
        self._bind_address = (host, port)
        self._guests: dict[_Address, _Guest] = {}  # The oldest first.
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
        text = (decode(data) or b"").split(b"\0", 1)[0]
        if text.startswith(b"c:"):
            self._greet(addr, text[2:])
        elif text.startswith(b"r:") and (guest := self._guests.get(addr)) is not None:
            _, separator, name = text[2:].partition(b":")
            if separator and name == guest.name and monotonic() < guest.until:
                guest.answer = _AGREED
        if self._guests and self._timer is None:
            self._timer = asyncio.get_running_loop().call_later(_REPEAT, self._repeat)

    def _greet(self, address: _Address, name: bytes) -> None:
        now = monotonic()
        known = self._guests.get(address)
        if known is not None:
            if not known.is_agreed:
                return
            if known.name == name and now < known.until:
                known.until = now + _PATIENCE
                return
            del self._guests[address]
        if sum(ip == address[0] for ip, _ in self._guests) >= _MOST_EACH:
            return
        if len(self._guests) >= _MOST:
            waiting = (other for other, guest in self._guests.items() if not guest.is_agreed)
            del self._guests[next(waiting, next(iter(self._guests)))]
        letters = "".join(random.choices(ascii_lowercase, k=_LETTERS))
        challenge = b"c:" + letters.encode("ascii") + b"\0"
        self._guests[address] = _Guest(name, challenge, now + _PATIENCE)

    def _repeat(self) -> None:
        self._timer = None
        if self._transport is None:
            return
        now = monotonic()
        for address, guest in list(self._guests.items()):
            if now >= guest.until + (0 if guest.is_agreed else _PATIENCE):
                del self._guests[address]
            elif guest.wants(now):
                self._transport.sendto(encode(guest.answer), address)
        if self._guests:
            self._timer = asyncio.get_running_loop().call_later(_REPEAT, self._repeat)

    def error_received(self, exc: Exception) -> None:
        _LOG.debug("a client before its connection is gone: %s", exc)
