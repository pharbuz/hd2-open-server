"""The objectives style. The rules, bytes and points are those of the original (2026-12-24)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from client_messages import fall_report
from hd2server.gamefiles.map_objects import Start, ZoneArea
from hd2server.gamefiles.maplist import VIP, Objective
from hd2server.session import messages, reports, world
from hd2server.session.loadout import parse_loadout
from hd2server.session.maps import AFRICA1
from hd2server.session.messages import ALLIES, AXIS, DONE, FAILED, OPEN, Score
from hd2server.session.objectives import Objectives
from hd2server.session.peer import Peer
from hd2server.session.settings import Style
from hd2server.session.world import (
    ChargeState,
    Zone,
    ZoneNews,
)
from objective_games import (
    FAR,
    ZONE,
    choice_of,
    new_area,
    new_charge,
    new_objective,
    new_peer,
    playing,
)
from scripted_players import (
    CHOICE,
    SETTINGS,
    ScriptedClient,
    for_slot,
    hosting,
    run_exchange,
    subtype_of,
)


class _Game:
    """One Axis and one Allied player; the time goes on in tenths of a second."""

    def __init__(self, *objectives: Objective, area: ZoneArea | None = None) -> None:
        self.axis, self.allied = new_peer(0, AXIS), new_peer(1, ALLIES)
        self.sent: list[bytes] = []
        self.style = Objectives({0: self.axis, 1: self.allied}, self.sent.append)
        zone = Zone(ZONE, AXIS, area or new_area(None))
        first = replace(AFRICA1.world, things=(zone,))
        self.style.set_world(first, front_line=False)
        self.style.set_objectives(objectives)
        self.style.begin_round(0.0)
        self.tenths = 0

    def play(self, seconds: float) -> bool:
        """Return whether something ended the round."""
        for _ in range(round(seconds * 10)):
            self.tenths += 1
            if self.style.advance(self.tenths / 10, self.tenths / 10 + 10, 1):
                return True
        return False

    @property
    def points(self) -> tuple[int, int]:
        sides = self.style.side_scores
        assert sides is not None
        return sides.points


def test_records_match_recordings() -> None:
    assert messages.objective(1, DONE).hex() == "5401000020c404"
    assert messages.objective(2, FAILED).hex() == "5401000040c804"
    assert messages.acted(1, reports.LAY_CHARGE, 83, 0).hex()[:14] == "2d80414c0100e0"
    assert messages.acted(1, reports.DEFUSE, 48, 0).hex()[:14] == "2d8061c20000e0"
    assert world.charge_laid(83, 1, 18).hex() == "6d0a03900098"
    # The last bits are garbage in the recordings.
    assert messages.objective(2, 0).hex()[:12] == "5401000040c0"
    assert world.charge_explodes(83).hex()[:4] == "6d0a"
    assert world.charge_explodes(83)[2] & 3 == 0x26 & 3
    assert world.charge_taken_away(48).hex() == "0d8626"
    assert world.charge_state(83, ChargeState.HIDDEN).hex() == "6d8a9f"


def test_reports_of_the_work() -> None:
    laying, defusing = bytes.fromhex("2d80414c0100e099"), bytes.fromhex("2d8061c20000e019")
    assert reports.parse_reports(laying, 1) == (reports.Riding(reports.LAY_CHARGE, 83, 0),)
    assert reports.parse_reports(defusing, 1) == (reports.Defusing(48, 0),)
    assert reports.parse_reports(defusing, 2) == ()


def test_an_objective_pays_its_side_and_who_lives_of_it() -> None:
    game = _Game(new_objective(3), new_objective(5))
    dead = new_peer(2, ALLIES)
    dead.health = 0
    game.style._peers[2] = dead  # type: ignore[index]
    game.style.set_objective(2, DONE)
    game.style.set_objective(2, DONE)  # Only once.
    game.style.set_objective(3, DONE)  # There is none.
    assert game.sent == [messages.objective(2, DONE)]
    assert (game.allied.score.points, game.axis.score.points, dead.score.points) == (5, 0, 0)
    assert game.points == (0, 5)
    assert not game.play(3)


def test_all_objectives_end_the_round_without_a_bonus() -> None:
    game = _Game(new_objective(), new_objective())
    for number in (1, 2):
        game.style.set_objective(number, DONE)
    assert game.play(2)
    assert game.style.end_round() == ALLIES
    assert game.points == (0, 6)
    sides = game.style.side_scores
    assert sides is not None and sides.wins == (0, 1)


def test_a_side_without_the_living_loses() -> None:
    """Recorded: 1 for the kill, 2 more, and both objectives; then the same for the Axis."""
    game = _Game(new_objective(), new_objective())
    game.axis.health = 0
    game.style.count_death(game.allied, game.axis)
    assert game.play(2)
    assert game.style.end_round() == ALLIES
    assert game.sent == [messages.objective(1, DONE), messages.objective(2, DONE)]
    assert game.points == (0, 9)
    game.style.clear()
    game.style.begin_round(2.0)
    game.axis.health, game.allied.health = 585, 0
    game.style.count_death(game.axis, game.allied)
    assert game.style.end_round() == AXIS
    assert game.sent[2:] == [messages.objective(1, FAILED), messages.objective(2, FAILED)]
    assert game.points == (7, 9)  # Kept from the round before.
    assert game.axis.score.points == 6  # Without the kill, which the fight counts.


def test_the_time_is_with_those_who_prevent() -> None:
    game = _Game(new_objective(3, AXIS), new_objective(4, AXIS))
    game.style.set_objective(1, DONE)
    assert game.style.end_round() == ALLIES
    assert game.points == (3, 4)
    game.style.set_objective(2, DONE)  # Too late.
    assert game.sent[-1] == messages.objective(2, FAILED)


def test_time_is_with_the_attackers_if_nobody_prevents() -> None:
    game = _Game(new_objective())
    game.axis.loadout = None  # Only looks on.
    game.axis.has_soldier = False
    assert not game.play(2)
    assert game.style.end_round() == ALLIES
    assert game.points == (0, 5)


def test_the_axis_win_if_nobody_lives() -> None:
    game = _Game(new_objective())
    game.axis.health = game.allied.health = 0
    assert game.play(2)
    assert game.style.end_round() == AXIS
    assert game.points == (3, 0)


def test_who_had_no_life_in_this_round_is_not_beaten() -> None:
    """Recorded: with one side still without a life the second round went on."""
    game = _Game(new_objective())
    game.axis.health = 0
    game.axis.begin_round(new_map=False)
    game.axis.awaits_round = False  # The round has started.
    assert not game.play(2)
    game.axis.has_soldier = True
    assert game.play(2)


def test_a_dead_friend_costs_the_side_nothing() -> None:
    game = _Game(new_objective())
    friend = new_peer(2, ALLIES)
    game.style.count_death(game.allied, friend)
    game.style.count_death(game.allied, game.allied)
    game.style.count_death(None, game.allied)
    assert game.points == (0, 0)
    assert game.style.scores == (Score(), Score(-10, 0, 3))


def test_a_new_map_begins_without_points() -> None:
    game = _Game(new_objective())
    game.style.set_objective(1, DONE)
    game.style.begin_map()
    assert game.points == (0, 0)


_VIP_UNIFORM = 146


class _VipGame(_Game):
    """The second objective is the life of an Axis player; everybody starts again and again."""

    def __init__(self) -> None:
        ways = tuple(Start((10.0 * x, 0.0, 0.0), 0.0) for x in range(9))
        vip = replace(new_objective(4), type=VIP, vip_uniform_id=_VIP_UNIFORM)
        super().__init__(new_objective(3), vip, area=replace(new_area(None), starts=ways))
        self.other = new_peer(2, AXIS)
        self.style._peers[2] = self.other  # type: ignore[index]

    def is_vip(self, peer: Peer, round_time: float = 5.0) -> bool:
        """Give a player a life like the host and tell whether it is that of the VIP."""
        choice = parse_loadout(CHOICE)
        assert choice is not None and not choice.is_vip
        life = self.style.life(peer, AXIS, choice, AFRICA1.geometry, round_time)
        assert life is not None
        peer.loadout, peer.health = life[0], 585
        assert (_VIP_UNIFORM in peer.loadout.slots) is peer.loadout.is_vip
        return peer.loadout.is_vip

    def restart(self) -> None:
        self.style.clear()
        for peer in self.style._peers.values():
            peer.begin_round(new_map=False)


def test_the_first_defender_of_a_round_is_the_vip() -> None:
    game = _VipGame()
    assert not game.is_vip(game.other, round_time=0.0)  # In the warm-up nobody is.
    assert game.is_vip(game.axis)
    assert not game.is_vip(game.other)
    assert game.is_vip(game.axis)  # Who lives keeps it.
    game.axis.health = 0
    assert not game.is_vip(game.axis)  # Only once in a round, and not another one
    game.style.forget(game.axis)  # when the first has left.
    assert not game.is_vip(game.other)
    assert not game.sent
    game.restart()
    assert game.is_vip(game.other)


def test_the_vip_of_the_next_round_is_drawn(monkeypatch: pytest.MonkeyPatch) -> None:
    """Recorded: who was not drawn came first and did not become it."""
    game = _VipGame()
    newcomer = new_peer(3, AXIS)
    newcomer.loadout = newcomer.spawn = None
    game.style._peers[3] = newcomer  # type: ignore[index]
    counts, draws = [], iter((2, 0, 1))

    def draw(count: int) -> int:
        counts.append(count)
        return next(draws)

    monkeypatch.setattr("hd2server.session.objectives.randrange", draw)
    for first, second in ((game.axis, game.other), (game.other, game.axis)):
        game.restart()
        game.style.draw_vip()
        assert not game.is_vip(first)
        assert game.is_vip(second)
    assert counts == [3, 3]  # Of two defenders: neither the attacker nor who was never here.
    # Who was drawn and has come during the warm-up keeps the others from it too.
    game.restart()
    assert not game.is_vip(game.axis, round_time=0.0)
    game.style.draw_vip()
    assert not game.is_vip(game.other)


@pytest.mark.parametrize(("team", "status"), [(AXIS, DONE), (ALLIES, FAILED)])
def test_the_death_of_the_vip_decides_the_objective(team: int, status: int) -> None:
    game = _VipGame()
    assert game.is_vip(game.axis)
    game.style.died(game.other)
    assert not game.sent
    game.axis.health, game.axis.team = 0, team
    game.style.died(game.axis)
    assert game.sent == [messages.objective(2, status)]
    assert game.points == (0, 4 if status == DONE else 0)


def test_who_only_looks_on_can_be_the_vip() -> None:
    """As in the program of the original: nothing there keeps the two apart."""
    game = _VipGame()
    choice = parse_loadout(CHOICE)
    assert choice is not None
    late = new_peer(3, AXIS)
    late.spawn = None
    chosen = replace(choice, zone=ZONE)
    life = game.style.life(late, AXIS, chosen, AFRICA1.geometry, 31.0)
    assert life is not None and life[0].only_watches and life[0].is_vip


def test_the_vip_through_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with playing(monkeypatch, new_charge()) as (host, anna, bert):
            vip = replace(new_objective(4), type=VIP, vip_uniform_id=_VIP_UNIFORM)
            host._occupation.set_objectives((new_objective(), vip))
            peer = host._peers[bert.number]

            async def live_again() -> None:
                anna.reliable.clear()
                body = int.from_bytes(choice_of(AXIS), "little") | 1 << 5
                await bert.say(for_slot(body.to_bytes(len(CHOICE), "little"), bert.number))
                await anna.until(lambda: peer.health > 0)
                assert peer.loadout is not None and peer.loadout.is_vip
                assert _VIP_UNIFORM in peer.items.values()
                start, points = peer.spawn, host._spawn_points
                assert start is not None and points is not None
                spawned = messages.respawned(
                    bert.number, start, peer.loadout, peer.first_object, points.geometry
                )
                await anna.until(lambda: spawned in anna.reliable)

            peer.health = 0
            await live_again()
            await bert.say(fall_report(bert.number, 1000))
            await anna.until(lambda: messages.objective(2, DONE) in anna.reliable)
            assert peer.score == Score(points=-1, deaths=1)
            # The start of a round draws: here only Bert defends.
            peer.health = 0
            host._occupation.clear()
            host._occupation._vip = anna.number  # type: ignore[attr-defined]
            host.rounds._start_round(host.rounds.started_at or 0.0)
            assert host._occupation._vip == bert.number  # type: ignore[attr-defined]
            await live_again()
            host.release(peer.dpnid)
            assert host._occupation._vip is None  # type: ignore[attr-defined]

    run_exchange(exchange)


def test_a_drawn_player_who_changes_sides_frees_the_place() -> None:
    game = _VipGame()
    game.style._vip = game.axis.number
    assert not game.is_vip(game.other)
    choice = parse_loadout(CHOICE)
    assert choice is not None
    attacker = replace(choice, side=ALLIES)
    assert game.style._as_vip(game.axis, attacker, is_warm_up=False) is attacker
    assert game.is_vip(game.other)


def test_a_zone_is_taken_after_its_full_time() -> None:
    game = _Game(new_objective(2), new_objective(2), area=new_area(1))
    game.allied.position = (0.0, 0.0, 0.0)
    assert not game.play(4)
    assert not game.sent  # Too early.
    game.play(2)
    taking = world.zones_changed([(ZoneNews.TAKING, Zone(ZONE, AXIS, new_area(1)))])
    assert game.sent == [taking]
    game.allied.position = FAR
    game.play(1)
    assert game.sent[1] == world.zones_changed([(ZoneNews.STOPPED, Zone(ZONE, AXIS, new_area(1)))])
    game.allied.position = (0.0, 0.0, 0.0)
    game.play(15)
    assert len(game.sent) == 3
    game.play(2)
    taken = world.zones_changed([(ZoneNews.OWNER, Zone(ZONE, ALLIES, new_area(1)))])
    assert game.sent[3:] == [taken, messages.objective(1, DONE)]
    assert game.allied.score.points == 2  # And nothing for the zone itself.
    game.allied.position, game.axis.position = FAR, (0.0, 0.0, 0.0)
    assert not game.play(20)
    assert len(game.sent) == 5  # Nobody takes it back.


@pytest.mark.parametrize(("is_defended", "expected"), [(True, 0), (False, 1)])
def test_its_owner_keeps_a_zone_by_being_there(is_defended: bool, expected: int) -> None:
    game = _Game(new_objective(), area=new_area(1, is_defended=is_defended))
    game.allied.position = game.axis.position = (0.0, 0.0, 0.0)
    game.play(7)
    assert len(game.sent) == expected


def test_a_zone_without_defence_is_taken_with_only_its_owner_there() -> None:
    game = _Game(new_objective(), area=new_area(1, is_defended=False))
    game.allied.position = game.axis.position = (0.0, 0.0, 0.0)
    game.play(7)
    game.allied.position = FAR
    game.play(16)
    assert game.sent[-1] == messages.objective(1, DONE)


def test_warm_up_counts_and_a_new_map_begins_anew() -> None:
    async def exchange() -> None:
        async with hosting(style=Style.OBJECTIVES) as host:
            host.set_map(SETTINGS, AFRICA1, objectives=(new_objective(), new_objective()))
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            loadout = host._peers[0].loadout
            assert loadout is not None
            both = new_objective(side=loadout.side), new_objective()
            host._occupation.set_objectives(both)
            # Recorded: what is reached in the warm-up is done and paid when the round begins.
            host._occupation.set_objective(1, DONE)
            host.rounds._start_round(0.0)
            score = host._peers[0].score
            assert score.points == 3
            assert host._occupation._statuses == [DONE, OPEN]  # type: ignore[attr-defined]
            await anna.wait_for(10)
            anna.reliable.clear()
            host._occupation.clear()
            host.rounds._move_players(0.0, SETTINGS)
            assert host._peers[0].score.points == 0
            await anna.wait_for(10, 2)
            kinds = [subtype_of(body) for body in anna.reliable]
            after = [kind for kind in kinds[kinds.index(6) :] if kind is not None]
            assert after[:5] == [6, 20, 12, 10, 10]

    run_exchange(exchange)


def test_who_joins_late_looks_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seen on the original with a real client."""

    async def exchange() -> None:
        async with playing(monkeypatch, new_charge()) as (host, anna, _):
            host._occupation.set_objective(1, DONE)
            for number, seconds, side in ((2, 29.0, AXIS), (3, 31.0, ALLIES)):
                monkeypatch.setattr(host.rounds, "time", lambda now, seconds=seconds: seconds)
                for peer in host._peers.values():
                    peer.position = FAR  # The only start place of the side is free.
                late = ScriptedClient(host, "Late", 1100 + number)
                await late.load()
                roster = int.from_bytes(late.reliable[-1], "little")
                # Before the end mark: the first objective is done, the second is not.
                assert roster >> roster.bit_length() - 5 - 8 == 19 << 8 | 1
                await late.choose(side)
                # Without a place chosen on the map nobody starts, though there is only one.
                await late.say(for_slot(CHOICE, number))
                await late.wait_for(15)
                assert late.reliable[-1] == messages.no_start(number, first=True)
                await late.say(for_slot(choice_of(side), number))
                await late.until(lambda n=number: host._peers[n].in_game)  # type: ignore[misc]
            in_time, looks_on = host._peers[2], host._peers[3]
            assert in_time.health and not looks_on.health
            assert in_time.loadout is not None and not in_time.loadout.only_watches
            assert looks_on.loadout is not None and looks_on.loadout.only_watches
            assert not host._occupation._is_beaten(ALLIES)  # type: ignore[attr-defined]
            host._peers[anna.number].health = 0
            assert host._occupation._is_beaten(ALLIES)  # type: ignore[attr-defined]
            host.rounds._restart_map(0.0)
            assert not looks_on.loadout.only_watches
            await late.until(lambda: 7 in map(subtype_of, late.reliable))
            again = int.from_bytes(choice_of(ALLIES, flags=1), "little") | 1 << 5
            await late.say(for_slot(again.to_bytes(len(CHOICE), "little"), 3))
            # Also a client that asks to look on gets a soldier: that is not its choice.
            await late.until(lambda: looks_on.health > 0)
            assert not looks_on.loadout.only_watches

    run_exchange(exchange)


def test_clock_of_a_round_that_is_over_comes_after_the_objectives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def exchange() -> None:
        async with playing(monkeypatch, new_charge()) as (host, _, bert):
            host._peers[bert.number].health = 0
            await bert.wait_for(13)
            assert [subtype_of(body) for body in bert.reliable][-4:] == [10, 10, 8, 13]

    run_exchange(exchange)
