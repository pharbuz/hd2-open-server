"""What the scripts of a mission ask and do; most of it was recorded on 2026-12-26."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, MapModels, Place
from hd2server.gamefiles.map_objects import ZoneArea, load_objects
from hd2server.gamefiles.maplist import Objective
from hd2server.gamefiles.script_language import read_code
from hd2server.gamefiles.stands import Stand
from hd2server.session import charges, doors, messages, reports, script_calls, world
from hd2server.session.cooperative import Cooperative
from hd2server.session.map_soldiers import MapSoldier, Stationed
from hd2server.session.maps import AFRICA1, playable
from hd2server.session.messages import ALLIES
from hd2server.session.mission import DONE, OPEN
from hd2server.session.world import World
from stage import CAR, Stage, run_action

_HERE = (0.0, 0.0, 0.0)
_GUARD, _LEFT, _RIGHT, _LEVER, _PLACE_FOR_IT = 95, 96, 97, 98, 99
_CHARGE, _TANK, _ZONE, _GUN = 100, 101, 102, 103
_CAR = replace(CAR, entity=104)
_RADIO = 284
_AREA = ZoneArea("z", 0, False, ALLIES, 0, Place(_HERE, (0, 0, 0, 1), (1, 1, 1)), ())
_NAMES = {
    "guard": _GUARD,
    "left": _LEFT,
    "right": _RIGHT,
    "lever": _LEVER,
    "place": _PLACE_FOR_IT,
    "charge": _CHARGE,
    "tank": _TANK,
    "zone": _ZONE,
    "gun": _GUN,
    "car": 104,
}


def _stage(**scripts: str) -> Stage:
    soldier = MapSoldier(_GUARD, messages.AXIS, 0xFF, 400)
    things = (
        soldier,
        world.Door(_LEFT, other_wing=_RIGHT, is_open=False, locked=False),
        world.Door(_RIGHT, other_wing=_LEFT, is_open=False, locked=False),
        world.Switch(_LEVER, 1, 2),
        world.Deposit(_PLACE_FOR_IT, _RADIO),
        world.Charge(_CHARGE, _HERE, 68, 0.0, 0, 0, world.ChargeState.FREE),
        world.Animation(_TANK),
        world.Zone(_ZONE, messages.AXIS, _AREA),
        world.Gun(_GUN, 1, ()),
        _CAR,
    )
    stands = {name: Stand(name.title(), _HERE) for name in _NAMES}
    stands["box"] = Stand("Box", _HERE, ((-1.0, -1.0, -1.0), (1.0, 1.0, 1.0)))
    stands["far"] = Stand("Far", (30.5, 0.0, 0.0))
    points = replace(
        AFRICA1,
        world=World(things, 200),
        posts=(Stationed("guard", soldier, _HERE, 0.0),),
        programs={name: read_code(text) for name, text in scripts.items()},
        stands=stands,
        entities=_NAMES,
        speeches={7: 1.0},
    )
    stage = Stage(style=Cooperative, players=2)
    stage.occupation.set_world(points.world, front_line=False)
    stage.occupation.set_objectives((Objective(None, 0, 0, 3, None),) * 3)
    for peer in stage.peers.values():
        peer.team = ALLIES
    stage.set_points(points)
    stage.sent.clear()
    return stage


def _answers(question: str, prepare: Callable[[Stage], object] = lambda stage: None) -> int:
    """Return what a question of the thing ``gun`` gives: it goes into the status of objective 1."""
    script = "frame g, f, t, c, p, n, l, b, s, x;"
    for name, thing in zip(
        "gftcpnlbx",
        ("guard", "far", "tank", "car", "place", "gun", "left", "box", "nobody"),
        strict=True,
    ):
        script += f'FRM_FindFrame({name}, "{thing}");'
    stage = _stage(gun=f"{script} integer a; a = {question}; SaveGameValue(1, a);")
    prepare(stage)
    stage.play(2)
    value = stage.fight.scripts._saved[1]
    assert isinstance(value, int)
    return value


def _stand(*places: float, dead: int = 0) -> Callable[[Stage], object]:
    def prepare(stage: Stage) -> None:
        for peer, x in zip(stage.peers.values(), places, strict=True):
            peer.position = (x, 0.0, 0.0)
        for number in range(dead):
            stage.peers[number].health = 0

    return prepare


def test_questions_about_people() -> None:
    assert _answers("_PlayerInRange(10)", _stand(9.9, 10)) == 1
    assert _answers("_PlayerInRange(10)", _stand(9, 9)) == 2
    assert _answers("_PlayerInRange(10)", _stand(9, 9, dead=1)) == 1
    assert _answers("_EnemyInRange(f, 31)") == 1
    assert _answers("_EnemyInRange(f, 30)") == 0
    assert _answers("_EnemyInRange(x, 30)") == 0
    assert _answers("_PlayerInBox(b)", _stand(0.99, 50)) == 1
    assert _answers("_PlayerInBox(b)", _stand(1, 50)) == 0
    assert _answers("_PlayerInBox(f)", _stand(0, 50)) == 0
    assert _answers("_FrameInRange(f)") == 30


def _kill_guard(stage: Stage) -> None:
    stage.fight.troops.bodies[_GUARD].health = 0


def test_somebody_dead_is_far_away() -> None:
    assert _answers("_FrameInRange(g)") == 0
    assert _answers("_FrameInRange(g)", _kill_guard) == 1000
    assert _answers("_EnemyInRange(f, 31)", _kill_guard) == 0
    assert _answers("_ACTOR_GetState(g)", _kill_guard) == 0


def test_questions_about_the_whole_side() -> None:
    every, one = "_MP_AllTeamMembersAreInRange(1, 10)", "_MP_IsTeamMemberInRange(1, 10)"
    assert (_answers(every, _stand(10, 3)), _answers(every, _stand(11, 3))) == (1, 0)
    assert (_answers(one, _stand(11, 9)), _answers(one, _stand(11, 10))) == (1, 0)
    assert _answers("_MP_AllTeamMembersAreInRange(0, 10)", _stand(1, 1)) == 0

    def without_lives(stage: Stage) -> None:
        _stand(1, 1, dead=1)(stage)
        for peer in stage.peers.values():
            peer.loadout = object()  # type: ignore[assignment]
        stage.occupation.set_lives(lives, is_shared=True)

    lives = 0
    assert (_answers(every, without_lives), _answers(one, without_lives)) == (1, 1)
    lives = 1  # The dead one could still come.
    assert (_answers(every, without_lives), _answers(one, without_lives)) == (0, 0)


def test_states_of_things() -> None:
    assert [_answers(f"_ACTOR_GetState({name})") for name in "gtcpnlbx"] == [
        *(1, 1, 1),  # Somebody living, something whole, a car.
        *(0, 1, 0),  # The empty place, the gun, the closed door.
        *(0, 0),  # A place without a thing, and nothing.
    ]
    assert _answers("_ACTOR_GetState(l)", lambda s: s.fight.doors.move(_LEFT, opening=True)) == 1
    assert _answers("_ACTOR_GetState(l)", lambda s: s.fight.doors.lock(_LEFT, is_locked=True)) == 4
    assert _answers("_ACTOR_GetState(t)", lambda s: s.fight.charges.destroy(_TANK)) == 0


def test_who_has_the_item_is_known_to_the_next_question() -> None:
    script = """
        frame who, me; FRM_GetMyFrame(me);
        Whenever got (_MP_IsItemInTeamInventory(1, 284, who)) {
            if (_FrameInRange(who) < 5) { SetObjectiveStatus(1, 1); }
            else { SetObjectiveStatus(2, 1); }
        }
    """
    for x, reached in ((3.0, 1), (9.0, 2)):
        stage = _stage(gun=script)
        stage.peers[1].position = (x, 0.0, 0.0)
        stage.play(1)
        assert stage.sent == []
        stage.peers[1].items = {5: _RADIO}
        stage.play(1)
        assert stage.sent == [messages.objective(reached, DONE)]


def test_what_happens_to_things() -> None:
    script = """
        frame l, g, t, c, n, z; FRM_FindFrame(l, "left"); FRM_FindFrame(g, "guard");
        FRM_FindFrame(t, "tank"); FRM_FindFrame(c, "charge"); FRM_FindFrame(n, "gun");
        FRM_FindFrame(z, "car");
        SetActorState(l, 1); delay(100); Door_Lock(l, 1); delay(100); SetActorState(l, 0);
        delay(100); Door_Lock(l, 1); delay(100); Door_Lock(l, 1); delay(100);
        SetActorState(c, 3); delay(100); SetActorState(n, 2); delay(100); SetActorState(t, 666);
        delay(100); HUMAN_Kill(t); delay(100); Car_SetFuel(z, 0); delay(100);
        MP_EnableSpawnZone("Zone", 1); delay(100); HUMAN_Kill(g);
    """
    stage = _stage(lever=script)
    run_action(lambda: stage.play(6))
    present = stage.fight.points
    assert present is not None
    assert stage.sent[:7] == [
        present.world.end_of_use(_LEFT, opening=True),
        present.world.end_of_use(_LEFT, opening=False),
        world.door_locked(_LEFT, is_locked=True),  # Not while it was open, and only once.
        world.charge_state(_CHARGE, world.ChargeState.HIDDEN),
        world.gun_destroyed(_GUN),
        messages.destroyed(_TANK),
        world.car_fuel(104, 0.0),
    ]
    assert not stage.fight.troops.bodies[_GUARD].health
    now = stage.fight.doors.now(present.world).things
    wings = [thing for thing in now if isinstance(thing, world.Door)]
    assert [wing.locked for wing in wings] == [True, True]
    stage.fight.clear()
    assert stage.fight.doors.state(_LEFT) == 0


def test_everybody_in_the_box_dies() -> None:
    stage = _stage(gun='frame b; FRM_FindFrame(b, "box"); HUMAN_KillAllInBox(b);')
    stage.peers[0].position = _HERE
    run_action(lambda: stage.play(0.2))
    assert [stage.peers[n].health for n in (0, 1)] == [0, 585]
    assert not stage.fight.troops.bodies[_GUARD].health


def test_explosion_of_a_script_hurts_whom_it_reaches() -> None:
    stage = _stage(gun='frame f; FRM_FindFrame(f, "far"); MakeExplosion(f, 5000000, 5000);')
    stage.peers[0].position = (31.0, 0.0, 0.0)
    run_action(lambda: stage.play(0.2))
    assert [stage.peers[n].health for n in (0, 1)] == [0, 585]


@pytest.mark.parametrize("is_touched", [False, True])
def test_a_script_has_the_last_word_about_a_door(
    monkeypatch: pytest.MonkeyPatch, is_touched: bool
) -> None:
    monkeypatch.setattr(doors, "_MOVE_TIME", 0.01)

    async def use() -> None:
        stage = _stage()
        own = stage.fight.doors
        request = messages.acted(0, 27, _LEFT, 0)
        stage.peers[0].health = 0
        own.use(stage.peers[0], request)
        assert stage.sent == []
        stage.peers[0].health = 585
        own.use(stage.peers[0], request)
        if is_touched:
            own.move(_LEFT, opening=False)
            own.lock(_LEFT, is_locked=True)
        count = len(stage.sent)
        await asyncio.sleep(0.05)
        assert len(stage.sent) == count + (not is_touched)
        assert own.state(_LEFT) == (4 if is_touched else 1)

    asyncio.run(use())


def test_a_charge_without_a_fuse_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(charges, "_WORK_TIMES", {reports.LAY_CHARGE: 0.0})

    async def lay() -> None:
        stage = _stage()
        stage.peers[0].items = {5: 68}
        stage.fight.charges.act(stage.peers[0], reports.LAY_CHARGE, _CHARGE)
        await asyncio.sleep(0.05)
        assert stage.sent[1:] == [world.charge_laid(_CHARGE, 0, 5)]
        assert stage.fight.charges.state(_CHARGE) == 1

    asyncio.run(lay())


def test_use_of_doors_and_switches_begins_scripts() -> None:
    use = "OnUse() { SetObjectiveStatus(%d, 1); }"
    stage = _stage(lever=use % 1, right=use % 2)
    assert stage.fight.charges.act(stage.peers[0], reports.USE, _LEVER)
    stage.play(0.2)
    assert stage.sent == [
        messages.acted(0, reports.USE, _LEVER, 0),
        messages.objective(1, DONE),
    ]
    (switch,) = stage.fight.charges.now(World((world.Switch(_LEVER, 1, 2),), 1)).things
    assert switch == world.Switch(_LEVER, 2, 2)
    stage.fight.doors.move(_LEFT, opening=True)
    stage.play(0.2)
    assert stage.sent[-1] == messages.objective(2, DONE)


@pytest.mark.parametrize(("positions", "states"), [(2, [2, 1, 2]), (0, [2, 3, 1])])
def test_positions_of_a_switch(positions: int, states: list[int]) -> None:
    switch, seen = world.Switch(1, 1, positions), []
    for _ in states:
        switch = switch.turned()
        seen.append(switch.state)
    assert seen == states


def test_calls_for_clients_match_the_recording() -> None:
    def same(recorded: str, sent: bytes, width: int) -> bool:
        both = (int.from_bytes(bytes.fromhex(recorded), "little"), int.from_bytes(sent, "little"))
        return not (both[0] ^ both[1]) & (1 << width) - 1

    assert same("44df09", script_calls.subtitles_on(is_on=True), 20)
    assert same("449f09", script_calls.subtitles_on(is_on=False), 20)
    assert same("645f0e5dc6c004", script_calls.subtitles_text(51999801), 51)
    both = script_calls.frame_on("k_blesk2", is_on=True), script_calls.lightning(23)
    value = int.from_bytes(bytes.fromhex("e4cbda97185bd9dc9a0c40c2eb02608e"), "little")
    assert int.from_bytes(both[0], "little") ^ value & (1 << 87) - 1 == 19 << 87
    assert value >> 87 & (1 << 35) - 1 == int.from_bytes(both[1], "little")
    # Together with what follows it: the player's action.
    assert same("8d1d01c0049a0043640700c013", messages.put_down(236, 2, 608), 101)


def test_speech_is_waited_for() -> None:
    stage = _stage(
        gun='frame g; FRM_FindFrame(g, "guard"); FRM_MorphSpeechDelayed(g, 7, 1, 2);'
        "FRM_MorphSpeech(g, 8, 3, 4); SUBTITLES_SetOn(1);"
    )
    stage.play(1.2)
    first = script_calls.speech("Guard", 7, (1, 2), is_awaited=True)
    assert stage.sent == [first]
    stage.play(0.2)
    assert stage.sent[1] == script_calls.speech("Guard", 8, (3, 4), is_awaited=False)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_brest_is_won_as_recorded() -> None:
    """The six charges, the radio, and everybody near the start; `k7`, local only."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "co_brest")), "co_brest")
    stage = Stage(style=Cooperative, players=2)
    stage.occupation.set_world(points.world, front_line=False)
    stage.occupation.set_objectives((Objective(None, 0, 0, 3, None),) * 4)
    for peer in stage.peers.values():
        peer.team, peer.position = ALLIES, (179.5, 2.0, 190.3)
    stage.set_points(points)
    stage.play(3)
    news = []
    stage.fight.occupation.set_objective = (  # type: ignore[method-assign]
        lambda number, status: news.append((number, status))
    )
    places, player = stage.fight.charges, stage.peers[0]
    places.put_down(player, 236)  # Without the radio nobody sees anything.
    player.items = {5: _RADIO}
    stage.sent.clear()
    places.put_down(player, 236)
    assert stage.sent == [messages.put_down(236, 0, 5)] and not player.items
    places.put_down(player, 236)
    assert len(stage.sent) == 1
    stage.play(1)
    assert news == [(2, DONE)]
    for entity in (225, 226):
        places.set_state(entity, world.ChargeState.LAID)
    stage.play(1)
    assert news[1:] == [(3, DONE)]
    for entity in (232, 233, 234, 235):
        places.set_state(entity, world.ChargeState.LAID)
    stage.play(3)
    assert news[2:] == [(4, OPEN), (1, DONE), (4, DONE)]
