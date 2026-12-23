"""Byte-exact tests pinning the captured DP8 session handshake.

Source: ``captures/hd2_v4_loopback.pcapng`` frames 179-188 — the original client
(2302) and original server (31567) over IPv4 loopback. See
``docs/reference/session-handshake.md``.

These pin CONFIRMED wire facts. Do not weaken them to make an implementation pass.
"""

from __future__ import annotations

import pytest

from hd2server.directplay.reliable import (
    CFrame,
    ControlFlag,
    DataFrame,
    ExOpCode,
    SackFrame,
)

# --- bControl flag bit values, derived byte-for-byte from the capture ---


def test_control_flag_values() -> None:
    assert int(ControlFlag.RETRY) == 0x01
    assert int(ControlFlag.KEEPALIVE_OR_CORRELATE) == 0x02
    assert int(ControlFlag.COALESCE) == 0x04
    assert int(ControlFlag.END_STREAM) == 0x08
    assert int(ControlFlag.SACK1) == 0x10
    assert int(ControlFlag.SACK2) == 0x20
    assert int(ControlFlag.SEND1) == 0x40
    assert int(ControlFlag.SEND2) == 0x80


# --- CONNECT / CONNECTED CFRAMEs (16-byte layout) ---

CONNECT = bytes.fromhex("880100000600010058c184d1dd22b501")
CONNECTED_SERVER = bytes.fromhex("880200000600010058c184d1dc22b501")
CONNECTED_CLIENT = bytes.fromhex("800201000600010058c184d1e122b501")


def test_connect_cframe_decode() -> None:
    f = CFrame.decode(CONNECT)
    assert f.opcode == ExOpCode.CONNECT
    assert f.msg_id == 0
    assert f.response_id == 0
    assert f.version == 0x00010006
    assert f.session_id == 0xD184C158
    assert f.timestamp == 0x01B522DD
    assert f.poll is True


def test_connected_cframe_decode() -> None:
    f = CFrame.decode(CONNECTED_SERVER)
    assert f.opcode == ExOpCode.CONNECTED
    assert f.session_id == 0xD184C158
    assert f.poll is True


def test_connected_client_confirm_decode() -> None:
    f = CFrame.decode(CONNECTED_CLIENT)
    assert f.opcode == ExOpCode.CONNECTED
    assert f.msg_id == 1
    assert f.poll is False


def test_cframe_rejects_data_frame() -> None:
    # A DFRAME (DATA flag set, e.g. command 0x7f) is not a CFRAME.
    with pytest.raises(ValueError):
        CFrame.decode(bytes.fromhex("7f000202c30000000000000000000000"))


# --- KeepAlive DFRAME: base header + dwSessID, no application payload ---

KEEPALIVE = bytes.fromhex("3f02000058c184d1")


def test_keepalive_dataframe() -> None:
    f = DataFrame.decode(KEEPALIVE)
    assert int(f.control) & int(ControlFlag.KEEPALIVE_OR_CORRELATE)
    assert f.session_id == 0xD184C158
    assert f.payload == b""


# --- Core connect-info DFRAME (command 0x7f = all DFRAME flags) ---

DFRAME_ACK = bytes.fromhex("7f000202c3000000")


def test_dframe_ack_payload() -> None:
    f = DataFrame.decode(DFRAME_ACK)
    assert f.command == 0x7F
    assert f.seq == 2
    assert f.next_receive == 2
    assert f.payload == bytes.fromhex("c3000000")


# --- SACK CFRAME (opcode 0x06, 12-byte layout) ---

SACK = bytes.fromhex("8006010002030000dd22b501")


def test_sack_frame_decode() -> None:
    f = SackFrame.decode(SACK)
    assert f.opcode == ExOpCode.SACK
    assert f.flags == 0x01  # RESPONSE
    assert f.retry == 0
    assert f.nseq == 2
    assert f.nrcv == 3
    assert f.timestamp == 0x01B522DD


def test_sack_frame_roundtrip() -> None:
    assert SackFrame.decode(SACK).encode() == SACK
