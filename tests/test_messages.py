"""Session messages, byte for byte against recordings of the original server.

The logs are captures/original-*-2026-12-22.log. The original server leaves garbage in the
bits after a message's end, so only the bits up to it are compared.
"""

from __future__ import annotations

import pytest

from hd2server.net import messages
from hd2server.net.loadout import Loadout, parse_loadout
from hd2server.net.maps import AFRICA1
from hd2server.net.replay_records import ROSTER

# "two-clients-actions": what both clients chose, both spawn records and the second roster.
_CHOICE = bytes.fromhex(
    "140000000000000040e90dcd0d0465aa2d8d0e2d2f05e488ad6c4e2c0f60c0ff00f0ff5f0410f0ff2f0710f0"
    "ffffff0ff0ffffff0ff0ffdf011050f0ffcf0320f0ff6f0c50f0ff1f0010f0ffbf0a10f0ff6f031000900100"
    "00f0ce171b040000000000000000000000000000009045b60cc40000003001"
)
_SPAWN_ANNA = bytes.fromhex(
    "4d050000c4f9f236987a010104b9b98501f0b06e8028bda1b981a04cb5a5d1a1e5a5801cb195cd89e50108f8"
    "1f004a008a00024c00e40002feffffff01feffffff014e003a000214500078000252008c0102540002000256"
    "0056010258006c00025a008c01025c008c01025e008c010260008c010262007800020032000000def9628300"
    "000000000000000000000000000000b2c8968118000000926c65aac7e0731491410193"
)
_SPAWN_BERT = bytes.fromhex(
    "4d050202f8c7c234427f43000895c9d101ecb0ae8128bda1b981a04cb5a5d1a1e5a5801cb195cd89e50108f8"
    "1f0064008a00026600e40002feffffff01feffffff0168003a0002146a007800026c008c01026e0002000270"
    "0056010272006c000274008c010276008c010278008c01027a008c01027c007800020032000000def9628300"
    "000000000000000000000000000000b2c8968118000000926c65aac7e0731491410193"
)
_ROSTER_BERT = bytes.fromhex(
    "b4020000a0000feb0648909b5b180000000000000000000000297f220495e5ebd3be212a040000f803000000"
    "000000000020e07f922c012802083001900308f8ffffff07f8ffffff073801e80008504001e001088801e001"
    "0848013006086801300608700130060878013006088001300608500108000858015805086001b00108000000"
    "000000000000000000000000000000000000000000000000000000000000d8615d03112a93a303f8ffffff07"
    "00000000000000acfe03000046444444240000ec00006c0100ec01006c0200ec02006c0300ecff7fa003006c"
    "0400ec04006c0500ec05006c0600ecffff1a00b01d00b01f00b02100b02300b02500b0ffff9b00c0a600c0ae"
    "00c0b600c0be00c0c600c0feff2f03005b03007b03009b0300bb0300db0300fbffbf0f006c1000ec10006c11"
    "00ec11006c1200ecffff69"
)
_ANNA_AT = 196  # Bit of the first of the six numbers for position and direction.


def _bits(body: bytes, offset: int, width: int) -> int:
    return int.from_bytes(body, "little") >> offset & ((1 << width) - 1)


def _same(built: bytes, captured: str | bytes, garbage: int) -> bool:
    """Compare all but the recorded garbage bits, which this server leaves zero."""
    raw = bytes.fromhex(captured) if isinstance(captured, str) else captured
    kept = 8 * len(raw) - garbage
    return len(built) == len(raw) and _bits(built, 0, 8 * len(raw)) == _bits(raw, 0, kept)


def _loadout() -> Loadout:
    loadout = parse_loadout(_CHOICE)
    assert loadout is not None
    return loadout


def test_player_messages_match_recordings() -> None:
    # "nine-clients", client "Anna", and "join-leave" for the player who left.
    assert _same(messages.player_joined(b"Bert"), "3401000040a84c8e0e607e", 6)
    assert _same(messages.player_joined(b"Carl"), "3401000060284c8e0d60b2", 6)
    assert _same(messages.round_started(), "7401000060ca", 6)
    for slot, team, captured in (
        (0, 1, "d40100000034cd"),
        (1, 0, "d401000020304d"),
        (2, 1, "d401000040344d"),
        (4, 1, "d401000080342d"),
        (8, 1, "d40100000035ed"),
    ):
        assert _same(messages.team_assigned(slot, team), captured, 7)
    assert _same(messages.player_left(0x26C77D35), "54000000a0a6efd86402", 6)


def test_clock_matches_recordings() -> None:
    # "join-leave": nobody, one and two players in the game; then hd2_v4_loopback.pcapng.
    none = "1401000020649f000000db01000000000000000000000000000000000098"
    one = "1401000000000000000000427e1d0000383100000000000000000000000000000000008009"
    two = "140100000000000000000002000000000020a43b0100407702000000000000000000000000000000000098"
    for captured, slots in ((none, []), (one, [0]), (two, [0, 1])):
        raw = bytes.fromhex(captured)
        start = 37 + 52 * len(slots) + 6
        round_ms, map_ms = _bits(raw, start, 32), _bits(raw, start + 32, 32)
        assert map_ms - round_ms == 10_100
        assert _same(messages.clock(round_ms, map_ms, slots), captured, 0)


def test_spawn_records_match_recordings() -> None:
    # The recorded records end with seven garbage bits; ours are those of another recording.
    assert _CHOICE != _for_bert()
    for body, slot, dpnid_bit, name, first_object, choice in (
        (_SPAWN_ANNA, 0, 138, b"Anna", 37, _CHOICE),
        (_SPAWN_BERT, 1, 138, b"Bert", 50, _for_bert()),
    ):
        loadout = parse_loadout(choice, slot)
        assert loadout is not None
        spawn = next(s for s in AFRICA1.spawns if s.x == _bits(body, 33, 16))
        built = messages.spawned(
            slot, _bits(body, dpnid_bit, 32), name, spawn, loadout, first_object
        )
        assert len(built) == len(body)
        assert _bits(built, 0, 1329) == _bits(body, 0, 1329)


def _for_bert() -> bytes:
    return (int.from_bytes(_CHOICE, "little") | 1 << 37).to_bytes(len(_CHOICE), "little")


def test_roster_with_a_player_in_the_game_matches_recording() -> None:
    raw = _ROSTER_BERT
    spawn = next(s for s in AFRICA1.spawns if s.x == _bits(_SPAWN_ANNA, 33, 16))
    position = AFRICA1.geometry.position(spawn.x, spawn.y, spawn.z)
    anna = messages.Soldier(0, position, _loadout(), 37)
    built = messages.roster(
        [(_bits(raw, 46, 32), b"Anna", anna), (_bits(raw, 1299, 32), b"Bert", None)]
    )
    # The position is a float computed from the quantized one: equal to 5 mm, not in all bits.
    end = _ANNA_AT + 96
    assert _bits(built, 0, _ANNA_AT) == _bits(raw, 0, _ANNA_AT)
    content = 8 * len(raw) - 4
    assert _bits(built, end, content - end) == _bits(raw, end, content - end)
    assert len(built) == len(raw)


def test_roster_without_soldiers_matches_recording() -> None:
    built = messages.roster([(_bits(ROSTER, 46, 32), b"Anna", None)])
    assert _same(built, ROSTER, 2)


def test_variable_names_keep_the_following_fields() -> None:
    spawn = AFRICA1.spawns[0]
    short = messages.spawned(3, 0x12345678, b"A", spawn, _loadout(), 60)
    long = messages.spawned(3, 0x12345678, b"A" * 20, spawn, _loadout(), 60)
    assert _bits(short, 98 + 16, 32) == _bits(long, 98 + 168, 32) == 0x12345678
    with pytest.raises(ValueError, match="NUL"):
        messages.player_joined(b"a\0b")


def test_client_messages() -> None:
    # hd2_v4_loopback.pcapng (slot 0), and slot 2 from "join-leave".
    parse = messages.parse_client_message
    assert parse(bytes.fromhex("3401000000d800cc")) == messages.MapLoaded(0)
    assert parse(bytes.fromhex("3401000040d800cc")) == messages.MapLoaded(2)
    assert parse(bytes.fromhex("b400000000000000400000006003")) == messages.TeamChoice(0, 2)
    assert parse(bytes.fromhex("b4000000400000004000000060ce")) == messages.TeamChoice(2, 2)
    # "chat": the original server returns a line with the next subtype to everybody.
    for line, sent in (
        (
            "740000000000000000000000405e5dda1b5cd81c99d9199ada1a9b1ede98dd989d9b989d981bc0fc",
            "940000000000000000000000405e5dda1b5cd81c99d9199ada1a9b1ede98dd989d9b989d981bc004",
        ),
        ("7400000000000000805978605a5e5dda1b1cc01c", "9400000000000000805978605a5e5dda1b1cc01c"),
        ("7400000040000000a05978605a5e5dda1b1cc01c", "9400000040000000a05978605a5e5dda1b1cc01c"),
        # To the team: original-chat-team-2026-12-22.log.
        ("7400000000000000805978607a5e5dda1b1cc01c", "9400000000000000805978607a5e5dda1b1cc01c"),
    ):
        chat = parse(bytes.fromhex(line))
        assert isinstance(chat, messages.Chat)
        assert chat.text.startswith(b"yuiop")
        assert _same(messages.chat(chat), sent, 5)
        for size in range(len(line) // 2):
            assert parse(bytes.fromhex(line)[:size]) is None
        assert parse(bytes.fromhex(line) + b"\0") is None
    control = 20 | 3 << 5 | 0x0A << 102 | 19 << 118
    assert parse(control.to_bytes(16, "little")) is None
    for size in (99, 100):
        long = 20 | 3 << 5 | int.from_bytes(b"a" * size, "little") << 102 | 19 << 110 + 8 * size
        assert (parse(long.to_bytes(15 + size, "little")) is not None) == (size == 99)
    empty = 20 | 3 << 5 | 19 << 110
    assert parse(empty.to_bytes(15, "little")) is None
    for other in ("", "14", "3401", "b40000000000", "b4000000000000006000000060ce", "ff" * 9):
        assert parse(bytes.fromhex(other)) is None
    assert parse(_CHOICE) is None


@pytest.mark.parametrize(
    ("spawn_x", "position"),
    [
        (31970, (41.9869, 0.3718, 81.0545)),
        (34070, (54.8698, 0.3888, 96.3121)),
        (21034, (-25.0817, -0.8037, -97.3999)),
    ],
)
def test_geometry_matches_positions_in_recorded_rosters(
    spawn_x: int, position: tuple[float, float, float]
) -> None:
    spawn = next(s for s in AFRICA1.spawns if s.x == spawn_x)
    found = AFRICA1.geometry.position(spawn.x, spawn.y, spawn.z)
    assert found == pytest.approx(position, abs=0.005)
