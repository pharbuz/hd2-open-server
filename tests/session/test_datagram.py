"""Capture-backed tests of the datagrams of the game session."""

from __future__ import annotations

import asyncio
import socket

import pytest

import replay_records as replay
from hd2server.session import datagram, messages
from hd2server.session.settings import MapSettings
from replay_records import RECORD_ZERO
from scripted_players import (
    FRAME_55,
    FRAME_201,
    SETTINGS,
    ScriptedClient,
    hosting,
    rejoin,
)

# UDP payloads from tshark -r captures/hd2_v4_loopback.pcapng.
_FRAME_202 = bytes.fromhex("122b7fccb5bce8f2b54357cfbd4313cdb503e80297431fcdb50323ccb54317d800cc")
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
    decoded = datagram.decode(RECORD_ZERO)
    assert len(decoded) == 501
    assert datagram.extract_ack(decoded) == -1
    assert decoded[11:18] == bytes.fromhex("018e0708000040")
    (record,) = datagram.parse_records(decoded)
    assert (record.tag, len(record.body), record.record_class, record.sequence) == (2, 483, 8, 0)
    assert record.body[:12] == bytes.fromhex("14000000406c45ca02000000")
    assert datagram.encode_record(record) == decoded[12:]
    assert datagram.encode(decoded) == RECORD_ZERO


@pytest.mark.parametrize(("wire", "ack"), [(FRAME_55, -1), (FRAME_201, 0)], ids=["initial", "zero"])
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
        datagram.decode(bytes([RECORD_ZERO[0] ^ 1]) + RECORD_ZERO[1:])


def test_parse_records_rejects_truncated_body() -> None:
    with pytest.raises(ValueError, match="body"):
        datagram.parse_records(datagram.decode(RECORD_ZERO)[:-1])


def test_decode_error_is_value_error() -> None:
    # The transport catches ValueError; DecodeError must stay a subclass of it.
    assert issubclass(datagram.DecodeError, ValueError)


def test_header_rejects_bad_class_or_magic() -> None:
    decoded = datagram.decode(FRAME_55)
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


def test_fragments_match_capture() -> None:
    # The same log: Bert's record 0, the first datagram the original server split.
    captured = tuple(bytes.fromhex(wire) for wire in _FRAGMENTS)
    assert [len(wire) for wire in captured] == [508, 11]
    whole = rejoin(captured)
    assert datagram.extract_connection(datagram.decode(whole)) == 1
    assert datagram.split_datagram(datagram.decode(whole), 1) == captured
    (record,) = datagram.parse_records(datagram.decode(whole))
    # The settings differ from RECORD_ZERO only in the run's own bytes; the list has two names.
    value = int.from_bytes(record.body, "little") >> 5
    settings = MapSettings(value & (1 << SETTINGS.width) - 1, SETTINGS.width)
    assert messages.settings(settings, [(b"Anna", 1, 0), (b"Bert", 2, 0)]) == record.body


@pytest.mark.parametrize("size", [470, 482, 483, 982, 983, 1500])
def test_fragments_carry_at_most_500_bytes(size: int) -> None:
    wire = datagram.encode_datagram(
        3, (datagram.Record(2, 8, 1, (bytes(range(250)) * 6)[:size]),), 7
    )
    packets = datagram.split_datagram(datagram.decode(wire), 5)
    assert len(packets) == (len(wire) - 3 + 499) // 500
    assert rejoin(packets) == wire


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


@pytest.mark.parametrize(
    ("size", "lost"), [(503, 0), (503, 1), (700, 0), (1200, 0), (1200, 1), (1200, 2)]
)
def test_scripted_client_begins_again_after_a_lost_piece(size: int, lost: int) -> None:
    """As it happened once: only then the repetition of the first record can help."""

    async def exchange() -> bytes:
        async with hosting() as host:
            client = ScriptedClient(host)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                sender.bind(("127.0.0.1", 0))
                client.sock.connect(sender.getsockname())
                first, second = (datagram.split_datagram(whole, number) for number in (0, 1))
                for piece in (*first[:lost], *first[lost + 1 :], *second):
                    sender.sendto(piece, client.sock.getsockname())
                async with asyncio.timeout(3):
                    return await client.packet()

    whole = bytes(3) + (bytes(range(100)) * 12)[:size]
    assert datagram.decode(asyncio.run(exchange()))[3:] == whole[3:]
