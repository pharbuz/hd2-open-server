"""The packet decoder on recorded and built messages."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from struct import pack

import pytest

import replay_records as replay
from hd2dev import decode
from hd2dev.__main__ import main
from hd2server.bits import BitWriter
from hd2server.gamefiles.cars import CarModel
from hd2server.gamefiles.default_map import AFRICA1
from hd2server.session import datagram, messages, reports
from hd2server.session.explosions import Mine
from hd2server.session.map_soldiers import MapSoldier
from hd2server.session.maps import AFRICA1 as AFRICA1_POINTS
from hd2server.session.messages import CoopLives, Score, SideScores
from hd2server.session.settings import build_settings
from hd2server.session.snapshot import Geometry, appeared, empty_snapshot, encode_snapshot
from hd2server.session.world import Car, Ground, Gun, World

_HELMET_RANK_DEATH = (
    "8c27a285384982d6fb1055b00500033704943941604fea051000880d00f8afee5e018a9ce0b724fd029873704b20"
    "401b1b00f05fddbd02d442c16f490a0630ebe049"
)


def _describe(body: bytes, *, from_client: bool = False, state: bool = False) -> str:
    _, text, understood = decode.describe(
        body, decode.Session(), from_client=from_client, state=state
    )
    assert understood, text
    return text


def test_settings_have_names() -> None:
    text = _describe(messages.settings(build_settings(AFRICA1, seed=7), [(b"Anna", 1, 2)]))
    for field in (
        "seed=7 ",
        "style=deathmatch",
        "maxclients=32 pointlimit=20",
        "floodprotect=1",
        "cooplives=-1",
        "directory='Africa1_mp'",
        "players=1 name='Anna' side=allies rank=2",
    ):
        assert field in text


def test_recorded_roster_and_spawn_are_understood() -> None:
    roster = _describe(replay.ROSTER)
    assert "same_things_as_client=1 players=1" in roster
    assert "thing=door32 locked=1 state=closed" in roster
    spawn = _describe(replay.RECORD_SIX)
    assert "entity=" in spawn and "appears=0 slot=0" in spawn
    assert "shoulder=none hands=" in spawn and "lock_picking=" in spawn
    assert "constant_1=50 constant_2=80 constant_3=0" in spawn


def test_own_messages_are_understood() -> None:
    score = messages.Score(-1, 12, 3)
    for body, expected in (
        (messages.clock(1000, 11100, [(3, score)]), "slot=3 points=-1 kills=12 deaths=3"),
        (messages.chat(reports.Chat(1, 0, True, b"hej")), "slot=1 unused=0 to_team=1 text='hej'"),
        (messages.round_restart(), "next_number=0 kind=end"),
        # As the original does on Arctic3 (2026-12-25), which has 114 wires.
        (
            messages.round_restart(Ground(2, (), AFRICA1_POINTS.geometry, wires=2)),
            "next_number=2 kind=wire number=0 cut=0 kind=wire number=1 cut=0 kind=end",
        ),
        (messages.teams([(0, 1), (1, 0)]), "slot=0 team=allies slot=1 team=axis slot=end"),
        (messages.stabbed(2, 85, 0, 0), "health=85 cause=knife body_part=trunk by=0 place=0"),
        (messages.stabbed(2, 85, 0, 0), "[voice] line=injury always=0"),
        (messages.promoted(4, 7), "entity=4 [rank] rank=7"),
        (messages.handled(0, reports.Handling(44, 45, 3, 1, 0, None)), "from=hands to=holsters"),
        (messages.laying_mine(1), "[action] action=17 target=0 parameter=0"),
        (messages.destroyed(43), "entity=43 destroyed=yes"),
        (messages.thing_moved(0, "teleport2"), "number=0 change=moved place='teleport2'"),
    ):
        assert expected in _describe(body)


def test_record_with_several_messages() -> None:
    text = _describe(bytes.fromhex(_HELMET_RANK_DEATH))
    thing, rank, death, _ = text.split(" <entity> ")
    assert thing.startswith("what=change number=79 change=lies")
    assert rank == "entity=1 [rank] rank=1"
    assert "[item dropped] object=1254" in death and "health=0 cause=bullet body_part=head" in death


def test_width_of_a_change_depends_on_the_thing() -> None:
    session = decode.Session()
    geometry = AFRICA1_POINTS.geometry
    laid = messages.mine_laid(Mine(5, 0, 70, (0.0, 1.0, 0.0), (0.0, 1.0, 0.0), 0.0), geometry)
    wires = messages.round_restart(Ground(9, (), geometry, wires=2, cut={1}))
    for body in (
        wires,
        messages.wire_cut(0),
        laid,
        messages.mine_taken_away(5),
        messages.mine_gone(5),
    ):
        _, text, understood = decode.describe(body, session, from_client=False, state=False)
        assert understood, text
    assert text == "what=change number=5 change=goes off"


@pytest.mark.parametrize(
    ("body", "problem"),
    [
        (b"", "too short"),
        (messages.round_started()[:3], "too short"),
        (messages.round_started() + b"xx", "2 more bytes"),
        (bytes([31]), "message type 31"),
        (bytes.fromhex("14ffffffffff"), "session message"),
    ],
)
def test_what_is_not_understood_is_marked(body: bytes, problem: str) -> None:
    _, text, understood = decode.describe(body, decode.Session(), from_client=False, state=False)
    assert not understood
    assert f"?? {problem}" in text and text.endswith(body.hex())


def test_unknown_map_needs_the_game() -> None:
    settings = build_settings(replace(AFRICA1, directory="Nowhere_mp"))
    _, text, understood = decode.describe(
        messages.settings(settings, []), decode.Session(), from_client=False, state=False
    )
    assert not understood and "--game-dir" in text


def _wires() -> Iterator[bytes]:
    settings = datagram.Record(
        2, 8, 0, messages.settings(build_settings(AFRICA1), [(b"Anna", 2, 0)] * 9)
    )
    whole = datagram.encode_datagram(-1, (settings,))
    yield from datagram.split_datagram(datagram.decode(whole), 3)
    joined = datagram.Record(2, 8, 1, messages.player_joined(b"Bert"))
    yield datagram.encode_datagram(0, (datagram.Record(0, 4, 0, empty_snapshot()), joined))
    yield datagram.encode_datagram(0, (joined,))  # Repeated.
    yield datagram.encode_ack(1)
    yield datagram.encode_probe(datagram.Probe(2, 99, 0))
    yield b"not a packet"


def _pcapng(wires: list[bytes]) -> bytes:
    def block(kind: int, body: bytes) -> bytes:
        body += bytes(-len(body) % 4)
        size = 12 + len(body)
        return pack("<II", kind, size) + body + pack("<I", size)

    data = block(0x0A0D0D0A, pack("<IHHq", 0x1A2B3C4D, 1, 0, -1)) + block(1, pack("<HHI", 1, 0, 0))
    for number, wire in enumerate(wires):
        udp = pack(">HHHH", 31568, 5000, 8 + len(wire), 0) + wire
        frame = bytes(14) + b"\x45" + bytes(8) + b"\x11" + bytes(2) + bytes([10, 0, 0, 1] * 2) + udp
        data += block(6, pack("<IIIII", 0, 0, number, len(frame), len(frame)) + frame)
    return data


@pytest.mark.parametrize("suffix", [".log", ".pcapng"])
def test_files(tmp_path: Path, capsys: pytest.CaptureFixture[str], suffix: str) -> None:
    path = tmp_path / f"recording{suffix}"
    wires = list(_wires())
    if suffix == ".log":
        lines = [f"0.5\t5000\t<\t{wire.hex()}\n" for wire in wires]
        path.write_text("0.1\tmark\t-\t616263\n" + "".join(lines), encoding="utf-8")
    else:
        path.write_bytes(_pcapng(wires))
    assert main(["decode", str(path)]) == 1  # One of them is no packet.
    shown = capsys.readouterr().out.splitlines()
    assert [line.split()[3] for line in shown] == ["settings:", "player", "datagram:"]
    who = "5000" if suffix == ".log" else "10.0.0.1:5000"
    assert shown[1].endswith(f" {who} < player joined: #1 name='Bert'")
    main(["decode", "--all", str(path)])
    names = [line.split()[3] for line in capsys.readouterr().out.splitlines()]
    assert names == ["settings:", "state:", "player", "acknowledgement:", "probe:", "datagram:"]
    main(["decode", "--summary", str(path)])
    assert "< player joined" in capsys.readouterr().out


def test_only_birds_have_messages_without_fields() -> None:
    assert _describe(bytes.fromhex("8d8609")) == "entity=52 birds fly up"
    _, text, understood = decode.describe(
        bytes.fromhex("ad8609"), decode.Session(), from_client=False, state=False
    )
    assert not understood and "entity=53" in text


def test_states_of_guns_and_cars() -> None:
    """A truck that drives, as the original server passed it on, a gun with a magazine."""
    truck = Car(130, CarModel(4, 50, 25.6018), (0, 0, 0), (0, 1, 0), 0)
    world = World((Gun(41, 209, ()), truck), first_start=109)
    session = decode.Session(points=replace(AFRICA1_POINTS, world=world))
    writer = BitWriter()
    fields = [(0, 1), (130, 9), (1, 1), (1, 1), (1, 1), (355, 9), (0, 1), (255, 9), (0, 1)]
    fields += [(1, 1), (0, 1), (511, 10), (1, 1), (511, 10), (600, 10), (1, 2), (0, 1)]
    fields += [(1, 1), (1, 1), (2, 3), (4, 3), (4, 3), (3, 4), (41, 6), (120, 8)]
    fields += [(41, 9), (0, 1), (1, 1), (3, 3), (7, 16), (50, 8), (4, 3), (511, 9)]
    for value, width in fields:
        writer.add(value, width)
    _, text, understood = decode.describe(writer.to_bytes(), session, from_client=False, state=True)
    assert understood and "step=(355 None 255) axis_and_turn=(-0°, -0°, 31°) mode=1" in text
    assert "wheels_1=[2] wheels_2=[] gear=2 steering=0.30 engine=120" in text
    assert "object=41 magazine=7 rounds=50" in text
    # The truck's fuel after somebody got in.
    fuel = bytes.fromhex("4d107d1498")
    _, text, understood = decode.describe(fuel, session, from_client=False, state=False)
    assert understood and text == "entity=130 car_part=fuel litres=50.0"


def test_damage_to_cars() -> None:
    """What the original server said about a truck on Africa5; its scale has 85 bits for a piece."""
    truck = Car(130, CarModel(4, 50, 25.6018), (0, 0, 0), (0, 1, 0), 0)
    geometry = Geometry((17, 15, 17), (0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
    points = replace(AFRICA1_POINTS, world=World((truck,), first_start=109), geometry=geometry)
    session = decode.Session(points=points)
    for body, expected in (
        ("4d106a820800194d1011206302", "wrecked wheel_off wheel=0 health=100 wheel_off wheel=2"),
        ("4d90d000001b7ab03c86c02b8fc1f2d8042998", "piece number=26 health=0 burns zone=0"),
    ):
        raw = bytes.fromhex(body)
        _, text, understood = decode.describe(raw, session, from_client=False, state=False)
        assert understood
        for part in expected.split():
            assert part.replace("_", " ") in text


def test_map_that_cannot_be_read_does_not_end_the_command(tmp_path: Path) -> None:
    with pytest.raises(decode.NotUnderstoodError, match="map Nowhere"):
        decode.Session(tmp_path).enter("Nowhere")
    session = decode.Session()
    with pytest.raises(decode.NotUnderstoodError):
        session.enter("Nowhere")
    laid = messages.mine_laid(
        Mine(5, 0, 70, (0.0, 1.0, 0.0), (0.0, 1.0, 0.0), 0.0), AFRICA1_POINTS.geometry
    )
    _, text, understood = decode.describe(laid, session, from_client=False, state=False)
    assert not understood and "map Nowhere is not known" in text  # Not read with another's size.


def test_cooperative_clock_has_the_lives() -> None:
    writer = BitWriter()
    for value, width in ((20, 5), (8, 32), (33, 6), (5100, 32), (15200, 32), (0xFFFE, 16)):
        writer.add(value, width)
    for width in (46, 46, 10, 10, 8, 8):  # Two scores, points and rounds of both sides.
        writer.add(0, width)
    writer.add(19, 5)
    _, text, understood = decode.describe(
        writer.to_bytes(), decode.Session(style=3), from_client=False, state=False
    )
    assert understood and "map_ms=15200 lives_used=-2 score=total" in text


def test_cooperative_clock_has_the_lives_of_each() -> None:
    lives = CoopLives((1, 0, 5, 0, 0, 3), is_shared=False)
    sides = SideScores((Score(), Score()), (0, 0), (0, 0), lives)
    _, text, understood = decode.describe(
        messages.clock(5100, 15200, [], sides),
        decode.Session(style=3, has_team_lives=False),
        from_client=False,
        state=False,
    )
    assert understood and "lives_used_0=1 lives_used_1=0 lives_used_2=5" in text


_AFTER_A_FIGHT = {
    # Recorded on Libya1 for a player who came later: one who was shot, one who is hidden and one
    # who went to a mounted gun.
    126: (
        "00fcff0f00f9005d000100018d0001ffffffff00ffffffff00ffffffff0005fa00ae0001fb00ae0001fc00ae"
        "0001fd00000001fe00aa00010000000000000000000000000000000000000000000000000000000000000000"
        "00e34a99961c742dfb3283a9990108000000",
        847,
        "health=0 head=249:item93x1 | lies_at=(-95.81 0.28 67.66) hidden=0 own_face=1 "
        "face='e_f053' animated=1",
    ),
    178: (
        "00fcffcf5744024b00014b028b0001ffffffff00ffffffff004a02040001054502ae00014602ae00014702ae"
        "00014802ae00014902ae00010000000000000000000000000000000000000000000000000000000000000000"
        "0005000000",
        742,
        "health=351 | hidden=1 own_face=0 animated=1",
    ),
    179: (
        "c30000feffe72b26812580802981458080ffffff7f80ffffff7f002901028080822601578000270157808027"
        "0157800028015780802801578000000000000000000000000000000000000000000000000000000000000000"
        "00000000",
        733,
        "in_vehicle=1 vehicle=97 seat=0 | hidden=0 own_face=0 animated=0 posture=0",
    ),
}


def test_soldiers_of_the_map_after_a_fight() -> None:
    low, step = (-226.476974, -16.839230, -406.043488), (0.00681601667, 0.0008882099, 0.0099455444)
    soldiers = tuple(MapSoldier(entity, 0, 0xFF, 0) for entity in _AFTER_A_FIGHT)
    points = replace(
        AFRICA1_POINTS, world=World(soldiers, 32), geometry=Geometry((16, 16, 16), low, step)
    )
    writer = BitWriter()
    for value, width in ((20, 5), (21, 32), (1, 1), (0, 8)):  # Nobody else is in the game.
        writer.add(value, width)
    for value, width in ((0, 1), (0, 16), (0xFFE0, 16), (0, 16), (0, 6)):
        writer.add(value, width)
    for entry, width, _ in _AFTER_A_FIGHT.values():
        writer.add(int.from_bytes(bytes.fromhex(entry), "little"), width)
    writer.add(19, 5)
    _, text, understood = decode.describe(
        writer.to_bytes(), decode.Session(points=points), from_client=False, state=False
    )
    assert understood, text
    for part in " | ".join(expected for *_, expected in _AFTER_A_FIGHT.values()).split(" | "):
        assert part in text
    # Messages and states name a soldier of the map like a player.
    geometry = points.geometry
    where = (geometry.quantize((-95.0, 0.3, 67.0)), geometry)
    for body, state in (
        (messages.hurt_by_car(126, 0, 0), False),
        (encode_snapshot(126, *appeared(*where)), True),
    ):
        _, _, understood = decode.describe(
            body, decode.Session(points=points), from_client=False, state=state
        )
        assert understood


def test_new_connection_from_the_same_port() -> None:
    joined = datagram.Record(2, 8, 1, messages.player_joined(b"Bert"))
    wires = []
    for seed in (1, 1, 2):
        zero = datagram.Record(2, 8, 0, messages.settings(build_settings(AFRICA1, seed=seed), []))
        wires += [datagram.encode_datagram(-1, (zero,)), datagram.encode_datagram(0, (joined,))]
    lines = decode.decode(decode.Datagram(0, "5000", False, wire) for wire in wires)
    assert [line.name for line in lines] == ["settings", "player joined"] * 2


def test_stray_fragments_are_waited_for() -> None:
    whole = datagram.encode_datagram(-1, (datagram.Record(2, 8, 0, bytes(1200)),))
    parts = datagram.split_datagram(datagram.decode(whole), 3)
    stray = bytearray(datagram.decode(parts[0]))
    stray[3] = 0x87
    way = decode._Way()
    for wire in (parts[0], datagram.encode(bytes(stray)), parts[2]):
        assert decode._whole(wire, way) is None
    assert decode._whole(parts[1], way) == bytes(3) + datagram.decode(whole)[3:]


def test_recording_that_was_cut_off(tmp_path: Path) -> None:
    wires = [datagram.encode_ack(0)] * 2
    path = tmp_path / "a.pcapng"
    path.write_bytes(_pcapng(wires)[:-9])
    assert len(list(decode.read(path))) == 1
    path = tmp_path / "a.log"
    path.write_text(f"0 1 < {wires[0].hex()}\n0 1 < {wires[0].hex()[:-1]}", encoding="utf-8")
    assert len(list(decode.read(path))) == 1


def test_scenery_that_breaks() -> None:
    assert _describe(messages.broken([(15, 0, 1), (4, 2, 2)])) == (
        "group=15 piece=0 version=1 <version> group=4 piece=2 version=2"
    )


def test_broken_scenery_in_the_roster() -> None:
    """A group that is gone, one with two broken pieces, and one that is whole."""
    world = World((), 200, groups=3, versions=((255,), (0, 2, 255), (0,)))
    body = messages.roster({}, world)
    _, text, _ = decode.describe(body, decode.Session(), from_client=False, state=False)
    assert "group=-1 group=1 piece=1 version=2 piece=2 version=255 piece=65535 group=-35" in text
