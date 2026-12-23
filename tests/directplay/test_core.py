"""Tests for the DirectPlay 8 Core (MC-DPL8CS) message layer."""

from __future__ import annotations

import struct

import pytest

from hd2server.directplay.core import (
    ACK_CONNECT_INFO,
    DN_MSG_INTERNAL_ACK_CONNECT_INFO,
    DN_MSG_INTERNAL_PLAYER_CONNECT_INFO,
    DN_OBJECT_TYPE_PEER,
    DP_OBJECT_TYPE_CLIENT,
    ConnectInfo,
    decode_packet_type,
)

APP_GUID = bytes(range(16))
INSTANCE_GUID = bytes(range(16, 32))


def test_round_trip_all_fields() -> None:
    info = ConnectInfo(
        flags=DP_OBJECT_TYPE_CLIENT,
        dnet_version=2,
        guid_instance=INSTANCE_GUID,
        guid_application=APP_GUID,
        name="PlayerOne",
        data=b"\x01\x02\x03",
        password="secret",
        connect_data=b"\xaa\xbb",
        url=b"x-directplay:/provider=%7B0%7D/",
    )
    assert ConnectInfo.decode(info.encode()) == info


def test_round_trip_minimal() -> None:
    info = ConnectInfo()
    assert ConnectInfo.decode(info.encode()) == info


def test_packet_type_is_first_dword() -> None:
    info = ConnectInfo()
    assert struct.unpack_from("<I", info.encode(), 0)[0] == DN_MSG_INTERNAL_PLAYER_CONNECT_INFO


def test_offsets_measured_from_end_of_packet_type() -> None:
    """dw*Offset values must be relative to the byte after the 4-byte packet type."""
    info = ConnectInfo(name="A", guid_instance=INSTANCE_GUID, guid_application=APP_GUID)
    data = info.encode()
    name_offset = struct.unpack_from("<I", data, 12)[0]  # dwNameOffset
    # Fixed header after dwPacketType is 80 bytes; name is the first variable field.
    assert name_offset == 80
    # At absolute byte 4 + offset sits the UTF-16-LE encoded name.
    assert data[4 + name_offset : 4 + name_offset + 4] == ("A".encode("utf-16-le") + b"\x00\x00")


def test_empty_optional_fields_have_zero_offset_and_size() -> None:
    info = ConnectInfo()
    data = info.encode()
    for off_field, size_field in ((12, 16), (20, 24), (28, 32), (36, 40), (44, 48)):
        assert struct.unpack_from("<I", data, off_field)[0] == 0
        assert struct.unpack_from("<I", data, size_field)[0] == 0


def test_decode_rejects_wrong_packet_type() -> None:
    bad = struct.pack("<I", 0x000000C2) + b"\x00" * 100
    with pytest.raises(ValueError, match="packet type"):
        ConnectInfo.decode(bad)


def test_decode_rejects_short_message() -> None:
    with pytest.raises(ValueError, match="too short"):
        ConnectInfo.decode(b"\x00" * 10)


def test_decode_packet_type() -> None:
    assert decode_packet_type(struct.pack("<I", DN_MSG_INTERNAL_PLAYER_CONNECT_INFO)) == (
        DN_MSG_INTERNAL_PLAYER_CONNECT_INFO
    )
    with pytest.raises(ValueError, match="shorter"):
        decode_packet_type(b"\x00\x00")


def test_ack_connect_info_is_bare_packet_type() -> None:
    assert ACK_CONNECT_INFO == struct.pack("<I", DN_MSG_INTERNAL_ACK_CONNECT_INFO)
    assert len(ACK_CONNECT_INFO) == 4


def test_peer_flag_round_trips() -> None:
    info = ConnectInfo(flags=DN_OBJECT_TYPE_PEER)
    assert ConnectInfo.decode(info.encode()).flags == DN_OBJECT_TYPE_PEER
