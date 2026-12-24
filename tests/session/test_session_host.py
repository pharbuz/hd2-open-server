"""UDP tests of the game session: joining, the players' states, repeats, removal."""

from __future__ import annotations

import asyncio
import struct
from dataclasses import replace
from random import Random
from types import SimpleNamespace

import pytest

from hd2server.bits import BitWriter
from hd2server.session import datagram, messages
from hd2server.session import host as gs
from hd2server.session import peer as peer_module
from hd2server.session.maps import AFRICA1
from hd2server.session.snapshot import (
    PlayerState,
    Shot,
    VehicleState,
    empty_snapshot,
    encode_snapshot,
)
from hd2server.session.world import Barrier, Door, World
from scripted_players import (
    CHOICE,
    FRAME_55,
    FRAME_190,
    FRAME_201,
    IDLE,
    SETTINGS,
    ScriptedClient,
    bits_of,
    duel,
    for_slot,
    hosting,
    idle_state,
    run_exchange,
    state_at,
    subtype_of,
)

# UDP payloads from tshark -r captures/hd2_v4_loopback.pcapng.
_FRAME_228 = bytes.fromhex("8e0004cffd46a541fd4257")
_FRAME_230 = bytes.fromhex("8e0005cffd47a541fd4257")


def test_probe_echo_matches_capture() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            client = ScriptedClient(host)
            await client.send(_FRAME_228)
            assert await client.packet() == _FRAME_230
            # The number of nobody is not answered, nor is one from another address.
            await client.send(datagram.encode_probe(datagram.Probe(4, 1, 0x40, connection=9)))
            host._peers[client.number].ip = "192.0.2.1"
            await client.send(_FRAME_228)
            await client.ack()
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(0.1):
                    await client.packet()

    run_exchange(exchange)


def test_record_zero_is_repeated_until_acknowledged() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            client = ScriptedClient(host)
            for _ in range(2):
                await client.send(FRAME_55)
                assert await client.packet() == FRAME_190
            await client.send(FRAME_201)
            await client.send(FRAME_55)  # A stale poll is not answered.
            await client.send(_FRAME_228)
            assert await client.packet() == _FRAME_230

    run_exchange(exchange)


def test_first_join_follows_the_recorded_order() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            assert host.round_elapsed is None
            client = ScriptedClient(host)
            await client.join()
            # captures/original-join-leave-2026-12-22.log, "Anna": settings, roster, round
            # start, team, spawn.
            assert [subtype_of(body) for body in client.reliable] == [0, 21, 11, 14, None]
            assert client.updates == list(range(len(client.updates)))
            assert host.round_elapsed is not None
            assert host.player_count == 1

    run_exchange(exchange)


def test_second_player_sees_the_first_and_both_see_the_second() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            bert = ScriptedClient(host, "Bert", 1002)
            assert (anna.number, bert.number) == (0, 1)
            assert await anna.wait_for(9) == messages.player_joined(b"Bert")
            await bert.join()
            await anna.until(lambda: len(anna.spawns()) == 2)

            settings = SETTINGS
            assert bert.reliable[0] == messages.settings(
                settings, [(b"Anna", messages.ALLIES, 0), (b"Bert", messages.AUTO_TEAM, 0)]
            )
            soldier = host._peers[0].soldier()
            assert soldier is not None
            assert bert.reliable[1] == messages.roster(
                [
                    (1001, b"Anna", messages.Score(), soldier),
                    (1002, b"Bert", messages.Score(), None),
                ],
                AFRICA1.world,
            )
            team = messages.team_assigned(1, 0)
            assert team in anna.reliable and team in bert.reliable
            assert anna.reliable[3] == messages.team_assigned(0, 1)
            # Only the first player starts the round.
            assert sum(subtype_of(body) == 11 for body in bert.reliable) == 0
            assert bert.spawns() == anna.spawns()[1:]
            first, second = anna.spawns()
            assert (bits_of(first, 17, 8), bits_of(second, 17, 8)) == (0, 1)
            assert bits_of(first, 33, 48) != bits_of(second, 33, 48)
            assert host._peers[1].first_object == host._peers[0].first_object + 13

    run_exchange(exchange)


def test_movement_reaches_the_other_player_only() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.join()
            await anna.until(lambda: len(anna.spawns()) == 2)
            await anna.settle()
            await bert.settle()
            for client, other in ((anna, bert), (bert, anna)):
                body = 1 | client.number << 1 | IDLE << 10 | 511 << 27
                wire = body.to_bytes(5, "little")
                expected = encode_snapshot(client.number, IDLE, 17)
                client.snapshots.clear()
                other.snapshots.clear()
                await client.act(wire)
                await other.until(lambda other=other, seen=expected: seen in other.snapshots)  # type: ignore[misc]
                assert other.snapshots.count(expected) == 1
                await client.until(lambda client=client: len(client.snapshots) >= 3)  # type: ignore[misc]
                assert set(client.snapshots) == {empty_snapshot()}
            # Nobody can move somebody else.
            bert.snapshots.clear()
            await anna.act((1 | 1 << 1 | IDLE << 10 | 511 << 27).to_bytes(5, "little"))
            await bert.until(lambda: len(bert.snapshots) >= 3)
            assert set(bert.snapshots) == {empty_snapshot()}

    run_exchange(exchange)


@pytest.mark.parametrize(
    ("body", "event"),
    [
        # captures/own-server-two-real-clients and original-real-shots: what a real client sent
        # reliably, and the event in the original server's unreliable state.
        ("018868462cf7adf603ef99d818fbdd1f4b3501fdfd7706ff01", "0001000"),  # Action 2, a shot.
        ("01483883ff", "0010000"),
        ("01483b83ff", "0010110"),
        ("01484101a00000000000000000000000001811c38c19e00cfe03", "0010100000101000000000000101000"),
    ],
)
def test_reliable_events_reach_the_other_player(body: str, event: str) -> None:
    raw = bytes.fromhex(body)

    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.join()
            await bert.settle()
            await anna.settle()
            bert.snapshots.clear()
            anna.sent += 1
            wire = datagram.encode_datagram(
                anna.received, (datagram.Record(2, 4, anna.sent, raw),), 0
            )
            await anna.send(wire)
            await anna.send(wire)  # A repetition is not a second shot.
            await bert.until(lambda: len(bert.snapshots) >= 5)
            (state,) = [body for body in bert.snapshots if body != empty_snapshot()]
            text = f"{int.from_bytes(state, 'little'):0{8 * len(state)}b}"[::-1]
            assert text.startswith("0" * 10 + "01" + event)
            assert text[12 + len(event) :].startswith("111")  # End of events, then an item.

    run_exchange(exchange)


def test_events_of_one_player_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(peer_module, "_EVENT_RATE", 0)
    monkeypatch.setattr(peer_module, "_EVENT_BURST", 3)
    shot = bytes.fromhex("01483883ff")

    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.join()
            await bert.settle()
            await anna.settle()
            bert.snapshots.clear()
            other = (int.from_bytes(shot, "little") | 1 << 1).to_bytes(len(shot), "little")
            for bad in (other, shot[:2], shot + bytes(gs._MAX_STATE)):
                anna.sent += 1
                record = datagram.Record(2, 4, anna.sent, bad)
                await anna.send(datagram.encode_datagram(anna.received, (record,), 0))
            await bert.until(lambda: host._peers[0].last_received == anna.sent)
            assert host._peers[0].event_allowance.left == 1  # The oversized one did not count.
            host._peers[0].event_allowance.left = 3
            first = anna.sent + 1
            many = tuple(datagram.Record(2, 4, first + i, shot) for i in range(50))
            anna.sent += len(many)
            await anna.send(datagram.encode_datagram(anna.received, many, 0))
            await bert.until(lambda: host._peers[0].last_received == anna.sent)
            await bert.until(lambda: bert.snapshots.count(empty_snapshot()) >= 5)
            assert len(bert.snapshots) - bert.snapshots.count(empty_snapshot()) == 3

    run_exchange(exchange)


@pytest.mark.parametrize("unknown", ["roster", "spawn"])
def test_movement_waits_until_the_player_is_announced(unknown: str) -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            bert = ScriptedClient(host, "Bert", 1002)
            if unknown == "roster":  # Bert has not acknowledged the roster with Anna in it.
                await anna.join()
                await bert.ack()
                await bert.wait_for(0)
                bert.silent = True
                await bert.say(for_slot(bytes.fromhex("3401000000d800cc"), bert.number))
                await bert.wait_for(21)
            else:  # Bert has not acknowledged Anna's spawn record.
                await bert.load()
                await bert.settle()
                await anna.load()
                await anna.choose()
                bert.silent = True
                await anna.say(CHOICE)
                await anna.until(lambda: len(anna.spawns()) == 1)
                await anna.settle()
                await bert.until(lambda: len(bert.spawns()) == 1)
            bert.snapshots.clear()
            await anna.act(idle_state(0))
            await bert.until(lambda: len(bert.snapshots) >= 4)
            assert encode_snapshot(0, IDLE, 17) not in bert.snapshots
            await bert.ack()
            await bert.settle()
            await anna.act(idle_state(0))
            await bert.until(lambda: encode_snapshot(0, IDLE, 17) in bert.snapshots)

    run_exchange(exchange)


def test_late_and_repeated_states_are_not_passed_on() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.join()
            await bert.settle()
            for sequence, expected in (
                (50, 1),
                (50, 1),
                (10, 1),
                (51, 2),
                (0x8010, 3),
                (0x10002, 4),
            ):
                anna.acting = sequence
                await anna.act(idle_state(0))
                seen = len(bert.snapshots)
                await bert.until(lambda seen=seen: len(bert.snapshots) >= seen + 4)  # type: ignore[misc]
                assert bert.snapshots.count(encode_snapshot(0, IDLE, 17)) == expected
            # Only one state per datagram, and none that is unreasonably long.
            state = datagram.Record(0, 4, 0x10003, idle_state(0))
            many = tuple(datagram.Record(0, 4, 0x10003 + n, state.body) for n in range(50))
            await anna.send(datagram.encode_datagram(anna.received, many))
            long = datagram.Record(0, 4, 0x10060, bytes(200))
            await anna.send(datagram.encode_datagram(anna.received, (long,)))
            seen = len(bert.snapshots)
            await bert.until(lambda: len(bert.snapshots) >= seen + 4)
            assert bert.snapshots.count(encode_snapshot(0, IDLE, 17)) == 5

    run_exchange(exchange)


def test_later_roster_has_the_players_present_positions() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            start = host._peers[0].position
            await anna.act(state_at(0, 30000, 4000, 40000))
            while host._peers[0].position == start:
                await asyncio.sleep(0.005)
            # A reliable state can be a late repetition: it must not move the player back.
            anna.sent += 1
            late = datagram.Record(2, 4, anna.sent, state_at(0, 100, 100, 100))
            await anna.send(datagram.encode_datagram(anna.received, (late,), 0))
            while host._peers[0].last_received != anna.sent:
                await asyncio.sleep(0.005)
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.load()
            # captures/original-two-clients-actions: bit 196 of a roster after "Anna".
            position = bits_of(bert.reliable[1], 196, 96).to_bytes(12, "little")
            assert struct.unpack("<3f", position) == pytest.approx(
                AFRICA1.geometry.position(30000, 4000, 40000), abs=1e-4
            )

    run_exchange(exchange)


def test_joining_while_another_player_loads() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            bert = ScriptedClient(host, "Bert", 1002)  # Only connected so far.
            carl = ScriptedClient(host, "Carl", 1003)
            await anna.ack()
            await anna.wait_for(0)
            settings = SETTINGS
            assert anna.reliable[0] == messages.settings(settings, [(b"Anna", 2, 0)])
            await bert.load()
            await anna.say(bytes.fromhex("3401000000d800cc"))
            await anna.wait_for(21)
            everybody = messages.roster(
                [
                    (dpnid, name, messages.Score(), None)
                    for dpnid, name in ((1001, b"Anna"), (1002, b"Bert"), (1003, b"Carl"))
                ],
                AFRICA1.world,
            )
            assert anna.reliable[1] == bert.reliable[1] == everybody
            # Loading the map again changes nothing.
            await anna.say(bytes.fromhex("3401000000d800cc"))
            await anna.settle()
            await carl.join()
            await anna.until(lambda: len(anna.spawns()) == 1)
            assert sum(subtype_of(body) == 21 for body in anna.reliable) == 1

    run_exchange(exchange)


def test_reused_number_belongs_to_the_new_player() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.join()
            assert set(host._peers[0].announced) == {0, 1}
            host.release(1002)
            assert set(host._peers[0].announced) == {0}

    run_exchange(exchange)


@pytest.mark.parametrize("border", [0x10000, 0x400000, 0x800000])
def test_record_numbers_have_no_end(border: int) -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            await anna.settle()
            peer = host._peers[0]
            assert not peer.unacked
            peer.last_sent = peer.acked = peer.last_received = border - 2
            peer.next_update_seq = border - 2
            peer.last_state = border - 2
            assert peer.is_newer_state(border - 1 - 0x800000)  # As read from the wire.
            assert peer.is_newer_state(border)
            assert not peer.is_newer_state(border - 1)
            for number in (border - 1, border, border + 1):
                host._send_reliable(peer, b"x")
                assert peer.unacked[-1].record.sequence == number
                record = datagram.Record(2, 8, number, bytes.fromhex("01487883ff"))
                await anna.send(datagram.encode_datagram(number, (record,)))
                while peer.unacked:
                    await asyncio.sleep(0.005)
                assert peer.last_received == number

    run_exchange(exchange)


def test_object_numbers_are_reused_when_they_run_out() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            assert host._peers[0].first_object == 37
            assert host._free_objects(13) == 50
            host._next_object = 1930
            assert host._free_objects(12) == 1930
            assert host._free_objects(13) == 50  # 37-49 are Anna's.
            assert host._free_objects(1893) is None
            peer = host._peers[0]
            peer.first_object, peer.items = 60, {}
            assert host._free_objects(13) == 37

    run_exchange(exchange)


def test_oversized_input_cannot_stop_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.load()
            await bert.choose()
            value = int.from_bytes(for_slot(CHOICE, 1), "little")
            for extra in (100, 8000):  # macOS sends at most 9216 bytes.
                name = int.from_bytes(b"A" * extra, "little")
                body = value & (1 << 69) - 1 | name << 69 | value >> 69 << 69 + 8 * extra
                await bert.say(body.to_bytes(len(CHOICE) + extra, "little"))
                bert.sent -= extra > 1000  # Too large a datagram is not even received.
            await bert.settle()
            assert bert.spawns() == []
            waiting, sent = len(host._peers[0].unacked), host._peers[0].last_sent
            with pytest.raises(datagram.DecodeError):
                host._send_reliable(host._peers[0], bytes(20000))
            assert (len(host._peers[0].unacked), host._peers[0].last_sent) == (waiting, sent)
            # Whatever else fails, the other players are still served.
            broken = host._resend_oldest
            monkeypatch.setattr(host, "_resend_oldest", lambda peer, now: 1 / 0)
            await asyncio.sleep(0.12)
            monkeypatch.setattr(host, "_resend_oldest", broken)
            anna.snapshots.clear()
            await anna.until(lambda: len(anna.snapshots) >= 5)

    run_exchange(exchange)


def test_leaving_player_is_reported_and_number_is_not_reused_at_once() -> None:
    changes = []

    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.join()
            host.on_peers_changed = lambda: changes.append(host.player_count)
            host.release(4242)  # Not a player.
            assert changes == []
            host.release(1002)
            assert changes == [1]
            assert await anna.wait_for(2) == messages.player_left(1002)
            carl = ScriptedClient(host, "Carl", 1003)
            assert carl.number == 2
            assert host.round_elapsed is not None
            host.release(1001)
            host.release(1003)
            assert host.round_elapsed is None
            assert ScriptedClient(host, "Dora", 1004).number == 3  # Carl's client may still send.

    run_exchange(exchange)


def test_server_full_and_names_are_bounded() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            for index in range(len(AFRICA1.spawns)):
                assert host.admit("x\0\n" + "ł" * 80, index + 2, "127.0.0.1") == index
            assert host.admit("late", 99, "127.0.0.1") is None
            assert host._peers[0].name == b"x" + b"?" * 30
            host.release(2)
            assert host.admit("\0", 100, "127.0.0.1") == len(AFRICA1.spawns)
            assert host._peers[len(AFRICA1.spawns)].name == b"Player"
        async with hosting(points=False) as host:
            assert [host.admit("a", n, "127.0.0.1") for n in (2, 3, 4)] == [0, 1, None]

    run_exchange(exchange)


def test_strangers_cannot_open_or_take_over_a_session() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            client = ScriptedClient(host)
            await client.join()
            await client.settle()
            peer = host._peers[client.number]
            address = peer.address
            wire = datagram.encode_ack(client.received, client.number)
            host.datagram_received(wire, ("192.0.2.7", 4000))
            assert peer.address == address
            host.datagram_received(datagram.encode_ack(-1, 5), ("127.0.0.1", 4000))
            assert host.peer_count == 1
            for junk in (
                b"",
                b"\x80" * 8,
                datagram.encode(bytes(3) + b"\x80" + bytes(8)),
                bytes(600),
            ):
                host.datagram_received(junk, ("127.0.0.1", 4000))

    run_exchange(exchange)


@pytest.mark.parametrize("broken", ["order", "short", "slot"])
def test_wrong_selection_cannot_spawn_player(broken: str) -> None:
    async def exchange() -> None:
        async with hosting() as host:
            client = ScriptedClient(host)
            await client.load()
            await client.choose()
            if broken == "order":
                client.sent += 1
            body = CHOICE[:15] if broken == "short" else CHOICE
            await client.say(for_slot(body, 3) if broken == "slot" else body)
            client.snapshots.clear()
            await client.until(lambda: len(client.snapshots) >= 3)
            assert client.spawns() == []
            client.sent = host._peers[0].last_received
            await client.say(CHOICE)
            await client.until(lambda: len(client.spawns()) == 1)

    run_exchange(exchange)


def test_teams_are_balanced_and_can_be_chosen() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            teams = []
            for index, wanted in enumerate((2, 2, 2, 1, 2)):
                client = ScriptedClient(host, "Bot", 1000 + index)
                await client.load()
                await client.choose(wanted)
                teams.append(host._peers[client.number].team)
            assert teams == [1, 0, 1, 1, 0]

    run_exchange(exchange)


def test_map_without_spawn_positions_stops_before_spawn_record() -> None:
    async def exchange() -> None:
        async with hosting(points=False) as host:
            client = ScriptedClient(host)
            await client.load()
            await client.choose()
            await client.say(CHOICE)
            client.snapshots.clear()
            await client.until(lambda: len(client.snapshots) >= 3)
            assert client.spawns() == []
            assert host.player_count == 1

    run_exchange(exchange)


def test_clock_follows_the_round(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 100.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)
    monkeypatch.setattr(gs, "_PEER_IDLE_TIMEOUT", 1000)

    async def exchange() -> None:
        nonlocal now
        async with hosting(round_limit=1) as host:
            client = ScriptedClient(host)
            await client.join()
            assert host.round_elapsed == 0
            now += 25.0
            assert host._clock_body(now) == messages.clock(25_000, 35_100, [(0, messages.Score())])
            now += 35.05  # The round is over: its clock stops, as recorded.
            await client.wait_for(13)
            now += 4.0
            assert host._clock_body(now) == messages.clock(60_000, 74_150, [(0, messages.Score())])

    run_exchange(exchange)


def test_everybody_gets_the_clock() -> None:
    async def exchange() -> None:
        async with hosting(periodic_interval=0.05) as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.join()
            for client in (anna, bert):
                done = sum(subtype_of(body) == 8 for body in client.reliable)
                assert len(await client.wait_for(8, done + 2)) == 43  # Both players are listed.

    run_exchange(exchange)


def test_probes_match_the_recording() -> None:
    # The original server to a real client: its first probes, 2 s and 2.0 s apart.
    for number, tick in ((1, 144068), (2, 148092), (3, 152140)):
        probe = datagram.question(number, tick // 2, 0)
        assert probe == datagram.Probe(2 * number, tick, 0x40)
    # The number has 8 bits and the time 32; both reach into the next byte.
    assert datagram.question(255, 0xFFFFFFFF, 3) == datagram.Probe(0xFE, 0xFFFFFFFF, 0x41, 3)
    assert datagram.question(256, 0, 3) == datagram.Probe(0, 0, 0x40, 3)


def test_clients_answer_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_PROBE_INTERVAL", 0.1)

    async def exchange() -> None:
        async with hosting() as host:
            client = ScriptedClient(host)
            await client.join()
            peer = host._peers[client.number]
            await client.until(lambda: peer.questions > 3 and peer.asked is None)

    run_exchange(exchange)


def test_ping_is_half_of_what_an_answer_takes(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)

    async def exchange() -> None:
        nonlocal now
        async with hosting() as host:
            await duel(host)
            anna, bert = host._peers[0], host._peers[1]
            assert anna.address is not None
            sent: list[bytes] = []
            transport = host._transport
            assert transport is not None
            monkeypatch.setattr(
                host, "_transport", SimpleNamespace(sendto=lambda d, _: sent.append(d))
            )
            now += 2.1
            host._ask_for_answers(now)
            host._ask_for_answers(now + 1)
            assert len(sent) == 2 and anna.asked is not None
            probe = datagram.decode_probe(sent[0])
            assert probe == anna.asked
            now += 0.09
            late = replace(probe, probe_id=probe.probe_id + 1)
            for wrong in (
                replace(late, tick=late.tick + 2),
                replace(late, probe_id=late.probe_id + 2),
            ):
                host._answer_probe(wrong, anna.address)
                assert anna.score.ping == 0
            host._answer_probe(late, anna.address)
            assert (anna.score.ping, bert.score.ping) == (45, 0)
            now += 1
            host._answer_probe(late, anna.address)  # Repeated.
            assert anna.score.ping == 45
            assert len(sent) == 2
            anna.score.kills = 1
            host._start_round(now)
            assert anna.score == messages.Score(ping=45)
            monkeypatch.setattr(host, "_transport", transport)

    run_exchange(exchange)


def test_removal_matches_the_recording() -> None:
    # hd2_v4_loopback.pcapng: 300 s after the player's last turn; the last 6 bits are garbage.
    recorded = bytes.fromhex("34020000600000000000000060ee")
    built = messages.removed(0, messages.INACTIVITY)
    assert len(built) == len(recorded)
    assert bits_of(built, 0, 106) == bits_of(recorded, 0, 106)


def test_idle_players_and_slow_ones_are_told_to_go(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)

    async def exchange() -> None:
        nonlocal now
        async with hosting() as host:
            await duel(host)
            anna, bert = host._peers[0], host._peers[1]
            told: list[bytes] = []
            monkeypatch.setattr(host, "_broadcast", told.append)

            host._send_away(now + 1000)
            assert told == []  # No limits.
            host.set_patience(0, 300)
            now += 299
            host._send_away(now)
            assert told == []
            writer = BitWriter()  # As a client sends a line of chat.
            for value, width in ((20, 5), (3, 32), (1, 32), (0, 32), (0, 1)):
                writer.add(value, width)
            writer.text(b"hello")
            writer.add(19, 5)
            line = writer.value.to_bytes((writer.width + 7) // 8, "little")
            host._handle_reliable(bert, line, old_round=False)
            assert len(told) == 1
            told.clear()
            now += 1
            host._send_away(now)
            assert told == [messages.removed(0, messages.INACTIVITY)]
            host._send_away(now + 299)
            assert told[1:] == [messages.removed(1, messages.INACTIVITY)]
            assert list(host._peers) == [0, 1]  # The clients leave by themselves.

            told.clear()
            host.set_patience(90, 0)
            anna.answer_time, bert.answer_time = 91, 90
            for _ in range(2):
                host._send_away(now)
            assert told == []
            anna.answer_time = 1
            host._send_away(now)
            assert told == []
            anna.answer_time = 91
            host._send_away(now)
            assert told == [messages.removed(0, messages.HIGH_PING)]

    run_exchange(exchange)


def test_what_counts_as_doing_something(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)

    async def exchange() -> None:
        nonlocal now
        async with hosting() as host:
            await duel(host)
            anna = host._peers[0]
            shot = bytes.fromhex("018868462cf7adf603ef99d818fbdd1f4b3501fdfd7706ff01")
            for body, newest, counts in (
                (idle_state(0), True, False),
                (state_at(0, 30000, 100, 30000), True, True),
                (state_at(0, 30000, 100, 30000), True, False),  # Clients at rest repeat it.
                (state_at(0, 30001, 100, 30000), True, True),
                (shot, False, True),
                # hd2_v4_loopback.pcapng, before the removal: the last steps, the last turn, rest.
                (bytes.fromhex("01dca59c0c2f65f01f"), True, True),
                (bytes.fromhex("01e438be64f09f"), True, True),
                (bytes.fromhex("010432f86f"), True, False),
            ):
                now += 10
                host._relay_state(anna, body, newest=newest)
                assert (anna.active_at == now) == counts, body.hex()

            assert anna.is_moved_by(PlayerState(0, 0, yaw=1.0))
            assert anna.is_moved_by(PlayerState(0, 0, pitch=1.0))
            here = PlayerState(0, 0, position=(1.0, 2.0, 3.0))
            assert anna.is_moved_by(here)
            monkeypatch.setattr(host._vehicles, "ammunition", lambda state: None)
            monkeypatch.setattr(host._fight, "fire", lambda *shot: None)
            anna.seat = 5, 1  # The place is the car's.
            assert not anna.is_moved_by(here)
            for state, counts in (
                (VehicleState(5, 0, 0, 1), False),
                (VehicleState(5, 0, 0, 1, step=(1.0, 0.0, 0.0)), True),
                (VehicleState(5, 0, 0, 1, shots=(Shot((1.0, 0.0, 0.0), (0.0, 0.0, 0.0)),)), True),
            ):
                now += 10
                host._relay_vehicle(anna, state, newest=False)
                assert (anna.active_at == now) == counts, state

    run_exchange(exchange)


def test_silent_player_is_dropped_and_probes_keep_one_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gs, "_PEER_IDLE_TIMEOUT", 0.3)
    dropped: list[int] = []

    async def exchange() -> None:
        async with hosting() as host:
            host.on_dropped = dropped.append
            loading = ScriptedClient(host, "Anna", 1001)
            ScriptedClient(host, "Bert", 1002)
            loop = asyncio.get_running_loop()
            end = loop.time() + 0.6
            while loop.time() < end:
                await loading.send(_FRAME_228)
                await asyncio.sleep(0.03)
            assert list(host._peers) == [0]
            assert dropped == [1002]

    run_exchange(exchange)


def test_peer_that_acknowledges_nothing_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_MAX_UNACKED", 3)

    async def exchange() -> None:
        async with hosting(periodic_interval=0.01) as host:
            await ScriptedClient(host).join()
            while host.peer_count:
                await asyncio.sleep(0.01)

    run_exchange(exchange)


def _same_but_the_last_bits(message: bytes, recorded: str, left_out: int = 1) -> bool:
    other = bytes.fromhex(recorded)
    keep = (1 << 8 * len(other) - left_out) - 1
    return len(message) == len(other) and not (
        int.from_bytes(message, "little") ^ int.from_bytes(other, "little") & keep
    )


def test_what_a_use_does_matches_the_original() -> None:
    """Recorded on Czech4 of the original server: double doors, a locked one, the barrier."""
    world = World(
        (
            Door(36, other_wing=37),
            Door(37, other_wing=36),
            Door(70, other_wing=71),
            Door(71, other_wing=70),
            Barrier(73),
            Door(74, locked=True),
        ),
        first_start=95,
    )
    assert world.usable == {36, 37, 70, 71, 73, 74}
    for used, moved, opened, closed in (
        (36, [37, 36], "ad0434123001", "ad8434123201"),
        (37, [36, 37], "8d04b4123001", "8d84b4123201"),
        (70, [71, 70], "ed0834233005", ""),
        (71, [70, 71], "cd08b4233001", ""),
        (73, [], "2d09cd", "2d89cc"),
        (74, [], "4d09cd", ""),
    ):
        assert [door.entity for door in world.moved_by(used)] == moved
        for opening, recorded in ((True, opened), (False, closed)):
            end = world.end_of_use(used, opening=opening)
            assert not recorded or _same_but_the_last_bits(end, recorded, 7 if moved else 1)


def test_a_locked_wing_stays_shut() -> None:
    world = World((Door(36, other_wing=37), Door(37, locked=True, other_wing=36)), first_start=95)
    assert world.moved_by(36) == (world.things[0],)
    # Both locked, on Czech4 of the original server on 2026-12-24; the last bits are garbage.
    shut = World(
        (Door(36, locked=True, other_wing=37), Door(37, locked=True, other_wing=36)), first_start=95
    )
    assert not shut.moved_by(37)
    assert _same_but_the_last_bits(shut.end_of_use(37, opening=True), "8d04b5123401", 7)


def test_door_records_match_captures() -> None:
    # captures/doors-original-2026-12-22e.pcap, frames 1499/1529 and 2856/2886. The game does
    # not clear the bits after the last field, so they are left out.
    for request, finished, door in (
        ("0d80b1910000e009", "8d04cc", 36),
        ("0d80b1850000e009", "2d04cc", 33),
    ):
        assert messages.used_door(bytes.fromhex(request), 0) == (door, True)
        assert messages.used_door(bytes.fromhex(request), 1) is None  # Somebody else's door.
        assert _same_but_the_last_bits(AFRICA1.world.end_of_use(door, opening=True), finished)
    for other in (
        "",
        "0148f536bc",
        "0d80b1",
        "0d80b1910000",
        "0d80b1010000e009",
        "0d80b1910000e00900",
        "ff" * 8,
    ):
        assert messages.used_door(bytes.fromhex(other), 0) is None


def test_chat_reaches_everybody_at_a_limited_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    line = bytes.fromhex("7400000000000000805978605a5e5dda1b1cc01c")
    monkeypatch.setattr(peer_module, "_MESSAGE_RATE", 0)
    monkeypatch.setattr(peer_module, "_MESSAGE_BURST", 2)

    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.load()
            await bert.say(line)  # In the name of player 0.
            for _ in range(3):  # The third one is too much.
                await bert.say(for_slot(line, 1))
            await anna.say(line)
            for client in (anna, bert):
                for count, slot in ((1, 1), (2, 1), (3, 0)):
                    assert bits_of(await client.wait_for(4, count), 37, 32) == slot

    run_exchange(exchange)


def test_door_use_is_shown_once_to_everybody(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_DOOR_MOVE_TIME", 0.1)
    action, finished = bytes.fromhex("0d80b1910000e009"), bytes.fromhex("8d044c")

    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.join()
            await anna.until(lambda: len(anna.spawns()) == 2)
            await anna.say(bytes.fromhex("01487883ff"))  # Not a door, not answered.
            # Action 27 with thing 41, a gun.
            await anna.say((int.from_bytes(action, "little") + (5 << 26)).to_bytes(8, "little"))
            await anna.say(action)
            anna.sent -= 1
            await anna.say(action)  # The same record again.
            for client in (anna, bert):
                await client.until(lambda client=client: finished in client.reliable)  # type: ignore[misc]
                assert client.reliable[-2:] == [action, finished]
            # The door stands open for whoever joins now, and is closed again when all have left.
            late = ScriptedClient(host, "Late", 1003)
            await late.load()
            players = [(p.dpnid, p.name, p.score, p.soldier()) for p in host._peers.values()]
            assert late.reliable[1] == messages.roster(players, AFRICA1.world, {36})
            assert late.reliable[1] != messages.roster(players, AFRICA1.world)
            for client in (anna, bert, late):
                host.release(client.dpnid)
            assert not host._fight.used

    run_exchange(exchange)


def test_doors_open_and_close(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_DOOR_MOVE_TIME", 0.01)

    async def exchange() -> None:
        async with hosting() as host:
            things = tuple(
                (
                    replace(
                        thing,
                        is_open=thing.entity == 33,
                        other_wing={35: 36, 36: 35}.get(thing.entity),
                    )
                    if isinstance(thing, Door)
                    else thing
                )
                for thing in AFRICA1.world.things
            )
            world = replace(AFRICA1.world, things=things)
            host.set_map(SETTINGS, replace(AFRICA1, world=world))
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            action = int.from_bytes(bytes.fromhex("0d80b1910000e009"), "little")
            for door, opening, others in (
                (32, True, set()),  # Locked.
                (35, True, {35, 36}),
                (36, False, set()),
                (33, False, {33}),  # Stands open when the map begins.
                (33, True, set()),
            ):
                anna.reliable.clear()
                request = action + (door - 36 << 26) + (0 if opening else 1 << 20)
                await anna.say(request.to_bytes(8, "little"))
                end = world.end_of_use(door, opening=opening)
                await anna.until(lambda end=end: end in anna.reliable)  # type: ignore[misc]
                assert host._fight.used == others, door

            # A door that somebody closed stands open again in the next round.
            host._peers[0].message_allowance.left = 5
            request = action + (33 - 36 << 26) + (1 << 20)
            await anna.say(request.to_bytes(8, "little"))
            await anna.until(lambda: host._fight.used == {33})
            anna.reliable.clear()
            host._restart_map(0.0)
            await anna.until(lambda: world.open_doors() in anna.reliable)
            assert not host._fight.used

    run_exchange(exchange)


def test_first_places_are_random() -> None:
    async def exchange() -> None:
        places = set()
        for seed in range(8):
            async with hosting() as host:
                host._random = Random(seed)
                client = ScriptedClient(host, "Anna", 1001)
                await client.join()
                places.add(host._peers[0].spawn)
        assert len(places) > 2
        assert places <= set(AFRICA1.spawns)

    run_exchange(exchange)


def test_lost_records_are_repeated_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gs, "_RESEND_DELAY", 0.02)

    async def exchange() -> None:
        async with hosting() as host:
            client = ScriptedClient(host)
            await client.join()
            await client.settle()
            peer = host._peers[client.number]
            first = client.received + 1
            for body in (b"one", b"two"):
                host._send_reliable(peer, body)

            async def sequences(count: int) -> list[int]:
                found: list[int] = []
                while len(found) < count:
                    records = datagram.parse_records(datagram.decode(await client.packet()))
                    # Every captured reliable record follows an update record.
                    assert records[0].tag == 0
                    found += [record.sequence for record in records if record.tag == 2]
                return found

            while await sequences(1) != [first + 1]:  # Both first copies are lost.
                pass
            assert await sequences(2) == [first, first]
            await client.send(datagram.encode_ack(first))
            while await sequences(1) != [first + 1]:
                pass
            await client.send(datagram.encode_ack(first + 1))
            while peer.unacked:
                await asyncio.sleep(0.01)

    run_exchange(exchange)


def test_repetition_backs_off() -> None:
    host = gs.GameSessionHost()
    peer = peer_module.Peer(0, 1, b"a", "127.0.0.1", 0.0)
    item = peer_module.Unacked(1, datagram.Record(2, 8, 1, b"x"), b"", 0.0, gs._RESEND_DELAY)
    peer.unacked.append(item)
    sent = []
    for tick in range(1, 201):  # Ten seconds of the 50 ms loop.
        host._resend_oldest(peer, tick * 0.05)
        if item.sent_at == tick * 0.05:
            sent.append(item.sent_at)
    gaps = [round(b - a, 2) for a, b in zip([0.0, *sent], sent, strict=False)]
    assert gaps == pytest.approx([0.25, 0.5, 1, 2, 2, 2, 2], abs=0.051)
