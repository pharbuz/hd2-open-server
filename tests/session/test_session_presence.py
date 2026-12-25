"""Players who answer slowly, do nothing, go silent or have to go."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest

from hd2server.bits import BitWriter
from hd2server.session import datagram, messages, rounds
from hd2server.session import host as gs
from hd2server.session.maps import AFRICA1
from hd2server.session.snapshot import (
    PlayerState,
    Shot,
    VehicleState,
)
from scripted_players import (
    SETTINGS,
    ScriptedClient,
    bits_of,
    duel,
    hosting,
    idle_state,
    roster_entries,
    run_exchange,
    state_at,
)

# UDP payloads from tshark -r captures/hd2_v4_loopback.pcapng.
_FRAME_228 = bytes.fromhex("8e0004cffd46a541fd4257")
_FRAME_230 = bytes.fromhex("8e0005cffd47a541fd4257")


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
    monkeypatch.setattr(rounds, "monotonic", lambda: now)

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
            host.rounds._start_round(now)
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
    monkeypatch.setattr(rounds, "monotonic", lambda: now)

    async def exchange() -> None:
        nonlocal now
        async with hosting() as host:
            await duel(host)
            anna, bert = host._peers[0], host._peers[1]
            told: list[bytes] = []
            monkeypatch.setattr(host.administration, "_broadcast", told.append)
            monkeypatch.setattr(host, "_broadcast", told.append)

            host.administration.check(now + 1000)
            assert told == []  # No limits.
            host.administration.max_inactivity = 300
            now += 299
            host.administration.check(now)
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
            host.administration.check(now)
            assert told == [messages.removed(0, messages.INACTIVITY)]
            host.administration.check(now + 299)
            assert told[1:] == [messages.removed(1, messages.INACTIVITY)]
            assert list(host._peers) == [0, 1]  # The clients leave by themselves.

            told.clear()
            host.administration.max_ping, host.administration.max_inactivity = 90, 0
            anna.answer_time, bert.answer_time = 91, 90
            for _ in range(2):
                host.administration.check(now)
            assert told == []
            anna.answer_time = 1
            host.administration.check(now)
            assert told == []
            anna.answer_time = 91
            host.administration.check(now)
            assert told == [messages.removed(0, messages.HIGH_PING)]

    run_exchange(exchange)


def test_what_counts_as_doing_something(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)
    monkeypatch.setattr(rounds, "monotonic", lambda: now)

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


def test_who_joins_after_others_left_gets_empty_entries_for_them() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, _ = await duel(host)
            host.release(anna.dpnid)
            late = ScriptedClient(host, "Late", 1003)
            await late.load()
            assert list(roster_entries(host)) == [1, 2]
            assert late.reliable[1] == messages.roster(roster_entries(host), AFRICA1.world)
            assert int.from_bytes(late.reliable[1][:6], "little") >> 38 & 255 == 3

    run_exchange(exchange)


def test_settings_name_the_players_by_slot() -> None:
    """Recorded: who got number 0 again stands before the players who were there."""

    async def exchange() -> None:
        async with hosting() as host:
            host._next_number = 31
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.load()
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.load()
            assert (anna.number, bert.number) == (31, 0)
            names = [(b"Bert", 2, 0), (b"Anna", 2, 0)]
            assert bert.reliable[0] == messages.settings(SETTINGS, names)

    run_exchange(exchange)
