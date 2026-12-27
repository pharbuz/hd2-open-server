"""UDP tests of rounds and of the change of the map."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from hd2server.gamefiles.default_map import AFRICA1 as AFRICA1_ENTRY
from hd2server.session import datagram, doors, messages, rounds
from hd2server.session import host as gs
from hd2server.session.maps import AFRICA1
from hd2server.session.peer import Peer
from hd2server.session.settings import Style, build_settings
from hd2server.session.snapshot import (
    encode_snapshot,
)
from hd2server.session.weather import Weather
from objective_games import new_objective
from scripted_players import (
    CHOICE,
    IDLE,
    SETTINGS,
    ScriptedClient,
    aim_at,
    bits_of,
    duel,
    for_slot,
    hits_seen,
    hosting,
    idle_state,
    round_again,
    run_exchange,
    shoot_record,
    state_at,
    subtype_of,
)


def _points(peer: Peer) -> int:
    """Return what somebody has on the scoreboard, without the ping: on a busy computer it is not 0."""
    return abs(peer.score.points) + peer.score.kills + peer.score.deaths


def test_round_ends_at_the_point_limit_and_begins_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)
    monkeypatch.setattr(rounds, "_BREAK", 1.0)
    monkeypatch.setattr(rounds, "_RESTART_WARM_UP", 1.2)

    async def exchange() -> None:
        async with hosting(point_limit=1) as host:
            anna, bert = await duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot = aim_at(anna, victim.position)
            await shoot_record(anna, shot)
            assert host.rounds.phase is rounds.Phase.PLAYING
            await shoot_record(anna, shot)
            for client in (anna, bert):
                await client.wait_for(13)
                clock, over = client.reliable[-2:]
                assert subtype_of(clock) == 8
                assert bits_of(clock, 43, 46) == 1 | 1 << 11
                assert over == messages.round_over()

            # A new life is possible, and a kill still counts, as recorded.
            await bert.say(round_again(1))
            await bert.wait_for(3)
            await bert.settle()
            for _ in range(2):
                await shoot_record(anna, aim_at(anna, victim.position))
            assert victim.health == 0
            assert (shooter.score, victim.score) == (messages.Score(2, 2), messages.Score(0, 0, 2))

            for client in (anna, bert):
                await client.wait_for(12)
                assert client.reliable[-3:] == [
                    messages.round_restart(),
                    AFRICA1.world.reset(),
                    messages.teams([(0, 1), (1, 0)]),
                ]
                assert client.other_round
            assert host.round_elapsed == 0

            # Who joins now starts with the first round's bit and sees nobody dead or armed.
            late = ScriptedClient(host, "Late", 1003)
            await late.load()
            soldiers = [host._peers[slot].soldier() for slot in (0, 1)]
            for soldier in soldiers:
                assert soldier is not None
                assert (soldier.health, soldier.loadout.object_count) == (585, 0)
            assert not late.other_round
            await late.choose()
            await late.say(for_slot(CHOICE, 2))
            await late.until(lambda: len(late.spawns()) == 1)
            assert host._peers[2].first_object == 37  # The numbers begin again.

            for client in (anna, bert, late):
                starts = 2 if client is anna else 1
                await client.wait_for(11, starts)
            # On a busy computer an earlier start can be the one that was seen.
            await late.until(lambda: not any(map(_points, host._peers.values())))
            elapsed = host.round_elapsed
            assert elapsed is not None
            assert elapsed < 1

            # The clients ask for their next life themselves and everything works as before.
            await anna.settle()
            await anna.say(round_again(0))
            body = await bert.wait_for(3, 2)
            assert bits_of(body, 37, 32) == 0
            assert (shooter.health, shooter.awaits_round) == (585, False)
            await anna.wait_for(3, 2)
            await anna.settle()
            await bert.settle()
            bert.snapshots.clear()
            await anna.act(idle_state(0))
            await bert.until(lambda: encode_snapshot(0, IDLE, 17) in bert.snapshots)

    run_exchange(exchange)


def test_round_bit_changes_back_with_every_round(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rounds, "_BREAK", 0)
    monkeypatch.setattr(rounds, "_RESTART_WARM_UP", 0)
    now = 100.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)
    monkeypatch.setattr(rounds, "monotonic", lambda: now)
    monkeypatch.setattr(gs, "_PEER_IDLE_TIMEOUT", 1000)

    async def exchange() -> None:
        nonlocal now
        async with hosting(round_limit=1) as host:
            client = ScriptedClient(host)
            await client.join()
            for count, other in ((1, True), (2, False), (3, True)):
                await client.settle()
                now += 60.0
                await client.wait_for(11, count + 1)
                assert client.other_round is other

    run_exchange(exchange)


_RAIN = Weather(9, (5, 6, 7, 8), (1, 2, 3, 4), 20.0, (1.0, 0.5))


def test_players_go_to_the_next_map_after_the_last_round(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rounds, "_BREAK", 0)
    monkeypatch.setattr(rounds, "_RESTART_WARM_UP", 0.5)
    monkeypatch.setattr(gs, "_PEER_IDLE_TIMEOUT", 1000)
    now = 100.0
    monkeypatch.setattr(gs, "monotonic", lambda: now)
    monkeypatch.setattr(rounds, "monotonic", lambda: now)

    async def exchange() -> None:
        nonlocal now
        async with hosting(round_limit=1) as host:
            next_map = build_settings(replace(AFRICA1_ENTRY, name="Burma1"))
            points = replace(AFRICA1, world=replace(AFRICA1.world, weather=_RAIN, sounds=("a",)))
            asked = 0

            def map_over() -> None:
                nonlocal asked
                asked += 1
                if asked == 3:  # Its files were still being read.
                    host.set_map(next_map, points)

            host.rounds.on_map_over = map_over
            host.set_map(SETTINGS, AFRICA1)
            host.rounds.count = 2
            anna, bert = await duel(host)
            now += 60
            await anna.wait_for(7)
            assert asked == 0
            now += 0.6
            await anna.wait_for(11, 2)
            await anna.say(round_again(0))
            await anna.wait_for(3)
            await anna.settle()
            host._fight.used.add(40)
            peer = host._peers[0]
            assert peer.in_game
            now += 60
            for client in (anna, bert):
                await client.wait_for(12, 2)
                await client.until(lambda c=client: c.reliable[-1] == points.world.weather_state())
                world = points.world
                assert client.reliable[-6:] == [
                    messages.next_map(next_map),
                    world.script_state(new_map=True),
                    world.reset(),
                    messages.map_ready(),
                    messages.teams([(0, 1), (1, 0)]),
                    world.weather_state(),
                ]
                assert not client.other_round
            assert asked == 3
            assert (peer.in_game, peer.loadout, peer.items, peer.health) == (False, None, {}, 0)
            assert not host._fight.used

            # A choice for the map before does not count.
            anna.other_round = True
            await anna.say(for_slot(CHOICE, 0))
            await anna.settle()
            assert not peer.in_game
            anna.other_round = False
            await anna.choose(0)
            await anna.settle()
            assert peer.team == 0
            now += 0.6
            await anna.wait_for(11, 3)
            await anna.say(for_slot(CHOICE, 0))
            await bert.until(lambda: len(bert.spawns()) == 2)
            assert peer.health == 585
            assert (_points(peer), host.rounds.over) == (0, 0)
            bert.snapshots.clear()
            await anna.until(lambda: len(anna.spawns()) == 3)
            await anna.settle()
            await anna.act(idle_state(0))
            await bert.until(lambda: encode_snapshot(0, IDLE, 17) in bert.snapshots)

            late = ScriptedClient(host, "Late", 1003)
            await late.load()
            assert late.reliable[0] == messages.settings(
                next_map, [(b"Anna", 1, 0), (b"Bert", messages.AXIS, 0), (b"Late", 2, 0)]
            )

    run_exchange(exchange)


def test_more_players_than_start_positions_share_them() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            host.set_map(SETTINGS, replace(AFRICA1, spawns=AFRICA1.spawns[:1]))
            for client in (anna, bert):
                await client.wait_for(6)
                await client.choose(0)
                await client.say(for_slot(CHOICE, client.number))
            await anna.until(lambda: len(anna.spawns()) == 4)
            assert host._peers[0].spawn == host._peers[1].spawn == AFRICA1.spawns[0]

    run_exchange(exchange)


def _loaded(client: ScriptedClient, things: int = 54) -> bytes:
    return (20 | 9 << 5 | client.number << 37 | things << 42 | 19 << 58).to_bytes(8, "little")


def test_player_who_loads_the_map_before_is_taken_along() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            slow = ScriptedClient(host, "Slow", 1002)
            await slow.ack()
            await slow.wait_for(0)
            quick = ScriptedClient(host, "Quick", 1003)  # Has not asked for the settings yet.
            next_map = build_settings(replace(AFRICA1_ENTRY, name="Burma1"))
            host.set_map(next_map, replace(AFRICA1, thing_count=101))
            await anna.wait_for(6)
            await anna.choose()
            await anna.say(for_slot(CHOICE, 0))
            await anna.until(lambda: len(anna.spawns()) == 2)
            await slow.settle()
            assert len(slow.reliable) == 1

            await slow.say(_loaded(slow))
            change = anna.reliable.index(messages.next_map(next_map))
            told = anna.reliable[change:]
            await slow.until(lambda: len(slow.reliable) == 2 + len(told))
            # The players of the map before, then what everybody else was told.
            names = (b"Anna", b"Slow", b"Quick")
            players = {n: (1001 + n, name, messages.Score(), None) for n, name in enumerate(names)}
            assert slow.reliable[1] == messages.roster(players, AFRICA1.world)
            assert slow.reliable[2:] == told
            assert len(slow.spawns()) == 1
            assert slow.other_round and host._peers[1].other_round
            await slow.choose()
            await slow.say(for_slot(CHOICE, 1))
            await anna.until(lambda: len(anna.spawns()) == 3)
            assert host._peers[1].in_game

            await quick.ack()
            await quick.wait_for(0)
            await quick.say(_loaded(quick, 101))
            await quick.wait_for(21)
            assert not quick.other_round

    run_exchange(exchange)


def test_kept_roster_has_the_objectives_of_the_map_before() -> None:
    async def exchange() -> None:
        async with hosting(style=Style.OBJECTIVES) as host:
            host.set_map(SETTINGS, AFRICA1, objectives=(new_objective(), new_objective()))
            host._occupation.set_objective(2, messages.DONE)
            slow = ScriptedClient(host, "Slow", 1001)  # Nobody else is there.
            await slow.ack()
            await slow.wait_for(0)
            next_map = build_settings(replace(AFRICA1_ENTRY, name="Burma1"))
            host.set_map(next_map, AFRICA1, objectives=(new_objective(),) * 3)
            await slow.say(_loaded(slow))
            await slow.wait_for(12)
            # The client reads as many statuses as the settings of that map have objectives.
            world = replace(AFRICA1.world, objectives=(messages.OPEN, messages.DONE))
            players = {0: (1001, b"Slow", messages.Score(), None)}
            assert slow.reliable[1:3] == [
                messages.roster(players, world),
                messages.next_map(next_map),
            ]

    run_exchange(exchange)


def test_player_who_loads_when_the_same_map_begins_again_just_joins() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            slow = ScriptedClient(host, "Slow", 1001)
            await slow.ack()
            await slow.wait_for(0)
            host.set_map(SETTINGS, AFRICA1)
            await slow.say(_loaded(slow))
            await slow.wait_for(21)
            assert not slow.other_round
            assert not any(subtype_of(body) == 6 for body in slow.reliable)

    run_exchange(exchange)


def test_player_with_another_version_of_the_map_is_dropped() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            dropped: list[int] = []
            host.on_dropped = dropped.append
            other = ScriptedClient(host, "Other", 1001)
            await other.ack()
            await other.wait_for(0)
            await other.send(
                datagram.encode_datagram(
                    other.received, (datagram.Record(2, 8, 0, _loaded(other, 55)),), other.number
                )
            )
            async with asyncio.timeout(3):
                while not dropped:
                    await asyncio.sleep(0.01)
            assert dropped == [1001]

    run_exchange(exchange)


def test_messages_from_the_last_round_do_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rounds, "_BREAK", 0)
    monkeypatch.setattr(doors, "_MOVE_TIME", 0.3)

    async def exchange() -> None:
        async with hosting(point_limit=1) as host:
            anna, bert = await duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot, weapons = aim_at(anna, victim.position), shooter.loadout
            items, worn = shooter.items, shooter.worn
            door = bytes.fromhex("0d80b1910000e009")
            await anna.say(door)  # Its movement would end after the restart.
            shooter.score.points = 1
            await anna.wait_for(12)
            await anna.settle()
            anna.other_round = False  # As if the client had not handled the restart yet.
            await anna.say(round_again(0))
            await anna.settle()
            assert shooter.awaits_round
            # Both alive again, armed and at the old places.
            victim.health, shooter.health, shooter.loadout = 585, 585, weapons
            shooter.items, shooter.worn = items, worn
            victim.protected_until = 0
            await anna.say(door)
            await shoot_record(anna, shot)
            start = shooter.position
            await anna.act(state_at(0, 30000, 3400, 40000))
            await asyncio.sleep(0.1)
            assert victim.health == 585
            assert shooter.position == start
            anna.other_round = True
            await shoot_record(anna, shot)
            assert victim.health == 35
            await asyncio.sleep(0.2)
            await bert.until(lambda: len(hits_seen(bert)) == 1)
            assert bert.reliable.count(door) == 1
            assert bytes.fromhex("8d044c") not in bert.reliable

    run_exchange(exchange)


def test_restart_reaches_clients_that_lost_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rounds, "_BREAK", 0)
    monkeypatch.setattr(gs, "_RESEND_DELAY", 0.02)

    async def exchange() -> None:
        async with hosting(point_limit=1) as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            await anna.settle()
            loading = ScriptedClient(host, "Bert", 1002)  # Gets the roster only after the restart.
            await loading.ack()
            await loading.wait_for(0)
            chooser = ScriptedClient(host, "Carl", 1003)  # Has no equipment yet.
            await chooser.load()
            host._peers[0].score.points = 1
            async with asyncio.timeout(3):
                while host.rounds.phase is not rounds.Phase.WARM_UP:
                    await asyncio.sleep(0.01)
            while True:  # All first copies are lost.
                try:
                    async with asyncio.timeout(0.001):
                        await anna.packet()
                except TimeoutError:
                    break
            anna.late_records = True
            await anna.wait_for(12)
            assert messages.round_over() in anna.reliable
            assert messages.round_restart() in anna.reliable
            assert host._peers[0].other_round and anna.other_round
            await chooser.wait_for(12)
            assert chooser.other_round
            assert not host._peers[1].other_round
            await loading.say(for_slot(bytes.fromhex("3401000000d800cc"), 1))
            await loading.wait_for(21)
            assert messages.round_restart() not in loading.reliable

    run_exchange(exchange)


def test_map_without_spawn_points_never_ends_a_round() -> None:
    async def exchange() -> None:
        async with hosting(points=False, point_limit=1) as host:
            await ScriptedClient(host).load()
            host.rounds.started_at = 0.0
            host._peers[0].score.points = 1
            await asyncio.sleep(0.2)
            assert host.rounds.phase is rounds.Phase.PLAYING

    run_exchange(exchange)


def test_record_header_has_a_23_bit_number_and_the_round() -> None:
    for number, other_round, raw in (
        (1, False, "010040"),
        (1, True, "0100c0"),
        (0x10000, False, "000041"),  # After about an hour of play.
        (0x3FFFFF, True, "ffffff"),
    ):
        record = datagram.Record(2, 8, number, b"x", other_round)
        assert datagram.encode_record(record)[3:6].hex() == raw
        assert datagram.parse_records(datagram.decode(datagram.encode_datagram(1, (record,)))) == (
            record,
        )
    with pytest.raises(datagram.DecodeError, match="sequence"):
        datagram.encode_record(datagram.Record(2, 8, -1, b"x"))


def test_numbers_go_on_from_zero_after_23_bits() -> None:
    assert datagram.encode_record(datagram.Record(2, 8, 0x400000, b"x"))[3:6] == bytes(3)
    for number in (0, 0x3FFFFF, 0x400000, 0x7FFFFF, 0x800000, 0x1234567):
        decoded = datagram.decode(
            datagram.encode_datagram(number - 1, (datagram.Record(2, 8, number, b"x"),))
        )
        for last in (number - 1, number, number + 70):
            assert datagram.unwrap(datagram.parse_records(decoded)[0].sequence, last) == number
            assert datagram.unwrap(datagram.extract_ack(decoded), last) == number - 1


def test_empty_server_forgets_the_round() -> None:
    async def exchange() -> None:
        async with hosting(point_limit=1) as host:
            client = ScriptedClient(host)
            await client.join()
            host._peers[0].score.points = 1
            await client.wait_for(13)
            host.release(client.dpnid)
            assert host.round_elapsed is None
            assert host.rounds.phase is rounds.Phase.PLAYING

    run_exchange(exchange)
