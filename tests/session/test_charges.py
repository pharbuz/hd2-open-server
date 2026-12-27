"""What players do for objectives; bytes and order are those of the original (2026-12-24, 2026-12-25)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from client_messages import fall_report
from hd2server.session import charges, messages, reports, world
from hd2server.session import host as gs
from hd2server.session.maps import AFRICA1
from hd2server.session.messages import ALLIES, DONE, Score
from hd2server.session.world import (
    Charge,
    ChargeState,
    Delivery,
    Ground,
    Photo,
    quantize_angle,
)
from objective_games import (
    CHARGE,
    CHARGE_ITEM,
    FAR,
    TARGET,
    charge_map,
    let_pass,
    new_charge,
    new_objective,
    playing,
    with_scripts,
)
from scripted_players import (
    SETTINGS,
    ScriptedClient,
    bits_of,
    hits_seen,
    run_exchange,
)


def _news(work: bytes, client: ScriptedClient, number: int) -> list[bytes]:
    return [
        work,
        world.charge_laid(CHARGE, client.number, number),
        world.charge_explodes(CHARGE),
        messages.destroyed(TARGET),
        world.charge_state(CHARGE, ChargeState.HIDDEN),
        messages.objective(1, DONE),
    ]


def test_a_laid_charge_destroys_its_target(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exchange() -> None:
        async with playing(monkeypatch, new_charge()) as (host, anna, bert):
            peer = host._peers[anna.number]
            before = [n for n, item in peer.items.items() if item == CHARGE_ITEM]
            work = messages.acted(anna.number, reports.LAY_CHARGE, CHARGE, 0)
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


def test_a_charge_is_taken_away(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exchange() -> None:
        async with playing(monkeypatch, new_charge(ChargeState.LAID)) as (_, anna, bert):
            # Both sides can do it, and it always counts for the side of the objective.
            # HD2.exe sends 22, which goes back as it came [CONFIRMED: experiment].
            wish = messages.acted(bert.number, reports.DEFUSE, CHARGE, 22)
            await bert.say(wish)
            await anna.until(lambda: messages.objective(2, DONE) in anna.reliable)
            assert wish in anna.reliable
            await bert.until(lambda: wish in bert.reliable)
            assert world.charge_taken_away(CHARGE) in anna.reliable

    run_exchange(exchange)


@pytest.mark.parametrize("reason", ["dead", "nothing", "other work", "other life"])
def test_interrupted_work_lays_nothing(monkeypatch: pytest.MonkeyPatch, reason: str) -> None:
    async def exchange() -> None:
        async with playing(monkeypatch, new_charge()) as (host, anna, _):
            peer = host._peers[anna.number]
            if reason == "nothing":
                peer.items = {n: i for n, i in peer.items.items() if i != CHARGE_ITEM}
            work = messages.acted(anna.number, reports.LAY_CHARGE, CHARGE, 0)
            await anna.say(work)
            await anna.until(lambda: work in anna.reliable)
            if reason == "dead":
                peer.health = 0
            elif reason == "other life":
                assert peer.spawn is not None and peer.loadout is not None
                peer.begin_life(peer.spawn, peer.position, peer.loadout, 700)  # The same start.
            elif reason == "other work":
                host._fight.charges.work(peer, reports.DEFUSE, CHARGE)
            await anna.until(lambda: not any(one.work for one in host._peers.values()))
            assert not any(body[:2] == b"\x4d\x1a" and len(body) == 6 for body in anna.reliable)
            points = host._spawn_points
            assert points is not None
            now = host._fight.charges.now(points.world).things[-1]
            assert isinstance(now, Charge) and now.state is ChargeState.FREE

    run_exchange(exchange)


def test_a_restart_and_leaving_stop_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exchange() -> None:
        async with playing(monkeypatch, new_charge()) as (host, anna, bert):
            work = messages.acted(anna.number, reports.LAY_CHARGE, CHARGE, 0)
            await anna.say(work)
            await bert.until(lambda: work in bert.reliable)
            host._fight.clear()
            assert not any(one.work for one in host._peers.values())
            host._fight.charges.work(host._peers[anna.number], reports.LAY_CHARGE, CHARGE)
            host._fight.forget(host._peers[anna.number])
            assert not any(one.work for one in host._peers.values())
            assert not host._fight.charges.work(host._peers[0], reports.GET_IN, CHARGE)
            assert not host._fight.charges.work(host._peers[0], reports.LAY_CHARGE, TARGET)

    run_exchange(exchange)


def _done_with(*things: Delivery | Photo | world.Blast | Charge, **scripts: str) -> gs.SpawnPoints:
    points = charge_map(new_charge())
    here = replace(points.world, things=(*points.world.things[:-1], *things))
    points = replace(points, world=here, bombs=(), entities={"place": _PLACE, "charge": CHARGE})
    return with_scripts(points, **scripts)


_PLACE, _CAMERA, _PAPERS = 212, 229, 239


@pytest.mark.parametrize("dies", [False, True])
def test_a_photograph(monkeypatch: pytest.MonkeyPatch, dies: bool) -> None:
    """As recorded on Czech3: either side can take it, nobody sees who has no camera."""
    script = "Whenever taken (_ACTOR_GetState(me)) { SetObjectiveStatus(2, 1); }"

    async def exchange() -> None:
        async with playing(monkeypatch, new_charge()) as (host, anna, bert):
            points = _done_with(Photo(_PLACE), place=script)
            host.set_map(SETTINGS, points, objectives=(new_objective(), new_objective()))
            peer, scripts = host._peers[bert.number], host._fight.charges
            monkeypatch.setitem(charges._WORK_TIMES, reports.USE, 0.1)
            assert scripts.act(peer, reports.USE, _PLACE) and not any(
                one.work for one in host._peers.values()
            )
            peer.items[500] = _CAMERA
            work = messages.acted(bert.number, reports.USE, _PLACE, 0)
            assert scripts.act(peer, reports.USE, _PLACE)
            assert any(one.work for one in host._peers.values())
            peer.health = 0 if dies else 585
            await anna.until(
                lambda: work in anna.reliable and not any(one.work for one in host._peers.values())
            )
            let_pass(host, 20)
            if not dies:
                await anna.until(lambda: messages.objective(2, DONE) in anna.reliable)
            await anna.settle()
            assert (messages.objective(2, DONE) in anna.reliable) is not dies
            assert _CAMERA in peer.items.values()

    run_exchange(exchange)


def test_something_is_brought(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Burma2: with the item and of the right side, from any distance, and again."""
    script = "Whenever there (_ACTOR_GetState(me) == 2) { SetObjectiveStatus(1, 1); }"

    async def exchange() -> None:
        async with playing(monkeypatch, new_charge()) as (host, anna, bert):
            points = _done_with(Delivery(_PLACE, _PAPERS, ALLIES), place=script)
            host.set_map(SETTINGS, points, objectives=(new_objective(), new_objective()))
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
            let_pass(host, 20)
            await anna.until(lambda: done in anna.reliable)
            assert anna.reliable.count(done) == 1
            assert not scripts.act(allied, reports.LAY_CHARGE, _PLACE)

    run_exchange(exchange)
    # Of the original server, Burma2, 2026-12-25.
    assert messages.delivered(47, 1, 3, 0).hex() == "ed055b0063780100c013"


def test_an_explosion_of_the_map_is_nobodys(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Alps3 on 2026-12-25: a death for everybody near, no point for or from anybody."""

    async def exchange() -> None:
        async with playing(monkeypatch, new_charge()) as (host, anna, bert):
            peers = [host._peers[client.number] for client in (anna, bert)]
            for peer in peers:
                peer.protected_until, peer.position = 0.0, (3.0, 0.0, 0.0)
            before = [replace(peer.score) for peer in peers]
            host._fight.blasts.explode((0.0, 1.0, 0.0), charges.Explosive(2500, 15), None)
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
    script = """Frame it; FRM_FindFrame(it, "place");
    Whenever burst (_ACTOR_GetState(me) == 2) { SetActorState(it, 1); }"""

    async def exchange() -> None:
        async with playing(monkeypatch, new_charge(ChargeState.LAID)) as (host, anna, bert):
            points = _done_with(new_charge(ChargeState.LAID), blast, charge=script)
            host.set_map(SETTINGS, points, objectives=(new_objective(), new_objective()))
            layer, victim = host._peers[anna.number], host._peers[bert.number]
            layer.position, layer.health = FAR, 585
            victim.position, victim.health, victim.protected_until = (3.0, 0.0, 0.0), 585, 0.0
            sent: list[bytes] = []
            host._fight.broadcast = sent.append  # type: ignore[assignment]
            scripts = host._fight.charges
            scripts._explode(scripts._charges[CHARGE], layer)
            let_pass(host, 20)
            assert sent[1] == messages.blown_up(victim.number, 0, layer.number)
            assert sent[2] == world.blast_goes_off(_PLACE)

    run_exchange(exchange)


@pytest.mark.parametrize("by_script", [True, False])
def test_a_charge_that_is_nobodys_hurts_nothing(
    monkeypatch: pytest.MonkeyPatch, by_script: bool
) -> None:
    """The fuse burns, but a script laid the charge, or the player has left meanwhile."""

    async def exchange() -> None:
        async with playing(monkeypatch, new_charge()) as (host, anna, bert):
            peer = host._peers[bert.number]
            peer.protected_until, peer.position = 0.0, (3.0, 0.0, 0.0)
            if by_script:
                host._fight.charges.set_state(CHARGE, ChargeState.LAID)
            else:
                await anna.say(messages.acted(anna.number, reports.LAY_CHARGE, CHARGE, 0))
                await bert.until(lambda: host._fight.charges.state(CHARGE) == ChargeState.LAID)
                host._remove([host._peers[anna.number]], "left")
            await bert.until(lambda: world.charge_explodes(CHARGE) in bert.reliable)
            await bert.settle()
            assert messages.destroyed(TARGET) not in bert.reliable
            assert peer.health and not hits_seen(bert)

    run_exchange(exchange)
