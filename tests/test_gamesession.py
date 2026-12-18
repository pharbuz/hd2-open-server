"""Capture-backed codec and UDP tests for the separate game-session transport."""

from __future__ import annotations

import asyncio
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest

from hd2server.net import gamesession as gs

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
        gs.Record(tag=2, record_class=8, sequence=0, body=bytes.fromhex("340100000015b58f")),
    )


def test_decode_rejects_bad_checksum() -> None:
    with pytest.raises(ValueError, match="checksum"):
        gs.decode(bytes([_FRAME_190[0] ^ 1]) + _FRAME_190[1:])


def test_parse_records_rejects_truncated_body() -> None:
    with pytest.raises(ValueError, match="body"):
        gs.parse_records(gs.decode(_FRAME_190)[:-1])


@asynccontextmanager
async def _host_and_client() -> AsyncIterator[tuple[gs.GameSessionHost, socket.socket]]:
    host = gs.GameSessionHost("127.0.0.1", 0, retry_interval=0)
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
    assert len(gs._RECORD_ONE) == 180
    assert len(gs._RECORD_TWO) == 7
    assert len(gs._RECORD_THREE) == 30
    assert len(gs._RECORD_FOUR) == 30
    assert len(gs._RECORD_FIVE) == 30
    assert len(gs._RECORD_SIX) == 167
    assert len(gs._RECORD_SIX_UPDATE) == 16
    assert gs._SMALL_UPDATE == bytes.fromhex("febb")


def test_encode_datagram_matches_records_four_five_six() -> None:
    assert (
        gs.encode_datagram(
            1,
            (
                gs.Record(tag=0, record_class=4, sequence=170, body=gs._SMALL_UPDATE),
                gs.Record(tag=2, record_class=8, sequence=4, body=gs._RECORD_FOUR),
            ),
        )
        == _FRAME_565
    )
    assert (
        gs.encode_datagram(
            1,
            (
                gs.Record(tag=0, record_class=4, sequence=270, body=gs._SMALL_UPDATE),
                gs.Record(tag=2, record_class=8, sequence=5, body=gs._RECORD_FIVE),
            ),
        )
        == _FRAME_778
    )
    assert (
        gs.encode_datagram(
            2,
            (
                gs.Record(tag=0, record_class=4, sequence=352, body=gs._RECORD_SIX_UPDATE),
                gs.Record(tag=2, record_class=8, sequence=6, body=gs._RECORD_SIX),
            ),
        )
        == _FRAME_951
    )


def test_heartbeat_matches_capture() -> None:
    assert gs.encode_datagram(0, (gs.Record(0, 4, 1, gs._HEARTBEAT_BODY),)) == _FRAME_215


def test_periodic_record_matches_capture() -> None:
    host = gs.GameSessionHost()
    seq, body = host._encode_periodic_record()
    assert seq == 7
    assert len(body) == 37
    # Matches the original seq-7 tick record (frame 987) exactly at tick 0.
    assert body == bytes.fromhex(
        "140100000000000000080042729c00002cb000000000000000000000000000000000008074"
    )
    seq2, body2 = host._encode_periodic_record()
    assert seq2 == 8
    assert body2[:12] == body[:12]  # header (type/zeros/cnt/const) is stable
    assert int.from_bytes(body2[12:16], "little") == int.from_bytes(body[12:16], "little") + 2500
    assert int.from_bytes(body2[16:20], "little") == int.from_bytes(body[16:20], "little") + 2500


def test_encode_datagram_matches_record_one_frame() -> None:
    datagram = gs.encode_datagram(
        0,
        (
            gs.Record(tag=0, record_class=4, sequence=0, body=gs._SMALL_UPDATE),
            gs.Record(tag=2, record_class=8, sequence=1, body=gs._RECORD_ONE),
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
