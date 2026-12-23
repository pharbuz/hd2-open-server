"""Tests for the DirectPlay 8 Reliable frame layer."""

from __future__ import annotations

from hd2server.directplay.reliable import (
    CFrame,
    CommandFlag,
    ControlFlag,
    DataFrame,
    ExOpCode,
    ReliableConnection,
)


def test_connect_frame_wire_format() -> None:
    frame = CFrame(
        opcode=ExOpCode.CONNECT,
        msg_id=0,
        response_id=0,
        session_id=0x12345678,
        timestamp=1000,
        poll=True,
    )
    assert frame.encode() == bytes.fromhex("880100000600010078563412e8030000")


def test_cframe_roundtrip() -> None:
    for opcode in (ExOpCode.CONNECT, ExOpCode.CONNECTED, ExOpCode.HARD_DISCONNECT):
        frame = CFrame(
            opcode=opcode,
            msg_id=7,
            response_id=3,
            session_id=0xDEADBEEF,
            timestamp=123456,
            poll=opcode != ExOpCode.HARD_DISCONNECT,
        )
        decoded = CFrame.decode(frame.encode())
        assert decoded == frame


def test_cframe_short_rejected() -> None:
    import pytest

    with pytest.raises(ValueError):
        CFrame.decode(b"\x88\x01\x00")


def test_dataframe_roundtrip() -> None:
    frame = DataFrame(seq=5, next_receive=6, payload=b"hello")
    decoded = DataFrame.decode(frame.encode())
    assert decoded.payload == b"hello"
    assert decoded.seq == 5
    assert decoded.next_receive == 6
    assert decoded.command & CommandFlag.DATA


def test_dataframe_with_masks() -> None:
    frame = DataFrame(
        seq=9,
        next_receive=10,
        payload=b"x",
        control=ControlFlag.SACK1 | ControlFlag.SEND1,
        sack_mask1=0xAABBCCDD,
        send_mask1=0x11223344,
    )
    decoded = DataFrame.decode(frame.encode())
    assert decoded.sack_mask1 == 0xAABBCCDD
    assert decoded.send_mask1 == 0x11223344
    assert decoded.payload == b"x"


def test_handshake_listener_side() -> None:
    listener = ReliableConnection(session_id=42)
    connector = ReliableConnection(session_id=42)

    # Connector sends CONNECT.
    connect = connector.connect(timestamp=1)
    assert connect[0] & CommandFlag.CFRAME

    # Listener replies CONNECTED.
    connected = listener.handle(connect, timestamp=2)
    assert connected is not None
    assert CFrame.decode(connected).opcode == ExOpCode.CONNECTED
    assert CFrame.decode(connected).poll is True
    assert listener.state == "connected"

    # Connector confirms with a final CONNECTED.
    confirm = connector.handle(connected, timestamp=3)
    assert confirm is not None
    assert CFrame.decode(confirm).opcode == ExOpCode.CONNECTED
    assert CFrame.decode(confirm).poll is False
    assert connector.state == "connected"


def test_handshake_wrong_session_ignored() -> None:
    listener = ReliableConnection(session_id=42)
    other = ReliableConnection(session_id=999)
    connect = other.connect(timestamp=1)
    assert listener.handle(connect, timestamp=2) is None
