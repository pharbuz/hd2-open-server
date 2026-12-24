"""Scripted players that join a game session over UDP, and what the tests send and read with them."""

from __future__ import annotations

import asyncio
import socket
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from math import hypot
from struct import pack

from hd2server.gamefiles.default_map import AFRICA1 as AFRICA1_ENTRY
from hd2server.gamefiles.game_map import _Triangle
from hd2server.session import datagram, messages, reports
from hd2server.session import host as gs
from hd2server.session.maps import AFRICA1
from hd2server.session.settings import build_settings

# UDP payloads from tshark -r captures/hd2_v4_loopback.pcapng.
FRAME_55 = bytes.fromhex("40fffecc05bce8f2fabc2800")
FRAME_190 = bytes.fromhex(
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
FRAME_201 = bytes.fromhex("4000ffcc05bce8f205435700")
FRAME_950 = bytes.fromhex(
    "d93f25cc2db8e8f2284757cf2547139a2c07e802f3461fcf2d0703cd2d4717cd2d475724208a1ac9"
    "48ed3a40236a38c8c9cfbaa1636b18adedb8173dd21813ddddb838ca3db7e832d248e732d2b8183dd"
    "29816dd7db7e8022e67e732424b473dd25817ddddb8a8c73db7e8a22e57175d2c47173de3500cc92d4"
    "717cd2d4717cd2d4717cd2d47175d68f11b092d47173001"
)
SETTINGS = build_settings(AFRICA1_ENTRY, seed=0x16522B62)  # The seed of the recorded run.


def rejoin(packets: tuple[bytes, ...]) -> bytes:
    """Undo split_datagram, like the original client."""
    if len(packets) == 1:
        return packets[0]
    parts = [datagram.decode(packet) for packet in packets]
    assert [part[3] for part in parts] == [0x80 | index for index in range(len(parts))]
    numbers = [int.from_bytes(part[4:8], "little") for part in parts]
    assert {number & 0x7FFFFFFF for number in numbers} == {numbers[0]}
    assert [number >> 31 for number in numbers] == [0] * (len(parts) - 1) + [1]
    return datagram.encode(bytes(3) + b"".join(part[8:] for part in parts))


DPNID = 0x118CCFAA
TEAM = 5
IDLE = 0b00000110010100001  # The 17 state bits of a player who stands still.
CHOICE = datagram.parse_records(datagram.decode(FRAME_950))[-1].body


def bits_of(body: bytes, offset: int, width: int) -> int:
    return (int.from_bytes(body, "little") >> offset) & ((1 << width) - 1)


def subtype_of(body: bytes) -> int | None:
    return bits_of(body, 5, 32) if bits_of(body, 0, 5) == 20 else None


def for_slot(body: bytes, slot: int) -> bytes:
    return (int.from_bytes(body, "little") | slot << 37).to_bytes(len(body), "little")


class ScriptedClient:
    """Speaks the client's side of the session the way the recorded clients did."""

    def __init__(self, host: gs.GameSessionHost, name: str = "Test", dpnid: int = DPNID) -> None:
        number = host.admit(name, dpnid, "127.0.0.1")
        assert number is not None
        self.host = host
        self.number = number
        self.dpnid = dpnid
        self.received = -1  # The last reliable record in order.
        self.sent = -1
        self.acting = 0  # Sequence of the next state.
        self.silent = False  # Do not acknowledge.
        self.other_round = False
        self.late_records = False
        self.reliable: list[bytes] = []
        self.snapshots: list[bytes] = []
        self.updates: list[int] = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.connect(host.address)
        self.sock.setblocking(False)

    async def send(self, wire: bytes) -> None:
        await asyncio.get_running_loop().sock_sendall(self.sock, wire)

    async def ack(self) -> None:
        await self.send(datagram.encode_ack(self.received, self.number))

    async def say(self, body: bytes) -> None:
        self.sent += 1
        record = datagram.Record(2, 8, self.sent, body, self.other_round)
        await self.send(datagram.encode_datagram(self.received, (record,), self.number))

    async def act(self, body: bytes) -> None:
        record = datagram.Record(0, 4, self.acting, body, self.other_round)
        self.acting += 1
        await self.send(datagram.encode_datagram(self.received, (record,), self.number))

    async def packet(self) -> bytes:
        """Return the next whole datagram."""
        parts = [await asyncio.get_running_loop().sock_recv(self.sock, 2048)]
        while len(parts[0]) != 11 and datagram.decode(parts[0])[3] & 0x80:
            if datagram.decode(parts[-1])[7] & 0x80:
                return rejoin(tuple(parts))
            parts.append(await asyncio.get_running_loop().sock_recv(self.sock, 2048))
        return parts[0]

    async def read(self) -> None:
        """Read one datagram and acknowledge what it brings."""
        wire = await self.packet()
        if len(wire) == datagram.PROBE_SIZE:
            probe = datagram.decode_probe(wire)
            assert probe.connection == self.number and probe.probe_id % 2 == 0
            await self.send(datagram.encode_probe(replace(probe, probe_id=probe.probe_id + 1)))
            return
        decoded = datagram.decode(wire)
        assert datagram.extract_connection(decoded) == self.number
        fresh = False
        for record in datagram.parse_records(decoded):
            if record.tag == 0:
                self.updates.append(record.sequence)
                self.snapshots.append(record.body)
            elif record.sequence == self.received + 1:
                self.received += 1
                self.reliable.append(record.body)
                fresh = True
                # A record lost before a restart is repeated with the bit of the round after it.
                assert record.other_round == self.other_round or self.late_records
                if subtype_of(record.body) in (6, 7):
                    self.other_round = not self.other_round  # Like the original client.
        if fresh and not self.silent:
            await self.ack()

    async def until(self, condition: Callable[[], bool]) -> None:
        async with asyncio.timeout(3):
            while not condition():
                await self.read()

    async def wait_for(self, subtype: int, count: int = 1) -> bytes:
        """Return the newest session message of a kind."""
        await self.until(lambda: sum(subtype_of(b) == subtype for b in self.reliable) >= count)
        return [body for body in self.reliable if subtype_of(body) == subtype][-1]

    def spawns(self) -> list[bytes]:
        return [body for body in self.reliable if body[:2] == b"\x4d\x05"]

    async def load(self) -> None:
        await self.ack()
        await self.wait_for(0)
        await self.say(for_slot(bytes.fromhex("3401000000d800cc"), self.number))
        await self.wait_for(21)

    async def choose(self, team: int = 2) -> None:
        writer = 20 | TEAM << 5 | self.number << 37 | team << 69 | 19 << 101
        await self.say(writer.to_bytes(14, "little"))
        await self.wait_for(14)

    async def join(self, spawns: int = 1) -> None:
        await self.load()
        await self.choose()
        await self.say(for_slot(CHOICE, self.number))
        await self.until(lambda: len(self.spawns()) >= spawns)

    async def settle(self) -> None:
        """Wait until the host has handled everything sent so far."""
        peer = self.host._peers[self.number]
        async with asyncio.timeout(3):
            while peer.acked < self.received or peer.last_received < self.sent:
                await asyncio.sleep(0.005)


@asynccontextmanager
async def hosting(
    *,
    periodic_interval: float = 5.0,
    points: bool = True,
    round_limit: int = 0,
    point_limit: int = 0,
) -> AsyncIterator[gs.GameSessionHost]:
    host = gs.GameSessionHost("127.0.0.1", 0, retry_interval=0, periodic_interval=periodic_interval)
    host.set_map(
        SETTINGS,
        AFRICA1 if points else None,
        round_limit,
        point_limit,
    )
    # Tests need known places; test_first_places_are_random has the real choice.
    host._random.choice = lambda free: free[0]  # type: ignore[method-assign, assignment]
    await host.start()
    try:
        yield host
    finally:
        host.close()


def run_exchange(exchange: Callable[[], object]) -> None:
    asyncio.run(asyncio.wait_for(exchange(), timeout=8))  # type: ignore[arg-type]


def idle_state(slot: int) -> bytes:
    return (1 | slot << 1 | IDLE << 10 | 511 << 27).to_bytes(5, "little")


def state_at(slot: int, x: int, y: int, z: int) -> bytes:
    """A state with an absolute position and nothing else that changed."""
    value, width = 1 | slot << 1, 10
    fields = ((1, 1), (1, 1), (0, 1), (x, 16), (1, 1), (y, 15), (z, 16), (0, 1), (0, 1), (0, 2))
    for field, size in (*fields, (0, 1), (0, 1), (511, 9)):
        value |= field << width
        width += size
    return value.to_bytes((width + 7) // 8, "little")


def aim_at(client: ScriptedClient, target: messages.Vector, height: float = 1.25) -> bytes:
    """A state with a shot from the client's player at a height above somebody's feet."""
    position = client.host._peers[client.number].position
    geometry = AFRICA1.geometry
    cells = [
        round((p + up - origin) / step)
        for p, up, origin, step in zip(
            position, (0, 1.25, 0), geometry.origin, geometry.step, strict=True
        )
    ]
    muzzle = geometry.position(*cells)
    way = [b + up - a for a, b, up in zip(muzzle, target, (0, height, 0), strict=True)]
    direction = pack("<3f", *(part / hypot(*way) for part in way))
    value, width = 1 | client.number << 1, 10
    fields = ((0, 1), (1, 1), (0, 2), (2, 5), (int.from_bytes(direction, "little"), 96))
    fields += ((cells[0], 16), (1, 1), (cells[1], 15), (cells[2], 16), (255, 8), (0, 1))
    for field, size in (*fields, (3, 2), (1, 1), (12, 9), (511, 9)):
        value |= field << width
        width += size
    return value.to_bytes((width + 7) // 8, "little")


async def shoot_record(client: ScriptedClient, body: bytes) -> None:
    client.sent += 1
    record = datagram.Record(2, 4, client.sent, body, client.other_round)
    await client.send(datagram.encode_datagram(client.received, (record,), client.number))
    await client.settle()


def hits_seen(client: ScriptedClient) -> list[tuple[int, int, int, int]]:
    """Victim, health left, part and shooter of every hit."""
    hits = []
    for body in client.reliable:
        if bits_of(body, 0, 5) != 13:
            continue
        at = 15
        if bits_of(body, at, 5) == 10:  # The dead first lose what was in the hands.
            at += 5 + 16 + 8 + 1 + 8 * bits_of(body, at + 29, 1) + 4 + 1 + 16
        if bits_of(body, at, 5) == 1:
            health, part = bits_of(body, at + 5, 10), bits_of(body, at + 19, 4)
            hits.append((bits_of(body, 5, 10), health, part, bits_of(body, at + 23, 16)))
    return hits


async def duel(host: gs.GameSessionHost) -> tuple[ScriptedClient, ScriptedClient]:
    anna = ScriptedClient(host, "Anna", 1001)
    await anna.join()
    bert = ScriptedClient(host, "Bert", 1002)
    await bert.join()
    await anna.until(lambda: len(anna.spawns()) == 2)
    await anna.settle()
    await bert.settle()
    return anna, bert


def round_again(slot: int) -> bytes:
    body = (int.from_bytes(CHOICE, "little") | 1 << 5).to_bytes(len(CHOICE), "little")
    return for_slot(body, slot)


def wall_at(x: float, cost: float) -> _Triangle:
    """A large triangle across all shots along x."""
    corner = (x, -100.0, -500.0)
    return _Triangle(corner, (0.0, 0.0, 2000.0), (0.0, 2000.0, 0.0), (1, 0, 0), True, cost, 0)


def to_hands(client: ScriptedClient, item: int) -> bytes:
    """The client's message that takes the first piece of an item out of the bags."""
    peer = client.host._peers[client.number]
    number = next(n for n, kind in peer.items.items() if kind == item)
    return messages.handled(client.number, reports.Handling(number, None, 1, 3, 0, None))
