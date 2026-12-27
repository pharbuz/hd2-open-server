"""UDP tests of shots, blows, falls and what a player holds."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from math import inf

import pytest

from client_messages import fall_report
from hd2server.gamefiles.game_map import GameMap
from hd2server.session import fight, messages, reports, rounds
from hd2server.session.loadout import IN_HANDS, ON_SHOULDER
from hd2server.session.maps import AFRICA1
from hd2server.session.snapshot import (
    empty_snapshot,
    encode_snapshot,
)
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
    roster_entries,
    round_again,
    run_exchange,
    shoot_record,
    state_at,
    subtype_of,
    to_hands,
    wall_at,
)


def _weapon(number: int, thing: int = 0) -> tuple[messages.Dropped]:
    """What a dead player loses who faces along x, if all random numbers are 0."""
    return (messages.Dropped(number, 127, 159, 3, thing),)


def test_rank_follows_the_points(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with hosting(point_limit=0) as host:
            anna, bert = await duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            victim.health = 0
            for points, sent in ((8, 0), (9, 1), (10, 1)):
                shooter.score.points = points
                host._fight.deaths.count(shooter, victim)
                await bert.until(lambda: not host._peers[1].unacked)
                assert bert.reliable.count(messages.promoted(0, 1)) == sent
            # Who joins now sees the rank before the name, and the side of the uniform.
            assert victim.loadout is not None
            victim.loadout = replace(victim.loadout, slots=(0xFFFF, 143, 0xFFFF, 0xFFFF, 0xFFFF))
            late = ScriptedClient(host, "Late", 1003)
            await late.load()
            assert late.reliable[0] == messages.settings(
                SETTINGS,
                [(b"Anna", messages.ALLIES, 1), (b"Bert", messages.AXIS, 0), (b"Late", 2, 0)],
            )
            # The own grenade takes the point and the rank.
            shooter.score.points, shooter.health = 10, 0
            host._fight.deaths.count(shooter, shooter)
            await anna.until(lambda: messages.promoted(0, 0) in anna.reliable)

    run_exchange(exchange)


def test_player_is_wounded_dies_and_returns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with hosting(periodic_interval=0.1) as host:
            anna, bert = await duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot = aim_at(anna, victim.position)
            await shoot_record(anna, shot)
            await shoot_record(anna, shot)
            # A Bren takes 550 of the soldier's 585, as in the recorded hit; everybody hears.
            for client in (anna, bert):
                await client.until(lambda client=client: len(hits_seen(client)) == 2)  # type: ignore[misc]
                assert hits_seen(client) == [(1, 35, 0, 0), (1, 0, 0, 0)]
            assert (shooter.score, victim.score) == (messages.Score(1, 1), messages.Score(0, 0, 1))
            clocks = sum(subtype_of(b) == 8 for b in bert.reliable)
            clock = await bert.wait_for(8, clocks + 2)
            assert bits_of(clock, 43, 46) == 1 | 1 << 11
            assert bits_of(clock, 43 + 52, 46) == 1 << 21

            # The dead neither act nor stop bullets, and new players learn of them.
            anna.snapshots.clear()
            await bert.act(idle_state(1))
            await shoot_record(bert, aim_at(bert, shooter.position))
            await shoot_record(anna, shot)
            await anna.until(lambda: len(anna.snapshots) >= 4)
            assert set(anna.snapshots) == {empty_snapshot()}
            assert shooter.health == 585
            soldier = victim.soldier()
            assert soldier is not None
            assert soldier.health == 0

            # The client asks for the next life by itself; the first choice no longer counts.
            old, old_objects = victim.spawn, victim.first_object
            await bert.say(for_slot(CHOICE, 1))
            await bert.settle()
            assert victim.health == 0
            again = (int.from_bytes(CHOICE, "little") | 1 << 5).to_bytes(len(CHOICE), "little")
            await bert.say(for_slot(again, 1))
            body = await bert.wait_for(3)
            assert await anna.wait_for(3) == body
            assert victim.spawn is not None
            assert victim.loadout is not None
            assert body == messages.respawned(1, victim.spawn, victim.loadout, 63, AFRICA1.geometry)
            assert (victim.health, old_objects, victim.first_object) == (585, 50, 63)
            assert victim.spawn != shooter.spawn
            assert old is not None
            assert victim.position == AFRICA1.geometry.position(
                victim.spawn.x, victim.spawn.y, victim.spawn.z
            )
            assert victim.score.deaths == 1
            await bert.settle()
            anna.snapshots.clear()
            await anna.settle()
            await bert.act(idle_state(1))
            await anna.until(lambda: encode_snapshot(1, IDLE, 17) in anna.snapshots)

    run_exchange(exchange)


def test_states_from_before_the_respawn_are_ignored() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            victim = host._peers[1]
            victim.health = 0
            again = (int.from_bytes(CHOICE, "little") | 1 << 5).to_bytes(len(CHOICE), "little")
            bert.silent = True
            await bert.say(for_slot(again, 1))
            await bert.wait_for(3)
            await anna.wait_for(3)  # It travels with the first state of the new life.
            bert.received -= 1  # The client has not handled the record yet.
            start = victim.position
            assert victim.health == 585
            anna.snapshots.clear()
            await bert.act(state_at(1, 30000, 3400, 40000))
            await anna.until(lambda: len(anna.snapshots) >= 4)
            assert set(anna.snapshots) == {empty_snapshot()}
            assert victim.position == start
            bert.received += 1
            await anna.settle()
            await bert.act(state_at(1, 30000, 3400, 40000))
            await anna.until(lambda: set(anna.snapshots) != {empty_snapshot()})
            assert victim.position == AFRICA1.geometry.position(30000, 3400, 40000)

    run_exchange(exchange)


def test_shots_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)
    monkeypatch.setattr(fight.combat, "WEAPONS", {29: fight.combat.Weapon(1, 100, 0)})

    async def exchange() -> None:
        async with hosting() as host:
            anna, _ = await duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot = aim_at(anna, victim.position)
            for _ in range(60):  # No real client reports a shot in an unreliable state.
                await anna.act(shot)
            await asyncio.sleep(0.1)
            assert victim.health == 585
            shooter.event_allowance.rate = 0
            shooter.event_allowance.left = 3
            for _ in range(6):
                await shoot_record(anna, shot)
            assert victim.health == 582

    run_exchange(exchange)


def test_shots_that_do_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, _ = await duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot = aim_at(anna, victim.position)
            await shoot_record(anna, shot)  # Just spawned.
            assert victim.health == 585
            victim.protected_until = 0
            await shoot_record(anna, aim_at(anna, victim.position, 2.0))  # Over the head.
            assert victim.health == 585
            here = shooter.position
            shooter.position = (here[0] + 5, *here[1:])  # The muzzle is somewhere else.
            await shoot_record(anna, shot)
            assert victim.health == 585
            shooter.position = here
            monkeypatch.setattr(host._fight.arms, "weapons", {})  # Not a gun.
            await shoot_record(anna, shot)
            assert victim.health == 585
            monkeypatch.undo()
            await shoot_record(anna, shot)
            assert victim.health == 35

    run_exchange(exchange)


@pytest.mark.parametrize(
    ("chance", "left", "keeps"),
    [
        (0.5, 505, False),  # The recorded hit on a helmet: 585 - 80.
        (0.9, 0, False),  # It does not help, but falls off all the same.
    ],
)
def test_helmet_may_stop_a_shot(chance: float, left: int, keeps: bool) -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, _ = await duel(host)
            victim = host._peers[1]
            victim.protected_until = 0
            assert victim.has_helmet
            host._fight.random.random = lambda: chance  # type: ignore[method-assign]
            await shoot_record(anna, aim_at(anna, victim.position, 1.7))
            assert (victim.health, victim.has_helmet) == (left, keeps)
            await shoot_record(anna, aim_at(anna, victim.position, 1.7))
            assert victim.health == 0

    run_exchange(exchange)


@pytest.mark.parametrize(
    ("place", "cost", "left"),
    [(-1, 260, 35), (0.5, 260, 295), (0.5, 550, 585), (0.5, inf, 585), (1.01, inf, 35)],
)
def test_walls_stop_shots(place: float, cost: float, left: int) -> None:
    """The wall is before the shooter, between both players or behind the victim."""

    async def exchange() -> None:
        async with hosting() as host:
            anna, _ = await duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            victim.protected_until = 0
            a, b = shooter.position, victim.position
            victim.position = b = (a[0] + 30, a[1], a[2])
            wall = wall_at(a[0] + place * 30, cost)
            host._fight.walls = GameMap()
            top = tuple(p + q for p, q in zip(wall.corner, wall.edge2, strict=True))
            side = tuple(p + q for p, q in zip(wall.corner, wall.edge1, strict=True))
            host._fight.walls.add(wall, [wall.corner, side, top])  # type: ignore[list-item]
            await shoot_record(anna, aim_at(anna, b))
            assert victim.health == left

    run_exchange(exchange)


def test_position_and_stance_follow_the_states() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            peer = host._peers[0]
            await anna.act(state_at(0, 30000, 3400, 40000))
            # A step of 127 * 0.6 / 127 - 0.3 m east and nothing else; then the item with stance.
            value, width = 1, 10
            fields = ((1, 1), (1, 1), (1, 1), (126, 7), (0, 1), (63, 7), (0, 2), (0, 2), (0, 1))
            for field, size in (*fields, (1, 1), (14, 9), (511, 9)):
                value |= field << width
                width += size
            await anna.act(value.to_bytes((width + 7) // 8, "little"))
            async with asyncio.timeout(3):
                while peer.stance != 2:
                    await asyncio.sleep(0.005)
            x, y, z = AFRICA1.geometry.position(30000, 3400, 40000)
            assert peer.position == pytest.approx((x + 0.298, y, z), abs=1e-3)

    run_exchange(exchange)


def _hear_everybody(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let nobody be silent because he or another one has just been heard."""
    monkeypatch.setattr("hd2server.session.voices._SILENT_AFTER", 0)
    monkeypatch.setattr("hd2server.session.voices._CRY_AGAIN", 0)


def _blow(client: ScriptedClient, height: float = 1.4, action: int = 8) -> bytes:
    """A knife's blow along the x axis from the client's player."""
    position = client.host._peers[client.number].position
    geometry = AFRICA1.geometry
    x, y, z = geometry.quantize((position[0], position[1] + height, position[2]))
    assert y is not None
    value, width = 1 | client.number << 1, 10
    fields = ((0, 1), (1, 1), (0, 2), (action, 5), (0x3F800000, 96), (x, 16), (1, 1), (y, 15))
    for field, size in (*fields, (z, 16), (0, 8), (0, 1), (3, 2), (1, 1), (12, 9), (511, 9)):
        value |= field << width
        width += size
    return value.to_bytes((width + 7) // 8, "little")


def test_knife_needs_to_be_in_the_hands_and_near(monkeypatch: pytest.MonkeyPatch) -> None:
    _hear_everybody(monkeypatch)
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)
    monkeypatch.setattr(fight.combat, "KNIVES", {60: 500})  # The recorded choice has no knife.

    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            attacker, victim = host._peers[0], host._peers[1]
            x, y, z = attacker.position
            victim.position = (x + 0.9, y, z)
            await shoot_record(anna, _blow(anna))
            assert victim.health == 585  # With a gun in the hands.
            taken = to_hands(anna, 60)
            host._fight.random.random = lambda: 0.0  # type: ignore[method-assign]
            gun = victim.held or 0
            await anna.say(taken)
            await bert.until(lambda: taken in bert.reliable)
            await shoot_record(anna, _blow(anna, action=2))
            assert victim.health == 585  # A knife does not shoot.
            victim.position = (x + 1.5, y, z)
            await shoot_record(anna, _blow(anna))
            assert victim.health == 585
            victim.position = (x + 0.9, y, z)
            await shoot_record(anna, _blow(anna))
            await shoot_record(anna, _blow(anna))
            for client in (anna, bert):
                await client.until(lambda client=client: len(hits_seen(client)) == 2)  # type: ignore[misc]
            assert messages.stabbed(1, 85, 0, 0) in bert.reliable
            assert messages.stabbed(1, 0, 0, 0, _weapon(gun)) in bert.reliable
            assert (attacker.score, victim.score) == (messages.Score(1, 1), messages.Score(0, 0, 1))

    run_exchange(exchange)


def test_helmet_does_not_help_against_a_knife(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)
    monkeypatch.setattr(fight.combat, "KNIVES", {60: 500})
    monkeypatch.setattr(fight.combat, "HELMET_CHANCE", 1.0)

    async def exchange() -> None:
        async with hosting() as host:
            anna, _ = await duel(host)
            victim = host._peers[1]
            x, y, z = host._peers[0].position
            victim.position = (x + 0.9, y, z)
            assert victim.has_helmet
            await anna.say(to_hands(anna, 60))
            await shoot_record(anna, _blow(anna, 1.7))
            assert (victim.health, victim.has_helmet) == (0, False)

    run_exchange(exchange)


def test_gun_follows_the_hands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot = aim_at(anna, victim.position)
            gun = shooter.held
            assert gun is not None
            away = messages.handled(0, reports.Handling(gun, None, 3, 1, 0, None))
            await anna.say(away)
            await bert.until(lambda: away in bert.reliable)
            await shoot_record(anna, shot)
            assert (shooter.held, victim.health) == (None, 585)
            soldier = shooter.soldier()
            assert soldier is not None
            assert IN_HANDS not in soldier.worn  # As a player who joins now sees it.
            # An object of somebody else is refused.
            stolen = reports.Handling(victim.first_object, None, 1, 3, 0, None)
            await anna.say(messages.handled(0, stolen))
            await anna.settle()
            assert shooter.held is None
            assert messages.handled(0, stolen) not in bert.reliable
            pistol = next(n for n, item in shooter.items.items() if item == 1)
            await anna.say(messages.handled(0, reports.Handling(pistol, None, 1, 3, 0, None)))
            await shoot_record(anna, shot)
            assert 585 - 216 <= victim.health < 585

    run_exchange(exchange)


def test_falls_hurt_and_count(monkeypatch: pytest.MonkeyPatch) -> None:
    _hear_everybody(monkeypatch)

    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            victim = host._peers[1]
            host._fight.random.random = lambda: 0.0  # type: ignore[method-assign]
            deadly = messages.fallen(1, 0, 0, _weapon(victim.held or 0))

            async def fall(damage: int, part: int = 0) -> None:
                await bert.say(fall_report(1, damage, part))
                await bert.settle()

            await fall(100)
            assert victim.health == 585  # Just spawned.
            victim.protected_until = 0
            await fall(40, 8)
            assert victim.health == 572  # As on the original server.
            await fall(40, 15)  # No such part.
            assert victim.health == 572
            await fall(1000)
            await anna.until(lambda: deadly in anna.reliable)
            assert messages.fallen(1, 572, 8) in anna.reliable
            await fall(100)
            assert victim.health == 0
            assert anna.reliable.count(deadly) == 1
            assert victim.score == messages.Score(points=-1, deaths=1)  # As recorded.

    run_exchange(exchange)


def _moves(client: ScriptedClient) -> list[bytes]:
    return [b for b in client.reliable if bits_of(b, 0, 5) == 13 and bits_of(b, 15, 5) in (7, 8)]


def test_guns_go_to_the_shoulder_and_back() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            peer = host._peers[0]
            gun = peer.held
            assert gun is not None
            places = []
            for start, end in ((3, 2), (2, 3), (3, 7)):
                move = reports.Handling(gun, None, start, end, 0, None)
                await anna.say(messages.handled(0, move))
                await anna.settle()
                places.append((peer.held, peer.shouldered))
            assert places == [(None, gun), (gun, None), (None, gun)]
            await bert.until(lambda: len(_moves(bert)) == 3)
            # The original server names the shoulder where the client left the place open.
            assert _moves(bert) == [
                messages.handled(0, reports.Handling(gun, None, start, end, 0, None))
                for start, end in ((3, 2), (2, 3), (3, 2))
            ]
            soldier = peer.soldier()
            assert soldier is not None
            assert (soldier.worn.get(IN_HANDS), soldier.worn.get(ON_SHOULDER)) == (None, gun)

    run_exchange(exchange)


def test_a_pistol_that_is_put_away_leaves_the_shoulder_alone() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            peer = host._peers[0]
            gun = peer.held
            assert gun is not None
            await anna.say(messages.handled(0, reports.Handling(gun, None, 3, 2, 0, None)))
            peer.items[900] = 260  # The silenced one of Sabre Squadron.
            for start, end in ((1, 3), (3, messages.ANYWHERE)):
                move = reports.Handling(900, None, start, end, 0, None)
                await anna.say(messages.handled(0, move))
                await anna.settle()
            await bert.settle()
            assert (peer.held, peer.shouldered) == (None, gun)

    run_exchange(exchange)


def test_unknown_moves_count_but_are_not_shown() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            peer = host._peers[0]
            gun, helmet = peer.held, peer.first_object
            assert gun is not None
            strange = (
                reports.Handling(gun, None, 3, 5, 0, None),  # To the back.
                reports.Handling(gun, None, 5, 3, 0, None),
                reports.Handling(gun, None, 1, 3, 1, None),
                reports.Handling(gun, None, 1, 3, 0, 9),
                reports.Handling(gun, gun, 1, 3, 0, None),
                reports.Handling(gun, None, 1, 2, 0, None),  # From a place where it is not.
            )
            held = []
            for move in strange:
                await anna.say(messages.handled(0, move))
                await anna.settle()
                held.append(peer.held)
            assert held == [None, gun, gun, gun, gun, None]
            assert peer.has_helmet
            await anna.say(messages.handled(0, reports.Handling(helmet, None, 0, 3, 0, None)))
            await anna.settle()
            await bert.settle()
            assert (peer.held, peer.has_helmet) == (helmet, False)
            assert not _moves(bert)

    run_exchange(exchange)


def test_quick_moves_are_not_lost_and_the_dead_move_nothing() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, _ = await duel(host)
            peer = host._peers[0]
            gun = peer.held
            assert gun is not None
            for start, end in ((3, 1), (1, 3)) * 8:
                move = reports.Handling(gun, None, start, end, 0, None)
                await anna.say(messages.handled(0, move))
            await anna.settle()
            assert peer.held == gun
            away = messages.handled(0, reports.Handling(gun, None, 3, 1, 0, None))
            await anna.until(lambda: anna.reliable.count(away) == 8)
            peer.health = 0
            await anna.say(away)
            await anna.settle()
            assert (peer.held, anna.reliable.count(away)) == (gun, 8)

    run_exchange(exchange)


def test_hands_after_a_restart_and_for_late_players(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rounds, "_BREAK", 0)

    async def exchange() -> None:
        async with hosting(point_limit=1) as host:
            anna, _ = await duel(host)
            peer = host._peers[0]
            await anna.say(to_hands(anna, 60))
            await anna.settle()
            soldier = peer.soldier()
            assert soldier is not None
            assert peer.items[soldier.worn[IN_HANDS]] == 60
            carl = ScriptedClient(host, "Carl", 1003)
            await carl.load()
            players = roster_entries(host)
            assert AFRICA1.world is not None
            assert messages.roster(players, AFRICA1.world) in carl.reliable
            peer.score.points = 1
            await anna.wait_for(12)
            assert (peer.items, peer.worn) == ({}, {})
            await anna.settle()
            await anna.say(round_again(0))
            await anna.wait_for(3)
            assert peer.loadout is not None
            assert peer.worn == peer.loadout.worn(peer.first_object)
            assert peer.items == peer.loadout.objects(peer.first_object)

    run_exchange(exchange)


def test_blows_that_do_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fight.combat, "KNIVES", {60: 500})

    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            carl = ScriptedClient(host, "Carl", 1003)
            await carl.join()
            attacker, far, near = (host._peers[n] for n in range(3))
            x, y, z = attacker.position
            far.position, near.position = (x + 0.5, y, z), (x + 0.3, y, z)
            await anna.say(to_hands(anna, 60))
            blow = _blow(anna)
            await shoot_record(anna, blow)
            assert (far.health, near.health) == (585, 585)  # Just spawned.
            far.protected_until = near.protected_until = 0
            attacker.position = (x - 2.5, y, z)  # The blow comes from somewhere else.
            await shoot_record(anna, blow)
            assert (far.health, near.health) == (585, 585)
            attacker.position = (x, y, z)
            wall = wall_at(x + 0.1, 1)
            host._fight.walls = GameMap()
            top = tuple(p + q for p, q in zip(wall.corner, wall.edge2, strict=True))
            side = tuple(p + q for p, q in zip(wall.corner, wall.edge1, strict=True))
            host._fight.walls.add(wall, [wall.corner, side, top])  # type: ignore[list-item]
            await shoot_record(anna, blow)
            assert (far.health, near.health) == (585, 585)
            host._fight.walls = None
            await shoot_record(anna, blow)  # The nearer one is hit, whoever joined first.
            assert (far.health, near.health) == (585, 85)

    run_exchange(exchange)
