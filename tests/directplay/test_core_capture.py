"""DirectPlay Core fixtures from captures/hd2_v4_loopback.pcapng."""

from __future__ import annotations

from dataclasses import replace

import pytest

from hd2server.directplay import core

# UDP payloads copied from tshark, including the four-byte Reliable DFRAME header.
_FRAME_184 = bytes.fromhex(
    "7f000101c10000000200000007000000ac0000000a0000000000000000000000"
    "0000000000000000580000005400000000000000000000000000000000000000"
    "000000000000000082b0e52aa0cfd4119e1d0050fc213de60000000000000000"
    "0000000000000000000000000000000000000000010000000c00000001000000"
    "5465737400ffffff8e5d2077feffffff0000000054f41a005e5d2077e8de0a0a"
    "29191c77545cee0aa4e80a0ad06f5d07a4e80a0a54006500730074000000"
)
_FRAME_185 = bytes.fromhex(
    "7f000102c2000000e80000000100000050000000010000000000000002000000"
    "d600000012000000000000000000000000000000000000000000000000000000"
    "a9cfbc113d17c141a9916cd3ddc9c26e82b0e52aa0cfd4119e1d0050fc213de6"
    "aacf8c1103000000000000000200000000000000abcf9c110000000002040000"
    "0200000000000000070000000000000000000000000000000000000000000000"
    "00000000aacf8c110000000000020000030000000000000007000000cc000000"
    "0a00000000000000000000000000000000000000540065007300740000007400"
    "650073007400670061006d006500000000"
)
_APP_GUID = bytes.fromhex("82b0e52aa0cfd4119e1d0050fc213de6")


def test_send_connect_info_decodes_frame_185() -> None:
    info = core.SendConnectInfo.decode(_FRAME_185[4:])
    assert info.reply_offset == 0xE8
    assert info.reply == b"\x00"
    assert info.flags == core.DPNSESSION_CLIENT_SERVER
    assert (info.max_players, info.current_players) == (0, 2)
    assert info.session_name == "testgame"
    assert info.password is None
    assert info.reserved_data == info.application_reserved_data == b""
    assert info.guid_instance == bytes.fromhex("a9cfbc113d17c141a9916cd3ddc9c26e")
    assert info.guid_application == _APP_GUID
    assert (info.dpnid, info.version, info.version_not_used) == (0x118CCFAA, 3, 0)
    assert info.entries == (
        core.NameTableEntry(dpnid=0x119CCFAB, flags=0x402, version=2, dnet_version=7),
        core.NameTableEntry(dpnid=0x118CCFAA, flags=0x200, version=3, dnet_version=7, name="Test"),
    )
    assert info.memberships == ()


def test_send_connect_info_reencodes_frame_185_byte_for_byte() -> None:
    payload = _FRAME_185[4:]
    assert core.SendConnectInfo.decode(payload).encode() == payload


def test_send_connect_info_round_trips_optional_fields() -> None:
    info = core.SendConnectInfo(
        flags=0,
        password="ż",
        session_name="",
        reserved_data=b"\x01\x02",
        application_reserved_data=b"\x03\x00",
        entries=(core.NameTableEntry(dpnid=1, name="Player", data=b"\x04", url=b"url\x00"),),
        memberships=(core.NameTableMembership(dpnid_player=1, dpnid_group=2, version=3),),
    )
    result = core.SendConnectInfo.decode(info.encode())
    assert result == info
    assert result.reply_offset == 0
    assert core.SendConnectInfo.decode(replace(info, reply=b"reply").encode()).reply == b"reply"


@pytest.mark.parametrize(
    ("payload", "error"),
    [
        (_FRAME_185[4:20], "too short"),
        (_FRAME_184[4:], "packet type"),
        (_FRAME_185[4:200], "name table"),
        (_FRAME_185[4:-1], "reply"),
    ],
    ids=("short-header", "wrong-type", "short-table", "short-reply"),
)
def test_send_connect_info_rejects_truncated_or_wrong_payload(payload: bytes, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        core.SendConnectInfo.decode(payload)


def test_player_connect_info_decodes_frame_184() -> None:
    assert core.ConnectInfo.decode(_FRAME_184[4:]) == core.ConnectInfo(
        flags=2,
        dnet_version=7,
        guid_application=_APP_GUID,
        name="Test",
        connect_data=bytes.fromhex(
            "0000000000000000000000000000000000000000010000000c00000001000000"
            "5465737400ffffff8e5d2077feffffff0000000054f41a005e5d2077e8de0a0a"
            "29191c77545cee0aa4e80a0ad06f5d07a4e80a0a"
        ),
    )
