"""The administrator's commands for the rules.

Bytes and numbers are those of the original server with scripted players on Africa2 and Czech3
(2026-12-25, local only).
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from hd2server.gamefiles.game_map import Vector
from hd2server.session import host as gs
from hd2server.session import messages, rounds, rules
from hd2server.session.peer import Peer
from hd2server.session.rounds import Phase
from hd2server.session.settings import OCCUPATION_SETTINGS, SessionSettings, Style, build_settings
from scripted_players import AFRICA1_ENTRY, duel, hosting, run_exchange

_SETTINGS = build_settings(AFRICA1_ENTRY, OCCUPATION_SETTINGS, 1234, Style.OCCUPATION)
_REST = "20002000200000006000e0ff3f000000200040060000802560c2"


@pytest.mark.parametrize(
    ("change", "recorded"),
    [
        (
            {"point_limit": 7},
            "5402000000200004e000c00360004001c0032000200020000000a000800c2000" + _REST,
        ),
        (  # More than fits.
            {"point_limit": 40000},
            "54020000002000040088d30360004001c0032000200020000000a000800c2000" + _REST,
        ),
        (
            {"round_limit": 99},
            "54020000002000040000600c60004001c0032000200020000000a000800c2000" + _REST,
        ),
    ],
)
def test_message_matches_the_recording(change: dict[str, int], recorded: str) -> None:
    now = _SETTINGS.with_rules(replace(OCCUPATION_SETTINGS, **change))
    sent, original = messages.new_rules(now), bytes.fromhex(recorded)
    assert sent[:-1] == original[:-1]
    assert sent[-1] == original[-1] & 3  # The other bits are unused; the original leaves any.
    # Nothing else in the settings is touched, and changing back gives the first bytes.
    assert now.with_rules(OCCUPATION_SETTINGS) == _SETTINGS


@pytest.mark.parametrize(
    ("command", "argument", "field", "value"),
    [
        (b"pointlimit", b"-3", "point_limit", -3),
        (b"pointlimit", b"08x", "point_limit", 8),
        (b"roundlimit", b"0", "round_limit", 1),
        (b"roundlimit", b"500", "round_limit", 99),
        (b"ROUNDCOUNT", b"-2", "round_count", -2),
        (b"warmup", b"0", "warmup", 1),
        (b"warmup", b"9999", "warmup", 5940),
        (b"respawntime", b"1", "respawn_time", 3),
        (b"respawntime", b"9999", "respawn_time", 5940),
        (b"spawnprotection", b"40", "spawn_protection", 15),
        (b"spawnprotection", b"-4", "spawn_protection", -4),
        (b"maxclients", b"50", "max_clients", 32),
        (b"maxping", b"900", "max_ping", 900),
        (b"maxinactivity", b"200", "max_inactivity", 200),
    ],
)
def test_values_are_those_of_the_recording(
    command: bytes, argument: bytes, field: str, value: int
) -> None:
    change = rules.changed(SessionSettings(), command, argument)
    is_told = not command.startswith((b"maxping", b"maxin"))
    assert change == (replace(SessionSettings(), **{field: value}), is_told)


def test_numbers_that_were_not_recorded() -> None:
    for argument, value in ((b"-", 0), (b"9" * 100, (1 << 31) - 1)):
        change = rules.changed(SessionSettings(), b"pointlimit", argument)
        assert change == (SessionSettings(point_limit=value), True)


@pytest.mark.parametrize(
    ("line", "times", "limits"),
    [
        (b"pointlimit 5 roundlimit 6", 2, (5, 6)),
        (b">pointlimit 6", 1, (6, 30)),
        (b"maxping 900 pointlimit 5", 1, (5, 30)),
        (b"pointlimit 5 nonsense roundlimit 6", 1, (5, 30)),
        (b"maxping 900", 0, (0, 30)),
        (b"pointlimit", None, (0, 30)),
        (b"pointlimit abc", None, (0, 30)),
        (b"floodprotect 0", None, (0, 30)),  # Nothing here would do what it says.
    ],
)
def test_one_line_changes_several_rules(
    line: bytes, times: int | None, limits: tuple[int, int]
) -> None:
    async def exchange() -> None:
        async with hosting() as host:
            host._map_settings = _SETTINGS
            host.set_rules(OCCUPATION_SETTINGS)
            anna, _ = await duel(host)
            peer = host._peers[0]
            peer.is_administrator = True
            told: list[bytes] = []
            host._broadcast = told.append  # type: ignore[method-assign]
            host.administration.run(peer, line)
            assert host.rules is not None
            assert (host.rules.point_limit, host.rules.round_limit) == limits
            assert (host.rounds.points, host.rounds.minutes) == limits
            assert told == [messages.new_rules(host._map_settings)] * (times or 0)
            assert (host.administration.max_ping == 900) == (b"maxping" in line)

    run_exchange(exchange)


def test_everybody_and_who_comes_later_learns_the_rule() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            host.set_rules(SessionSettings())
            clients = await duel(host)
            host._peers[1].is_administrator = True
            host.administration.run(host._peers[1], b"maxclients 2")
            for client in clients:
                body = messages.new_rules(host._map_settings)
                await client.until(lambda c=client, b=body: b in c.reliable)  # type: ignore[misc]
            assert host.capacity == 2 and host.admit("Carl", 1003, "127.0.0.1") is None
            assert host._map_settings.to_bytes()[14:16] == b"\2\0"
            host.set_map(_SETTINGS, None)  # The next map has the same rules.
            assert host._map_settings.to_bytes()[14:16] == b"\2\0"

    run_exchange(exchange)


def test_who_was_loading_learns_the_rule() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            host.set_rules(SessionSettings())
            await duel(host)
            for changes, told in ((True, 1), (False, 0)):
                peer = Peer(5, 1005, b"Carl", "127.0.0.1", 0.0, ("127.0.0.1", 9))
                sent: list[bytes] = []
                host._send_reliable = lambda _, body, *a, to=sent: to.append(body)  # type: ignore
                host._send = lambda *a: None  # type: ignore[assignment, method-assign]
                host._send_record_zero(peer, 0.0)
                if changes:
                    host.set_rules(SessionSettings(falling_damage=0))
                host._send_roster(peer)
                assert sent.count(messages.new_rules(host._map_settings)) == told

    run_exchange(exchange)


def test_sides_need_not_be_even() -> None:
    host = gs.GameSessionHost(style=Style.OCCUPATION)
    for value in (1, 0):
        host.set_rules(replace(OCCUPATION_SETTINGS, auto_team_balance=value))
        assert host._occupation.evens_teams is bool(value)


def test_limits_count_in_the_round_that_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    for module in (gs, rounds):
        monkeypatch.setattr(module, "monotonic", lambda: now)

    async def exchange() -> None:
        async with hosting() as host:
            usual = SessionSettings()
            host.set_rules(replace(usual, round_count=0))
            await duel(host)
            match = host.rounds
            assert match.started_at is not None and match.count == 0
            start = match.started_at
            for rule in (
                {"round_limit": 1},
                {"point_limit": -3},  # As on the original, reached at once.
            ):
                match.phase, match.started_at = Phase.PLAYING, start
                match.advance(start + 60)
                assert match.phase is Phase.PLAYING
                host.set_rules(replace(usual, **rule))
                match.advance(start + 60)
                assert match.phase is Phase.OVER
                host.set_rules(usual)
            host.set_rules(replace(usual, round_count=0))
            assert match.count == 1  # Now the map ends with this round.

    run_exchange(exchange)


def test_warm_up_changes_while_it_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    for module in (gs, rounds):
        monkeypatch.setattr(module, "monotonic", lambda: now)

    async def exchange() -> None:
        async with hosting() as host:
            host.set_rules(SessionSettings())
            await duel(host)
            assert host.rounds.restart(now)
            host.set_rules(SessionSettings(warmup=4))
            host.rounds.advance(now + 4.1)
            assert host.rounds.phase is Phase.WARM_UP
            host.rounds.advance(now + 4.3)  # 4.15 s on the original.
            assert host.rounds.phase is Phase.PLAYING
            clock = host.rounds.clock(now + 4.3 + 5.1)
            scores = [(p.number, p.score) for p in host._peers.values()]
            assert clock == messages.clock(5100, 9200, scores, None)  # As recorded.

    run_exchange(exchange)


@pytest.mark.parametrize(
    ("rule", "victim_lost", "shooter_lost"),
    [
        ({"inverse_damage": 0}, 550, 0),
        ({"inverse_damage": 10}, 550, 54),  # Not 55: 0.1 is a bit less in single precision.
        ({"inverse_damage": 30}, 550, 164),
        ({"inverse_damage": 50}, 550, 275),
        ({"inverse_damage": 100}, 550, 550),
        ({"friendly_fire": 0}, 0, 0),
        ({"spawn_protection": 15}, 0, 0),
    ],
)
def test_damage_among_friends(rule: dict[str, int], victim_lost: int, shooter_lost: int) -> None:
    async def exchange() -> None:
        async with hosting() as host:
            usual = SessionSettings(friendly_fire=1, spawn_protection=0)
            host.set_rules(usual)
            await duel(host)
            host.set_rules(replace(usual, **rule))
            by, victim = host._peers[0], host._peers[1]
            host._occupation.are_friends = lambda a, b: a is not b  # type: ignore[method-assign]
            place: Vector = (0.0, 1.0, 0.0)
            for hurt in (
                lambda: host._fight.hurt_inside(victim, 550.0, place, (1.0, 0.0, 0.0), by),
                lambda: host._fight.hurt_by_blast(victim, 550.0, by),
            ):
                by.health = victim.health = 585
                hurt()
                assert (585 - victim.health, 585 - by.health) == (victim_lost, shooter_lost)

    run_exchange(exchange)
