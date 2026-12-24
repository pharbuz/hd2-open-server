"""Session messages, byte for byte against recordings of the original server.

The logs are captures/original-*-2026-12-22.log. The original server leaves garbage in the
bits after a message's end, so only the bits up to it are compared.
"""

from __future__ import annotations

from dataclasses import replace
from math import cos, pi, sin

import pytest

from client_messages import fall_report
from hd2server.bits import BitWriter
from hd2server.gamefiles.default_map import AFRICA1 as DEFAULT_MAP
from hd2server.session import messages, reports
from hd2server.session.explosions import Mine
from hd2server.session.loadout import Loadout, parse_loadout
from hd2server.session.maps import AFRICA1
from hd2server.session.settings import build_settings
from hd2server.session.world import FUEL_SCALE, Ground, Lying, car_fuel
from replay_records import ROSTER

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
    return replace(loadout, side=0)  # As the server does in a deathmatch.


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
        assert _same(
            messages.clock(round_ms, map_ms, [(slot, messages.Score()) for slot in slots]),
            captured,
            0,
        )


@pytest.mark.parametrize(
    ("built", "recorded"),
    [
        (messages.round_over(), "b40100008009"),
        (messages.round_restart(), "f400000000000098"),
        (messages.round_started(), "74010000604e"),
        # One, two and three players: real-client-rounds, two-clients-round-end, rounds-point-limit.
        (messages.teams([(0, 1)]), "9401000000289c"),
        (messages.teams([(0, 0)]), "9401000000209c"),
        (messages.teams([(0, 1), (1, 0)]), "940100000028209c"),
        (messages.teams([(0, 1), (1, 0), (2, 0)]), "94010000002840209c"),
    ],
)
def test_round_messages_match_recordings(built: bytes, recorded: str) -> None:
    fields = int.from_bytes(bytes.fromhex(recorded), "little")
    end = int.from_bytes(built, "little").bit_length()  # The last field, 19, has its top bit set.
    assert fields & (1 << end) - 1 == int.from_bytes(built, "little")
    assert (end + 7) // 8 == len(bytes.fromhex(recorded))


def test_spawn_records_match_recordings() -> None:
    # The recorded records end with seven garbage bits; ours are those of another recording.
    assert _CHOICE != _for_bert()
    for body, slot, dpnid_bit, name, first_object, choice in (
        (_SPAWN_ANNA, 0, 138, b"Anna", 37, _CHOICE),
        (_SPAWN_BERT, 1, 138, b"Bert", 50, _for_bert()),
    ):
        loadout = parse_loadout(choice, slot)
        assert loadout is not None
        loadout = replace(loadout, side=0)
        spawn = next(s for s in AFRICA1.spawns if s.x == _bits(body, 33, 16))
        built = messages.spawned(
            slot,
            _bits(body, dpnid_bit, 32),
            name,
            spawn,
            loadout,
            first_object,
            AFRICA1.geometry,
            42,
        )
        assert len(built) == len(body)
        assert _same(built, body, 8 * len(body) - _length(built))


def _length(built: bytes) -> int:
    """Return the bits of a message; its last field, 19, has the top bit set."""
    return int.from_bytes(built, "little").bit_length()


def _for_bert() -> bytes:
    return (int.from_bytes(_CHOICE, "little") | 1 << 37).to_bytes(len(_CHOICE), "little")


def test_roster_with_a_player_in_the_game_matches_recording() -> None:
    raw = _ROSTER_BERT
    spawn = next(s for s in AFRICA1.spawns if s.x == _bits(_SPAWN_ANNA, 33, 16))
    position = AFRICA1.geometry.position(spawn.x, spawn.y, spawn.z)
    anna = messages.Soldier(
        0, position, _loadout(), 37, 585, _loadout().objects(37), _loadout().worn(37)
    )
    built = messages.roster(
        {
            0: (_bits(raw, 46, 32), b"Anna", messages.Score(), anna),
            1: (_bits(raw, 1299, 32), b"Bert", messages.Score(), None),
        },
        AFRICA1.world,
    )
    # The position is a float computed from the quantized one: equal to 5 mm, not in all bits.
    end = _ANNA_AT + 96
    assert _bits(built, 0, _ANNA_AT) == _bits(raw, 0, _ANNA_AT)
    content = 8 * len(raw) - 4
    assert _bits(built, end, content - end) == _bits(raw, end, content - end)
    assert len(built) == len(raw)


def test_who_has_left_keeps_an_entry_in_the_roster() -> None:
    # Original server, 2026-12-24: player 0 has left, 1 and 2 play, 3 has just loaded the map.
    raw = bytes.fromhex(
        "b4020000200100000000c0ffffff3f0000000000f01a92d12e84878707100000" "0000000000000038"
    )
    worn = _loadout().worn(13)
    bert = messages.Soldier(1, (0, 0, 0), _loadout(), 13, 585, _loadout().objects(13), worn)
    built = messages.roster(
        {
            1: (_bits(raw, 164, 32), b"Bxxx", messages.Score(), bert),
            3: (0, b"Dxxx", messages.Score(), None),
        },
        AFRICA1.world,
    )
    end = 164 + 32 + 40 + 32 + 46
    assert _bits(built, 0, end) == _bits(raw, 0, end)


def test_roster_without_soldiers_matches_recording() -> None:
    built = messages.roster(
        {0: (_bits(ROSTER, 46, 32), b"Anna", messages.Score(), None)}, AFRICA1.world
    )
    assert _same(built, ROSTER, 2)


def test_variable_names_keep_the_following_fields() -> None:
    spawn = AFRICA1.spawns[0]
    short = messages.spawned(3, 0x12345678, b"A", spawn, _loadout(), 60, AFRICA1.geometry, 42)
    long = messages.spawned(3, 0x12345678, b"A" * 20, spawn, _loadout(), 60, AFRICA1.geometry, 42)
    assert _bits(short, 98 + 16, 32) == _bits(long, 98 + 168, 32) == 0x12345678
    with pytest.raises(ValueError, match="NUL"):
        messages.player_joined(b"a\0b")


def test_client_messages() -> None:
    # hd2_v4_loopback.pcapng (slot 0), and slot 2 from "join-leave".
    parse = reports.parse_client_message
    assert parse(bytes.fromhex("3401000000d800cc")) == reports.MapLoaded(0)
    assert parse(bytes.fromhex("3401000040d800cc")) == reports.MapLoaded(2)
    assert parse(bytes.fromhex("b400000000000000400000006003")) == reports.TeamChoice(0, 2)
    assert parse(bytes.fromhex("b4000000400000004000000060ce")) == reports.TeamChoice(2, 2)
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
        assert isinstance(chat, reports.Chat)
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
    # The server cuts the numbers off: the true place is up to one step further.
    for exact, value, step in zip(position, found, AFRICA1.geometry.step, strict=True):
        assert -1e-4 <= exact - value < step


@pytest.mark.parametrize(
    ("body", "slot", "health", "part", "shooter"),
    [
        # captures/original-hits-*-2026-12-22.log; the first was also a hit in the trunk.
        ("2d8030420000c073dfff099875f004", 1, 35, 0, 0),
        ("4d8030420000c07f1ffa0a9875f004", 2, 35, 0, 0),
    ],
)
def test_hit_matches_recordings(body: str, slot: int, health: int, part: int, shooter: int) -> None:
    raw = bytes.fromhex(body)
    # The middle of each quantized step; the heights and places wrap around at 2.016 m.
    x, y, z = (((_bits(raw, bit, 7) + 0.5) / 63.5) - 2 for bit in (55, 63, 70))
    assert _bits(raw, 82, 1) == 0  # No pitch.
    yaw = (_bits(raw, 77, 5) + 0.5) / 4.92846 - 3.145
    direction = (cos(yaw), 0.0, sin(yaw))
    built = messages.hurt(slot, health, part, shooter, (x, y + 128 / 63.5, z), direction)
    content = 91 + 5 + 9 + 5 + 5
    assert _bits(built, 0, content) == _bits(raw, 0, content)
    assert len(built) == len(raw)


def test_death_and_pitch_in_a_hit() -> None:
    built = messages.hurt(3, 0, 11, 7, (0.0, 1.7, 0.0), (0.0, -1.0, 0.0))
    assert _bits(built, 20, 10) == 0
    assert _bits(built, 82, 1) == 1
    assert _bits(built, 83, 5) == int((3.145 - pi / 2) * 4.92846)
    assert _bits(built, 83 + 5 + 8, 13) == 19 | 115 << 5


# original-hits-respawn: what a dead player asked for and got; the first answer in that log.
_RESPAWNED = bytes.fromhex(
    "7400000020000000c005752800c1ab93d21b9a1b08ca545b1a1d5a5e0ac8115bd99c581e8080ff018009a008"
    "20a009400e20e0ffffff1fe0ffffff1fc009a0032040e109800720000ac01820200a200020400a601520600a"
    "c00620800ac01820a00ac01820c00ac01820e00ac01820000b8007200020030000e09d2f3608000000000000"
    "000000000000000000208b6c198801000020c956a67a0c3e471119143073"
)


def test_respawn_matches_recording() -> None:
    body = _RESPAWNED
    choice = (int.from_bytes(_for_bert(), "little") | 1 << 5).to_bytes(len(_CHOICE), "little")
    assert parse_loadout(choice, 1) is None
    loadout = parse_loadout(choice, 1, respawn=True)
    assert loadout is not None
    loadout = replace(loadout, side=0)
    spawn = messages.Spawn(
        _bits(body, 69, 16), _bits(body, 86, 15), _bits(body, 101, 16), _bits(body, 117, 8)
    )
    built = messages.respawned(1, spawn, loadout, 76, AFRICA1.geometry)
    content = 8 * len(body) - 7
    assert _bits(built, 0, content) == _bits(body, 0, content)
    assert len(built) == len(body)


def test_clock_with_a_ping_matches_recordings() -> None:
    # hd2_v4_loopback.pcapng: a real client on the original; the totals have no ping.
    for ping, captured in (
        (1, "140100000000000000040042ae92000068a6000000000000000000000000000000000080b9"),
        (5, "14010000000000000014004286690100407d010000000000000000000000000000000080b9"),
    ):
        raw = bytes.fromhex(captured)
        round_ms, map_ms = _bits(raw, 95, 32), _bits(raw, 127, 32)
        assert _same(messages.clock(round_ms, map_ms, [(0, messages.Score(ping=ping))]), raw, 4)
    most = messages.clock(0, 0, [(0, messages.Score(ping=5000))])
    assert _bits(most, 37 + 6 + 31, 10) == 1023


def test_clock_with_scores_matches_recording() -> None:
    # original-hits-late-join: player 0 killed player 2.
    raw = bytes.fromhex(
        "14010000000840000000000200000000004000000001000006000000000020649f000000db01000840000100"
        "000000000000000000000098"
    )
    none, dead = messages.Score(), messages.Score(deaths=1)
    scores = [(0, messages.Score(1, 1)), (1, none), (2, dead), (3, none)]
    start = 37 + 52 * len(scores) + 6
    built = messages.clock(_bits(raw, start, 32), _bits(raw, start + 32, 32), scores)
    assert _same(built, raw, 0)


# The same log: the roster for a player who joined after that. Bert is wounded, Carl is dead.
_ROSTER_LATE = bytes.fromhex(
    "b402000060813f873459909b5b180000000040000200000080277f2204cfe4eb4387212a040000f803000000"
    "000000000020e07f922c012802083001900308f8ffffff07f8ffffff073801e80008504001e001088801e001"
    "0848013006086801300608700130060878013006088001300608500108000858015805086001b00108000000"
    "000000000000000000000000000000000000000000000000000000000000c8e71025132a93a3030800000000"
    "0000000000b0e17784e0997c7de83044850000007f00000000000000000004fc0f6532004500013300720001"
    "ffffffff00ffffffff0034001d00010a35003c00013e003c00013600c600013a00c600013b00c600013c00c6"
    "00013d00c6000137000100013800ab0001390036000100000000000000000000000000000000000000000000"
    "0000000000000000000000f81cb2644361726c0002000000000020000000cefb93103c93af0f1d86a8100000"
    "e00f00000000000000008080ff01e007a008200008400e20e0ffffff1fe0ffffff1fe0ffffff1f4041088007"
    "2060098007206008c01820e008c018200009c018202009c018204009c018208008200020a008601520c008c0"
    "0620000000000000000000000000000000000000000000000000000000000000000000609f43908c28ccae0c"
    "60000000000000000000009f1f138267f2f5a1c31015020000fc01000000000000000010f03f496601140104"
    "6801c80104fcffffff03fcffffff036c01740004287001f000049401f0000474011803048401180304880118"
    "03048c01180304900118030478010400047c01ac02048001d800040000000000000000000000000000000000"
    "00000000000000000000000000000000e87348923185d19501fcffffff030000000000000056ff0300160080"
    "0e802080a6c1bf11a1debf9f008c888888480000d80100d80200d80300d80400d80500d80600d8ffff400700"
    "d80800d80900d80a00d80b00d80c00d8ffff3500603b00603f00604300604700604b0060ffff3701804d0180"
    "5d01806d01807d01808d0180fdff5f0600b60600f60600360700760700b60700f6ff7f1f00d82000d82100d8"
    "2200d82300d82400d8ffff13"
)


def test_roster_with_wounded_and_dead_players_matches_recording() -> None:
    raw = _ROSTER_LATE
    bit = 46
    for name, first, health, score in (
        (b"Anna", 37, 585, messages.Score(1, 1)),
        (b"Bert", 50, 404, messages.Score()),
        (b"Carl", 63, 0, messages.Score(deaths=1)),
    ):
        items, worn = _loadout().objects(first), _loadout().worn(first)
        soldier = messages.Soldier(
            (first - 37) // 13, (0.0, 0.0, 0.0), _loadout(), first, health, items, worn
        )
        built = messages.roster({0: (_bits(raw, bit, 32), name, score, soldier)}, AFRICA1.world)
        # Compared up to the position and after the direction, to the end of the equipment.
        before = 32 + 40 + 32 + 46
        assert _bits(built, 46, before) == _bits(raw, bit, before)
        size = _loadout().encode_present(first, health, items, worn)[1]
        start = before + 192
        assert _bits(built, 46 + start, size) == _bits(raw, bit + start, size)
        bit += start + size


# captures/original-knife-grenades-mine-2026-12-22.pcapng: what a real client reported and the
# original server's record for everybody. The knife is object 44; the client's last byte ends
# with bits of an older message.
_HANDLED = (
    ("0d80c30290013c01", "0d80c30290013c01", reports.Handling(44, None, 1, 3, 0, None)),
    ("0d80230390013cc1", "0d80230390013c01", reports.Handling(50, None, 1, 3, 0, None)),
    ("0d00c402d002b0c093", "0d00c402d002b0c013", reports.Handling(44, 45, 3, 1, 0, None)),
)


@pytest.mark.parametrize(("sent", "answer", "report"), _HANDLED)
def test_handling_of_equipment_matches_captures(
    sent: str, answer: str, report: reports.Handling
) -> None:
    assert reports.parse_reports(bytes.fromhex(sent), 0) == (report,)
    assert reports.parse_reports(bytes.fromhex(sent), 1) == ()
    assert messages.handled(0, report).hex() == answer
    assert report.is_known
    for size in range(len(sent) // 2):
        assert reports.parse_reports(bytes.fromhex(sent)[:size], 0) == ()
    assert reports.parse_reports(bytes.fromhex(sent) + b"\0", 0) == ()


def test_handling_with_another_owner_survives() -> None:
    for report in (
        reports.Handling(44, None, 3, 1, 15, 1023),
        reports.Handling(44, 45, 1, 3, 0, 7),
    ):
        assert reports.parse_reports(messages.handled(31, report), 31) == (report,)
        assert not report.is_known


def test_what_is_in_the_hands_after_handling() -> None:
    def held(start: int, end: int, other: int | None = None) -> int | None:
        return reports.Handling(44, other, start, end, 0, None).after(3, 9)

    assert [held(1, 3), held(3, 1), held(1, 2)] == [44, None, 9]
    assert [held(3, 1, 45), held(1, 3, 45), held(1, 2, 45)] == [45, 44, 9]


def test_car_lost_on_deadly_ground() -> None:
    # A real driver on Africa5, 2026-12-24.
    sent, lost = bytes.fromhex("4d109c"), reports.LostCar(130)
    assert reports.parse_reports(sent, 1) == (lost,)
    for other in (b"", sent[:2], sent + b"\0", b"\x4c\x10\x9c", b"\x4d\x90\x9c"):
        assert reports.parse_reports(other, 1) == ()
    # Together with something of the player, in both orders; the last 5 bits end a record.
    fall = fall_report(1, 40, 8)
    ended = 8 * len(fall)
    while not int.from_bytes(fall, "little") >> ended - 1 & 1:
        ended -= 1
    first = int.from_bytes(fall, "little") & (1 << ended - 5) - 1
    both = first | int.from_bytes(sent, "little") << ended - 5
    data = both.to_bytes((both.bit_length() + 7) // 8, "little")
    assert reports.parse_reports(data, 1) == (reports.Fall(40, 8), lost)
    both = int.from_bytes(sent, "little") & (1 << 19) - 1 | int.from_bytes(fall, "little") << 19
    data = both.to_bytes((both.bit_length() + 7) // 8, "little")
    assert reports.parse_reports(data, 1) == (lost, reports.Fall(40, 8))


def test_fuel_that_the_driver_leaves() -> None:
    # A real driver who got out of a Tiger on Africa5, 2026-12-24.
    (left,) = reports.parse_reports(bytes.fromhex("2d114db898"), 1)
    assert isinstance(left, reports.FuelLeft) and left.entity == 137
    assert left.litres == pytest.approx(449.912, abs=0.001)
    for size in range(5):
        assert reports.parse_reports(bytes.fromhex("2d114db898")[:size], 1) == ()
    for units in range(0, 1 << 16, 7):  # Passed on as it came.
        (left,) = reports.parse_reports(car_fuel(137, units / FUEL_SCALE), 1)
        assert left == reports.FuelLeft(137, units / FUEL_SCALE)


def test_reported_falls() -> None:
    assert reports.parse_reports(fall_report(1, 40, 8), 1) == (reports.Fall(40, 8),)
    assert reports.parse_reports(fall_report(1, 40), 2) == ()  # Somebody else.
    assert reports.parse_reports(fall_report(1, 40, kind=1), 1) == ()  # Not a fall.
    assert reports.parse_reports(fall_report(1, 40, by=2), 1) == ()


def test_records_of_falls_and_stabs_match_captures() -> None:
    # captures/original-falls-scores-2026-12-22.log: 40 points at a leg and a knife in the trunk. The
    # bit after the end of the first one is a rest of an older message.
    recorded = int.from_bytes(bytes.fromhex("2d80c0236000805907cf"), "little")
    assert int.from_bytes(messages.fallen(1, 572, 8), "little") == recorded & ~(1 << 79)
    assert messages.stabbed(2, 85, 0, 0).hex() == "4d8050c500008059074f"
    # The original server gives no sound with a deadly fall, but 115 with a deadly stab.
    assert len(messages.fallen(1, 0, 0)) == 9
    assert int.from_bytes(messages.stabbed(2, 0, 0, 0), "little") >> 60 & 0xFF == 115


def test_a_record_may_hold_several_reports() -> None:
    move = reports.Handling(44, None, 1, 3, 0, None)
    records = [messages.handled(3, move), messages.laying_mine(3), fall_report(3, 40, 8)]
    value, width = 0, 0
    for record in records:  # Without the end of all but the last one.
        bits = int.from_bytes(record, "little")
        size = max(n for n in range(5, 8 * len(record)) if bits >> n == 19)
        value |= (bits & (1 << size) - 1) << width
        width += size
    for end, expected in (
        (19, (move, reports.LayingMine(), reports.Fall(40, 8))),
        (31, (move, reports.LayingMine(), reports.Fall(40, 8))),
    ):
        joined = (value | end << width).to_bytes((width + 5 + 7) // 8, "little")
        assert reports.parse_reports(joined, 3) == expected
        assert reports.parse_reports(joined[: len(records[0])], 3) == (move,)
        assert reports.parse_reports(joined, 2) == ()


def test_things_in_the_roster_follow_their_numbers() -> None:
    # The original server, Africa5, 2026-12-24: item 0, mine 1, item 2, mine 3.
    items = [Lying(n, 29, 102 + n, (float(n), 0.6, 0.0), 127, None) for n in (0, 2)]
    mines = [Mine(n, 2, 71, (float(n), 0.0, 5.0), (0.0, 1.0, 0.0), 0.0) for n in (3, 1)]
    alone, together = BitWriter(), BitWriter()
    for item, mine in ((items[0], mines[1]), (items[1], mines[0])):
        Ground(4, (item,), AFRICA1.geometry).write(alone)
        Ground(4, (), AFRICA1.geometry, (mine,)).write(alone)
    Ground(4, items, AFRICA1.geometry, mines).write(together)
    assert (together.value, together.width) == (alone.value, alone.width)


def test_mine_records_match_captures() -> None:
    # captures/original-mines-2026-12-22.log: the mine of player 1 on level ground, then another
    # player steps on it. The second record goes on with that player's end.
    laid = bytes.fromhex("2c000002008c00b4f5623402f9fefe4e")
    value = int.from_bytes(laid, "little")
    x, y, z = value >> 57 & 0xFFFF, value >> 74 & 0x7FFF, value >> 89 & 0xFFFF
    place = AFRICA1.geometry.position(x, y, z)
    middle = tuple(p + s / 2 for p, s in zip(place, AFRICA1.geometry.step, strict=True))
    mine = Mine(0, 1, 70, (middle[0], middle[1], middle[2]), (0, 1, 0), 0.0)
    built = messages.mine_laid(mine, AFRICA1.geometry)
    assert built == laid
    # A player who joins finds the same bits behind the kind of the thing in the roster.
    writer = BitWriter()
    Ground(1, (), AFRICA1.geometry, (mine,)).write(writer)
    assert writer.value == 2 | ((value >> 9) & (1 << writer.width - 6) - 1) << 6
    gone = int.from_bytes(bytes.fromhex("0c006803282780bf9f3300200020100060cec113"), "little")
    assert int.from_bytes(messages.mine_gone(0), "little") == gone & (1 << 19) - 1 | 19 << 19
    parts = int.from_bytes(messages.blown_up(3, 0, 1), "little") >> 15
    size = 5 + 10 + 4 + 4 + 16 + 1 + 5 + 8 + 1 + 5 + 5
    assert any(gone >> n & (1 << size) - 1 == parts for n in range(19, 160 - size + 1))


def test_points_may_fall_below_zero() -> None:
    # captures/original-mines-2026-12-22.log and others: 2047 in 11 bits after an own grenade.
    body = messages.clock(0, 0, [(0, messages.Score(points=-1, deaths=1))])
    value = int.from_bytes(body, "little")
    assert any(value >> n & 0x7FF | (value >> n + 11 & 0x3FF) << 11 == 2047 for n in range(60, 200))


def test_next_map_has_the_map_part_of_the_settings() -> None:
    """Recorded: a round on the original server with ``-roundcount 1`` (2026-12-23)."""
    whole = build_settings(DEFAULT_MAP, seed=5)
    body = messages.next_map(whole)
    assert body.startswith(
        bytes.fromhex("d400000020c84c2e6d2c2c0620c84c2e6d2c2ce6ab0d0ee0ffffff1fe0ff")
    )
    assert len(body) == whole.width // 8 - 64 + 6
    assert messages.map_ready() == bytes.fromhex("9402000000000098")


def test_rank_is_a_tenth_of_the_points() -> None:
    """The original server showed rank 1 in 42 of 42 clocks with 11 points, 0 with up to 9."""
    ranks = {points: messages.Score(points).rank for points in (-3, 0, 9, 10, 11, 69, 70, 500)}
    assert ranks == {-3: 0, 0: 0, 9: 0, 10: 1, 11: 1, 69: 6, 70: 7, 500: 7}
    writer = BitWriter()
    messages.Score(11, 11, 2).write(writer)
    assert (writer.width, writer.value >> 41) == (46, 1)


def test_promotion_matches_recording() -> None:
    # original-hits-helmets, record 239: a helmet comes to rest, then player 1 gets rank 1.
    recorded = "8c27a285384982d6fb1055b00500033704943941604fea051000880d00f8afee5e018a9c"
    assert _bits(bytes.fromhex(recorded), 93, 29) == _bits(messages.promoted(1, 1), 0, 29)


def test_total_of_the_clock_has_no_rank() -> None:
    # original-hits-helmets, records 139, 194 and 242: totals of 13, 20 and 25 points, rank 0.
    body = messages.clock(0, 0, [(0, messages.Score(11)), (1, messages.Score(9))])
    total = 37 + 2 * 52 + 6 + 64
    assert (_bits(body, total, 11), _bits(body, total + 41, 5)) == (20, 0)
    assert _bits(body, 37 + 6 + 41, 5) == 1


# What the original server sent on 2026-12-23 about things that players drop. The last byte of a
# client's message ends with bits of an older one.
@pytest.mark.parametrize(
    ("raw", "slot", "report"),
    [
        ("0d007502f0f78fe009", 0, reports.Dropping(39, 127, 127, 4)),
        ("0d00750200f0efe109", 0, reports.Dropping(39, 0, 127, 15)),
        ("2d00450300f40fe009", 1, reports.Dropping(52, 64, 127, 0)),
    ],
)
def test_wish_to_drop_something_is_read(raw: str, slot: int, report: reports.Dropping) -> None:
    assert reports.parse_reports(bytes.fromhex(raw), slot) == (report,)
    assert reports.parse_reports(bytes.fromhex(raw), slot + 1) == ()
    assert reports.parse_reports(bytes.fromhex(raw)[:4], slot) == ()


@pytest.mark.parametrize(
    ("raw", "slot", "what"),
    [
        ("0d007502f0670200e0d9", 0, messages.Dropped(39, 127, None, 3, 0)),
        ("0d007502e0ef0700e009", 0, messages.Dropped(39, 254, None, 15, 1)),
        ("2d00450300040a00e009", 1, messages.Dropped(52, 64, None, 0, 2)),
        ("2d008503f0671e00e009", 1, messages.Dropped(56, 127, None, 3, 7)),
    ],
)
def test_dropped_thing_matches_recording(raw: str, slot: int, what: messages.Dropped) -> None:
    built = messages.dropped(slot, what)
    assert _bits(built, 0, 76) == _bits(bytes.fromhex(raw), 0, 76)


def test_vanished_thing_matches_recording() -> None:
    assert messages.thing_gone(2).hex() == "0c013001"
    assert messages.thing_gone(5).hex() == "8c023001"


def test_death_with_a_gun_in_the_hands_matches_recording() -> None:
    raw = bytes.fromhex("2d00450360989322000400000200cc397842")
    weapon = messages.Dropped(52, 134, 156, 4, 8)
    built = messages.fallen(1, 0, 0, weapon)
    # The original let the voice be heard this time, which comes after the hit.
    assert _bits(built, 0, 114) == _bits(raw, 0, 114)
