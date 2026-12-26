"""The objectives style. The rules, bytes and points are those of the original (2026-12-24)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import replace

import pytest

from client_messages import fall_report
from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, MapModels, Place, load_map
from hd2server.gamefiles.map_bombs import ANIMATION, MapBomb, Part
from hd2server.gamefiles.map_objects import Start, ZoneArea, load_objects
from hd2server.gamefiles.maplist import VIP, Objective
from hd2server.session import charges, messages, reports, rounds, world
from hd2server.session import host as gs
from hd2server.session.loadout import _NAME_BIT, parse_loadout
from hd2server.session.maps import AFRICA1, playable, quantize_angle
from hd2server.session.messages import ALLIES, AXIS, Score
from hd2server.session.mission import (
    DONE,
    FAILED,
    OPEN,
    Carrying,
    Effect,
    Mission,
    Nearing,
    Pass,
    Program,
    SavedValue,
    SaveValue,
    SetCharge,
    SetObjective,
    SetOff,
    StateWatch,
    Wait,
    effects_of,
)
from hd2server.session.objectives import Objectives
from hd2server.session.occupation import Occupation
from hd2server.session.peer import Peer
from hd2server.session.script_runs import ScriptRuns
from hd2server.session.settings import Style
from hd2server.session.snapshot import Vector
from hd2server.session.solids import Solids
from hd2server.session.world import (
    FIRST_ENTITY,
    Charge,
    ChargeState,
    Delivery,
    Ground,
    Gun,
    Photo,
    Zone,
    ZoneNews,
)
from scripted_players import (
    CHOICE,
    SETTINGS,
    ScriptedClient,
    bits_of,
    for_slot,
    hits_seen,
    hosting,
    run_exchange,
    subtype_of,
)

_NO_TURN = (0.0, 0.0, 0.0, 1.0)
_FAR = (500.0, 0.0, 500.0)
_ZONE, _CHARGE, _TARGET = 200, 210, 211
_CHARGE_ITEM = 60  # Something that the recorded equipment has.


def _objective(value: int = 3, side: int = ALLIES) -> Objective:
    return Objective(None, 1, 2, value, None, side)


def _area(objective: int | None, owner: int = AXIS, *, is_defended: bool = True) -> ZoneArea:
    place = Place((0.0, 0.0, 0.0), _NO_TURN, (10.0, 10.0, 10.0))
    return ZoneArea("zone", 0, False, owner, 15, place, (), objective, is_defended)


def _passes(host: gs.GameSessionHost, number: int) -> None:
    """Let the scripts go on for so many tenths of a second."""
    for _ in range(number):
        host._fight.charges.runs.go_through()


def _peer(number: int, side: int, position: Vector = _FAR) -> Peer:
    loadout = parse_loadout(CHOICE)
    assert loadout is not None
    peer = Peer(number, 1000 + number, b"Test", "127.0.0.1", 0.0, health=585, position=position)
    peer.loadout, peer.team = replace(loadout, side=side), side
    peer.has_soldier = True
    peer.spawn = messages.Spawn(0, 0, 0, 0)
    return peer


class _Game:
    """One Axis and one Allied player; the time goes on in tenths of a second."""

    def __init__(self, *objectives: Objective, area: ZoneArea | None = None) -> None:
        self.axis, self.allied = _peer(0, AXIS), _peer(1, ALLIES)
        self.sent: list[bytes] = []
        self.style = Objectives({0: self.axis, 1: self.allied}, self.sent.append)
        zone = Zone(_ZONE, AXIS, area or _area(None))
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
    assert reports.parse_reports(defusing, 1) == (reports.Defusing(48),)
    assert reports.parse_reports(defusing, 2) == ()


def test_an_objective_pays_its_side_and_who_lives_of_it() -> None:
    game = _Game(_objective(3), _objective(5))
    dead = _peer(2, ALLIES)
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
    game = _Game(_objective(), _objective())
    for number in (1, 2):
        game.style.set_objective(number, DONE)
    assert game.play(2)
    assert game.style.end_round() == ALLIES
    assert game.points == (0, 6)
    sides = game.style.side_scores
    assert sides is not None and sides.wins == (0, 1)


def test_a_side_without_the_living_loses() -> None:
    """Recorded: 1 for the kill, 2 more, and both objectives; then the same for the Axis."""
    game = _Game(_objective(), _objective())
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
    game = _Game(_objective(3, AXIS), _objective(4, AXIS))
    game.style.set_objective(1, DONE)
    assert game.style.end_round() == ALLIES
    assert game.points == (3, 4)
    game.style.set_objective(2, DONE)  # Too late.
    assert game.sent[-1] == messages.objective(2, FAILED)


def test_time_is_with_the_attackers_if_nobody_prevents() -> None:
    game = _Game(_objective())
    game.axis.loadout = None  # Only looks on.
    game.axis.has_soldier = False
    assert not game.play(2)
    assert game.style.end_round() == ALLIES
    assert game.points == (0, 5)


def test_the_axis_win_if_nobody_lives() -> None:
    game = _Game(_objective())
    game.axis.health = game.allied.health = 0
    assert game.play(2)
    assert game.style.end_round() == AXIS
    assert game.points == (3, 0)


def test_who_had_no_life_in_this_round_is_not_beaten() -> None:
    """Recorded: with one side still without a life the second round went on."""
    game = _Game(_objective())
    game.axis.health = 0
    game.axis.begin_round(new_map=False)
    game.axis.awaits_round = False  # The round has started.
    assert not game.play(2)
    game.axis.has_soldier = True
    assert game.play(2)


def test_a_dead_friend_costs_the_side_nothing() -> None:
    game = _Game(_objective())
    friend = _peer(2, ALLIES)
    game.style.count_death(game.allied, friend)
    game.style.count_death(game.allied, game.allied)
    game.style.count_death(None, game.allied)
    assert game.points == (0, 0)
    assert game.style.scores == (Score(), Score(-10, 0, 3))


def test_a_new_map_begins_without_points() -> None:
    game = _Game(_objective())
    game.style.set_objective(1, DONE)
    game.style.begin_map()
    assert game.points == (0, 0)


_VIP_UNIFORM = 146


class _VipGame(_Game):
    """The second objective is the life of an Axis player; everybody starts again and again."""

    def __init__(self) -> None:
        ways = tuple(Start((10.0 * x, 0.0, 0.0), 0.0) for x in range(9))
        vip = replace(_objective(4), type=VIP, vip_uniform_id=_VIP_UNIFORM)
        super().__init__(_objective(3), vip, area=replace(_area(None), starts=ways))
        self.other = _peer(2, AXIS)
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
    newcomer = _peer(3, AXIS)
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
    late = _peer(3, AXIS)
    late.spawn = None
    chosen = replace(choice, zone=_ZONE)
    life = game.style.life(late, AXIS, chosen, AFRICA1.geometry, 31.0)
    assert life is not None and life[0].only_watches and life[0].is_vip


def test_the_vip_through_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with _playing(monkeypatch, _charge()) as (host, anna, bert):
            vip = replace(_objective(4), type=VIP, vip_uniform_id=_VIP_UNIFORM)
            host._occupation.set_objectives((_objective(), vip))
            peer = host._peers[bert.number]

            async def live_again() -> None:
                anna.reliable.clear()
                body = int.from_bytes(_choice(AXIS), "little") | 1 << 5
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
    game = _Game(_objective(2), _objective(2), area=_area(1))
    game.allied.position = (0.0, 0.0, 0.0)
    assert not game.play(4)
    assert not game.sent  # Too early.
    game.play(2)
    taking = world.zones_changed([(ZoneNews.TAKING, Zone(_ZONE, AXIS, _area(1)))])
    assert game.sent == [taking]
    game.allied.position = _FAR
    game.play(1)
    assert game.sent[1] == world.zones_changed([(ZoneNews.STOPPED, Zone(_ZONE, AXIS, _area(1)))])
    game.allied.position = (0.0, 0.0, 0.0)
    game.play(15)
    assert len(game.sent) == 3
    game.play(2)
    taken = world.zones_changed([(ZoneNews.OWNER, Zone(_ZONE, ALLIES, _area(1)))])
    assert game.sent[3:] == [taken, messages.objective(1, DONE)]
    assert game.allied.score.points == 2  # And nothing for the zone itself.
    game.allied.position, game.axis.position = _FAR, (0.0, 0.0, 0.0)
    assert not game.play(20)
    assert len(game.sent) == 5  # Nobody takes it back.


@pytest.mark.parametrize(("is_defended", "expected"), [(True, 0), (False, 1)])
def test_its_owner_keeps_a_zone_by_being_there(is_defended: bool, expected: int) -> None:
    game = _Game(_objective(), area=_area(1, is_defended=is_defended))
    game.allied.position = game.axis.position = (0.0, 0.0, 0.0)
    game.play(7)
    assert len(game.sent) == expected


def test_a_zone_without_defence_is_taken_with_only_its_owner_there() -> None:
    game = _Game(_objective(), area=_area(1, is_defended=False))
    game.allied.position = game.axis.position = (0.0, 0.0, 0.0)
    game.play(7)
    game.allied.position = _FAR
    game.play(16)
    assert game.sent[-1] == messages.objective(1, DONE)


def test_warm_up_counts_and_a_new_map_begins_anew() -> None:
    async def exchange() -> None:
        async with hosting(style=Style.OBJECTIVES) as host:
            host.set_map(SETTINGS, AFRICA1, objectives=(_objective(), _objective()))
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            loadout = host._peers[0].loadout
            assert loadout is not None
            both = _objective(side=loadout.side), _objective()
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


def _choice(side: int, flags: int = 0) -> bytes:
    """The recorded equipment with the start zone that the player chose on the map."""
    loadout = parse_loadout(CHOICE)
    assert loadout is not None
    zone_bit = _NAME_BIT + 8 * (len(loadout.preset) + 1) + 1 + 8
    value = int.from_bytes(CHOICE, "little") & ~(4095 << zone_bit)
    return (value | (_ZONE + side | flags << 10) << zone_bit).to_bytes(len(CHOICE), "little")


def _start(side: int) -> Start:
    return Start((100.0, 0.0, 50.0 * side), 1.0 + side)


def _points(charge: Charge) -> gs.SpawnPoints:
    """A charge beside something that is destroyed for the first objective."""
    zones = tuple(
        Zone(_ZONE + side, side, replace(_area(None, side), starts=(_start(side),)))
        for side in (AXIS, ALLIES)
    )
    part = Part((Place((0, 0, 0), _NO_TURN, (1, 1, 1)),), (-1, -1, -1), (1, 1, 1), in_metres=False)
    target = MapBomb(_TARGET - FIRST_ENTITY, ANIMATION, (0.0, 0.0, 0.0), 500, 0, 0, (part,))
    things = (*AFRICA1.world.things, *zones, charge)
    hidden = SetCharge(_CHARGE, ChargeState.HIDDEN)
    return replace(
        AFRICA1,
        spawns=(),
        world=replace(AFRICA1.world, things=things, wires=2),
        bombs=(target,),
        mission=Mission(
            {_TARGET: (hidden, SetObjective(1, DONE))},
            (StateWatch(_CHARGE, ChargeState.FREE, False, (SetObjective(2, DONE),)),),
        ),
    )


def _charge(state: ChargeState = ChargeState.FREE) -> Charge:
    return Charge(_CHARGE, (2.0, 0.0, 0.0), _CHARGE_ITEM, 0.1, 8000, 15, state)


@asynccontextmanager
async def _playing(
    monkeypatch: pytest.MonkeyPatch, charge: Charge
) -> AsyncIterator[tuple[gs.GameSessionHost, ScriptedClient, ScriptedClient]]:
    monkeypatch.setattr(charges, "_WORK_TIMES", {reports.LAY_CHARGE: 0.1, reports.DEFUSE: 0.1})
    monkeypatch.setattr("hd2server.session.objectives.CHECK_INTERVAL", 0.05)
    monkeypatch.setattr(Occupation, "pause", 0.2)
    monkeypatch.setattr(rounds, "_RESTART_WARM_UP", 0.2)
    async with hosting(style=Style.OBJECTIVES) as host:
        objectives = (_objective(), _objective())
        host.set_map(SETTINGS, _points(charge), objectives=objectives)
        players = []
        for name, side in (("Anna", ALLIES), ("Bert", AXIS)):
            client = ScriptedClient(host, name, 1001 + side)
            await client.load()
            await client.choose(side)
            await client.say(for_slot(_choice(side), client.number))
            await client.until(lambda c=client: host._peers[c.number].in_game)  # type: ignore[misc]
            players.append(client)
        yield host, players[0], players[1]


def test_a_laid_charge_destroys_its_target(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exchange() -> None:
        async with _playing(monkeypatch, _charge()) as (host, anna, bert):
            peer = host._peers[anna.number]
            before = [n for n, item in peer.items.items() if item == _CHARGE_ITEM]
            work = messages.acted(anna.number, reports.LAY_CHARGE, _CHARGE, 0)
            await anna.say(work)
            await bert.until(lambda: messages.objective(1, DONE) in bert.reliable)
            assert [body for body in bert.reliable if body in _news(work, anna, before[-1])] == (
                _news(work, anna, before[-1])
            )
            assert before[-1] not in peer.items
            assert peer.spawn is not None and peer.spawn.heading == quantize_angle(1.0 + ALLIES)
            assert (peer.score.points, host.zone_points) == (3, (0, 3))
            late = ScriptedClient(host, "Late", 1009)
            await late.load()
            points = host._spawn_points
            assert points is not None
            now = host._fight.charges.now(points.world).things[-1]
            assert isinstance(now, Charge) and now.state is ChargeState.HIDDEN
            await anna.say(work)  # There is no room for another one.
            await anna.settle()
            await bert.until(lambda: bert.reliable.count(work) == 2)
            host._peers[bert.number].health = 0
            await bert.wait_for(13)
            assert host.zone_points == (0, 8)
            peer.protected_until = 0.0
            await anna.say(fall_report(anna.number, 1000))  # Deaths still count, as recorded.
            await bert.until(lambda: peer.health == 0)
            assert peer.score == Score(points=7, deaths=1)
            await bert.wait_for(12)  # After the restart everything is to be done again.
            await bert.until(lambda: messages.objective(2, 0) in bert.reliable)
            assert messages.objective(1, 0) in bert.reliable
            ground = Ground(2, (), AFRICA1.geometry, wires=2)
            assert messages.round_restart(ground) in bert.reliable
            now = host._fight.charges.now(points.world).things[-1]
            assert isinstance(now, Charge) and now.state is ChargeState.FREE
            await bert.wait_for(11)
            assert host.zone_points == (0, 8) and peer.score.points == 7

    run_exchange(exchange)


def _news(work: bytes, client: ScriptedClient, number: int) -> list[bytes]:
    return [
        work,
        world.charge_laid(_CHARGE, client.number, number),
        world.charge_explodes(_CHARGE),
        messages.destroyed(_TARGET),
        world.charge_state(_CHARGE, ChargeState.HIDDEN),
        messages.objective(1, DONE),
    ]


def test_a_charge_is_taken_away(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exchange() -> None:
        async with _playing(monkeypatch, _charge(ChargeState.LAID)) as (_, anna, bert):
            # Both sides can do it, and it always counts for the side of the objective.
            await bert.say(messages.acted(bert.number, reports.DEFUSE, _CHARGE, 0))
            await anna.until(lambda: messages.objective(2, DONE) in anna.reliable)
            assert world.charge_taken_away(_CHARGE) in anna.reliable

    run_exchange(exchange)


def test_who_joins_late_looks_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seen on the original with a real client."""

    async def exchange() -> None:
        async with _playing(monkeypatch, _charge()) as (host, anna, _):
            host._occupation.set_objective(1, DONE)
            for number, seconds, side in ((2, 29.0, AXIS), (3, 31.0, ALLIES)):
                monkeypatch.setattr(host.rounds, "time", lambda now, seconds=seconds: seconds)
                for peer in host._peers.values():
                    peer.position = _FAR  # The only start place of the side is free.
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
                await late.say(for_slot(_choice(side), number))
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
            again = int.from_bytes(_choice(ALLIES, flags=1), "little") | 1 << 5
            await late.say(for_slot(again.to_bytes(len(CHOICE), "little"), 3))
            # Also a client that asks to look on gets a soldier: that is not its choice.
            await late.until(lambda: looks_on.health > 0)
            assert not looks_on.loadout.only_watches

    run_exchange(exchange)


@pytest.mark.parametrize("reason", ["dead", "nothing", "other work", "other life"])
def test_interrupted_work_lays_nothing(monkeypatch: pytest.MonkeyPatch, reason: str) -> None:
    async def exchange() -> None:
        async with _playing(monkeypatch, _charge()) as (host, anna, _):
            peer = host._peers[anna.number]
            if reason == "nothing":
                peer.items = {n: i for n, i in peer.items.items() if i != _CHARGE_ITEM}
            work = messages.acted(anna.number, reports.LAY_CHARGE, _CHARGE, 0)
            await anna.say(work)
            await anna.until(lambda: work in anna.reliable)
            if reason == "dead":
                peer.health = 0
            elif reason == "other life":
                peer.spawn = messages.Spawn(1, 1, 1, 1)
            elif reason == "other work":
                host._fight.charges.work(peer, reports.DEFUSE, _CHARGE)
            await anna.until(lambda: not host._fight.charges._working)
            assert not any(body[:2] == b"\x4d\x1a" and len(body) == 6 for body in anna.reliable)
            points = host._spawn_points
            assert points is not None
            now = host._fight.charges.now(points.world).things[-1]
            assert isinstance(now, Charge) and now.state is ChargeState.FREE

    run_exchange(exchange)


def test_a_restart_and_leaving_stop_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exchange() -> None:
        async with _playing(monkeypatch, _charge()) as (host, anna, bert):
            work = messages.acted(anna.number, reports.LAY_CHARGE, _CHARGE, 0)
            await anna.say(work)
            await bert.until(lambda: work in bert.reliable)
            host._fight.clear()
            assert not host._fight.charges._working
            host._fight.charges.work(host._peers[anna.number], reports.LAY_CHARGE, _CHARGE)
            host._fight.forget(host._peers[anna.number])
            assert not host._fight.charges._working
            assert not host._fight.charges.work(host._peers[0], reports.GET_IN, _CHARGE)
            assert not host._fight.charges.work(host._peers[0], reports.LAY_CHARGE, _TARGET)

    run_exchange(exchange)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize("directory", ["czech1_obj", "africa1_obj", "africa3_obj", "africa4_obj"])
def test_charges_of_real_maps_destroy_what_their_scripts_hide(directory: str) -> None:
    """Each charge reaches what belongs to it, and only a radio has nothing to say about its charge."""

    async def exchange() -> None:
        with GameFiles(GAME_DIR) as files:
            models = MapModels(files, directory)
            points, walls = playable(load_objects(models), directory), load_map(models)
        async with hosting(style=Style.OBJECTIVES) as host:
            host.set_map(SETTINGS, points, walls=walls)
            for charge in points.world.things:
                if not isinstance(charge, Charge):
                    continue
                host._fight.clear()
                blast = charges.Explosive(charge.power, charge.radius)
                host._fight.explode(charge.position, blast, _peer(0, ALLIES))
                used = host._fight.used
                assert len(used) == 1 or directory == "africa1_obj"  # The tanks stand together.
                effects = tuple(effects_of(points.mission.deaths[entity] for entity in used))
                hidden = {e.entity for e in effects if isinstance(e, SetCharge)}
                assert charge.entity in hidden or effects == (SetObjective(2, DONE),)

    run_exchange(exchange)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize(
    ("directory", "tanks", "number", "later"),  # In tenths of a second.
    [
        ("africa1_obj", ("m_nadrz", "m_nadrz2", "m_nadrz3", "m_nadrz4", "m_nadrz5"), 1, 8),
        ("arctic3_obj", ("m_nadrz_", "m_nadrz_2", "m_nadrz_3", "m_nadrz_4"), 3, 11),
    ],
)
def test_the_last_tank_reaches_the_objective(
    directory: str, tanks: tuple[str, ...], number: int, later: int
) -> None:
    """The script of each sends a signal to another one, which looks at all; as recorded."""

    async def exchange() -> None:
        with GameFiles(GAME_DIR) as files:
            objects = load_objects(MapModels(files, directory))
        names = [actor.name.lower() for actor in objects.actors]
        entities = [FIRST_ENTITY + names.index(tank) for tank in tanks]
        async with hosting(style=Style.OBJECTIVES) as host:
            host.set_map(SETTINGS, playable(objects, directory))
            host._occupation.set_objectives([_objective()] * 4)
            by, scripts = _peer(0, ALLIES), host._fight.charges
            statuses = host._occupation._statuses  # type: ignore[attr-defined]
            for _ in range(2):
                scripts.clear()
                statuses[:] = [0] * 4
                for entity in entities:
                    scripts.thing_destroyed(entity, by)
                    scripts.thing_destroyed(entity, by)
                    _passes(host, later - 1)
                    assert statuses[number - 1] == 0
                    _passes(host, 1)
                assert statuses[number - 1] == DONE

    run_exchange(exchange)


def _done_with(mission: Mission, *things: Delivery | Photo) -> gs.SpawnPoints:
    points = _points(_charge())
    here = replace(points.world, things=(*points.world.things[:-1], *things))
    return replace(points, world=here, mission=mission, bombs=())


_PLACE, _CAMERA, _PAPERS = 212, 229, 239


@pytest.mark.parametrize("dies", [False, True])
def test_a_photograph(monkeypatch: pytest.MonkeyPatch, dies: bool) -> None:
    """As recorded on Czech3: either side can take it, nobody sees who has no camera."""
    watch = StateWatch(_PLACE, 0, True, (SetObjective(2, DONE),))

    async def exchange() -> None:
        async with _playing(monkeypatch, _charge()) as (host, anna, bert):
            points = _done_with(Mission(watches=(watch,)), Photo(_PLACE))
            host.set_map(SETTINGS, points, objectives=(_objective(), _objective()))
            peer, scripts = host._peers[bert.number], host._fight.charges
            monkeypatch.setitem(charges._WORK_TIMES, reports.USE, 0.1)
            assert scripts.act(peer, reports.USE, _PLACE) and not scripts._working
            peer.items[500] = _CAMERA
            work = messages.acted(bert.number, reports.USE, _PLACE, 0)
            assert scripts.act(peer, reports.USE, _PLACE)
            assert scripts._working
            peer.health = 0 if dies else 585
            await anna.until(lambda: work in anna.reliable and not scripts._working)
            _passes(host, 5)
            if not dies:
                await anna.until(lambda: messages.objective(2, DONE) in anna.reliable)
            await anna.settle()
            assert (messages.objective(2, DONE) in anna.reliable) is not dies
            assert _CAMERA in peer.items.values()

    run_exchange(exchange)


def test_something_is_brought(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Burma2: with the item and of the right side, from any distance, and again."""
    watch = StateWatch(_PLACE, 2, False, (SetObjective(1, DONE),))

    async def exchange() -> None:
        async with _playing(monkeypatch, _charge()) as (host, anna, bert):
            points = _done_with(Mission(watches=(watch,)), Delivery(_PLACE, _PAPERS, ALLIES))
            host.set_map(SETTINGS, points, objectives=(_objective(), _objective()))
            allied, axis = host._peers[anna.number], host._peers[bert.number]
            scripts, done = host._fight.charges, messages.objective(1, DONE)
            axis.items[500] = _PAPERS
            for peer in (allied, axis):
                assert scripts.act(peer, reports.USE, _PLACE)
            shown = [messages.acted(p.number, reports.USE, _PLACE, 0) for p in (allied, axis)]
            await anna.until(lambda: anna.reliable[-2:] == shown)
            allied.items[501] = _PAPERS
            for _ in range(2):
                assert scripts.act(allied, reports.USE, _PLACE)
            brought = messages.delivered(_PLACE, anna.number, reports.USE, 0)
            await anna.until(lambda: anna.reliable.count(brought) == 2)
            _passes(host, 10)
            await anna.until(lambda: done in anna.reliable)
            assert anna.reliable.count(done) == 1
            assert not scripts.act(allied, reports.LAY_CHARGE, _PLACE)

    run_exchange(exchange)
    # Of the original server, Burma2, 2026-12-25.
    assert messages.delivered(47, 1, 3, 0).hex() == "ed055b0063780100c013"


def test_documents_are_carried_to_a_place(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Burma1: the Allies have them, then somebody is near with them."""
    papers = 254
    mission = Mission(
        carrying=(
            Carrying(ALLIES, papers, (SetObjective(1, DONE), SaveValue(10, 1))),
            Carrying(ALLIES, papers, (SetObjective(2, DONE),), (50.0, 0.0, 0.0), 30.0, 10),
        ),
        values={10: 0},
    )

    async def exchange() -> None:
        async with _playing(monkeypatch, _charge()) as (host, anna, bert):
            host.set_map(SETTINGS, _done_with(mission), objectives=(_objective(),) * 3)
            allied, axis = host._peers[anna.number], host._peers[bert.number]
            occupation = host._occupation
            seen: list[list[int]] = []

            def look() -> None:
                _passes(host, 5)
                seen.append(occupation._statuses[:2])  # type: ignore[attr-defined]

            axis.items[500], axis.position = papers, (50.0, 0.0, 0.0)
            look()
            del axis.items[500]
            allied.items[500], allied.position = papers, (81.0, 0.0, 0.0)
            allied.health = 1
            look()
            allied.position, allied.health = (79.0, 0.0, 0.0), 0
            look()
            allied.health = 1
            look()
            assert seen == [[OPEN, OPEN], [DONE, OPEN], [DONE, OPEN], [DONE, DONE]]

    run_exchange(exchange)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_a_script_destroys_a_thing() -> None:
    """The transformer of Arctic3, when its charge explodes; who joins later knows it too."""

    async def exchange() -> None:
        with GameFiles(GAME_DIR) as files:
            points = playable(load_objects(MapModels(files, "arctic3_obj")), "arctic3_obj")
        async with hosting(style=Style.OBJECTIVES) as host:
            host.set_map(SETTINGS, points)
            sent: list[bytes] = []
            host._fight.broadcast = sent.append  # type: ignore[assignment]
            charge = host._fight.charges._charges[63]
            for _ in range(2):  # Also in the next round, but only once in each.
                host._fight.clear()
                sent.clear()
                (thing,) = [it for it in host._fight.targets if it.bomb.index + FIRST_ENTITY == 68]
                x, y, z = thing.bomb.parts[0].middle
                ray = (x - 20, y, z), (1.0, 0.0, 0.0), 40.0
                solids = Solids(None, [thing])
                assert solids.struck(*ray)
                assert solids.first_surface(*ray)
                for _ in range(2):
                    host._fight.charges._change(charge, ChargeState.EXPLODED, _peer(0, AXIS))
                    _passes(host, 10)
                assert sent.count(messages.destroyed(68)) == 1
                assert 68 in host._fight.used
                assert thing.is_gone
                assert not solids.struck(*ray)
                assert solids.first_surface(*ray) is None

    run_exchange(exchange)


def test_clock_of_a_round_that_is_over_comes_after_the_objectives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def exchange() -> None:
        async with _playing(monkeypatch, _charge()) as (host, _, bert):
            host._peers[bert.number].health = 0
            await bert.wait_for(13)
            assert [subtype_of(body) for body in bert.reliable][-4:] == [10, 10, 8, 13]

    run_exchange(exchange)


async def _script_plays(directory: str, exercise: _Exercise) -> None:
    with GameFiles(GAME_DIR, sabre=True) as files:
        objects = load_objects(MapModels(files, directory))
    names = [actor.name.lower() for actor in objects.actors]
    async with hosting(style=Style.OBJECTIVES) as host:
        host.set_map(SETTINGS, playable(objects, directory))
        host._occupation.set_objectives([_objective()] * 3)
        sent: list[bytes] = []
        host._fight.broadcast = sent.append  # type: ignore[assignment]
        await exercise(host, sent, lambda name: FIRST_ENTITY + names.index(name))


type _Exercise = Callable[
    [gs.GameSessionHost, list[bytes], Callable[[str], int]], Coroutine[None, None, None]
]
_SABRE = pytest.mark.skipif(
    not (GAME_DIR / "SabreSquadron.dta").exists(), reason="no Sabre Squadron"
)


@_SABRE
def test_a_script_blows_up_a_gun() -> None:
    """Alps3, as recorded on 2026-12-25: two explosions, one after the other, then the gun."""

    async def exercise(
        host: gs.GameSessionHost, sent: list[bytes], entity: Callable[[str], int]
    ) -> None:
        scripts, gun = host._fight.charges, entity("la_pak_")
        blasts = [world.blast_goes_off(entity(name)) for name in ("dummy_expl_02", "dummy_expl01")]
        points = host._spawn_points
        assert points is not None

        def gun_now() -> Gun:
            things = scripts.now(points.world).things
            return next(t for t in things if isinstance(t, Gun) and t.entity == gun)

        charge = scripts._charges[entity("w_explosive_02")]
        for is_stopped in (False, True):
            sent.clear()
            _passes(host, 4)
            scripts._change(charge, ChargeState.EXPLODED, _peer(0, AXIS))
            _passes(host, 1)
            assert not sent
            _passes(host, 1)
            assert blasts[0] in sent and messages.destroyed(entity("bedny")) in sent
            _passes(host, 2)
            assert blasts[1] not in sent
            if is_stopped:
                host._fight.clear()  # The next round has begun meanwhile.
            _passes(host, 1)
            assert (blasts[1] in sent) is not is_stopped
            _passes(host, 1)
            assert (sent[-1] == world.gun_destroyed(gun)) is not is_stopped
            assert gun_now().is_destroyed is not is_stopped
            host._fight.clear()
            assert not gun_now().is_destroyed

    run_exchange(lambda: _script_plays("alps3_obj", exercise))


@_SABRE
@pytest.mark.parametrize("has_passed", [False, True])
def test_a_tank_reaches_places_or_is_lost(has_passed: bool) -> None:
    """Alps3, as recorded on 2026-12-25; the tank can still be lost at the end."""

    async def exercise(
        host: gs.GameSessionHost, sent: list[bytes], entity: Callable[[str], int]
    ) -> None:
        tank = entity("panzer")
        statuses = host._occupation._statuses  # type: ignore[attr-defined]
        points = host._spawn_points
        assert points is not None
        first = host._vehicles._cars[tank]
        for _ in range(2):
            host._fight.clear()
            host._vehicles.clear()
            cars = host._vehicles._cars
            statuses[:] = [OPEN] * 3
            _passes(host, 5)
            assert statuses == [OPEN] * 3
            if has_passed:
                near, end = (n.place for n in sorted(points.mission.nearing, key=_distance_of))
                cars[tank] = replace(first, position=near)
                _passes(host, 10)
                assert statuses == [OPEN, DONE, OPEN]
                cars[tank] = replace(first, position=end)
                _passes(host, 10)
                assert statuses == [OPEN, DONE, DONE]
            host._fight.wrecks._wreck(cars[tank], None)
            if not has_passed:
                # As recorded: 0.4 s from the first one to the second, 0.2 s to the third.
                for passes, failed in ((7, 0), (1, 1), (3, 1), (1, 2), (1, 2), (1, 3)):
                    _passes(host, passes)
                    assert statuses == [FAILED] * failed + [OPEN] * (3 - failed)
            _passes(host, 20)
            # Recorded too: objective 3, reached at the end, is lost with the tank. That 2 is not
            # comes from the script of the map.
            assert statuses == [FAILED, DONE if has_passed else FAILED, FAILED]

    run_exchange(lambda: _script_plays("alps3_obj", exercise))


def _distance_of(near: Nearing) -> float:
    return near.distance


def test_an_explosion_of_the_map_is_nobodys(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Alps3 on 2026-12-25: a death for everybody near, no point for or from anybody."""

    async def exchange() -> None:
        async with _playing(monkeypatch, _charge()) as (host, anna, bert):
            peers = [host._peers[client.number] for client in (anna, bert)]
            for peer in peers:
                peer.protected_until, peer.position = 0.0, (3.0, 0.0, 0.0)
            before = [replace(peer.score) for peer in peers]
            host._fight.explode((0.0, 1.0, 0.0), charges.Explosive(2500, 15), None)
            await anna.until(lambda: len(hits_seen(anna)) == 2)
            for peer, score in zip(peers, before, strict=True):
                assert not peer.health
                assert peer.score == replace(score, deaths=score.deaths + 1)

    run_exchange(exchange)
    # Health 0, kind 4, no part, slot -1.
    assert bits_of(messages.blown_up(2, 0, messages.NOBODY), 20, 34) == 4 << 10 | 0xFFFF << 18


def test_a_charge_kills_before_the_explosions_of_the_map(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Ardennes1: the kill is that of the player who laid the charge."""
    blast = world.Blast(_PLACE, (2.0, 1.0, 0.0), 2500, 15)
    watch = StateWatch(_CHARGE, ChargeState.EXPLODED, False, (SetOff(_PLACE),))

    async def exchange() -> None:
        async with _playing(monkeypatch, _charge(ChargeState.LAID)) as (host, anna, bert):
            points = _points(_charge(ChargeState.LAID))
            here = replace(points.world, things=(*points.world.things, blast))
            points = replace(points, world=here, mission=Mission(watches=(watch,)), bombs=())
            host.set_map(SETTINGS, points, objectives=(_objective(), _objective()))
            layer, victim = host._peers[anna.number], host._peers[bert.number]
            layer.position, layer.health = _FAR, 585
            victim.position, victim.health, victim.protected_until = (3.0, 0.0, 0.0), 585, 0.0
            sent: list[bytes] = []
            host._fight.broadcast = sent.append  # type: ignore[assignment]
            scripts = host._fight.charges
            scripts._explode(scripts._charges[_CHARGE], layer)
            _passes(host, 5)
            assert sent[1] == messages.blown_up(victim.number, 0, layer.number)
            assert sent[2] == world.blast_goes_off(_PLACE)

    run_exchange(exchange)


def test_scripts_take_their_time() -> None:
    """One thing in a pass, a look every fifth, each wait once; a new event takes over."""
    done: list[tuple[int, Effect]] = []
    waiting = [(SetObjective(1, DONE), Wait(0.2), SetObjective(2, DONE))]
    now = 0

    def due(script: str) -> tuple[Program, None] | None:
        return (waiting.pop(), None) if script == "a" and waiting else None

    runs = ScriptRuns(lambda effect, _: done.append((now, effect)), lambda question: False, due)
    runs.begin(("a", "b"))
    question = SavedValue(1)
    both = Pass((SetObjective(3, DONE), SetObjective(4, DONE)))
    jump = Pass(ends=True)
    runs.start("b", (Pass(), Pass((), question, skip=1), jump, both, jump, both), None)
    for now in range(1, 12):
        if now == 11:
            runs.start("b", (SetObjective(5, DONE),), None)
        runs.go_through()
    assert [(at, effect.number) for at, effect in done if isinstance(effect, SetObjective)] == [
        *((3, 3), (3, 4), (5, 1), (8, 2), (11, 5))
    ]
    # The clock of the server: what it slept through is not made up for.
    done.clear()
    for number, second in enumerate((50.0, 50.05, 50.1, 50.31, 90.0), 1):
        runs.start("a", (SetObjective(number, DONE),) * 9, None)
        runs.advance(second)
    assert [effect.number for _, effect in done if isinstance(effect, SetObjective)] == [
        *(1, 3, 4, 4, 5)
    ]
