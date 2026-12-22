"""Capture-backed codec and UDP tests for the separate game-session transport."""

from __future__ import annotations

import asyncio
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest

from hd2server.net import gamesession as gs
from hd2server.net import replay_records as replay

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
_FRAME_214 = bytes.fromhex(
    "749439cc15b6e8f2154957cf1d4913cd1509e976c74b1fcc1509a3cf1549774dff7a74c940900bd0"
    "d5b6e8322a4917cd154917cd75bc08cd155106dc04d817cda54a177d1049a7ca15f91ecda542177d1"
    "849a78615f9e8329447177d0449a7de15f902cda55e177d0c49a78015f9e8327e49d7bb158969cdd5"
    "cf170d9b49d75b158929ccd5b7e8a217498ccf15f215cdce4b173617490cce155212cdeeb6a8c1152"
    "51acdf94417a11b49fbc3152518cdf95d1721eab629cda508177d5649a78815f950cda500177d4049"
    "a7ffffa7"
)
_FRAME_565 = bytes.fromhex(
    "10a590cc65bbe8f2644457cf6d4413676504e9761f441fc9650403cc654437a9974317"
    "cd4b4d17cd654417cd654417cd654417cd65441798"
)
_FRAME_778 = bytes.fromhex(
    "f5dd91cc65bbe8f2644457cf6d4413c36404e9761f441fc8650403cc65443769eb4c17"
    "8daf4d17cd654417cd654417cd654417cd65441798"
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
_FRAME_232 = bytes.fromhex("0c287fccadbce8f2ac4357cfa54313c1ad03e976b3431fcfad03c3ccad4317346d")
_FRAME_356 = bytes.fromhex(
    "2b6c8fcc65bbe8f2644457cf6d44138b6504e9761f441fce650403cc654437e93343170df4"
    "4c17cd654417cd654417cd654417cd65441798"
)
_FRAME_950 = bytes.fromhex(
    "d93f25cc2db8e8f2284757cf2547139a2c07e802f3461fcf2d0703cd2d4717cd2d475724208a1ac9"
    "48ed3a40236a38c8c9cfbaa1636b18adedb8173dd21813ddddb838ca3db7e832d248e732d2b8183dd"
    "29816dd7db7e8022e67e732424b473dd25817ddddb8a8c73db7e8a22e57175d2c47173de3500cc92d4"
    "717cd2d4717cd2d4717cd2d47175d68f11b092d47173001"
)


def test_frame_190_record_and_round_trip() -> None:
    decoded = gs.decode(_FRAME_190)
    assert len(decoded) == 501
    assert gs.extract_ack(decoded) == -1
    assert decoded[11:18] == bytes.fromhex("018e0708000040")
    (record,) = gs.parse_records(decoded)
    assert (record.tag, len(record.body), record.record_class, record.sequence) == (2, 483, 8, 0)
    assert record.body[:12] == bytes.fromhex("14000000406c45ca02000000")
    assert gs.encode_record(record) == decoded[12:]
    assert gs.encode(decoded) == _FRAME_190


@pytest.mark.parametrize(
    ("wire", "ack"), [(_FRAME_55, -1), (_FRAME_201, 0)], ids=["initial", "zero"]
)
def test_ack_only_matches_capture(wire: bytes, ack: int) -> None:
    decoded = gs.decode(wire)
    assert gs.extract_ack(decoded) == ack
    assert gs.parse_records(decoded) == ()
    assert gs.encode_ack(ack) == wire


def test_frame_202_distinguishes_record_tags_from_classes() -> None:
    decoded = gs.decode(_FRAME_202)
    assert gs.extract_ack(decoded) == 0
    assert gs.parse_records(decoded) == (
        gs.Record(tag=0, record_class=4, sequence=0, body=bytes.fromhex("ffcf")),
        gs.Record(tag=2, record_class=8, sequence=0, body=bytes.fromhex("3401000000d800cc")),
    )


@pytest.mark.parametrize("left_over", range(4))
def test_bytes_after_the_last_whole_word_are_not_masked(left_over: int) -> None:
    body = bytes(range(1, 6 + left_over))  # 12 + 6 + 5 bytes end on a word boundary.
    wire = gs.encode_datagram(0, (gs.Record(2, 8, 1, body),))
    assert (len(wire) - 3) % 4 == left_over
    assert wire[len(wire) - left_over :] == body[len(body) - left_over :]
    assert wire[len(wire) - left_over - 4 : len(wire) - left_over] != body[-left_over - 4 :][:4]
    assert gs.parse_records(gs.decode(wire))[0].body == body


def test_decode_rejects_bad_checksum() -> None:
    with pytest.raises(ValueError, match="checksum"):
        gs.decode(bytes([_FRAME_190[0] ^ 1]) + _FRAME_190[1:])


def test_parse_records_rejects_truncated_body() -> None:
    with pytest.raises(ValueError, match="body"):
        gs.parse_records(gs.decode(_FRAME_190)[:-1])


def test_decode_error_is_value_error() -> None:
    # The transport catches ValueError; DecodeError must stay a subclass of it.
    assert issubclass(gs.DecodeError, ValueError)


def test_header_rejects_bad_class_or_magic() -> None:
    decoded = gs.decode(_FRAME_55)
    with pytest.raises(gs.DecodeError, match="header"):
        gs.extract_ack(decoded[:3] + b"\x02" + decoded[4:])
    with pytest.raises(gs.DecodeError, match="header"):
        gs.extract_ack(decoded[:4] + b"\xff" + decoded[5:])


def test_decode_probe_rejects_wrong_size() -> None:
    with pytest.raises(gs.DecodeError, match="probe size"):
        gs.decode_probe(b"\x00" * 10)


@asynccontextmanager
async def _host_and_client(
    *, periodic_interval: float = 5.0
) -> AsyncIterator[tuple[gs.GameSessionHost, socket.socket]]:
    host = gs.GameSessionHost("127.0.0.1", 0, retry_interval=0, periodic_interval=periodic_interval)
    # The first join must reproduce hd2_v4_loopback.pcapng, so its spawn position comes first.
    host.set_map(replay.RECORD_ZERO, (0xFF7D563996D712, 0x437F4234C2C7F8))
    await host.start()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.connect(host.address)
            client.setblocking(False)
            yield host, client
    finally:
        host.close()


def test_probe_echo_matches_capture() -> None:
    async def exchange() -> None:
        async with _host_and_client() as (_, client):
            loop = asyncio.get_running_loop()
            probe = gs.encode_probe(gs.Probe(probe_id=4, tick=36018, state=0x40))
            assert probe == _FRAME_228
            await loop.sock_sendall(client, probe)
            reply = await loop.sock_recv(client, 1024)
            assert reply == _FRAME_230
            assert gs.decode_probe(reply) == gs.Probe(probe_id=5, tick=36018, state=0x40)

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_game_session_sends_record_zero_until_peer_acks() -> None:
    async def exchange() -> None:
        async with _host_and_client() as (host, client):
            loop = asyncio.get_running_loop()
            # Repeat ACK -1 to simulate a lost response. Then ACK record 0.
            for _ in range(2):
                await loop.sock_sendall(client, _FRAME_55)
                assert await loop.sock_recv(client, 1024) == _FRAME_190
            await loop.sock_sendall(client, _FRAME_201)
            await loop.sock_sendall(client, _FRAME_55)
            # A probe reply makes the absence of a stale retransmit observable.
            await loop.sock_sendall(client, _FRAME_228)
            assert await loop.sock_recv(client, 1024) == _FRAME_230
            assert host.is_record_zero_acked(client.getsockname())

            await loop.sock_sendall(client, _FRAME_202)
            assert await loop.sock_recv(client, 1024) == _FRAME_201

            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as second_client:
                second_client.connect(host.address)
                second_client.setblocking(False)
                await loop.sock_sendall(second_client, _FRAME_55)
                assert await loop.sock_recv(second_client, 1024) == _FRAME_190
                assert not host.is_record_zero_acked(second_client.getsockname())

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_record_body_lengths() -> None:
    assert len(replay.RECORD_ONE) == 180
    assert len(replay.RECORD_TWO) == 7
    assert len(replay.RECORD_THREE) == 30
    assert len(replay.RECORD_FOUR) == 30
    assert len(replay.RECORD_FIVE) == 30
    assert len(replay.RECORD_SIX) == 167
    assert len(replay.RECORD_SIX_UPDATE) == 16
    assert replay.SMALL_UPDATE == bytes.fromhex("febb")


def test_encode_datagram_matches_records_four_five_six() -> None:
    assert (
        gs.encode_datagram(
            1,
            (
                gs.Record(tag=0, record_class=4, sequence=170, body=replay.SMALL_UPDATE),
                gs.Record(tag=2, record_class=8, sequence=4, body=replay.RECORD_FOUR),
            ),
        )
        == _FRAME_565
    )
    assert (
        gs.encode_datagram(
            1,
            (
                gs.Record(tag=0, record_class=4, sequence=270, body=replay.SMALL_UPDATE),
                gs.Record(tag=2, record_class=8, sequence=5, body=replay.RECORD_FIVE),
            ),
        )
        == _FRAME_778
    )
    assert (
        gs.encode_datagram(
            2,
            (
                gs.Record(tag=0, record_class=4, sequence=352, body=replay.RECORD_SIX_UPDATE),
                gs.Record(tag=2, record_class=8, sequence=6, body=replay.RECORD_SIX),
            ),
        )
        == _FRAME_951
    )


def test_heartbeat_matches_capture() -> None:
    assert gs.encode_datagram(0, (gs.Record(0, 4, 1, replay.SMALL_UPDATE),)) == _FRAME_215


def test_periodic_record_matches_capture() -> None:
    body = gs.GameSessionHost._encode_periodic_body(0)
    # Keep the recurring 37-byte form from frame 1235 as our first standalone tick.
    assert body == bytes.fromhex(
        "140100000000000000080042729c00002cb0000000000000000000000000000000000080b9"
    )
    following = gs.GameSessionHost._encode_periodic_body(1)
    assert following[:12] == body[:12]  # header (type/zeros/cnt/const) is stable
    for field in (slice(12, 16), slice(16, 20)):
        step = int.from_bytes(following[field], "little") - int.from_bytes(body[field], "little")
        assert step == 2500


def test_encode_datagram_matches_record_one_frame() -> None:
    datagram = gs.encode_datagram(
        0,
        (
            gs.Record(tag=0, record_class=4, sequence=0, body=replay.SMALL_UPDATE),
            gs.Record(tag=2, record_class=8, sequence=1, body=replay.RECORD_ONE),
        ),
    )
    assert datagram == _FRAME_214


def test_host_sends_record_one_after_client_record_zero() -> None:
    async def exchange() -> None:
        async with _host_and_client() as (host, client):
            loop = asyncio.get_running_loop()
            await loop.sock_sendall(client, _FRAME_55)  # ACK -1
            assert await loop.sock_recv(client, 1024) == _FRAME_190  # record 0
            await loop.sock_sendall(client, _FRAME_202)  # client record 0 (ack=0)
            assert await loop.sock_recv(client, 1024) == _FRAME_201  # ACK of client record 0
            assert await loop.sock_recv(client, 2048) == _FRAME_214  # record 1

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


async def _recv_reliable(client: socket.socket) -> bytes:
    while True:
        wire = await asyncio.get_running_loop().sock_recv(client, 2048)
        if any(record.tag == 2 for record in gs.parse_records(gs.decode(wire))):
            return wire


async def _join(client: socket.socket, *, select: bool = True) -> list[bytes]:
    send = asyncio.get_running_loop().sock_sendall
    await send(client, _FRAME_55)
    frames = [await _recv_reliable(client)]
    await send(client, _FRAME_202)
    frames.append(await _recv_reliable(client))
    await send(
        client,
        gs.encode_datagram(1, (gs.Record(2, 8, 1, bytes.fromhex("b400000000000000400000006003")),)),
    )
    frames.append(await _recv_reliable(client))
    for ack in range(2, 5):
        await send(client, gs.encode_ack(ack))
        frames.append(await _recv_reliable(client))
    if select:
        await send(client, _FRAME_950)
        frames.append(await _recv_reliable(client))
    return frames


def test_out_of_order_selection_cannot_spawn_player() -> None:
    async def exchange() -> None:
        async with _host_and_client() as (_, client):
            await _join(client, select=False)
            loop = asyncio.get_running_loop()
            selection = gs.parse_records(gs.decode(_FRAME_950))[-1]
            await loop.sock_sendall(
                client, gs.encode_datagram(5, (gs.Record(2, 8, 3, selection.body),))
            )
            assert await loop.sock_recv(client, 2048) == gs.encode_ack(1)
            await loop.sock_sendall(client, _FRAME_228)
            assert await loop.sock_recv(client, 2048) == _FRAME_230
            await loop.sock_sendall(client, _FRAME_950)
            assert await _recv_reliable(client) == _FRAME_951

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_truncated_selection_cannot_spawn_player() -> None:
    async def exchange() -> None:
        async with _host_and_client() as (_, client):
            await _join(client, select=False)
            loop = asyncio.get_running_loop()
            selection = gs.parse_records(gs.decode(_FRAME_950))[-1]
            await loop.sock_sendall(
                client, gs.encode_datagram(5, (gs.Record(2, 8, 2, selection.body[:15]),))
            )
            assert await loop.sock_recv(client, 2048) == gs.encode_ack(2)
            await loop.sock_sendall(client, _FRAME_228)
            assert await loop.sock_recv(client, 2048) == _FRAME_230

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def _bits(body: bytes, offset: int, width: int) -> int:
    return (int.from_bytes(body, "little") >> offset) & ((1 << width) - 1)


def test_two_udp_peers_have_distinct_ids_and_spawns_with_exact_first_join() -> None:
    async def exchange() -> None:
        async with _host_and_client() as (host, first):
            assert await _join(first) == [
                _FRAME_190,
                _FRAME_214,
                _FRAME_232,
                _FRAME_356,
                _FRAME_565,
                _FRAME_778,
                _FRAME_951,
            ]
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as second:
                second.connect(host.address)
                second.setblocking(False)
                frames = await _join(second)
                join = gs.parse_records(gs.decode(frames[1]))[-1]
                update, spawn = gs.parse_records(gs.decode(frames[6]))
                assert _bits(join.body, 46, 32) == _bits(spawn.body, 138, 32) == 0x118CCFAB
                assert _bits(spawn.body, 32, 56) == 0x437F4234C2C7F8
                assert _bits(update.body, 12, 48) == 0x7F4234C2C7F8
                assert _bits(spawn.body, 170 + 21 * 8 + 31, 16) == 43 + 13  # after the first 13

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_round_clock_starts_only_after_two_spawn_acknowledgements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 100.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)

    async def ack_and_sync(client: socket.socket, ack: int) -> None:
        loop = asyncio.get_running_loop()
        await loop.sock_sendall(client, gs.encode_ack(ack))
        await loop.sock_sendall(client, _FRAME_228)
        while await loop.sock_recv(client, 2048) != _FRAME_230:
            pass

    async def exchange() -> None:
        nonlocal now
        async with _host_and_client() as (host, first):
            await _join(first)
            await ack_and_sync(first, 6)
            assert host.round_elapsed is None
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as second:
                second.connect(host.address)
                second.setblocking(False)
                await _join(second)
                await ack_and_sync(second, 5)
                assert host.round_elapsed is None
                await ack_and_sync(second, 6)
                assert host.round_elapsed == 0
                now += 3.25
                await ack_and_sync(second, 6)  # Retransmitted ACK must not reset the clock.
                assert host.round_elapsed == 3.25

                # Keep only the second peer alive after the silence deadline begins.
                now += 25.75
                await ack_and_sync(second, 6)
                now += 1
                while host.round_elapsed is not None:
                    await asyncio.get_running_loop().sock_recv(second, 2048)
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as replacement:
                    replacement.connect(host.address)
                    replacement.setblocking(False)
                    frames = await _join(replacement)
                    assert frames[1] == _FRAME_214  # The expired first slot is reusable.
                    await ack_and_sync(replacement, 6)
                    assert host.round_elapsed == 0

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_late_join_starts_its_own_reliable_tick_sequence() -> None:
    async def exchange() -> None:
        async with _host_and_client(periodic_interval=0.01) as (host, first):
            await _join(first)
            _, first_tick = gs.parse_records(gs.decode(await _recv_reliable(first)))
            assert first_tick.sequence == 7
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as second:
                second.connect(host.address)
                second.setblocking(False)
                await _join(second)
                _, second_tick = gs.parse_records(gs.decode(await _recv_reliable(second)))
                assert second_tick.sequence == 7
                assert len(second_tick.body) == 37

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_map_without_spawn_positions_stops_before_spawn_record() -> None:
    preset = (int.from_bytes(b"John\0\0", "little") << 5).to_bytes(7, "little")

    async def exchange() -> None:
        async with _host_and_client() as (host, client):
            loop = asyncio.get_running_loop()
            custom = gs.encode_datagram(-1, (gs.Record(2, 8, 0, b"custom map"),))
            host.set_map(custom, ())
            await loop.sock_sendall(client, _FRAME_55)
            assert await loop.sock_recv(client, 1024) == custom
            seen = []
            for ack in range(6):
                body = b"\x14\0\0\0" + bytes(4) + preset
                message = gs.encode_datagram(ack, (gs.Record(2, 8, ack, body),))
                await loop.sock_sendall(client, message)
                assert await loop.sock_recv(client, 1024) == gs.encode_ack(ack)
                if ack < 5:
                    records = gs.parse_records(gs.decode(await loop.sock_recv(client, 1024)))
                    seen.append(records[1].sequence)
            assert seen == [1, 2, 3, 4, 5]
            # The probe echo is the next packet, so no spawn record was sent.
            await loop.sock_sendall(client, _FRAME_228)
            assert await loop.sock_recv(client, 1024) == _FRAME_230
            assert host.player_count == 1

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_peer_table_is_bounded_and_keeps_players(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_MAX_PEERS", 3)

    async def exchange() -> None:
        async with _host_and_client() as (host, client):
            loop = asyncio.get_running_loop()
            await loop.sock_sendall(client, _FRAME_55)
            await loop.sock_recv(client, 1024)
            await loop.sock_sendall(client, _FRAME_202)
            await loop.sock_recv(client, 1024)
            assert host.player_count == 1
            for _ in range(5):
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stranger:
                    stranger.connect(host.address)
                    stranger.setblocking(False)
                    await loop.sock_sendall(stranger, _FRAME_55)
                    assert await loop.sock_recv(stranger, 1024) == _FRAME_190
                assert host.peer_count <= 3
            assert host.player_count == 1

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_polls_do_not_keep_an_acknowledged_peer_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_PEER_IDLE_TIMEOUT", 0.3)

    async def exchange() -> None:
        async with _host_and_client() as (host, client):
            loop = asyncio.get_running_loop()
            await loop.sock_sendall(client, _FRAME_55)
            await loop.sock_recv(client, 1024)
            await loop.sock_sendall(client, _FRAME_201)
            reply = None
            while reply is None:  # The restarted client polls until it is served again.
                await loop.sock_sendall(client, _FRAME_55)
                try:
                    async with asyncio.timeout(0.05):
                        reply = await loop.sock_recv(client, 1024)
                except TimeoutError:
                    continue
            assert reply == _FRAME_190

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_door_records_match_captures() -> None:
    # captures/doors-original-2026-12-22e.pcap, frames 1499/1529 and 2856/2886. The game does
    # not clear the four bits after the last field, so they are left out.
    for request, finished, door in (
        ("0d80b1910000e009", "8d04cc", 36),
        ("0d80b1850000e009", "2d04cc", 33),
    ):
        assert gs._used_door(bytes.fromhex(request)) == door
        fields = int.from_bytes(bytes.fromhex(finished), "little") & 0xFFFFF
        assert int.from_bytes(gs._encode_action_finished(door), "little") == fields
    for other in ("", "0148f536bc", "0d80b1", "0d80b1910000", "0d80b1010000e009", "ff" * 8):
        assert gs._used_door(bytes.fromhex(other)) is None


def test_door_use_is_confirmed_once_and_finished(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_DOOR_MOVE_TIME", 0.1)
    action = bytes.fromhex("0d80b1910000e009")

    async def exchange() -> None:
        async with _host_and_client() as (_, client):
            loop = asyncio.get_running_loop()
            await _join(client)
            other = gs.Record(2, 4, 3, bytes.fromhex("01487883ff"))  # not a door, not answered
            request = gs.Record(2, 8, 4, action)
            await loop.sock_sendall(client, gs.encode_ack(6))
            for record in (other, request, request):
                await loop.sock_sendall(client, gs.encode_datagram(6, (record,)))
            received = []
            for _ in range(12):
                records = gs.parse_records(gs.decode(await loop.sock_recv(client, 2048)))
                reliable = [r for r in records if r.tag == 2]
                # Every captured in-game reliable record follows an update record.
                assert not reliable or [r.tag for r in records] == [0, 2]
                received += reliable
                for record in reliable:  # An unacknowledged record would be repeated.
                    await loop.sock_sendall(client, gs.encode_ack(record.sequence))
            assert received == [
                gs.Record(2, 8, 7, action),
                gs.Record(2, 8, 8, bytes.fromhex("8d040c")),
            ]

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_lost_join_records_are_repeated_until_acknowledged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_RESEND_DELAY", 0.02)

    async def exchange() -> None:
        async with _host_and_client() as (host, client):
            loop = asyncio.get_running_loop()

            async def next_with(sequence: int) -> tuple[gs.Record, ...]:
                while True:
                    records = gs.parse_records(gs.decode(await _recv_reliable(client)))
                    if records[-1].sequence == sequence:
                        return records

            await loop.sock_sendall(client, _FRAME_55)
            await _recv_reliable(client)
            await loop.sock_sendall(client, _FRAME_202)
            previous_update = -1
            for sequence in range(1, 7):
                # The client ignores ("loses") two copies and acknowledges the third one.
                copies = [await next_with(sequence) for _ in range(3)]
                assert len({records[-1] for records in copies}) == 1
                assert len({records[0].body for records in copies}) == 1
                for update, _ in copies:
                    assert update.tag == 0 and update.sequence > previous_update
                    previous_update = update.sequence
                if sequence == 1:
                    body = bytes.fromhex("b400000000000000400000006003")
                    reply = gs.encode_datagram(1, (gs.Record(2, 8, 1, body),))
                else:
                    reply = _FRAME_950 if sequence == 5 else gs.encode_ack(sequence)
                await loop.sock_sendall(client, reply)
            while not host._peers[client.getsockname()].spawn_acked:
                await asyncio.sleep(0.01)
            assert not host._peers[client.getsockname()].unacked

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_lost_in_game_records_are_repeated_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_RESEND_DELAY", 0.02)

    async def exchange() -> None:
        async with _host_and_client() as (host, client):
            loop = asyncio.get_running_loop()
            await _join(client)
            await loop.sock_sendall(client, gs.encode_ack(6))
            address = client.getsockname()
            while host._peers[address].unacked:
                await asyncio.sleep(0.01)
            peer = host._peers[address]
            for body in (b"seven", b"eight"):
                host._send_in_game(peer, address, body)

            async def sequences(count: int) -> list[int]:
                wires = [await _recv_reliable(client) for _ in range(count)]
                return [gs.parse_records(gs.decode(wire))[-1].sequence for wire in wires]

            while await sequences(1) != [8]:  # Both first copies are lost.
                pass
            assert await sequences(2) == [7, 7]
            await loop.sock_sendall(client, gs.encode_ack(7))
            while await sequences(1) != [8]:
                pass
            await loop.sock_sendall(client, gs.encode_ack(8))
            while peer.unacked:
                await asyncio.sleep(0.01)

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))


def test_repetition_backs_off() -> None:
    host = gs.GameSessionHost()
    address = ("127.0.0.1", 1)
    peer = gs._Peer(record_zero_sent_at=0, last_seen=0)
    item = gs._Unacked(1, gs.Record(2, 8, 1, b"x"), b"", 0.0, gs._RESEND_DELAY)
    peer.unacked.append(item)
    sent = []
    for tick in range(1, 201):  # Ten seconds of the 50 ms loop.
        host._resend_oldest(peer, address, tick * 0.05)
        if item.sent_at == tick * 0.05:
            sent.append(item.sent_at)
    gaps = [round(b - a, 2) for a, b in zip([0.0, *sent], sent, strict=False)]
    assert gaps == pytest.approx([0.25, 0.5, 1, 2, 2, 2, 2], abs=0.051)


def test_peer_that_acknowledges_nothing_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_MAX_UNACKED", 3)

    async def exchange() -> None:
        async with _host_and_client(periodic_interval=0.01) as (host, client):
            await _join(client)
            while host.peer_count:
                await asyncio.sleep(0.01)
            assert host.player_count == 0

    asyncio.run(asyncio.wait_for(exchange(), timeout=5))
