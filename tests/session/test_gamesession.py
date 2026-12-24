"""Capture-backed codec and UDP tests for the separate game-session transport."""

from __future__ import annotations

import asyncio
import socket
import struct
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from math import hypot, inf, pi
from random import Random
from struct import pack
from types import SimpleNamespace
from typing import Any

import pytest
from test_snapshot import looking

import replay_records as replay
from client_messages import fall_report
from hd2server.bits import BitWriter
from hd2server.gamefiles.armour import Armour, Plate, Shape, Wheel
from hd2server.gamefiles.bodywork import Bodywork, Branch
from hd2server.gamefiles.cars import CarModel
from hd2server.gamefiles.default_map import AFRICA1 as AFRICA1_ENTRY
from hd2server.gamefiles.game_map import GameMap, Place, _Triangle
from hd2server.gamefiles.items import Item, Kind
from hd2server.gamefiles.map_bombs import ANIMATION, BARREL, MapBomb, Part
from hd2server.gamefiles.turrets import Step
from hd2server.session import datagram, fight, messages
from hd2server.session import host as gs
from hd2server.session import peer as peer_module
from hd2server.session import things as things_module
from hd2server.session.explosions import Mine
from hd2server.session.loadout import IN_HANDS, ON_HEAD, ON_SHOULDER
from hd2server.session.maps import AFRICA1
from hd2server.session.peer import Peer
from hd2server.session.settings import build_settings
from hd2server.session.snapshot import (
    PlayerState,
    Shot,
    VehicleState,
    empty_snapshot,
    encode_snapshot,
)
from hd2server.session.world import Car, Ground, Gun, Lying, Weather, World, car_fuel

# UDP payloads from tshark -r captures/hd2_v4_loopback.pcapng.
_FRAME_55 = bytes.fromhex("40fffecc05bce8f2fabc2800")
_FRAME_190 = bytes.fromhex(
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
_FRAME_201 = bytes.fromhex("4000ffcc05bce8f205435700")
_FRAME_202 = bytes.fromhex("122b7fccb5bce8f2b54357cfbd4313cdb503e80297431fcdb50323ccb54317d800cc")
_FRAME_228 = bytes.fromhex("8e0004cffd46a541fd4257")
_FRAME_230 = bytes.fromhex("8e0005cffd47a541fd4257")
_FRAME_565 = bytes.fromhex(
    "10a590cc65bbe8f2644457cf6d4413676504e9761f441fc9650403cc654437a9974317"
    "cd4b4d17cd654417cd654417cd654417cd65441798"
)
_FRAME_951 = bytes.fromhex(
    "2dbcd8cc1db6e8f21f4957cf5d4913ad1c0917e16c248eaec8be8872e3ba88cfe57689"
    "cf154f178d504c17cd0f9e81f44b34e8cd4ddcda1c1ce129fe5b61aa6ca4c8b781a8ec"
    "c66cf8ec97d1acdcda44f8481f35024941cd974915951dad17cfe3b6e8321cb7e832e2"
    "484dcd274915d941496fcd1f1717411c4b77cd1f4915af1d1f16cf79497bcd1f2f1741"
    "1c4b7fcd914815a71dc516cf71499bcc1f2717b51d4b17ff1d491713e42b94cd1d4917"
    "cd1d4917cd1d4917cd1d49177fd5df96d51d49175f712cbd0afd3a035c5c4804"
)
_FRAME_215 = bytes.fromhex("42083fcc45bce8f2454357cc4d4313cc4503e9bb")
_FRAME_950 = bytes.fromhex(
    "d93f25cc2db8e8f2284757cf2547139a2c07e802f3461fcf2d0703cd2d4717cd2d475724208a1ac9"
    "48ed3a40236a38c8c9cfbaa1636b18adedb8173dd21813ddddb838ca3db7e832d248e732d2b8183dd"
    "29816dd7db7e8022e67e732424b473dd25817ddddb8a8c73db7e8a22e57175d2c47173de3500cc92d4"
    "717cd2d4717cd2d4717cd2d47175d68f11b092d47173001"
)

_SETTINGS = build_settings(AFRICA1_ENTRY, seed=0x16522B62)  # The seed of the recorded run.


_FRAGMENTS = (
    "870c0c4d845217cd8453e832baade8f284f010c5855257d9855217ad39bf22c5855217cd8552134d875217ad"
    "8512166d857217cd855217cd85f2174d897217ed857217ed855217ad85b2e8f2855217ed851211cd85d232ed"
    "4d1e39a0a97e11ed4d1e39a0a97ef166885cf7327aad082d7a0d3345087fba4189b6bb0348ff5b83811633c5"
    "aa3f1929299cda60c91c1389a1da9ae028de1ba94b7f1a63c91c1389a15a38a08b36d9e088fc5b8381163345"
    "087fba418916390009ffbbe0491f1389a15a38a08b16390009ffbbe0491f1389a1da9ae028de1bc9287edbe3"
    "8ab6bb0348ff5b83811633c5aa3f19c9287edbe38ab6bb0348ff5b8381163345087fba4189767ba3abfe9940"
    "8bb6bb0348ff5b83811633c5aa3f19e9e93c39610bdf1929299cda60c91c13cdc55417edc57317edc51317ed"
    "053017edc5d317ed05f017edc59317ed05b017ed055016ed057016ed650d16ed053016ed05d016ed05f016ed"
    "059016ed05b016ed055015ed057015ed051015ed053015ed05d015ed05f015ed059015ed05b015edc55314ed"
    "057014ed051014ed05d014ed05f014ed05b014ed05f011ed658d116d654d10ed656d10ed65cd106d65ed106d"
    "658d106d65ad106d658d1f8d656d1bed652d1bed650d19eda5b219eda5d218eda53206eda5d206eda5f206ed"
    "a5b206eda5f204eda5d20bed650d3705487f1beda5063147",
    "0109204cfc42174dfa628f",
)


def test_frame_190_record_and_round_trip() -> None:
    decoded = datagram.decode(_FRAME_190)
    assert len(decoded) == 501
    assert datagram.extract_ack(decoded) == -1
    assert decoded[11:18] == bytes.fromhex("018e0708000040")
    (record,) = datagram.parse_records(decoded)
    assert (record.tag, len(record.body), record.record_class, record.sequence) == (2, 483, 8, 0)
    assert record.body[:12] == bytes.fromhex("14000000406c45ca02000000")
    assert datagram.encode_record(record) == decoded[12:]
    assert datagram.encode(decoded) == _FRAME_190


@pytest.mark.parametrize(
    ("wire", "ack"), [(_FRAME_55, -1), (_FRAME_201, 0)], ids=["initial", "zero"]
)
def test_ack_only_matches_capture(wire: bytes, ack: int) -> None:
    decoded = datagram.decode(wire)
    assert datagram.extract_ack(decoded) == ack
    assert datagram.parse_records(decoded) == ()
    assert datagram.encode_ack(ack) == wire


def test_frame_202_distinguishes_record_tags_from_classes() -> None:
    decoded = datagram.decode(_FRAME_202)
    assert datagram.extract_ack(decoded) == 0
    assert datagram.parse_records(decoded) == (
        datagram.Record(tag=0, record_class=4, sequence=0, body=bytes.fromhex("ffcf")),
        datagram.Record(tag=2, record_class=8, sequence=0, body=bytes.fromhex("3401000000d800cc")),
    )


@pytest.mark.parametrize("left_over", range(4))
def test_bytes_after_the_last_whole_word_are_not_masked(left_over: int) -> None:
    body = bytes(range(1, 6 + left_over))  # 12 + 6 + 5 bytes end on a word boundary.
    wire = datagram.encode_datagram(0, (datagram.Record(2, 8, 1, body),))
    assert (len(wire) - 3) % 4 == left_over
    assert wire[len(wire) - left_over :] == body[len(body) - left_over :]
    assert wire[len(wire) - left_over - 4 : len(wire) - left_over] != body[-left_over - 4 :][:4]
    assert datagram.parse_records(datagram.decode(wire))[0].body == body


def test_decode_rejects_bad_checksum() -> None:
    with pytest.raises(ValueError, match="checksum"):
        datagram.decode(bytes([_FRAME_190[0] ^ 1]) + _FRAME_190[1:])


def test_parse_records_rejects_truncated_body() -> None:
    with pytest.raises(ValueError, match="body"):
        datagram.parse_records(datagram.decode(_FRAME_190)[:-1])


def test_decode_error_is_value_error() -> None:
    # The transport catches ValueError; DecodeError must stay a subclass of it.
    assert issubclass(datagram.DecodeError, ValueError)


def test_header_rejects_bad_class_or_magic() -> None:
    decoded = datagram.decode(_FRAME_55)
    with pytest.raises(datagram.DecodeError, match="header"):
        datagram.extract_ack(decoded[:3] + b"\x02" + decoded[4:])
    with pytest.raises(datagram.DecodeError, match="header"):
        datagram.extract_ack(decoded[:5] + b"\xfe" + decoded[6:])


def test_connection_number_matches_capture() -> None:
    # captures/original-nine-clients-2026-12-22.log: client "Bert" has connection number 1.
    poll = bytes.fromhex("4000ffcc04bce8f2fabc2800")
    assert datagram.encode_ack(-1, 1) == poll
    assert datagram.extract_connection(datagram.decode(poll)) == 1
    probe = datagram.decode_probe(bytes.fromhex("a20103cffc41396dfd4257"))
    assert probe.connection == 1
    assert datagram.encode_probe(probe) == bytes.fromhex("a20103cffc41396dfd4257")


def _rejoin(packets: tuple[bytes, ...]) -> bytes:
    """Undo split_datagram, like the original client."""
    if len(packets) == 1:
        return packets[0]
    parts = [datagram.decode(packet) for packet in packets]
    assert [part[3] for part in parts] == [0x80 | index for index in range(len(parts))]
    numbers = [int.from_bytes(part[4:8], "little") for part in parts]
    assert {number & 0x7FFFFFFF for number in numbers} == {numbers[0]}
    assert [number >> 31 for number in numbers] == [0] * (len(parts) - 1) + [1]
    return datagram.encode(bytes(3) + b"".join(part[8:] for part in parts))


def test_fragments_match_capture() -> None:
    # The same log: Bert's record 0, the first datagram the original server split.
    captured = tuple(bytes.fromhex(wire) for wire in _FRAGMENTS)
    assert [len(wire) for wire in captured] == [508, 11]
    whole = _rejoin(captured)
    assert datagram.extract_connection(datagram.decode(whole)) == 1
    assert datagram.split_datagram(datagram.decode(whole), 1) == captured
    (record,) = datagram.parse_records(datagram.decode(whole))
    # The settings differ from RECORD_ZERO only in the run's own bytes; the list has two names.
    fields = (int.from_bytes(record.body, "little") >> 5).to_bytes(len(record.body), "little")
    settings = fields[: len(_SETTINGS)]
    assert messages.settings(settings, [(b"Anna", 1, 0), (b"Bert", 2, 0)]) == record.body


@pytest.mark.parametrize("size", [470, 482, 483, 982, 983, 1500])
def test_fragments_carry_at_most_500_bytes(size: int) -> None:
    wire = datagram.encode_datagram(
        3, (datagram.Record(2, 8, 1, (bytes(range(250)) * 6)[:size]),), 7
    )
    packets = datagram.split_datagram(datagram.decode(wire), 5)
    assert len(packets) == (len(wire) - 3 + 499) // 500
    assert _rejoin(packets) == wire


def test_decode_probe_rejects_wrong_size() -> None:
    with pytest.raises(datagram.DecodeError, match="probe size"):
        datagram.decode_probe(b"\x00" * 10)


def test_captured_datagrams_match() -> None:
    update = datagram.Record(0, 4, 170, replay.SMALL_UPDATE)
    clock = bytes.fromhex("140100002064f20700002e09000000000000000000000000000000000098")
    assert datagram.encode_datagram(1, (update, datagram.Record(2, 8, 4, clock))) == _FRAME_565
    spawn = (
        datagram.Record(0, 4, 352, replay.RECORD_SIX_UPDATE),
        datagram.Record(2, 8, 6, replay.RECORD_SIX),
    )
    assert datagram.encode_datagram(2, spawn) == _FRAME_951
    assert (
        datagram.encode_datagram(0, (datagram.Record(0, 4, 1, replay.SMALL_UPDATE),)) == _FRAME_215
    )


# --- The host with scripted clients -----------------------------------------

_DPNID = 0x118CCFAA
_TEAM = 5
_IDLE = 0b00000110010100001  # The 17 state bits of a player who stands still.
_CHOICE = datagram.parse_records(datagram.decode(_FRAME_950))[-1].body


def _bits(body: bytes, offset: int, width: int) -> int:
    return (int.from_bytes(body, "little") >> offset) & ((1 << width) - 1)


def _subtype(body: bytes) -> int | None:
    return _bits(body, 5, 32) if _bits(body, 0, 5) == 20 else None


def _for_slot(body: bytes, slot: int) -> bytes:
    return (int.from_bytes(body, "little") | slot << 37).to_bytes(len(body), "little")


class _Client:
    """Speaks the client's side of the session the way the recorded clients did."""

    def __init__(self, host: gs.GameSessionHost, name: str = "Test", dpnid: int = _DPNID) -> None:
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
                return _rejoin(tuple(parts))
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
                if _subtype(record.body) in (6, 7):
                    self.other_round = not self.other_round  # Like the original client.
        if fresh and not self.silent:
            await self.ack()

    async def until(self, condition: Callable[[], bool]) -> None:
        async with asyncio.timeout(3):
            while not condition():
                await self.read()

    async def wait_for(self, subtype: int, count: int = 1) -> bytes:
        """Return the newest session message of a kind."""
        await self.until(lambda: sum(_subtype(b) == subtype for b in self.reliable) >= count)
        return [body for body in self.reliable if _subtype(body) == subtype][-1]

    def spawns(self) -> list[bytes]:
        return [body for body in self.reliable if body[:2] == b"\x4d\x05"]

    async def load(self) -> None:
        await self.ack()
        await self.wait_for(0)
        await self.say(_for_slot(bytes.fromhex("3401000000d800cc"), self.number))
        await self.wait_for(21)

    async def choose(self, team: int = 2) -> None:
        writer = 20 | _TEAM << 5 | self.number << 37 | team << 69 | 19 << 101
        await self.say(writer.to_bytes(14, "little"))
        await self.wait_for(14)

    async def join(self, spawns: int = 1) -> None:
        await self.load()
        await self.choose()
        await self.say(_for_slot(_CHOICE, self.number))
        await self.until(lambda: len(self.spawns()) >= spawns)

    async def settle(self) -> None:
        """Wait until the host has handled everything sent so far."""
        peer = self.host._peers[self.number]
        async with asyncio.timeout(3):
            while peer.acked < self.received or peer.last_received < self.sent:
                await asyncio.sleep(0.005)


@asynccontextmanager
async def _hosting(
    *,
    periodic_interval: float = 5.0,
    points: bool = True,
    round_limit: int = 0,
    point_limit: int = 0,
) -> AsyncIterator[gs.GameSessionHost]:
    host = gs.GameSessionHost("127.0.0.1", 0, retry_interval=0, periodic_interval=periodic_interval)
    host.set_map(
        _SETTINGS,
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


def _run(exchange: Callable[[], object]) -> None:
    asyncio.run(asyncio.wait_for(exchange(), timeout=8))  # type: ignore[arg-type]


def test_probe_echo_matches_capture() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            client = _Client(host)
            await client.send(_FRAME_228)
            assert await client.packet() == _FRAME_230
            # The number of nobody is not answered, nor is one from another address.
            await client.send(datagram.encode_probe(datagram.Probe(4, 1, 0x40, connection=9)))
            host._peers[client.number].ip = "192.0.2.1"
            await client.send(_FRAME_228)
            await client.ack()
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(0.1):
                    await client.packet()

    _run(exchange)


def test_record_zero_is_repeated_until_acknowledged() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            client = _Client(host)
            for _ in range(2):
                await client.send(_FRAME_55)
                assert await client.packet() == _FRAME_190
            await client.send(_FRAME_201)
            await client.send(_FRAME_55)  # A stale poll is not answered.
            await client.send(_FRAME_228)
            assert await client.packet() == _FRAME_230

    _run(exchange)


def test_first_join_follows_the_recorded_order() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            assert host.round_elapsed is None
            client = _Client(host)
            await client.join()
            # captures/original-join-leave-2026-12-22.log, "Anna": settings, roster, round
            # start, team, spawn.
            assert [_subtype(body) for body in client.reliable] == [0, 21, 11, 14, None]
            assert client.updates == list(range(len(client.updates)))
            assert host.round_elapsed is not None
            assert host.player_count == 1

    _run(exchange)


def test_second_player_sees_the_first_and_both_see_the_second() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            bert = _Client(host, "Bert", 1002)
            assert (anna.number, bert.number) == (0, 1)
            assert await anna.wait_for(9) == messages.player_joined(b"Bert")
            await bert.join()
            await anna.until(lambda: len(anna.spawns()) == 2)

            settings = _SETTINGS
            assert bert.reliable[0] == messages.settings(
                settings, [(b"Anna", messages.ALLIES, 0), (b"Bert", messages.AUTO_TEAM, 0)]
            )
            soldier = host._peers[0].soldier()
            assert soldier is not None
            assert bert.reliable[1] == messages.roster(
                [
                    (1001, b"Anna", messages.Score(), soldier),
                    (1002, b"Bert", messages.Score(), None),
                ],
                AFRICA1.world,
            )
            team = messages.team_assigned(1, 0)
            assert team in anna.reliable and team in bert.reliable
            assert anna.reliable[3] == messages.team_assigned(0, 1)
            # Only the first player starts the round.
            assert sum(_subtype(body) == 11 for body in bert.reliable) == 0
            assert bert.spawns() == anna.spawns()[1:]
            first, second = anna.spawns()
            assert (_bits(first, 17, 8), _bits(second, 17, 8)) == (0, 1)
            assert _bits(first, 33, 48) != _bits(second, 33, 48)
            assert host._peers[1].first_object == host._peers[0].first_object + 13

    _run(exchange)


def test_movement_reaches_the_other_player_only() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            bert = _Client(host, "Bert", 1002)
            await bert.join()
            await anna.until(lambda: len(anna.spawns()) == 2)
            await anna.settle()
            await bert.settle()
            for client, other in ((anna, bert), (bert, anna)):
                body = 1 | client.number << 1 | _IDLE << 10 | 511 << 27
                wire = body.to_bytes(5, "little")
                expected = encode_snapshot(client.number, _IDLE, 17)
                client.snapshots.clear()
                other.snapshots.clear()
                await client.act(wire)
                await other.until(lambda other=other, seen=expected: seen in other.snapshots)  # type: ignore[misc]
                assert other.snapshots.count(expected) == 1
                await client.until(lambda client=client: len(client.snapshots) >= 3)  # type: ignore[misc]
                assert set(client.snapshots) == {empty_snapshot()}
            # Nobody can move somebody else.
            bert.snapshots.clear()
            await anna.act((1 | 1 << 1 | _IDLE << 10 | 511 << 27).to_bytes(5, "little"))
            await bert.until(lambda: len(bert.snapshots) >= 3)
            assert set(bert.snapshots) == {empty_snapshot()}

    _run(exchange)


def _idle(slot: int) -> bytes:
    return (1 | slot << 1 | _IDLE << 10 | 511 << 27).to_bytes(5, "little")


def _at(slot: int, x: int, y: int, z: int) -> bytes:
    """A state with an absolute position and nothing else that changed."""
    value, width = 1 | slot << 1, 10
    fields = ((1, 1), (1, 1), (0, 1), (x, 16), (1, 1), (y, 15), (z, 16), (0, 1), (0, 1), (0, 2))
    for field, size in (*fields, (0, 1), (0, 1), (511, 9)):
        value |= field << width
        width += size
    return value.to_bytes((width + 7) // 8, "little")


@pytest.mark.parametrize(
    ("body", "event"),
    [
        # captures/own-server-two-real-clients and original-real-shots: what a real client sent
        # reliably, and the event in the original server's unreliable state.
        ("018868462cf7adf603ef99d818fbdd1f4b3501fdfd7706ff01", "0001000"),  # Action 2, a shot.
        ("01483883ff", "0010000"),
        ("01483b83ff", "0010110"),
        ("01484101a00000000000000000000000001811c38c19e00cfe03", "0010100000101000000000000101000"),
    ],
)
def test_reliable_events_reach_the_other_player(body: str, event: str) -> None:
    raw = bytes.fromhex(body)

    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            bert = _Client(host, "Bert", 1002)
            await bert.join()
            await bert.settle()
            await anna.settle()
            bert.snapshots.clear()
            anna.sent += 1
            wire = datagram.encode_datagram(
                anna.received, (datagram.Record(2, 4, anna.sent, raw),), 0
            )
            await anna.send(wire)
            await anna.send(wire)  # A repetition is not a second shot.
            await bert.until(lambda: len(bert.snapshots) >= 5)
            (state,) = [body for body in bert.snapshots if body != empty_snapshot()]
            text = f"{int.from_bytes(state, 'little'):0{8 * len(state)}b}"[::-1]
            assert text.startswith("0" * 10 + "01" + event)
            assert text[12 + len(event) :].startswith("111")  # End of events, then an item.

    _run(exchange)


def test_events_of_one_player_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(peer_module, "_EVENT_RATE", 0)
    monkeypatch.setattr(peer_module, "_EVENT_BURST", 3)
    shot = bytes.fromhex("01483883ff")

    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            bert = _Client(host, "Bert", 1002)
            await bert.join()
            await bert.settle()
            await anna.settle()
            bert.snapshots.clear()
            other = (int.from_bytes(shot, "little") | 1 << 1).to_bytes(len(shot), "little")
            for bad in (other, shot[:2], shot + bytes(gs._MAX_STATE)):
                anna.sent += 1
                record = datagram.Record(2, 4, anna.sent, bad)
                await anna.send(datagram.encode_datagram(anna.received, (record,), 0))
            await bert.until(lambda: host._peers[0].last_received == anna.sent)
            assert host._peers[0].event_allowance.left == 1  # The oversized one did not count.
            host._peers[0].event_allowance.left = 3
            first = anna.sent + 1
            many = tuple(datagram.Record(2, 4, first + i, shot) for i in range(50))
            anna.sent += len(many)
            await anna.send(datagram.encode_datagram(anna.received, many, 0))
            await bert.until(lambda: host._peers[0].last_received == anna.sent)
            await bert.until(lambda: bert.snapshots.count(empty_snapshot()) >= 5)
            assert len(bert.snapshots) - bert.snapshots.count(empty_snapshot()) == 3

    _run(exchange)


@pytest.mark.parametrize("unknown", ["roster", "spawn"])
def test_movement_waits_until_the_player_is_announced(unknown: str) -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            bert = _Client(host, "Bert", 1002)
            if unknown == "roster":  # Bert has not acknowledged the roster with Anna in it.
                await anna.join()
                await bert.ack()
                await bert.wait_for(0)
                bert.silent = True
                await bert.say(_for_slot(bytes.fromhex("3401000000d800cc"), bert.number))
                await bert.wait_for(21)
            else:  # Bert has not acknowledged Anna's spawn record.
                await bert.load()
                await bert.settle()
                await anna.load()
                await anna.choose()
                bert.silent = True
                await anna.say(_CHOICE)
                await anna.until(lambda: len(anna.spawns()) == 1)
                await anna.settle()
                await bert.until(lambda: len(bert.spawns()) == 1)
            bert.snapshots.clear()
            await anna.act(_idle(0))
            await bert.until(lambda: len(bert.snapshots) >= 4)
            assert encode_snapshot(0, _IDLE, 17) not in bert.snapshots
            await bert.ack()
            await bert.settle()
            await anna.act(_idle(0))
            await bert.until(lambda: encode_snapshot(0, _IDLE, 17) in bert.snapshots)

    _run(exchange)


def test_late_and_repeated_states_are_not_passed_on() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            bert = _Client(host, "Bert", 1002)
            await bert.join()
            await bert.settle()
            for sequence, expected in (
                (50, 1),
                (50, 1),
                (10, 1),
                (51, 2),
                (0x8010, 3),
                (0x10002, 4),
            ):
                anna.acting = sequence
                await anna.act(_idle(0))
                seen = len(bert.snapshots)
                await bert.until(lambda seen=seen: len(bert.snapshots) >= seen + 4)  # type: ignore[misc]
                assert bert.snapshots.count(encode_snapshot(0, _IDLE, 17)) == expected
            # Only one state per datagram, and none that is unreasonably long.
            state = datagram.Record(0, 4, 0x10003, _idle(0))
            many = tuple(datagram.Record(0, 4, 0x10003 + n, state.body) for n in range(50))
            await anna.send(datagram.encode_datagram(anna.received, many))
            long = datagram.Record(0, 4, 0x10060, bytes(200))
            await anna.send(datagram.encode_datagram(anna.received, (long,)))
            seen = len(bert.snapshots)
            await bert.until(lambda: len(bert.snapshots) >= seen + 4)
            assert bert.snapshots.count(encode_snapshot(0, _IDLE, 17)) == 5

    _run(exchange)


def test_later_roster_has_the_players_present_positions() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            start = host._peers[0].position
            await anna.act(_at(0, 30000, 4000, 40000))
            while host._peers[0].position == start:
                await asyncio.sleep(0.005)
            # A reliable state can be a late repetition: it must not move the player back.
            anna.sent += 1
            late = datagram.Record(2, 4, anna.sent, _at(0, 100, 100, 100))
            await anna.send(datagram.encode_datagram(anna.received, (late,), 0))
            while host._peers[0].last_received != anna.sent:
                await asyncio.sleep(0.005)
            bert = _Client(host, "Bert", 1002)
            await bert.load()
            # captures/original-two-clients-actions: bit 196 of a roster after "Anna".
            position = _bits(bert.reliable[1], 196, 96).to_bytes(12, "little")
            assert struct.unpack("<3f", position) == pytest.approx(
                AFRICA1.geometry.position(30000, 4000, 40000), abs=1e-4
            )

    _run(exchange)


def test_joining_while_another_player_loads() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            bert = _Client(host, "Bert", 1002)  # Only connected so far.
            carl = _Client(host, "Carl", 1003)
            await anna.ack()
            await anna.wait_for(0)
            settings = _SETTINGS
            assert anna.reliable[0] == messages.settings(settings, [(b"Anna", 2, 0)])
            await bert.load()
            await anna.say(bytes.fromhex("3401000000d800cc"))
            await anna.wait_for(21)
            everybody = messages.roster(
                [
                    (dpnid, name, messages.Score(), None)
                    for dpnid, name in ((1001, b"Anna"), (1002, b"Bert"), (1003, b"Carl"))
                ],
                AFRICA1.world,
            )
            assert anna.reliable[1] == bert.reliable[1] == everybody
            # Loading the map again changes nothing.
            await anna.say(bytes.fromhex("3401000000d800cc"))
            await anna.settle()
            await carl.join()
            await anna.until(lambda: len(anna.spawns()) == 1)
            assert sum(_subtype(body) == 21 for body in anna.reliable) == 1

    _run(exchange)


def test_reused_number_belongs_to_the_new_player() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            bert = _Client(host, "Bert", 1002)
            await bert.join()
            assert set(host._peers[0].announced) == {0, 1}
            host.release(1002)
            assert set(host._peers[0].announced) == {0}

    _run(exchange)


@pytest.mark.parametrize("border", [0x10000, 0x400000, 0x800000])
def test_record_numbers_have_no_end(border: int) -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            await anna.settle()
            peer = host._peers[0]
            assert not peer.unacked
            peer.last_sent = peer.acked = peer.last_received = border - 2
            peer.next_update_seq = border - 2
            peer.last_state = border - 2
            assert peer.is_newer_state(border - 1 - 0x800000)  # As read from the wire.
            assert peer.is_newer_state(border)
            assert not peer.is_newer_state(border - 1)
            for number in (border - 1, border, border + 1):
                host._send_reliable(peer, b"x")
                assert peer.unacked[-1].record.sequence == number
                record = datagram.Record(2, 8, number, bytes.fromhex("01487883ff"))
                await anna.send(datagram.encode_datagram(number, (record,)))
                while peer.unacked:
                    await asyncio.sleep(0.005)
                assert peer.last_received == number

    _run(exchange)


def test_object_numbers_are_reused_when_they_run_out() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            assert host._peers[0].first_object == 37
            assert host._free_objects(13) == 50
            host._next_object = 1930
            assert host._free_objects(12) == 1930
            assert host._free_objects(13) == 50  # 37-49 are Anna's.
            assert host._free_objects(1893) is None
            peer = host._peers[0]
            peer.first_object, peer.items = 60, {}
            assert host._free_objects(13) == 37

    _run(exchange)


def test_oversized_input_cannot_stop_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            bert = _Client(host, "Bert", 1002)
            await bert.load()
            await bert.choose()
            value = int.from_bytes(_for_slot(_CHOICE, 1), "little")
            for extra in (100, 8000):  # macOS sends at most 9216 bytes.
                name = int.from_bytes(b"A" * extra, "little")
                body = value & (1 << 69) - 1 | name << 69 | value >> 69 << 69 + 8 * extra
                await bert.say(body.to_bytes(len(_CHOICE) + extra, "little"))
                bert.sent -= extra > 1000  # Too large a datagram is not even received.
            await bert.settle()
            assert bert.spawns() == []
            waiting, sent = len(host._peers[0].unacked), host._peers[0].last_sent
            with pytest.raises(datagram.DecodeError):
                host._send_reliable(host._peers[0], bytes(20000))
            assert (len(host._peers[0].unacked), host._peers[0].last_sent) == (waiting, sent)
            # Whatever else fails, the other players are still served.
            broken = host._resend_oldest
            monkeypatch.setattr(host, "_resend_oldest", lambda peer, now: 1 / 0)
            await asyncio.sleep(0.12)
            monkeypatch.setattr(host, "_resend_oldest", broken)
            anna.snapshots.clear()
            await anna.until(lambda: len(anna.snapshots) >= 5)

    _run(exchange)


def test_leaving_player_is_reported_and_number_is_not_reused_at_once() -> None:
    changes = []

    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            bert = _Client(host, "Bert", 1002)
            await bert.join()
            host.on_peers_changed = lambda: changes.append(host.player_count)
            host.release(4242)  # Not a player.
            assert changes == []
            host.release(1002)
            assert changes == [1]
            assert await anna.wait_for(2) == messages.player_left(1002)
            carl = _Client(host, "Carl", 1003)
            assert carl.number == 2
            assert host.round_elapsed is not None
            host.release(1001)
            host.release(1003)
            assert host.round_elapsed is None
            assert _Client(host, "Dora", 1004).number == 3  # Carl's client may still send.

    _run(exchange)


def test_server_full_and_names_are_bounded() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            for index in range(len(AFRICA1.spawns)):
                assert host.admit("x\0\n" + "ł" * 80, index + 2, "127.0.0.1") == index
            assert host.admit("late", 99, "127.0.0.1") is None
            assert host._peers[0].name == b"x" + b"?" * 30
            host.release(2)
            assert host.admit("\0", 100, "127.0.0.1") == len(AFRICA1.spawns)
            assert host._peers[len(AFRICA1.spawns)].name == b"Player"
        async with _hosting(points=False) as host:
            assert [host.admit("a", n, "127.0.0.1") for n in (2, 3, 4)] == [0, 1, None]

    _run(exchange)


def test_strangers_cannot_open_or_take_over_a_session() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            client = _Client(host)
            await client.join()
            await client.settle()
            peer = host._peers[client.number]
            address = peer.address
            wire = datagram.encode_ack(client.received, client.number)
            host.datagram_received(wire, ("192.0.2.7", 4000))
            assert peer.address == address
            host.datagram_received(datagram.encode_ack(-1, 5), ("127.0.0.1", 4000))
            assert host.peer_count == 1
            for junk in (
                b"",
                b"\x80" * 8,
                datagram.encode(bytes(3) + b"\x80" + bytes(8)),
                bytes(600),
            ):
                host.datagram_received(junk, ("127.0.0.1", 4000))

    _run(exchange)


@pytest.mark.parametrize("broken", ["order", "short", "slot"])
def test_wrong_selection_cannot_spawn_player(broken: str) -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            client = _Client(host)
            await client.load()
            await client.choose()
            if broken == "order":
                client.sent += 1
            body = _CHOICE[:15] if broken == "short" else _CHOICE
            await client.say(_for_slot(body, 3) if broken == "slot" else body)
            client.snapshots.clear()
            await client.until(lambda: len(client.snapshots) >= 3)
            assert client.spawns() == []
            client.sent = host._peers[0].last_received
            await client.say(_CHOICE)
            await client.until(lambda: len(client.spawns()) == 1)

    _run(exchange)


def test_teams_are_balanced_and_can_be_chosen() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            teams = []
            for index, wanted in enumerate((2, 2, 2, 1, 2)):
                client = _Client(host, "Bot", 1000 + index)
                await client.load()
                await client.choose(wanted)
                teams.append(host._peers[client.number].team)
            assert teams == [1, 0, 1, 1, 0]

    _run(exchange)


def test_map_without_spawn_positions_stops_before_spawn_record() -> None:
    async def exchange() -> None:
        async with _hosting(points=False) as host:
            client = _Client(host)
            await client.load()
            await client.choose()
            await client.say(_CHOICE)
            client.snapshots.clear()
            await client.until(lambda: len(client.snapshots) >= 3)
            assert client.spawns() == []
            assert host.player_count == 1

    _run(exchange)


def test_clock_follows_the_round(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 100.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)
    monkeypatch.setattr(gs, "_PEER_IDLE_TIMEOUT", 1000)

    async def exchange() -> None:
        nonlocal now
        async with _hosting(round_limit=1) as host:
            client = _Client(host)
            await client.join()
            assert host.round_elapsed == 0
            now += 25.0
            assert host._clock_body(now) == messages.clock(25_000, 35_100, [(0, messages.Score())])
            now += 35.05  # The round is over: its clock stops, as recorded.
            await client.wait_for(13)
            now += 4.0
            assert host._clock_body(now) == messages.clock(60_000, 74_150, [(0, messages.Score())])

    _run(exchange)


def test_everybody_gets_the_clock() -> None:
    async def exchange() -> None:
        async with _hosting(periodic_interval=0.05) as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            bert = _Client(host, "Bert", 1002)
            await bert.join()
            for client in (anna, bert):
                done = sum(_subtype(body) == 8 for body in client.reliable)
                assert len(await client.wait_for(8, done + 2)) == 43  # Both players are listed.

    _run(exchange)


def test_probes_match_the_recording() -> None:
    # The original server to a real client: its first probes, 2 s and 2.0 s apart.
    for number, tick in ((1, 144068), (2, 148092), (3, 152140)):
        probe = datagram.question(number, tick // 2, 0)
        assert probe == datagram.Probe(2 * number, tick, 0x40)
    # The number has 8 bits and the time 32; both reach into the next byte.
    assert datagram.question(255, 0xFFFFFFFF, 3) == datagram.Probe(0xFE, 0xFFFFFFFF, 0x41, 3)
    assert datagram.question(256, 0, 3) == datagram.Probe(0, 0, 0x40, 3)


def test_clients_answer_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_PROBE_INTERVAL", 0.1)

    async def exchange() -> None:
        async with _hosting() as host:
            client = _Client(host)
            await client.join()
            peer = host._peers[client.number]
            await client.until(lambda: peer.questions > 3 and peer.asked is None)

    _run(exchange)


def test_ping_is_half_of_what_an_answer_takes(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)

    async def exchange() -> None:
        nonlocal now
        async with _hosting() as host:
            await _duel(host)
            anna, bert = host._peers[0], host._peers[1]
            assert anna.address is not None
            sent: list[bytes] = []
            transport = host._transport
            assert transport is not None
            monkeypatch.setattr(
                host, "_transport", SimpleNamespace(sendto=lambda d, _: sent.append(d))
            )
            now += 2.1
            host._ask_for_answers(now)
            host._ask_for_answers(now + 1)
            assert len(sent) == 2 and anna.asked is not None
            probe = datagram.decode_probe(sent[0])
            assert probe == anna.asked
            now += 0.09
            late = replace(probe, probe_id=probe.probe_id + 1)
            for wrong in (
                replace(late, tick=late.tick + 2),
                replace(late, probe_id=late.probe_id + 2),
            ):
                host._answer_probe(wrong, anna.address)
                assert anna.score.ping == 0
            host._answer_probe(late, anna.address)
            assert (anna.score.ping, bert.score.ping) == (45, 0)
            now += 1
            host._answer_probe(late, anna.address)  # Repeated.
            assert anna.score.ping == 45
            assert len(sent) == 2
            anna.score.kills = 1
            host._start_round(now)
            assert anna.score == messages.Score(ping=45)
            monkeypatch.setattr(host, "_transport", transport)

    _run(exchange)


def test_removal_matches_the_recording() -> None:
    # hd2_v4_loopback.pcapng: 300 s after the player's last turn; the last 6 bits are garbage.
    recorded = bytes.fromhex("34020000600000000000000060ee")
    built = messages.removed(0, messages.INACTIVITY)
    assert len(built) == len(recorded)
    assert _bits(built, 0, 106) == _bits(recorded, 0, 106)


def test_idle_players_and_slow_ones_are_told_to_go(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)

    async def exchange() -> None:
        nonlocal now
        async with _hosting() as host:
            await _duel(host)
            anna, bert = host._peers[0], host._peers[1]
            told: list[bytes] = []
            monkeypatch.setattr(host, "_broadcast", told.append)

            host._send_away(now + 1000)
            assert told == []  # No limits.
            host.set_patience(0, 300)
            now += 299
            host._send_away(now)
            assert told == []
            writer = BitWriter()  # As a client sends a line of chat.
            for value, width in ((20, 5), (3, 32), (1, 32), (0, 32), (0, 1)):
                writer.add(value, width)
            writer.text(b"hello")
            writer.add(19, 5)
            line = writer.value.to_bytes((writer.width + 7) // 8, "little")
            host._handle_reliable(bert, line, old_round=False)
            assert len(told) == 1
            told.clear()
            now += 1
            host._send_away(now)
            assert told == [messages.removed(0, messages.INACTIVITY)]
            host._send_away(now + 299)
            assert told[1:] == [messages.removed(1, messages.INACTIVITY)]
            assert list(host._peers) == [0, 1]  # The clients leave by themselves.

            told.clear()
            host.set_patience(90, 0)
            anna.answer_time, bert.answer_time = 91, 90
            for _ in range(2):
                host._send_away(now)
            assert told == []
            anna.answer_time = 1
            host._send_away(now)
            assert told == []
            anna.answer_time = 91
            host._send_away(now)
            assert told == [messages.removed(0, messages.HIGH_PING)]

    _run(exchange)


def test_what_counts_as_doing_something(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)

    async def exchange() -> None:
        nonlocal now
        async with _hosting() as host:
            await _duel(host)
            anna = host._peers[0]
            shot = bytes.fromhex("018868462cf7adf603ef99d818fbdd1f4b3501fdfd7706ff01")
            for body, newest, counts in (
                (_idle(0), True, False),
                (_at(0, 30000, 100, 30000), True, True),
                (_at(0, 30000, 100, 30000), True, False),  # Clients at rest repeat it.
                (_at(0, 30001, 100, 30000), True, True),
                (shot, False, True),
                # hd2_v4_loopback.pcapng, before the removal: the last steps, the last turn, rest.
                (bytes.fromhex("01dca59c0c2f65f01f"), True, True),
                (bytes.fromhex("01e438be64f09f"), True, True),
                (bytes.fromhex("010432f86f"), True, False),
            ):
                now += 10
                host._relay_state(anna, body, newest=newest)
                assert (anna.active_at == now) == counts, body.hex()

            assert anna.is_moved_by(PlayerState(0, 0, yaw=1.0))
            assert anna.is_moved_by(PlayerState(0, 0, pitch=1.0))
            here = PlayerState(0, 0, position=(1.0, 2.0, 3.0))
            assert anna.is_moved_by(here)
            monkeypatch.setattr(host._vehicles, "ammunition", lambda state: None)
            monkeypatch.setattr(host._fight, "fire", lambda *shot: None)
            anna.seat = 5, 1  # The place is the car's.
            assert not anna.is_moved_by(here)
            for state, counts in (
                (VehicleState(5, 0, 0, 1), False),
                (VehicleState(5, 0, 0, 1, step=(1.0, 0.0, 0.0)), True),
                (VehicleState(5, 0, 0, 1, shots=(Shot((1.0, 0.0, 0.0), (0.0, 0.0, 0.0)),)), True),
            ):
                now += 10
                host._relay_vehicle(anna, state, newest=False)
                assert (anna.active_at == now) == counts, state

    _run(exchange)


def test_silent_player_is_dropped_and_probes_keep_one_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gs, "_PEER_IDLE_TIMEOUT", 0.3)
    dropped: list[int] = []

    async def exchange() -> None:
        async with _hosting() as host:
            host.on_dropped = dropped.append
            loading = _Client(host, "Anna", 1001)
            _Client(host, "Bert", 1002)
            loop = asyncio.get_running_loop()
            end = loop.time() + 0.6
            while loop.time() < end:
                await loading.send(_FRAME_228)
                await asyncio.sleep(0.03)
            assert list(host._peers) == [0]
            assert dropped == [1002]

    _run(exchange)


def test_peer_that_acknowledges_nothing_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_MAX_UNACKED", 3)

    async def exchange() -> None:
        async with _hosting(periodic_interval=0.01) as host:
            await _Client(host).join()
            while host.peer_count:
                await asyncio.sleep(0.01)

    _run(exchange)


def test_door_records_match_captures() -> None:
    # captures/doors-original-2026-12-22e.pcap, frames 1499/1529 and 2856/2886. The game does
    # not clear the four bits after the last field, so they are left out.
    for request, finished, door in (
        ("0d80b1910000e009", "8d04cc", 36),
        ("0d80b1850000e009", "2d04cc", 33),
    ):
        assert messages.used_door(bytes.fromhex(request), 0) == door
        assert messages.used_door(bytes.fromhex(request), 1) is None  # Somebody else's door.
        fields = int.from_bytes(bytes.fromhex(finished), "little") & 0xFFFFF
        assert int.from_bytes(messages.action_finished(door), "little") == fields
    for other in (
        "",
        "0148f536bc",
        "0d80b1",
        "0d80b1910000",
        "0d80b1010000e009",
        "0d80b1910000e00900",
        "ff" * 8,
    ):
        assert messages.used_door(bytes.fromhex(other), 0) is None


def test_chat_reaches_everybody_at_a_limited_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    line = bytes.fromhex("7400000000000000805978605a5e5dda1b1cc01c")
    monkeypatch.setattr(peer_module, "_MESSAGE_RATE", 0)
    monkeypatch.setattr(peer_module, "_MESSAGE_BURST", 2)

    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            bert = _Client(host, "Bert", 1002)
            await bert.load()
            await bert.say(line)  # In the name of player 0.
            for _ in range(3):  # The third one is too much.
                await bert.say(_for_slot(line, 1))
            await anna.say(line)
            for client in (anna, bert):
                for count, slot in ((1, 1), (2, 1), (3, 0)):
                    assert _bits(await client.wait_for(4, count), 37, 32) == slot

    _run(exchange)


def test_door_use_is_shown_once_to_everybody(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_DOOR_MOVE_TIME", 0.1)
    action, finished = bytes.fromhex("0d80b1910000e009"), bytes.fromhex("8d040c")

    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            bert = _Client(host, "Bert", 1002)
            await bert.join()
            await anna.until(lambda: len(anna.spawns()) == 2)
            await anna.say(bytes.fromhex("01487883ff"))  # Not a door, not answered.
            # Action 27 with thing 41, a gun.
            await anna.say((int.from_bytes(action, "little") + (5 << 26)).to_bytes(8, "little"))
            await anna.say(action)
            anna.sent -= 1
            await anna.say(action)  # The same record again.
            for client in (anna, bert):
                await client.until(lambda client=client: finished in client.reliable)  # type: ignore[misc]
                assert client.reliable[-2:] == [action, finished]
            # The door stands open for whoever joins now, and is closed again when all have left.
            late = _Client(host, "Late", 1003)
            await late.load()
            players = [(p.dpnid, p.name, p.score, p.soldier()) for p in host._peers.values()]
            assert late.reliable[1] == messages.roster(players, AFRICA1.world, {36})
            assert late.reliable[1] != messages.roster(players, AFRICA1.world)
            for client in (anna, bert, late):
                host.release(client.dpnid)
            assert not host._fight.used

    _run(exchange)


def test_first_places_are_random() -> None:
    async def exchange() -> None:
        places = set()
        for seed in range(8):
            async with _hosting() as host:
                host._random = Random(seed)
                client = _Client(host, "Anna", 1001)
                await client.join()
                places.add(host._peers[0].spawn)
        assert len(places) > 2
        assert places <= set(AFRICA1.spawns)

    _run(exchange)


def test_lost_records_are_repeated_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_RESEND_DELAY", 0.02)

    async def exchange() -> None:
        async with _hosting() as host:
            client = _Client(host)
            await client.join()
            await client.settle()
            peer = host._peers[client.number]
            first = client.received + 1
            for body in (b"one", b"two"):
                host._send_reliable(peer, body)

            async def sequences(count: int) -> list[int]:
                found: list[int] = []
                while len(found) < count:
                    records = datagram.parse_records(datagram.decode(await client.packet()))
                    # Every captured reliable record follows an update record.
                    assert records[0].tag == 0
                    found += [record.sequence for record in records if record.tag == 2]
                return found

            while await sequences(1) != [first + 1]:  # Both first copies are lost.
                pass
            assert await sequences(2) == [first, first]
            await client.send(datagram.encode_ack(first))
            while await sequences(1) != [first + 1]:
                pass
            await client.send(datagram.encode_ack(first + 1))
            while peer.unacked:
                await asyncio.sleep(0.01)

    _run(exchange)


def test_repetition_backs_off() -> None:
    host = gs.GameSessionHost()
    peer = peer_module.Peer(0, 1, b"a", "127.0.0.1", 0.0)
    item = peer_module.Unacked(1, datagram.Record(2, 8, 1, b"x"), b"", 0.0, gs._RESEND_DELAY)
    peer.unacked.append(item)
    sent = []
    for tick in range(1, 201):  # Ten seconds of the 50 ms loop.
        host._resend_oldest(peer, tick * 0.05)
        if item.sent_at == tick * 0.05:
            sent.append(item.sent_at)
    gaps = [round(b - a, 2) for a, b in zip([0.0, *sent], sent, strict=False)]
    assert gaps == pytest.approx([0.25, 0.5, 1, 2, 2, 2, 2], abs=0.051)


def _aim(client: _Client, target: messages.Vector, height: float = 1.25) -> bytes:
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


async def _shoot(client: _Client, body: bytes) -> None:
    client.sent += 1
    record = datagram.Record(2, 4, client.sent, body, client.other_round)
    await client.send(datagram.encode_datagram(client.received, (record,), client.number))
    await client.settle()


def _hits(client: _Client) -> list[tuple[int, int, int, int]]:
    """Victim, health left, part and shooter of every hit."""
    hits = []
    for body in client.reliable:
        if _bits(body, 0, 5) != 13:
            continue
        at = 15
        if _bits(body, at, 5) == 10:  # The dead first lose what was in the hands.
            at += 5 + 16 + 8 + 1 + 8 * _bits(body, at + 29, 1) + 4 + 1 + 16
        if _bits(body, at, 5) == 1:
            health, part = _bits(body, at + 5, 10), _bits(body, at + 19, 4)
            hits.append((_bits(body, 5, 10), health, part, _bits(body, at + 23, 16)))
    return hits


def _weapon(number: int, thing: int = 0) -> messages.Dropped:
    """What a dead player loses who faces along x, if all random numbers are 0."""
    return messages.Dropped(number, 127, 159, 3, thing)


async def _duel(host: gs.GameSessionHost) -> tuple[_Client, _Client]:
    anna = _Client(host, "Anna", 1001)
    await anna.join()
    bert = _Client(host, "Bert", 1002)
    await bert.join()
    await anna.until(lambda: len(anna.spawns()) == 2)
    await anna.settle()
    await bert.settle()
    return anna, bert


def test_rank_follows_the_points(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with _hosting(point_limit=0) as host:
            anna, bert = await _duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            victim.health = 0
            for points, sent in ((8, 0), (9, 1), (10, 1)):
                shooter.score.points = points
                host._fight.count_death(shooter, victim)
                await bert.until(lambda: not host._peers[1].unacked)
                assert bert.reliable.count(messages.promoted(0, 1)) == sent
            # Who joins now sees the rank before the name, and the side of the uniform.
            assert victim.loadout is not None
            victim.loadout = replace(victim.loadout, slots=(0xFFFF, 143, 0xFFFF, 0xFFFF, 0xFFFF))
            late = _Client(host, "Late", 1003)
            await late.load()
            assert late.reliable[0] == messages.settings(
                _SETTINGS,
                [(b"Anna", messages.ALLIES, 1), (b"Bert", messages.AXIS, 0), (b"Late", 2, 0)],
            )
            # The own grenade takes the point and the rank.
            shooter.score.points, shooter.health = 10, 0
            host._fight.count_death(shooter, shooter)
            await anna.until(lambda: messages.promoted(0, 0) in anna.reliable)

    _run(exchange)


def test_player_is_wounded_dies_and_returns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with _hosting(periodic_interval=0.1) as host:
            anna, bert = await _duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot = _aim(anna, victim.position)
            await _shoot(anna, shot)
            await _shoot(anna, shot)
            # A Bren takes 550 of the soldier's 585, as in the recorded hit; everybody hears.
            for client in (anna, bert):
                await client.until(lambda client=client: len(_hits(client)) == 2)  # type: ignore[misc]
                assert _hits(client) == [(1, 35, 0, 0), (1, 0, 0, 0)]
            assert (shooter.score, victim.score) == (messages.Score(1, 1), messages.Score(0, 0, 1))
            clocks = sum(_subtype(b) == 8 for b in bert.reliable)
            clock = await bert.wait_for(8, clocks + 2)
            assert _bits(clock, 43, 46) == 1 | 1 << 11
            assert _bits(clock, 43 + 52, 46) == 1 << 21

            # The dead neither act nor stop bullets, and new players learn of them.
            anna.snapshots.clear()
            await bert.act(_idle(1))
            await _shoot(bert, _aim(bert, shooter.position))
            await _shoot(anna, shot)
            await anna.until(lambda: len(anna.snapshots) >= 4)
            assert set(anna.snapshots) == {empty_snapshot()}
            assert shooter.health == 585
            soldier = victim.soldier()
            assert soldier is not None
            assert soldier.health == 0

            # The client asks for the next life by itself; the first choice no longer counts.
            old, old_objects = victim.spawn, victim.first_object
            await bert.say(_for_slot(_CHOICE, 1))
            await bert.settle()
            assert victim.health == 0
            again = (int.from_bytes(_CHOICE, "little") | 1 << 5).to_bytes(len(_CHOICE), "little")
            await bert.say(_for_slot(again, 1))
            body = await bert.wait_for(3)
            assert await anna.wait_for(3) == body
            assert victim.spawn is not None
            assert victim.loadout is not None
            assert body == messages.respawned(1, victim.spawn, victim.loadout, 63, AFRICA1.geometry)
            assert (victim.health, old_objects, victim.first_object) == (585, 50, 63)
            assert victim.spawn != shooter.spawn
            assert old is not None
            assert victim.position == AFRICA1.geometry.position(
                victim.spawn.x, victim.spawn.y, victim.spawn.z
            )
            assert victim.score.deaths == 1
            await bert.settle()
            anna.snapshots.clear()
            await anna.settle()
            await bert.act(_idle(1))
            await anna.until(lambda: encode_snapshot(1, _IDLE, 17) in anna.snapshots)

    _run(exchange)


def test_states_from_before_the_respawn_are_ignored() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            victim = host._peers[1]
            victim.health = 0
            again = (int.from_bytes(_CHOICE, "little") | 1 << 5).to_bytes(len(_CHOICE), "little")
            bert.silent = True
            await bert.say(_for_slot(again, 1))
            await bert.wait_for(3)
            await anna.wait_for(3)  # It travels with the first state of the new life.
            bert.received -= 1  # The client has not handled the record yet.
            start = victim.position
            assert victim.health == 585
            anna.snapshots.clear()
            await bert.act(_at(1, 30000, 3400, 40000))
            await anna.until(lambda: len(anna.snapshots) >= 4)
            assert set(anna.snapshots) == {empty_snapshot()}
            assert victim.position == start
            bert.received += 1
            await anna.settle()
            await bert.act(_at(1, 30000, 3400, 40000))
            await anna.until(lambda: set(anna.snapshots) != {empty_snapshot()})
            assert victim.position == AFRICA1.geometry.position(30000, 3400, 40000)

    _run(exchange)


def test_shots_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_SPAWN_PROTECTION", 0)
    monkeypatch.setattr(fight.combat, "WEAPONS", {29: fight.combat.Weapon(1, 100, 0)})

    async def exchange() -> None:
        async with _hosting() as host:
            anna, _ = await _duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot = _aim(anna, victim.position)
            for _ in range(60):  # No real client reports a shot in an unreliable state.
                await anna.act(shot)
            await asyncio.sleep(0.1)
            assert victim.health == 585
            shooter.event_allowance.rate = 0
            shooter.event_allowance.left = 3
            for _ in range(6):
                await _shoot(anna, shot)
            assert victim.health == 582

    _run(exchange)


def test_shots_that_do_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna, _ = await _duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot = _aim(anna, victim.position)
            await _shoot(anna, shot)  # Just spawned.
            assert victim.health == 585
            victim.protected_until = 0
            await _shoot(anna, _aim(anna, victim.position, 2.0))  # Over the head.
            assert victim.health == 585
            here = shooter.position
            shooter.position = (here[0] + 5, *here[1:])  # The muzzle is somewhere else.
            await _shoot(anna, shot)
            assert victim.health == 585
            shooter.position = here
            monkeypatch.setattr(fight.combat, "WEAPONS", {})  # Not a gun.
            await _shoot(anna, shot)
            assert victim.health == 585
            monkeypatch.undo()
            await _shoot(anna, shot)
            assert victim.health == 35

    _run(exchange)


def _again(slot: int) -> bytes:
    body = (int.from_bytes(_CHOICE, "little") | 1 << 5).to_bytes(len(_CHOICE), "little")
    return _for_slot(body, slot)


def test_round_ends_at_the_point_limit_and_begins_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_SPAWN_PROTECTION", 0)
    monkeypatch.setattr(gs, "_BREAK", 1.0)
    monkeypatch.setattr(gs, "_RESTART_WARM_UP", 1.2)

    async def exchange() -> None:
        async with _hosting(point_limit=1) as host:
            anna, bert = await _duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot = _aim(anna, victim.position)
            await _shoot(anna, shot)
            assert host._phase is gs._Phase.PLAYING
            await _shoot(anna, shot)
            for client in (anna, bert):
                await client.wait_for(13)
                clock, over = client.reliable[-2:]
                assert _subtype(clock) == 8
                assert _bits(clock, 43, 46) == 1 | 1 << 11
                assert over == messages.round_over()

            # Kills no longer count, but a new life is possible.
            await bert.say(_again(1))
            await bert.wait_for(3)
            await bert.settle()
            for _ in range(2):
                await _shoot(anna, _aim(anna, victim.position))
            assert victim.health == 0
            assert (shooter.score, victim.score) == (messages.Score(1, 1), messages.Score(0, 0, 1))

            for client in (anna, bert):
                await client.wait_for(12)
                assert client.reliable[-3:] == [
                    messages.round_restart(),
                    AFRICA1.world.reset(),
                    messages.teams([(0, 1), (1, 0)]),
                ]
                assert client.other_round
            assert host.round_elapsed == 0

            # Who joins now starts with the first round's bit and sees nobody dead or armed.
            late = _Client(host, "Late", 1003)
            await late.load()
            soldiers = [host._peers[slot].soldier() for slot in (0, 1)]
            for soldier in soldiers:
                assert soldier is not None
                assert (soldier.health, soldier.loadout.object_count) == (585, 0)
            assert not late.other_round
            await late.choose()
            await late.say(_for_slot(_CHOICE, 2))
            await late.until(lambda: len(late.spawns()) == 1)
            assert host._peers[2].first_object == 37  # The numbers begin again.

            for client in (anna, bert, late):
                starts = 2 if client is anna else 1
                await client.wait_for(11, starts)
            assert all(p.score == messages.Score() for p in host._peers.values())
            elapsed = host.round_elapsed
            assert elapsed is not None
            assert elapsed < 1

            # The clients ask for their next life themselves and everything works as before.
            await anna.settle()
            await anna.say(_again(0))
            body = await bert.wait_for(3, 2)
            assert _bits(body, 37, 32) == 0
            assert (shooter.health, shooter.awaits_round) == (585, False)
            await anna.wait_for(3, 2)
            await anna.settle()
            await bert.settle()
            bert.snapshots.clear()
            await anna.act(_idle(0))
            await bert.until(lambda: encode_snapshot(0, _IDLE, 17) in bert.snapshots)

    _run(exchange)


def test_round_bit_changes_back_with_every_round(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_BREAK", 0)
    monkeypatch.setattr(gs, "_RESTART_WARM_UP", 0)
    now = 100.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)
    monkeypatch.setattr(gs, "_PEER_IDLE_TIMEOUT", 1000)

    async def exchange() -> None:
        nonlocal now
        async with _hosting(round_limit=1) as host:
            client = _Client(host)
            await client.join()
            for count, other in ((1, True), (2, False), (3, True)):
                await client.settle()
                now += 60.0
                await client.wait_for(11, count + 1)
                assert client.other_round is other

    _run(exchange)


_RAIN = Weather((2, 4), (1, 2, 3, 4), (5, 6, 7, 8), 20.0, (1.0, 0.5), (25.0, 12.0), 9, (0, -1, 0))


def test_players_go_to_the_next_map_after_the_last_round(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_BREAK", 0)
    monkeypatch.setattr(gs, "_RESTART_WARM_UP", 0.5)
    monkeypatch.setattr(gs, "_PEER_IDLE_TIMEOUT", 1000)
    now = 100.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)

    async def exchange() -> None:
        nonlocal now
        async with _hosting(round_limit=1) as host:
            next_map = build_settings(replace(AFRICA1_ENTRY, name="Burma1"))
            points = replace(AFRICA1, world=replace(AFRICA1.world, weather=_RAIN, sounds=("a",)))
            asked = 0

            def map_over() -> None:
                nonlocal asked
                asked += 1
                if asked == 3:  # Its files were still being read.
                    host.set_map(next_map, points, 1, 0, None, 2)

            host.on_map_over = map_over
            host.set_map(_SETTINGS, AFRICA1, 1, 0, None, 2)
            anna, bert = await _duel(host)
            now += 60
            await anna.wait_for(7)
            assert asked == 0
            now += 0.6
            await anna.wait_for(11, 2)
            await anna.say(_again(0))
            await anna.wait_for(3)
            await anna.settle()
            host._fight.used.add(40)
            peer = host._peers[0]
            assert peer.in_game
            now += 60
            for client in (anna, bert):
                await client.wait_for(12, 2)
                await client.until(lambda c=client: c.reliable[-1] == points.world.weather_state())
                world = points.world
                assert client.reliable[-6:] == [
                    messages.next_map(next_map),
                    world.script_state(new_map=True),
                    world.reset(),
                    messages.map_ready(),
                    messages.teams([(0, 1), (1, 0)]),
                    world.weather_state(),
                ]
                assert not client.other_round
            assert asked == 3
            assert (peer.in_game, peer.loadout, peer.items, peer.health) == (False, None, {}, 0)
            assert not host._fight.used

            # A choice for the map before does not count.
            anna.other_round = True
            await anna.say(_for_slot(_CHOICE, 0))
            await anna.settle()
            assert not peer.in_game
            anna.other_round = False
            await anna.choose(0)
            await anna.settle()
            assert peer.team == 0
            now += 0.6
            await anna.wait_for(11, 3)
            await anna.say(_for_slot(_CHOICE, 0))
            await bert.until(lambda: len(bert.spawns()) == 2)
            assert peer.health == 585
            assert (peer.score, host._rounds) == (messages.Score(), 0)
            bert.snapshots.clear()
            await anna.until(lambda: len(anna.spawns()) == 3)
            await anna.settle()
            await anna.act(_idle(0))
            await bert.until(lambda: encode_snapshot(0, _IDLE, 17) in bert.snapshots)

            late = _Client(host, "Late", 1003)
            await late.load()
            assert late.reliable[0] == messages.settings(
                next_map, [(b"Anna", 1, 0), (b"Bert", messages.AXIS, 0), (b"Late", 2, 0)]
            )

    _run(exchange)


def test_more_players_than_start_positions_share_them() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            host.set_map(_SETTINGS, replace(AFRICA1, spawns=AFRICA1.spawns[:1]))
            for client in (anna, bert):
                await client.wait_for(6)
                await client.choose(0)
                await client.say(_for_slot(_CHOICE, client.number))
            await anna.until(lambda: len(anna.spawns()) == 4)
            assert host._peers[0].spawn == host._peers[1].spawn == AFRICA1.spawns[0]

    _run(exchange)


def test_player_who_loads_the_map_before_is_dropped() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            dropped: list[int] = []
            host.on_dropped = dropped.append
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            slow = _Client(host, "Slow", 1002)
            await slow.ack()
            await slow.wait_for(0)
            quick = _Client(host, "Quick", 1003)  # Has not asked for the settings yet.
            next_map = build_settings(replace(AFRICA1_ENTRY, name="Burma1"))
            host.set_map(next_map, AFRICA1)
            await anna.wait_for(6)
            loaded = _for_slot(bytes.fromhex("3401000000d800cc"), slow.number)
            records = tuple(datagram.Record(2, 8, number, loaded) for number in (0, 1))
            await slow.send(datagram.encode_datagram(slow.received, records, slow.number))
            await anna.wait_for(2)
            assert dropped == [1002]
            await quick.load()
            assert quick.reliable[0] == messages.settings(
                next_map, [(b"Anna", 1, 0), (b"Quick", 2, 0)]
            )
            assert not quick.other_round

    _run(exchange)


def test_messages_from_the_last_round_do_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_BREAK", 0)
    monkeypatch.setattr(gs, "_DOOR_MOVE_TIME", 0.3)

    async def exchange() -> None:
        async with _hosting(point_limit=1) as host:
            anna, bert = await _duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot, weapons = _aim(anna, victim.position), shooter.loadout
            items, worn = shooter.items, shooter.worn
            door = bytes.fromhex("0d80b1910000e009")
            await anna.say(door)  # Its movement would end after the restart.
            shooter.score.points = 1
            await anna.wait_for(12)
            await anna.settle()
            anna.other_round = False  # As if the client had not handled the restart yet.
            await anna.say(_again(0))
            await anna.settle()
            assert shooter.awaits_round
            # Both alive again, armed and at the old places.
            victim.health, shooter.health, shooter.loadout = 585, 585, weapons
            shooter.items, shooter.worn = items, worn
            victim.protected_until = 0
            await anna.say(door)
            await _shoot(anna, shot)
            start = shooter.position
            await anna.act(_at(0, 30000, 3400, 40000))
            await asyncio.sleep(0.1)
            assert victim.health == 585
            assert shooter.position == start
            anna.other_round = True
            await _shoot(anna, shot)
            assert victim.health == 35
            await asyncio.sleep(0.2)
            await bert.until(lambda: len(_hits(bert)) == 1)
            assert bert.reliable.count(door) == 1
            assert bytes.fromhex("8d040c") not in bert.reliable

    _run(exchange)


def test_restart_reaches_clients_that_lost_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_BREAK", 0)
    monkeypatch.setattr(gs, "_RESEND_DELAY", 0.02)

    async def exchange() -> None:
        async with _hosting(point_limit=1) as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            await anna.settle()
            loading = _Client(host, "Bert", 1002)  # Gets the roster only after the restart.
            await loading.ack()
            await loading.wait_for(0)
            chooser = _Client(host, "Carl", 1003)  # Has no equipment yet.
            await chooser.load()
            host._peers[0].score.points = 1
            async with asyncio.timeout(3):
                while host._phase is not gs._Phase.WARM_UP:
                    await asyncio.sleep(0.01)
            while True:  # All first copies are lost.
                try:
                    async with asyncio.timeout(0.001):
                        await anna.packet()
                except TimeoutError:
                    break
            anna.late_records = True
            await anna.wait_for(12)
            assert messages.round_over() in anna.reliable
            assert messages.round_restart() in anna.reliable
            assert host._peers[0].other_round and anna.other_round
            await chooser.wait_for(12)
            assert chooser.other_round
            assert not host._peers[1].other_round
            await loading.say(_for_slot(bytes.fromhex("3401000000d800cc"), 1))
            await loading.wait_for(21)
            assert messages.round_restart() not in loading.reliable

    _run(exchange)


def test_map_without_spawn_points_never_ends_a_round() -> None:
    async def exchange() -> None:
        async with _hosting(points=False, point_limit=1) as host:
            await _Client(host).load()
            host._round_started_at = 0.0
            host._peers[0].score.points = 1
            await asyncio.sleep(0.2)
            assert host._phase is gs._Phase.PLAYING

    _run(exchange)


def test_record_header_has_a_23_bit_number_and_the_round() -> None:
    for number, other_round, raw in (
        (1, False, "010040"),
        (1, True, "0100c0"),
        (0x10000, False, "000041"),  # After about an hour of play.
        (0x3FFFFF, True, "ffffff"),
    ):
        record = datagram.Record(2, 8, number, b"x", other_round)
        assert datagram.encode_record(record)[3:6].hex() == raw
        assert datagram.parse_records(datagram.decode(datagram.encode_datagram(1, (record,)))) == (
            record,
        )
    with pytest.raises(datagram.DecodeError, match="sequence"):
        datagram.encode_record(datagram.Record(2, 8, -1, b"x"))


def test_numbers_go_on_from_zero_after_23_bits() -> None:
    assert datagram.encode_record(datagram.Record(2, 8, 0x400000, b"x"))[3:6] == bytes(3)
    for number in (0, 0x3FFFFF, 0x400000, 0x7FFFFF, 0x800000, 0x1234567):
        decoded = datagram.decode(
            datagram.encode_datagram(number - 1, (datagram.Record(2, 8, number, b"x"),))
        )
        for last in (number - 1, number, number + 70):
            assert datagram.unwrap(datagram.parse_records(decoded)[0].sequence, last) == number
            assert datagram.unwrap(datagram.extract_ack(decoded), last) == number - 1


def test_empty_server_forgets_the_round() -> None:
    async def exchange() -> None:
        async with _hosting(point_limit=1) as host:
            client = _Client(host)
            await client.join()
            host._peers[0].score.points = 1
            await client.wait_for(13)
            host.release(client.dpnid)
            assert host.round_elapsed is None
            assert host._phase is gs._Phase.PLAYING

    _run(exchange)


@pytest.mark.parametrize(
    ("chance", "left", "keeps"),
    [
        (0.5, 505, False),  # The recorded hit on a helmet: 585 - 80.
        (0.9, 0, False),  # It does not help, but falls off all the same.
    ],
)
def test_helmet_may_stop_a_shot(chance: float, left: int, keeps: bool) -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna, _ = await _duel(host)
            victim = host._peers[1]
            victim.protected_until = 0
            assert victim.has_helmet
            host._fight.random.random = lambda: chance  # type: ignore[method-assign]
            await _shoot(anna, _aim(anna, victim.position, 1.7))
            assert (victim.health, victim.has_helmet) == (left, keeps)
            await _shoot(anna, _aim(anna, victim.position, 1.7))
            assert victim.health == 0

    _run(exchange)


def _wall(x: float, cost: float) -> _Triangle:
    """A large triangle across all shots along x."""
    corner = (x, -100.0, -500.0)
    return _Triangle(corner, (0.0, 0.0, 2000.0), (0.0, 2000.0, 0.0), (1, 0, 0), True, cost, 0)


@pytest.mark.parametrize(
    ("place", "cost", "left"),
    [(-1, 260, 35), (0.5, 260, 295), (0.5, 550, 585), (0.5, inf, 585), (1.01, inf, 35)],
)
def test_walls_stop_shots(place: float, cost: float, left: int) -> None:
    """The wall is before the shooter, between both players or behind the victim."""

    async def exchange() -> None:
        async with _hosting() as host:
            anna, _ = await _duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            victim.protected_until = 0
            a, b = shooter.position, victim.position
            victim.position = b = (a[0] + 30, a[1], a[2])
            wall = _wall(a[0] + place * 30, cost)
            host._fight.walls = GameMap()
            top = tuple(p + q for p, q in zip(wall.corner, wall.edge2, strict=True))
            side = tuple(p + q for p, q in zip(wall.corner, wall.edge1, strict=True))
            host._fight.walls.add(wall, [wall.corner, side, top])  # type: ignore[list-item]
            await _shoot(anna, _aim(anna, b))
            assert victim.health == left

    _run(exchange)


def test_position_and_stance_follow_the_states() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna = _Client(host, "Anna", 1001)
            await anna.join()
            peer = host._peers[0]
            await anna.act(_at(0, 30000, 3400, 40000))
            # A step of 127 * 0.6 / 127 - 0.3 m east and nothing else; then the item with stance.
            value, width = 1, 10
            fields = ((1, 1), (1, 1), (1, 1), (126, 7), (0, 1), (63, 7), (0, 2), (0, 2), (0, 1))
            for field, size in (*fields, (1, 1), (14, 9), (511, 9)):
                value |= field << width
                width += size
            await anna.act(value.to_bytes((width + 7) // 8, "little"))
            async with asyncio.timeout(3):
                while peer.stance != 2:
                    await asyncio.sleep(0.005)
            x, y, z = AFRICA1.geometry.position(30000, 3400, 40000)
            assert peer.position == pytest.approx((x + 0.298, y, z), abs=1e-3)

    _run(exchange)


def _blow(client: _Client, height: float = 1.4, action: int = 8) -> bytes:
    """A knife's blow along the x axis from the client's player."""
    position = client.host._peers[client.number].position
    geometry = AFRICA1.geometry
    x, y, z = geometry.quantize((position[0], position[1] + height, position[2]))
    assert y is not None
    value, width = 1 | client.number << 1, 10
    fields = ((0, 1), (1, 1), (0, 2), (action, 5), (0x3F800000, 96), (x, 16), (1, 1), (y, 15))
    for field, size in (*fields, (z, 16), (0, 8), (0, 1), (3, 2), (1, 1), (12, 9), (511, 9)):
        value |= field << width
        width += size
    return value.to_bytes((width + 7) // 8, "little")


def _to_hands(client: _Client, item: int) -> bytes:
    """The client's message that takes the first piece of an item out of the bags."""
    peer = client.host._peers[client.number]
    number = next(n for n, kind in peer.items.items() if kind == item)
    return messages.handled(client.number, messages.Handling(number, None, 1, 3, 0, None))


def test_knife_needs_to_be_in_the_hands_and_near(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_SPAWN_PROTECTION", 0)
    monkeypatch.setattr(fight.combat, "KNIVES", {60: 500})  # The recorded choice has no knife.

    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            attacker, victim = host._peers[0], host._peers[1]
            x, y, z = attacker.position
            victim.position = (x + 0.9, y, z)
            await _shoot(anna, _blow(anna))
            assert victim.health == 585  # With a gun in the hands.
            taken = _to_hands(anna, 60)
            host._fight.random.random = lambda: 0.0  # type: ignore[method-assign]
            gun = victim.held or 0
            await anna.say(taken)
            await bert.until(lambda: taken in bert.reliable)
            await _shoot(anna, _blow(anna, action=2))
            assert victim.health == 585  # A knife does not shoot.
            victim.position = (x + 1.5, y, z)
            await _shoot(anna, _blow(anna))
            assert victim.health == 585
            victim.position = (x + 0.9, y, z)
            await _shoot(anna, _blow(anna))
            await _shoot(anna, _blow(anna))
            for client in (anna, bert):
                await client.until(lambda client=client: len(_hits(client)) == 2)  # type: ignore[misc]
            assert messages.stabbed(1, 85, 0, 0) in bert.reliable
            assert messages.stabbed(1, 0, 0, 0, _weapon(gun)) in bert.reliable
            assert (attacker.score, victim.score) == (messages.Score(1, 1), messages.Score(0, 0, 1))

    _run(exchange)


def test_helmet_does_not_help_against_a_knife(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_SPAWN_PROTECTION", 0)
    monkeypatch.setattr(fight.combat, "KNIVES", {60: 500})
    monkeypatch.setattr(fight.combat, "HELMET_CHANCE", 1.0)

    async def exchange() -> None:
        async with _hosting() as host:
            anna, _ = await _duel(host)
            victim = host._peers[1]
            x, y, z = host._peers[0].position
            victim.position = (x + 0.9, y, z)
            assert victim.has_helmet
            await anna.say(_to_hands(anna, 60))
            await _shoot(anna, _blow(anna, 1.7))
            assert (victim.health, victim.has_helmet) == (0, False)

    _run(exchange)


def test_gun_follows_the_hands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot = _aim(anna, victim.position)
            gun = shooter.held
            assert gun is not None
            away = messages.handled(0, messages.Handling(gun, None, 3, 1, 0, None))
            await anna.say(away)
            await bert.until(lambda: away in bert.reliable)
            await _shoot(anna, shot)
            assert (shooter.held, victim.health) == (None, 585)
            soldier = shooter.soldier()
            assert soldier is not None
            assert IN_HANDS not in soldier.worn  # As a player who joins now sees it.
            # An object of somebody else is refused.
            stolen = messages.Handling(victim.first_object, None, 1, 3, 0, None)
            await anna.say(messages.handled(0, stolen))
            await anna.settle()
            assert shooter.held is None
            assert messages.handled(0, stolen) not in bert.reliable
            pistol = next(n for n, item in shooter.items.items() if item == 1)
            await anna.say(messages.handled(0, messages.Handling(pistol, None, 1, 3, 0, None)))
            await _shoot(anna, shot)
            assert 585 - 216 <= victim.health < 585

    _run(exchange)


def test_falls_hurt_but_do_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            victim = host._peers[1]
            host._fight.random.random = lambda: 0.0  # type: ignore[method-assign]
            deadly = messages.fallen(1, 0, 0, _weapon(victim.held or 0))

            async def fall(damage: int, part: int = 0) -> None:
                await bert.say(fall_report(1, damage, part))
                await bert.settle()

            await fall(100)
            assert victim.health == 585  # Just spawned.
            victim.protected_until = 0
            await fall(40, 8)
            assert victim.health == 572  # As on the original server.
            await fall(40, 15)  # No such part.
            assert victim.health == 572
            await fall(1000)
            await anna.until(lambda: deadly in anna.reliable)
            assert messages.fallen(1, 572, 8) in anna.reliable
            await fall(100)
            assert victim.health == 0
            assert anna.reliable.count(deadly) == 1
            assert victim.score == messages.Score()

    _run(exchange)


def _moves(client: _Client) -> list[bytes]:
    return [b for b in client.reliable if _bits(b, 0, 5) == 13 and _bits(b, 15, 5) in (7, 8)]


def test_guns_go_to_the_shoulder_and_back() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            peer = host._peers[0]
            gun = peer.held
            assert gun is not None
            places = []
            for start, end in ((3, 2), (2, 3), (3, 7)):
                move = messages.Handling(gun, None, start, end, 0, None)
                await anna.say(messages.handled(0, move))
                await anna.settle()
                places.append((peer.held, peer.shouldered))
            assert places == [(None, gun), (gun, None), (None, gun)]
            await bert.until(lambda: len(_moves(bert)) == 3)
            # The original server names the shoulder where the client left the place open.
            assert _moves(bert) == [
                messages.handled(0, messages.Handling(gun, None, start, end, 0, None))
                for start, end in ((3, 2), (2, 3), (3, 2))
            ]
            soldier = peer.soldier()
            assert soldier is not None
            assert (soldier.worn.get(IN_HANDS), soldier.worn.get(ON_SHOULDER)) == (None, gun)

    _run(exchange)


def test_unknown_moves_count_but_are_not_shown() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            peer = host._peers[0]
            gun, helmet = peer.held, peer.first_object
            assert gun is not None
            strange = (
                messages.Handling(gun, None, 3, 5, 0, None),  # To the back.
                messages.Handling(gun, None, 5, 3, 0, None),
                messages.Handling(gun, None, 1, 3, 1, None),
                messages.Handling(gun, None, 1, 3, 0, 9),
                messages.Handling(gun, gun, 1, 3, 0, None),
                messages.Handling(gun, None, 1, 2, 0, None),  # From a place where it is not.
            )
            held = []
            for move in strange:
                await anna.say(messages.handled(0, move))
                await anna.settle()
                held.append(peer.held)
            assert held == [None, gun, gun, gun, gun, None]
            assert peer.has_helmet
            await anna.say(messages.handled(0, messages.Handling(helmet, None, 0, 3, 0, None)))
            await anna.settle()
            await bert.settle()
            assert (peer.held, peer.has_helmet) == (helmet, False)
            assert not _moves(bert)

    _run(exchange)


def test_quick_moves_are_not_lost_and_the_dead_move_nothing() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna, _ = await _duel(host)
            peer = host._peers[0]
            gun = peer.held
            assert gun is not None
            for start, end in ((3, 1), (1, 3)) * 8:
                move = messages.Handling(gun, None, start, end, 0, None)
                await anna.say(messages.handled(0, move))
            await anna.settle()
            assert peer.held == gun
            away = messages.handled(0, messages.Handling(gun, None, 3, 1, 0, None))
            await anna.until(lambda: anna.reliable.count(away) == 8)
            peer.health = 0
            await anna.say(away)
            await anna.settle()
            assert (peer.held, anna.reliable.count(away)) == (gun, 8)

    _run(exchange)


def test_hands_after_a_restart_and_for_late_players(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_BREAK", 0)

    async def exchange() -> None:
        async with _hosting(point_limit=1) as host:
            anna, _ = await _duel(host)
            peer = host._peers[0]
            await anna.say(_to_hands(anna, 60))
            await anna.settle()
            soldier = peer.soldier()
            assert soldier is not None
            assert peer.items[soldier.worn[IN_HANDS]] == 60
            carl = _Client(host, "Carl", 1003)
            await carl.load()
            players = [(p.dpnid, p.name, p.score, p.soldier()) for p in host._peers.values()]
            assert AFRICA1.world is not None
            assert messages.roster(players, AFRICA1.world) in carl.reliable
            peer.score.points = 1
            await anna.wait_for(12)
            assert (peer.items, peer.worn) == ({}, {})
            await anna.settle()
            await anna.say(_again(0))
            await anna.wait_for(3)
            assert peer.loadout is not None
            assert peer.worn == peer.loadout.worn(peer.first_object)
            assert peer.items == peer.loadout.objects(peer.first_object)

    _run(exchange)


def test_blows_that_do_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fight.combat, "KNIVES", {60: 500})

    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            carl = _Client(host, "Carl", 1003)
            await carl.join()
            attacker, far, near = (host._peers[n] for n in range(3))
            x, y, z = attacker.position
            far.position, near.position = (x + 0.5, y, z), (x + 0.3, y, z)
            await anna.say(_to_hands(anna, 60))
            blow = _blow(anna)
            await _shoot(anna, blow)
            assert (far.health, near.health) == (585, 585)  # Just spawned.
            far.protected_until = near.protected_until = 0
            attacker.position = (x - 2.5, y, z)  # The blow comes from somewhere else.
            await _shoot(anna, blow)
            assert (far.health, near.health) == (585, 585)
            attacker.position = (x, y, z)
            wall = _wall(x + 0.1, 1)
            host._fight.walls = GameMap()
            top = tuple(p + q for p, q in zip(wall.corner, wall.edge2, strict=True))
            side = tuple(p + q for p, q in zip(wall.corner, wall.edge1, strict=True))
            host._fight.walls.add(wall, [wall.corner, side, top])  # type: ignore[list-item]
            await _shoot(anna, blow)
            assert (far.health, near.health) == (585, 585)
            host._fight.walls = None
            await _shoot(anna, blow)  # The nearer one is hit, whoever joined first.
            assert (far.health, near.health) == (585, 85)

    _run(exchange)


def _throw(client: _Client, direction: tuple[float, float, float], strength: int) -> bytes:
    """A state that throws the grenade in the hands from 1.5 m above the feet."""
    x, y, z = client.host._peers[client.number].position
    cells = AFRICA1.geometry.quantize((x, y + 1.5, z))
    assert cells[1] is not None
    value, width = 1 | client.number << 1, 10
    aim = int.from_bytes(pack("<3f", *direction), "little")
    fields = ((0, 1), (1, 1), (0, 2), (6, 5), (aim, 96), (cells[0], 16), (1, 1), (cells[1], 15))
    for field, size in (
        *fields,
        *((cells[2], 16), (0, 8), (1, 1), (strength, 4), (3, 2), (1, 1), (12, 9), (511, 9)),
    ):
        value |= field << width
        width += size
    return value.to_bytes((width + 7) // 8, "little")


def _ground(height: float) -> GameMap:
    ground = GameMap()
    corners = ((-2000.0, height, -2000.0), (6000.0, height, -2000.0), (-2000.0, height, 6000.0))
    edges = (8000.0, 0.0, 0.0), (0.0, 0.0, 8000.0)
    triangle = _Triangle(corners[0], *edges, (0.0, -1.0, 0.0), False, inf, 0)
    ground.triangles.append(triangle)
    ground._cells = _Everywhere(triangle)
    return ground


class _Everywhere(dict[tuple[int, int], Any]):
    """Every cell of the map holds the same thing."""

    def __init__(self, thing: _Triangle) -> None:
        self._thing = thing

    def get(self, _cell: tuple[int, int], _default: Any = None) -> Any:
        return [self._thing]


def test_grenade_hurts_everybody_near(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_SPAWN_PROTECTION", 0)
    monkeypatch.setattr(fight.explosions, "GRENADES", {60: fight.explosions.Explosive(1500, 5)})

    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            carl = _Client(host, "Carl", 1003)
            await carl.join()
            thrower, near, far = (host._peers[n] for n in range(3))
            x, y, z = thrower.position
            host._fight.walls = _ground(y)
            near.position, far.position = (x + 2, y, z), (x, y, z + 4.5)
            near.worn, far.worn = {}, {}
            await _shoot(anna, _throw(anna, (0.0, -1.0, 0.0), 1))
            assert (near.health, far.health) == (585, 585)  # The gun is in the hands.
            await anna.say(_to_hands(anna, 60))
            await anna.settle()
            grenade = thrower.held
            assert grenade is not None
            await _shoot(anna, _throw(anna, (0.0, -1.0, 0.0), 1))
            assert (thrower.held, grenade in thrower.items) == (None, False)
            await bert.until(lambda: len(_hits(bert)) == 2)
            # The farthest one stretches the radius and loses nothing.
            assert far.health == 585
            assert (thrower.health, near.health) == (0, 0)
            assert {hit[:1] + hit[3:] for hit in _hits(bert)} == {(0, 0), (1, 0)}
            assert thrower.score == messages.Score(points=0, kills=1, deaths=1)
            assert near.score == messages.Score(deaths=1)
            soldier = thrower.soldier()
            assert soldier is not None
            assert grenade not in soldier.items

    _run(exchange)


def test_wall_protects_from_a_grenade_and_a_restart_removes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gs, "_SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with _hosting() as host:
            _, _ = await _duel(host)
            thrower, victim = host._peers[0], host._peers[1]
            x, y, z = thrower.position
            victim.position = (x + 3, y, z)
            thrower.position = (x + 200, y, z)
            wall = _wall(x + 1.5, inf)
            host._fight.walls = GameMap()
            top = tuple(p + q for p, q in zip(wall.corner, wall.edge2, strict=True))
            side = tuple(p + q for p, q in zip(wall.corner, wall.edge1, strict=True))
            host._fight.walls.add(wall, [wall.corner, side, top])  # type: ignore[list-item]
            mighty = fight.explosions.Explosive(1999, 10)
            host._fight._explode((x, y + 0.2, z), mighty, thrower)
            assert victim.health == 585
            host._fight.walls = _ground(y)

            def fly(restarts: int) -> None:
                thrower.flying = 1
                falling = fight.explosions.Grenade(mighty, (x, y + 0.2, z), (0, -5, 0))
                host._fight._fly(falling, thrower, restarts, 0)
                assert thrower.flying == 0

            fly(host._fight.restarts - 1)
            del host._peers[0]  # The thrower leaves.
            fly(host._fight.restarts)
            host._peers[0] = thrower
            assert victim.health == 585
            worn = victim.worn
            fly(host._fight.restarts)
            assert victim.health == 0
            victim.health, victim.worn, thrower.score = 585, worn, messages.Score()
            victim.items = victim.loadout.objects(victim.first_object) if victim.loadout else {}
            host._fight.walls = None
            host._fight._explode((x, y + 0.2, z), mighty, thrower)
            assert victim.health == 0
            assert thrower.score == messages.Score(points=1, kills=1)

    _run(exchange)


def _bomb(entity: int, kind: int, at: tuple[float, float, float], power: float) -> MapBomb:
    place = Place(at, (0, 0, 0, 1), (1, 1, 1))
    part = Part((place,), (-1, -1, -1), (1, 1, 1), in_metres=False)
    return MapBomb(entity - 32, kind, at, 1500, power, 10, (part,))


def test_destroyed_tank_explodes_and_takes_others_along(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with _hosting() as host:
            _, bert = await _duel(host)
            thrower, victim = host._peers[0], host._peers[1]
            assert host._spawn_points is not None
            tank = _bomb(48, ANIMATION, (0.0, 0.0, 0.0), 2000)
            barrel = _bomb(45, BARREL, (-4.0, 0.0, 0.0), 1999)
            host._spawn_points = host._fight.points = replace(
                host._spawn_points, bombs=(tank, barrel)
            )
            host._fight.clear()
            thrower.position, victim.position = (300.0, 0.0, 0.0), (-6.5, 0.0, 0.0)
            victim.worn = {}
            grenade = fight.explosions.Explosive(1000, 5)
            host._fight._explode((2.0, 0.0, 0.0), grenade, thrower)
            assert not host._fight.used  # One such grenade is not enough.
            host._fight._explode((2.0, 0.0, 0.0), grenade, thrower)
            assert host._fight.used == {48}
            assert victim.health == 585  # The farthest one from the tank, but near the barrel.
            await bert.until(lambda: victim.health == 0)
            assert bytes.fromhex("0d0613") in bert.reliable  # As recorded.
            assert host._fight.used == {48}  # The clients work out the barrel on their own.
            assert thrower.score == messages.Score(points=1, kills=1)
            late = _Client(host, "Late", 1003)
            await late.join()
            world = host._spawn_points.world
            with_tank, before = BitWriter(), BitWriter()
            world.write(with_tank, (None, None), {48})
            world.write(before, (None, None))
            assert with_tank.value != before.value
            host._fight.clear()
            assert not host._fight.used
            assert not any(target.lost for target in host._fight.targets)

    _run(exchange)


def test_tank_of_an_earlier_round_or_of_a_player_who_left_hurts_nobody() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            _, _ = await _duel(host)
            thrower, victim = host._peers[0], host._peers[1]
            victim.protected_until = 0
            target = fight.explosions.Target(_bomb(48, ANIMATION, victim.position, 2000))
            host._fight._blow_up(target, thrower, host._fight.restarts - 1)
            other = fight.explosions.Target(_bomb(49, ANIMATION, victim.position, 2000))
            host._fight.targets = [other]
            del host._peers[0]
            host._fight._blow_up(target, thrower, host._fight.restarts)
            host._peers[0] = thrower
            assert victim.health == 585
            assert other.is_gone  # What the clients let explode themselves is gone here too.
            host._fight._blow_up(target, thrower, host._fight.restarts)
            assert victim.health == 0

    _run(exchange)


def test_mine_kills_whoever_steps_on_it_but_not_its_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_SPAWN_PROTECTION", 0)
    monkeypatch.setattr(fight.explosions, "MINE_LAID_AFTER", 0)
    monkeypatch.setattr(fight.explosions, "MINE_ARMED_AFTER", 0)

    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            owner, victim = host._peers[0], host._peers[1]
            await anna.say(messages.laying_mine(0))
            await anna.settle()
            assert not host._fight.things.mines  # There is none in the hands.
            gun = owner.held
            assert gun is not None
            owner.items[gun] = 70
            await anna.say(messages.laying_mine(0))
            await anna.until(lambda: bool(host._fight.things.mines))
            (mine, _), *_ = host._fight.things.mines
            assert owner.held is None
            await anna.until(lambda: messages.laying_mine(0) in anna.reliable)
            late = _Client(host, "Carl", 1003)
            await late.load()
            players = [(p.dpnid, p.name, p.score, p.soldier()) for p in host._peers.values()]
            assert AFRICA1.world is not None
            ground = Ground(mine.number + 1, (), AFRICA1.geometry, (mine,))
            assert messages.roster(players, AFRICA1.world, (), ground) in late.reliable
            assert messages.mine_laid(mine, AFRICA1.geometry) not in late.reliable
            for peer in (owner, victim):
                peer.position = (mine.position[0] + 3, *mine.position[1:])
            owner.position = mine.position
            host._fight.step_on_mine(owner)
            host._fight.step_on_mine(victim)
            assert (owner.health, victim.health, len(host._fight.things.mines)) == (585, 585, 1)
            owner.position = (mine.position[0] + 300, *mine.position[1:])
            victim.position = (mine.position[0] + 0.4, *mine.position[1:])
            host._fight.step_on_mine(victim)
            assert (victim.health, host._fight.things.mines) == (0, [])
            assert owner.score == messages.Score(points=1, kills=1)
            await bert.until(lambda: messages.mine_gone(mine.number) in bert.reliable)

    _run(exchange)


def test_mines_wait_to_be_armed_and_leave_with_their_owner() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            owner, victim = host._peers[0], host._peers[1]
            gun = owner.held
            assert gun is not None
            owner.items[gun] = 70
            laying = messages.LayingMine()
            count = len(owner.unacked)
            host._handle_report(owner, laying)
            host._handle_report(owner, laying)  # Once is enough.
            assert len(owner.unacked) == count + 1
            for start, end in ((3, 1), (1, 3)):  # Taking it out of the hands stops the work.
                host._handle_report(owner, messages.Handling(gun, None, start, end, 0, None))
            host._fight._lay_mine(owner, gun, host._fight.restarts)
            assert not host._fight.things.mines
            host._handle_report(owner, laying)
            host._fight._lay_mine(owner, gun, host._fight.restarts - 1)
            owner.health = 0
            host._fight._lay_mine(owner, gun, host._fight.restarts)
            assert not host._fight.things.mines
            owner.health = 585
            host._fight._lay_mine(owner, gun, host._fight.restarts)
            (mine, _), *_ = host._fight.things.mines
            victim.position, victim.protected_until = mine.position, 0
            host._fight.step_on_mine(victim)
            assert (victim.health, len(host._fight.things.mines)) == (585, 1)
            host._remove([owner], "test")
            assert not host._fight.things.mines
            await bert.until(lambda: messages.mine_gone(mine.number) in bert.reliable)

    _run(exchange)


def test_quick_throws_are_counted_but_not_guessed() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            await _duel(host)
            peer = host._peers[0]
            grenades = peer.bagged_grenades()
            assert len(grenades) >= 2
            throw = fight.Throw((1.0, 0.0, 0.0), peer.position, 5, quick=True)
            for _ in range(len(grenades) + 1):
                host._fight.throw(peer, throw)
            assert peer.quick_throws == peer.flying == len(grenades)
            assert peer.items.keys() >= set(grenades)
            soldier = peer.soldier()
            assert soldier is not None
            assert not soldier.items.keys() & set(grenades)
            # One of them may still come into the hands: the client knows better.
            move = messages.Handling(peer.held or 0, grenades[0], 3, 1, 0, None)
            host._handle_report(peer, move)
            assert peer.held == grenades[0]
            peer.flying = 99
            host._fight.throw(peer, replace(throw, quick=False))
            assert peer.held == grenades[0]  # Too many are in the air.

    _run(exchange)


_CARRIED = {
    29: Item(10.0, 2, Kind.WEAPON),
    1: Item(1.0, 1, Kind.WEAPON),
    69: Item(2.0, 2, Kind.HEAD_GEAR),
    56: Item(0.5, 1, Kind.KNIFE),
}


def _drop(slot: int, number: int, force: int = 4) -> bytes:
    """What a real client sends to drop something straight ahead, along x."""
    value = 13 | slot << 5 | 10 << 15 | number << 20 | 127 << 36 | 1 << 44 | 127 << 45
    return (value | force << 53 | 24 << 58 | 19 << 63).to_bytes(9, "little")


def _take(slot: int, number: int) -> bytes:
    value = 13 | slot << 5 | 9 << 15 | number << 20 | 7 << 36 | 24 << 39 | 19 << 44
    return value.to_bytes(7, "little")


def test_dropped_gun_can_be_taken_by_somebody_else() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            host.set_items(_CARRIED)
            owner, finder = host._peers[0], host._peers[1]
            things = host._fight.things
            gun, other_gun = owner.held or 0, finder.held or 0
            owner.items[gun] = finder.items[other_gun] = 29
            await anna.say(_drop(0, other_gun))  # Somebody else's.
            await anna.settle()
            assert not things.lying
            await anna.say(_drop(0, gun))
            # The original server answers force 4 with 3 and leaves out a level pitch.
            await bert.until(
                lambda: messages.dropped(0, messages.Dropped(gun, 127, None, 3, 0)) in bert.reliable
            )
            assert (owner.held, gun in owner.items) == (None, False)
            x, y, z = owner.position
            assert things.lying[0].position == pytest.approx((x + 0.12, y + 1.2, z - 0.21))
            taken = messages.taken(1, 0, IN_HANDS)
            await bert.say(_take(1, 5))  # There is none.
            finder.worn[ON_SHOULDER] = next(n for n in finder.items if n not in finder.worn)
            await bert.say(_take(1, 0))  # No room for it.
            await bert.settle()
            assert len(things.lying) == 1
            await bert.say(_drop(1, other_gun))
            await bert.say(_take(1, 0))
            await anna.until(lambda: taken in anna.reliable)
            assert finder.held == gun
            assert finder.items[gun] == 29
            assert list(things.lying) == [1]
            # A late player learns of the gun in the other hands and of the one on the ground.
            carl = _Client(host, "Carl", 1003)
            await carl.load()
            players = [(p.dpnid, p.name, p.score, p.soldier()) for p in host._peers.values()]
            assert AFRICA1.world is not None
            ground = Ground(2, tuple(things.lying.values()), AFRICA1.geometry)
            assert messages.roster(players, AFRICA1.world, (), ground) in carl.reliable
            # Who comes next does not get the numbers of objects that others have.
            count = owner.loadout.object_count if owner.loadout else 0
            first = host._free_objects(count) or 0
            assert not set(range(first, first + count)) & {gun, other_gun}

    _run(exchange)


def test_place_of_what_is_taken() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            await _duel(host)
            things, peer = host._fight.things, host._peers[0]
            things.table = _CARRIED
            peer.items, peer.worn = {}, {}
            assert [things._place(peer, item) for item in (29, 1, 69, 56)] == [
                IN_HANDS,
                IN_HANDS,
                ON_HEAD,
                IN_HANDS,
            ]
            peer.items, peer.worn = {1: 1, 2: 69}, {IN_HANDS: 1, ON_HEAD: 2}
            assert [things._place(peer, item) for item in (29, 1, 69, 56)] == [
                ON_SHOULDER,
                1,  # The holsters; a gun and a helmet are too large for them.
                None,
                1,
            ]
            peer.items |= dict.fromkeys(range(10, 16), 56)  # Two of each: they are full.
            assert things._place(peer, 56) is None
            peer.items, peer.worn = dict.fromkeys(range(10, 13), 29), {IN_HANDS: 10}
            assert things._place(peer, 56) is None  # 30.5 kg are too heavy.
            assert things._place(peer, 200) is None  # Not in the table.

    _run(exchange)


def test_things_vanish_and_a_restart_takes_them_away(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(things_module, "_LEAST_TIME", 0.1)
    monkeypatch.setattr(things_module, "_MORE_TIME", 0.0)

    async def exchange() -> None:
        async with _hosting() as host:
            anna, _ = await _duel(host)
            things = host._fight.things
            numbers = sorted(host._peers[0].items)
            await anna.say(_drop(0, numbers[2]))
            await anna.until(lambda: messages.thing_gone(0) in anna.reliable)
            assert not things.lying
            await anna.say(_drop(0, numbers[3]))
            await anna.until(lambda: bool(things.lying))
            host._fight.clear()
            assert not things.lying
            await asyncio.sleep(0.15)
            assert anna.reliable.count(messages.thing_gone(1)) == 0

    _run(exchange)


def test_numbers_of_things_skip_those_in_use(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(things_module, "_NUMBERS", 5)
    things = things_module.Things(lambda _: None, Random())
    things.clear(2)
    assert [things.new_number() for _ in range(4)] == [2, 3, 4, 2]
    place = Lying(3, 29, 1, (0.0, 0.0, 0.0), 0, None)
    things.lying[3] = place
    assert things.new_number() == 4


def test_gun_turns_before_its_gunner_looks_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    looks: list[float] = []

    def remember(_: object, peer: Peer) -> None:
        looks.append(peer.yaw)

    monkeypatch.setattr("hd2server.session.vehicles.Vehicles.before_look", remember)

    async def exchange() -> None:
        async with _hosting() as host:
            await _duel(host)
            gunner = host._peers[0]
            before = gunner.yaw
            looks.clear()
            host._relay_state(gunner, looking(767, 767))
            assert looks == [before] and gunner.yaw != before
            assert gunner.pitch == pytest.approx(pi / 2, abs=0.01)

    _run(exchange)


def test_gun_on_the_map_and_shells(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            gunner, victim = host._peers[0], host._peers[1]
            points = host._spawn_points
            assert points is not None
            x, y, z = victim.position
            guns = tuple(
                Gun(entity, item, (), ((0, (x - 3, y, z)),))
                for entity, item in ((41, 216), (42, 209))
            )
            host._vehicles.set_world(World(guns, 200))
            fight = host._fight

            async def ride(action: int, gun: int) -> None:
                report = messages.Riding(action, gun, 0)
                await anna.say(messages.rode(0, report))
                await bert.until(lambda: messages.rode(0, report) in bert.reliable)

            # Two shots in one state count once.
            shots = (Shot((1.0, 0.0, 0.0), (x - 2, y + 0.5, z)),) * 2
            shot = gs.VehicleState(41, 0, 0b1100001, 9, shots=shots)
            await ride(messages.GET_IN, 41)
            assert gunner.position == (x - 3, y, z)
            host._relay_vehicle(gunner, shot, newest=True)
            # [CONFIRMED: experiment] An MG 42 takes 239 from a leg.
            assert victim.health == 585 - 239
            far = replace(shot.shots[0], muzzle=(x - 40, y + 0.5, z))
            fight.fire(gunner, far, 216)
            fight.fire(gunner, shot.shots[0], None)
            fight.fire(gunner, shot.shots[0], 220)  # What nobody knows.
            assert victim.health == 585 - 239
            await ride(messages.GET_IN, 42)
            host._relay_vehicle(gunner, replace(shot, entity=42), newest=True)
            assert victim.health == 0
            assert gunner.score.kills == 1
            victim.health, gunner.health = 585, 585
            fight.walls = GameMap()
            fight.fire(gunner, Shot((0.0, 1.0, 0.0), (x - 2, y + 0.5, z)), 209)  # Into the sky.
            assert victim.health == 585
            # Who dies behind a gun frees it, and keeps what was in the hands.
            gunner.health, gunner.seat = 0, (42, 0)
            things = len(fight.things.lying)
            assert fight.things.drop_at_death(gunner) is None
            assert (gunner.seat, len(fight.things.lying)) == (None, things)

    _run(exchange)


def test_driver_reports_that_the_ground_destroyed_the_car() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            await _duel(host)
            driver, other = host._peers[0], host._peers[1]
            car = Car(130, CarModel(4, 50.0, 25.6, ()), (0.0, 0.0, 0.0), (0.0, -1.0, 0.0), 0.0)
            host._vehicles.set_world(World((car,), 200))
            driver.seat = 130, 0
            for sender, is_wrecked in ((other, False), (driver, True)):
                host._handle_in_game(sender, bytes.fromhex("4d109c"), old_round=False)
                now = host._vehicles.car(130)
                assert now is not None and now.is_wrecked is is_wrecked
            assert not driver.health and other.health

    _run(exchange)


def test_dead_driver_reports_the_fuel() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            await _duel(host)
            driver = host._peers[0]
            seats = ((0, (0.0, 1.0, 0.0)),)
            model = CarModel(4, 450.0, 25.6, seats)
            car = Car(137, model, (0.0, 0.0, 0.0), (0.0, -1.0, 0.0), 0.0)
            host._vehicles.set_world(World((car,), 200))
            host._vehicles.act(driver, messages.Riding(messages.GET_IN, 137, 0))
            driver.lose_health(driver.health)
            host._handle_in_game(driver, bytes.fromhex("2d114db898"), old_round=False)
            now = host._vehicles.car(137)
            assert now is not None and now.fuel == pytest.approx(449.912, abs=0.001)

    _run(exchange)


def test_only_the_driver_sets_off_a_heavy_mine(monkeypatch: pytest.MonkeyPatch) -> None:
    """The states of a gunner in the same car do not count against the driver's own mine."""
    now = 100.0
    monkeypatch.setattr("hd2server.session.vehicles.monotonic", lambda: now)

    async def exchange() -> None:
        nonlocal now
        async with _hosting() as host:
            await _duel(host)
            driver, other = host._peers[0], host._peers[1]
            size = ((-1.0, 0.0, -1.0), (1.0, 2.0, 1.0))
            place = Place((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0))
            triangle = Shape((((-1.0, 5.0, -1.0), (1.0, 5.0, -1.0), (0.0, 5.0, 1.0)),))
            armour = Armour(
                *((Plate(triangle, (0.0, 5.0, 0.0), 1, 0),), (), {}),
                Bodywork((), (), (Branch(0, Step(place), size, None),), size),
                *({}, ((0.0, 1.0, 0.0),)),
                (Wheel((0.0, 0.5, 0.0), 0.5),),
            )
            seats = ((0, (0.0, 1.0, 0.0)), (1, (0.0, 1.0, 0.0)))
            model = CarModel(4, 50.0, 25.6, seats, armour=armour)
            car = Car(130, model, (0.0, 0.0, 0.0), (0.0, -1.0, 0.0), 0.0)
            host._vehicles.set_world(World((car,), 200))
            driver.seat, other.seat = (130, 0), (130, 1)
            mine = Mine(5, 0, 71, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 0.0)
            now += 0.1
            host._relay_vehicle(driver, VehicleState(130, 0, 0, 1), newest=True)
            for owner, seat, goes_off in ((driver, 1, False), (driver, 0, False), (other, 0, True)):
                host._fight.things.mines[:] = [(mine, owner)]
                sender = driver if seat == 0 else other
                now += 0.1
                state = VehicleState(130, seat, 0, 1)
                host._relay_vehicle(sender, state, newest=True)
                assert host._vehicles.cars and bool(host._fight.things.mines) is not goes_off
            assert driver.health == other.health == 0
            host.close()
            assert not any(car.is_wrecked for car in host._vehicles.cars)

    _run(exchange)


def test_driver_on_the_wire() -> None:
    async def exchange() -> None:
        async with _hosting() as host:
            anna, bert = await _duel(host)
            driver = host._peers[0]
            model = CarModel(4, 50.0, 25.6, ((0, (0.0, 1.0, 0.0)),))
            car = Car(130, model, (0.0, 0.0, 0.0), (0.0, -1.0, 0.0), 0.0)
            host._vehicles.set_world(World((car,), 200))
            ride = messages.Riding(messages.GET_IN, 130, 0)
            await anna.say(messages.rode(0, ride))
            await bert.until(lambda: car_fuel(130, 50.0) in bert.reliable)
            assert driver.position == (0.0, 1.0, 0.0)
            # A state with the way in the messages' own numbers, forward as far as it goes.
            writer = BitWriter()
            for value, width in (
                *((1, 1), (130, 9), (1, 1), (1, 1), (1, 1)),
                *((511, 9), (0, 1), (255, 9), (0, 1), (0, 1), (1, 2), (0, 1), (0, 1), (511, 9)),
            ):
                writer.add(value, width)
            host._relay_state(driver, writer.to_bytes())
            assert driver.position == pytest.approx((1.28, 1.0, 0.0), abs=0.01)
            for _ in range(500):
                host._relay_state(driver, writer.to_bytes())
            # What is dropped off the map lies at its edge; it must not lock anybody out.
            thing = driver.held
            assert thing is not None
            await anna.say(_drop(0, thing))
            await bert.until(lambda: len(host._fight.things.lying) == 1)
            host._send_roster(host._peers[1])
            # Another round: everybody is on foot and the car is back.
            host._restart_map(0.0)
            assert driver.seat is None
            assert host._vehicles.now(World((car,), 200)) == World((car,), 200)

    _run(exchange)
