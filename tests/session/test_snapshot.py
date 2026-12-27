"""Player states: hd2_v4_loopback.pcapng and original-two-clients-actions-2026-12-22.log."""

from __future__ import annotations

from math import pi

import pytest

from hd2server.bits import BitReader, BitWriter
from hd2server.session.maps import AFRICA1
from hd2server.session.peer import Peer
from hd2server.session.snapshot import PlayerState, encode_snapshot, parse_client_snapshot
from replay_records import RECORD_SIX_UPDATE

_GEOMETRY = AFRICA1.geometry
_IDLE = bytes.fromhex("018432f89f")
# "actions": Anna's action 4, with an origin, a target and four more fields.
_AIMED = bytes.fromhex("0184210000c03f0000204000006040111145443333c8f30cfe03")


def _state(body: bytes, slot: int = 0) -> PlayerState:
    state, vehicle = parse_client_snapshot(body, slot, _GEOMETRY)
    assert vehicle is None
    assert state is not None
    return state


def _bits(text: str) -> tuple[int, int]:
    return int(text[::-1], 2), len(text)


def test_idle_state_is_passed_on_unchanged() -> None:
    state = _state(_IDLE)
    assert (state.bits, state.width) == _bits("10000101001100000")
    assert state.position is None
    # The same state as the original server sent it, for slot 1.
    sent = int.from_bytes(encode_snapshot(1, state.bits, state.width), "little")
    assert sent == 1 << 1 | state.bits << 10 | 511 << 27


def test_empty_snapshots() -> None:
    assert parse_client_snapshot(bytes.fromhex("ffcf"), 0, _GEOMETRY) == (None, None)


@pytest.mark.parametrize(
    ("body", "width"),
    [
        # hd2_v4_loopback.pcapng: relative position, then absolute position and direction.
        ("010c58ed99e3367798c84ac8dc7fc8f0ff", 115),
        ("012c71ed9863d5f75fc1bffef35f32f8cf", 114),
    ],
)
def test_captured_absolute_positions(body: str, width: int) -> None:
    state = _state(bytes.fromhex(body))
    assert state.position is not None
    x, y, z = state.position
    assert -155 < x < 248 and -4 < y < 31 and -340 < z < 230
    assert abs(state.width - width) <= 2


def looking(yaw: int, pitch: int | None) -> bytes:
    """Build the state of a player in slot 0 who only looks somewhere."""
    writer = BitWriter()
    writer.add(BitReader(_IDLE).take(10), 10)
    for bit in (1, 0, 0, 1, 0):  # Something moved: neither the place nor the speed, but the look.
        writer.add(bit, 1)
    writer.add(yaw, 10)
    writer.add(int(pitch is not None), 1)
    if pitch is not None:
        writer.add(pitch, 10)
    writer.add(511, 10)
    writer.add(0, 4)
    writer.add(511, 9)
    return writer.to_bytes()


def test_where_a_player_looks() -> None:
    level = _state(looking(1023, None))
    assert (level.yaw, level.pitch) == (pytest.approx(pi, abs=0.01), 0)
    up, down = _state(looking(511, 767)), _state(looking(511, 255))
    assert up.yaw == pytest.approx(0, abs=0.01)
    assert (up.pitch, down.pitch) == pytest.approx((pi / 2, -pi / 2), abs=0.01)


@pytest.mark.parametrize(
    ("velocity", "is_moving"), [((127, 127), False), ((127, 140), True), ((90, 127), True)]
)
def test_who_is_in_motion(velocity: tuple[int, int], is_moving: bool) -> None:
    writer = BitWriter()
    writer.add(BitReader(_IDLE).take(10), 10)
    for bit in (1, 0, 1):  # Something moved: not the place, but the speed.
        writer.add(bit, 1)
    writer.add(velocity[0], 8)
    writer.add(0, 1)
    writer.add(velocity[1], 8)
    writer.add(0, 5)
    writer.add(511, 9)
    state = _state(writer.to_bytes())
    peer = Peer(0, 1000, b"Anna", "127.0.0.1", 0.0)
    peer.is_moving = not is_moving
    peer.follow(state)
    assert (state.is_moving, peer.is_moving) == (is_moving, is_moving)
    peer.follow(_state(_IDLE))
    assert not peer.is_moving


def test_aimed_action_keeps_its_fields() -> None:
    state = _state(_AIMED)
    captured = int.from_bytes(_AIMED, "little") >> 10
    assert state.bits == captured & ((1 << state.width) - 1)


@pytest.mark.parametrize("action", [2, 3, 5, 8, 9])
def test_server_leaves_the_aim_out_of_other_actions(action: int) -> None:
    writer = BitWriter()
    reader = BitReader(_AIMED)
    writer.add(reader.take(19), 19)
    writer.add(action, 5)
    reader.take(5)
    if action == 5:
        writer.add(0x561234, 24)
    writer.add(reader.take(reader.left), 8 * len(_AIMED) - 24)
    state = _state(writer.value.to_bytes((writer.width + 7) // 8, "little"))
    # "actions": the original server sent action 2 without anything after its number and
    # action 5 with the two values only.
    fields = BitWriter()
    fields.add(*_bits("1000011"))
    fields.add(0, 2)
    fields.add(action, 5)
    if action == 5:
        fields.add(0x561234, 24)
    fields.add(3, 2)
    fields.add(*_bits("1001100000"))
    assert (state.bits, state.width) == (fields.value, fields.width)


def test_spawn_update_has_the_same_grammar() -> None:
    from_client = bytes((RECORD_SIX_UPDATE[0] | 1, *RECORD_SIX_UPDATE[1:]))
    assert _state(from_client).width == 105


def _with_origin(raw: int) -> bytes:
    value = int.from_bytes(_AIMED, "little")
    mask = 0xFFFFFFFF << 24
    return (value & ~mask | raw << 24).to_bytes(len(_AIMED), "little")


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"\x01",
        _IDLE[:3],
        _AIMED[:12],
        _IDLE + b"\0",
        bytes((_IDLE[0] & ~1, *_IDLE[1:])),  # Not from a client.
        b"\x03" + _IDLE[1:],  # Somebody else's player.
        b"\xff" * 40,  # An empty list with far too much behind it.
        _with_origin(0x7FC00000),  # Not a number.
        _with_origin(0x7F800000),  # Infinity.
    ],
)
def test_unexpected_snapshots_are_rejected(body: bytes) -> None:
    with pytest.raises(ValueError):
        parse_client_snapshot(body, 0, _GEOMETRY)


def test_every_truncation_is_rejected() -> None:
    for size in range(len(_AIMED) - 1):
        with pytest.raises(ValueError):
            parse_client_snapshot(_AIMED[:size], 0, _GEOMETRY)
