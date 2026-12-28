"""What the scripts of a mission ask and do; most of it was recorded on 2026-12-26."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace

import pytest

from conftest import GAME_DIR
from hd2server.bits import BitWriter
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.items import ITEM_TABLE, Item, Kind, read_items
from hd2server.gamefiles.map_objects import ZoneArea, load_objects
from hd2server.gamefiles.maplist import Objective
from hd2server.gamefiles.scene import Place
from hd2server.gamefiles.script_language import Value, read_code
from hd2server.gamefiles.stands import Stand
from hd2server.session import charges, doors, messages, reports, script_calls, world
from hd2server.session.cooperative import Cooperative
from hd2server.session.loadout import parse_loadout
from hd2server.session.map_scripts import MapScripts
from hd2server.session.map_soldiers import MapSoldier, Stationed
from hd2server.session.maps import AFRICA1, playable
from hd2server.session.messages import ALLIES, DONE, OPEN
from hd2server.session.peer import Allowance
from hd2server.session.script_machine import Script
from hd2server.session.world import Lying, World
from scripted_players import CHOICE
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
        world.Door(_LEFT, other_wing=_RIGHT, seconds=1.0),
        world.Door(_RIGHT, other_wing=_LEFT, seconds=1.0),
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
    assert _answers("_ACTOR_GetState(l)", lambda s: s.fight.doors.move(_LEFT, opening=True)) == 2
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
        delay(100); Door_Lock(l, 1); delay(1500); Door_Lock(l, 1); delay(100); Door_Lock(l, 1); delay(100);
        SetActorState(c, 3); delay(100); SetActorState(n, 2); delay(100); SetActorState(t, 666);
        delay(100); HUMAN_Kill(t); delay(100); Car_SetFuel(z, 0); delay(100);
        MP_EnableSpawnZone("Zone", 1); delay(100); HUMAN_Kill(g);
    """
    stage = _stage(lever=script)
    run_action(lambda: stage.play(8))
    present = stage.fight.points
    assert present is not None
    assert stage.sent[:7] == [
        present.world.end_of_use(_LEFT, opening=True),
        present.world.end_of_use(_LEFT, opening=False),
        world.door_locked(_LEFT, is_locked=True),  # Not while it was open or moved, and only once.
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


def test_a_script_moves_the_barrier() -> None:
    """Recorded on Burgundy1: up, up again, down, and down again; who joins learns how it stands."""
    moves = "; delay(100); ".join(f"SetActorState(p, {state})" for state in (1, 1, 0, 0, 1))
    stage = _stage(lever=f'frame p; FRM_FindFrame(p, "pole"); {moves};')
    points = stage.fight.points
    assert points is not None
    pole = world.Barrier(55)
    things = replace(points.world, things=(*points.world.things, pole))
    stage.set_points(replace(points, world=things, entities={**points.entities, "pole": 55}))
    run_action(lambda: stage.play(1))
    up, down = bytes.fromhex("ed0626"), bytes.fromhex("ed8626")
    assert stage.sent == [up, up, down, down, up]
    for used, state in ((stage.fight.used, 0), ((), 1)):
        writer = BitWriter()
        pole.write(writer, used)
        assert (writer.width, writer.to_bytes()) == (2, bytes([state]))
    stage.fight.clear()
    assert not stage.fight.used  # In a new round it is down again.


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


def test_a_door_moves_when_the_hand_has(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Burma1: a script asks how the door moves and sees 2, or 3 the next time."""
    monkeypatch.setattr(doors, "_MOVE_TIME", 0.01)
    script = "OnUse() { SaveGameValue(1, _ACTOR_GetState(d)); }"

    async def use() -> None:
        stage = _stage(left=f'Block {{ Frame d; FRM_FindFrame(d, "left"); }} {script}')
        own, saved = stage.fight.doors, stage.fight.scripts._saved
        stage.play(1)
        stage.peers[0].health = 0
        own.use(stage.peers[0], messages.acted(0, 27, _LEFT, 0))
        assert stage.sent == []
        stage.peers[0].health = 585
        for action, moves, rests in ((27, 2, 1), (28, 3, 0)):
            stage.sent.clear()
            request = messages.acted(0, action, _LEFT, 0)
            own.use(stage.peers[0], request)
            stage.play(0.5)
            assert stage.sent == [request] and saved.get(1) != moves
            assert own.state(_LEFT) == 1 - rests
            await asyncio.sleep(0.05)
            assert len(stage.sent) == 2 and own.state(_LEFT) == own.state(_RIGHT) == moves
            stage.play(0.5)
            assert saved[1] == moves
            stage.play(1)
            assert own.state(_LEFT) == rests

    asyncio.run(use())


def _is_recorded(own: bytes, recorded: str, bits: int) -> bool:
    """Compare up to the end of the message; the original does not clear the bits after it."""
    mask = (1 << bits) - 1
    assert len(own) == len(bytes.fromhex(recorded))
    return (
        int.from_bytes(own, "little") ^ int.from_bytes(bytes.fromhex(recorded), "little")
    ) & mask == 0


def test_key_of_a_door_as_recorded() -> None:
    """Recorded on Brest on 2026-12-26 at ``mesh24``, whose key is item 240."""
    lock, unlock, entity = 0, 1, 54
    wrong = "0d8011d80000e009"

    async def use() -> None:
        stage = _stage()
        points = stage.fight.points
        assert points is not None
        door = world.Door(entity, locked=True, key=240, seconds=1.0)
        stage.set_points(replace(points, world=World((door,), 200)))
        own, player = stage.fight.doors, stage.peers[0]
        player.message_allowance = Allowance(100.0, 100.0)

        def said(action: int) -> bytes:
            stage.sent.clear()
            own.use(player, messages.acted(0, action, entity, 0))
            (body,) = stage.sent
            return body

        player.items = {500: 241}
        assert said(unlock) == world.door_wrong_key(entity, bytes.fromhex(wrong))
        assert own.state(entity) == 4
        player.items = {500: 241, 501: 240}
        assert _is_recorded(said(unlock), "cd863500466003008067", 78) and own.state(entity) == 0
        assert _is_recorded(said(unlock), "0d8011d80000e009", 60)
        own.move(entity, opening=True)
        assert _is_recorded(said(lock), "0d8001d80000e009", 60)  # Not while it moves or is open.
        stage.play(1.5)
        assert _is_recorded(said(lock), "0d8001d80000e009", 60) and own.state(entity) == 1
        own.move(entity, opening=False)
        stage.play(1.5)
        assert _is_recorded(said(14), "0d80e1d80000e009", 60) and own.state(entity) == 0
        player.items = {}
        assert said(lock) == world.door_wrong_key(entity, bytes.fromhex("0d8001d80000e009"))
        assert own.state(entity) == 0
        player.items = {501: 240}
        assert _is_recorded(said(lock), "cd063600066003008027", 78) and own.state(entity) == 4

    asyncio.run(use())


def test_door_without_a_key_is_locked_by_everybody() -> None:
    """Both wings at once; also on a map without scripts, where doors come to rest too."""

    async def use() -> None:
        stage = _stage()
        points = stage.fight.points
        assert points is not None
        stage.set_points(replace(points, programs={}))
        own, player = stage.fight.doors, stage.peers[0]
        own.move(_LEFT, opening=True)
        stage.play(1.5)
        own.move(_LEFT, opening=False)
        stage.play(1.5)
        stage.sent.clear()
        request = messages.acted(0, 0, _LEFT, 0)
        own.use(player, request)
        assert stage.sent == [world.door_locked(_LEFT, is_locked=True, action=request)]
        assert own.state(_LEFT) == own.state(_RIGHT) == 4
        own.use(player, messages.acted(0, 0, 99, 0))
        assert len(stage.sent) == 1

    asyncio.run(use())


@pytest.mark.parametrize(("key", "state"), [(world.NO_KEY, 0), (240, 4)])
def test_only_a_lock_without_a_key_can_be_picked(
    key: int, state: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recorded at the cells of Libya1 on 2026-12-28 and at ``mesh24`` of Brest: no scripts."""
    monkeypatch.setattr(doors, "_PICK_TIME", 0.02)
    monkeypatch.setattr(doors, "_SLOWER", 0.0)

    async def use() -> None:
        stage = _stage()
        points = stage.fight.points
        assert points is not None
        door = world.Door(38, locked=True, key=key, seconds=1.0)
        stage.set_points(replace(points, world=World((door,), 200)))
        player = stage.peers[0]
        player.loadout = parse_loadout(CHOICE)
        player.message_allowance = Allowance(100.0, 100.0)
        pick = messages.acted(0, 14, 38, 0)
        stage.fight.doors.use(player, pick)
        await asyncio.sleep(0.05)
        news = [world.door_locked(38, is_locked=False)] if key == world.NO_KEY else []
        assert stage.sent == [pick, *news]
        assert stage.fight.doors.state(38) == state

    asyncio.run(use())


def test_picking_a_lock_begins_the_script_of_the_door(monkeypatch: pytest.MonkeyPatch) -> None:
    """Recorded on Brest on 2026-12-27; here the locks name a key, so only the script opens one."""
    monkeypatch.setattr(doors, "_PICK_TIME", 0.02)
    monkeypatch.setattr(doors, "_SLOWER", 0.0)
    pick = messages.acted(0, 14, _LEFT, 0)

    async def use() -> None:
        opens = "frame me; FRM_GetMyFrame(me); OnUse() { DOOR_Lock(me, 0); }"
        stage = _stage(left=opens)
        points = stage.fight.points
        assert points is not None
        things = tuple(
            replace(it, key=240) if isinstance(it, world.Door) else it for it in points.world.things
        )
        stage.set_points(replace(points, world=replace(points.world, things=things)))
        own, player = stage.fight.doors, stage.peers[0]
        stage.play(0.5)  # The script learns what it belongs to.
        player.loadout = parse_loadout(CHOICE)
        assert player.loadout is not None
        player.message_allowance = Allowance(100.0, 100.0)

        async def state(*actions: tuple[int, int]) -> int | None:
            own.lock(_LEFT, is_locked=True)
            for action, door in actions:
                own.use(player, messages.acted(0, action, door, 0))
            await asyncio.sleep(0.05)
            stage.play(0.5)
            return own.state(_LEFT)

        assert await state((14, _LEFT)) == 0
        assert stage.sent[-2:] == [pick, world.door_locked(_LEFT, is_locked=False)]
        own.lock(_LEFT, is_locked=True)
        own.move(_LEFT, opening=True)  # So does an attempt to open it.
        stage.play(0.5)
        assert own.state(_LEFT) == 0
        assert await state((14, _RIGHT)) == 4  # It has no script.
        assert await state((14, _LEFT), (0, _RIGHT)) == 4  # Something else ends the work.
        own.use(player, pick)
        player.health = 0
        await asyncio.sleep(0.05)
        stage.play(0.5)
        assert own.state(_LEFT) == 4

    asyncio.run(use())


def test_a_door_that_a_script_locks_meanwhile_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    """The original goes on with the hand too, and then says that the door stays as it is."""
    monkeypatch.setattr(doors, "_MOVE_TIME", 0.01)

    async def use() -> None:
        stage = _stage()
        own = stage.fight.doors
        own.use(stage.peers[0], messages.acted(0, 27, _LEFT, 0))
        own.lock(_LEFT, is_locked=True)
        await asyncio.sleep(0.05)
        assert len(stage.sent) == 3 and own.state(_LEFT) == 4

    asyncio.run(use())


def test_doors_that_close_by_themselves() -> None:
    """As recorded on Burgundy2 and Burgundy3, 2026-12-26: after 15 s, counted from the last opening."""
    stage = _stage(right='OnUse() { SaveGameValue("used", _LoadGameValue("used") + 1); }')
    left, right = (world.Door(e, other_wing=o) for e, o in ((_LEFT, _RIGHT), (_RIGHT, _LEFT)))
    points = stage.fight.points
    assert points is not None
    others = tuple(t for t in points.world.things if t.entity not in (_LEFT, _RIGHT))
    pair = replace(left, closes=True), replace(right, closes=True)
    stage.set_points(replace(points, world=replace(points.world, things=(*others, *pair))))
    own, sent = stage.fight.doors, stage.sent
    sent.clear()
    own.move(_LEFT, opening=True)
    stage.play(4)
    own.move(_LEFT, opening=True)
    stage.play(14.7)
    assert len(sent) == 2
    stage.play(0.6)
    assert sent[2:] == [world.World(pair, 200).end_of_use(_LEFT, opening=False)]
    assert (own.state(_LEFT), own.state(_RIGHT)) == (0, 0)
    assert stage.fight.scripts._saved == {"used": 3}

    own.move(_LEFT, opening=True)
    own.move(_LEFT, opening=False)
    stage.play(16)
    assert len(sent) == 5
    stage.set_points(replace(points, world=replace(points.world, things=(*others, left, right))))
    own.move(_LEFT, opening=True)
    stage.play(20)
    assert len(sent) == 6  # The map does not say that these close.

    stage.set_points(replace(points, world=replace(points.world, things=(*others, *pair))))
    own.move(_LEFT, opening=True)
    stage.play(5)
    stage.fight.clear()  # A new round has its doors as the map begins.
    sent.clear()
    stage.play(20)
    assert sent == []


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
    # Sicily2, where the script calls ``FRM_MorphSpeechDelayed``.
    assert same(
        "840dd9db18dd9bdc570cc0f96fd94080cc04",
        script_calls.speech("doctor_1", 56999911, (1, 50)),
        139,
    )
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
    stage.play(1.1)
    first = script_calls.speech("Guard", 7, (1, 2))
    assert stage.sent == [first]
    stage.play(0.2)
    assert stage.sent[1] == script_calls.speech("Guard", 8, (3, 4))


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


def _real(directory: str) -> tuple[Stage, Callable[[str], int]]:
    """Play a real map without soldiers; also what finds an entity by its name."""
    with GameFiles(GAME_DIR) as files:
        points = playable(load_objects(MapModels(files, directory)), directory)
    stage = Stage(players=2)
    stage.occupation.set_world(points.world, front_line=False)
    stage.set_points(points)
    stage.play(2)
    return stage, lambda name: points.entities[name]


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_radio_of_burma1_plays_while_its_door_is_open() -> None:
    """Recorded on 2026-12-26: 0.5 s after the door; that all are off is told with the map."""
    stage, entity = _real("burma1_mp_zone")
    assert stage.sent == []
    door = entity("m_b_budv_05")
    for opening in (True, False):
        stage.sent.clear()
        stage.fight.doors.move(door, opening=opening)
        stage.play(0.7)
        assert stage.sent[1:] == [script_calls.frame_on("S_dorcon_17", is_on=opening)]
        stage.play(1)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_light_of_a_door_on_czech4() -> None:
    """Recorded on 2026-12-26, 1.27 s after the door moved."""
    stage, entity = _real("czech4_mp_zone")
    for opening, recorded in ((True, "6410d9db9b1c0c0c40c004"), (False, "6410d9db9b1c0c0c00c004")):
        stage.sent.clear()
        stage.fight.doors.move(entity("door00"), opening=opening)
        stage.play(1)
        assert len(stage.sent) == 1
        stage.play(0.5)
        assert [body.hex() for body in stage.sent[1:]] == [recorded]
        stage.play(1)  # Its script remembers what comes next.


def test_a_sound_that_is_off_is_not_told_again() -> None:
    stage = _stage()
    points = stage.fight.points
    assert points is not None
    script = 'frame s; FRM_FindFrame(s, "box"); FRM_SetOn(s, 0); FRM_SetOn(s, 1); FRM_SetOn(s, 0);'
    world_now = replace(points.world, sounds=("Box",))
    stage.set_points(replace(points, world=world_now, programs={"gun": read_code(script)}))
    stage.sent.clear()
    stage.play(1)
    assert stage.sent == [script_calls.frame_on("Box", is_on=on) for on in (True, False)]


def test_a_script_that_cannot_go_on_stops_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    call = MapScripts.call

    def fails(self: MapScripts, script: Script, name: str, arguments: tuple[Value, ...]) -> object:
        if name == "bad":
            raise LookupError
        return call(self, script, name, arguments)

    monkeypatch.setattr(MapScripts, "call", fails)
    stage = _stage(
        gun="Bad(); SetObjectiveStatus(1, 1);", tank="A(); B(); SetObjectiveStatus(2, 1);"
    )
    stage.play(1)
    assert stage.sent == [messages.objective(2, DONE)]


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_who_joins_is_told_of_the_sounds_so_far() -> None:
    """As recorded on Africa2 and Burma1: the last new one first; the lights of Normandy are none."""
    stage, _ = _real("africa2_mp_zone")
    points = stage.fight.points
    assert points is not None and points.world.sounds == ()
    calls = {
        script_calls.frame_on(one.name, is_on=True): one.name for one in points.stands.values()
    }
    told = [calls[body] for body in stage.sent if body in calls]
    assert len(told) >= 10
    now = stage.fight.scripts.now(points.world).sounds
    assert list(now) == list(reversed(dict.fromkeys(told)))
    stage.fight.clear()
    assert stage.fight.scripts.now(points.world).sounds == ()

    stage, entity = _real("burma1_mp_zone")
    points = stage.fight.points
    assert points is not None
    stage.fight.doors.move(entity("m_b_budv_05"), opening=True)
    stage.play(1)
    assert stage.fight.scripts.now(points.world).sounds == points.world.sounds

    stage, _ = _real("normandy_mp")
    points = stage.fight.points
    assert points is not None and len(stage.sent) == 3
    assert stage.fight.scripts.now(points.world).sounds == ()


def test_time_that_the_server_slept_through_is_not_made_up_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scripts = _stage(gun="A();").fight.scripts
    passes: list[float] = []
    monkeypatch.setattr(scripts, "go_through", lambda: passes.append(now))
    for now in (50.0, 50.05, 50.12, 50.35, 90.0):
        scripts.advance(now)
    assert passes == [50.0, 50.12, 50.35, 50.35, 90.0]


def test_thing_is_put_somewhere_else_by_its_model() -> None:
    stage = _stage()
    points = stage.fight.points
    assert points is not None
    lying = Lying(0, _RADIO, 109, _HERE, 5, 6), Lying(1, 7, 110, _HERE, 5, 6)
    script = 'frame m, p; FRM_FindFrame(m, "D_Radio"); FRM_FindFrame(p, "{}"); ITEM_Teleport(m, p);'
    things = stage.fight.things
    things.table = {_RADIO: Item(1.0, 1, Kind.MISSION, model="d_radio")}
    turned = Stand("Far", (30.5, 0.0, 0.0), ahead=(-1.0, 0.0, 0.0))

    def play(place: str) -> None:
        code = read_code(script.format(place))
        stands = points.stands | {"far": turned}
        world = replace(points.world, lying=lying)
        stage.set_points(replace(points, world=world, programs={"gun": code}, stands=stands))
        stage.sent.clear()
        stage.play(1)

    play("far")
    assert stage.sent == [messages.thing_moved(0, "Far")]
    assert things.lying == {0: Lying(0, _RADIO, 109, turned.position, 255, None), 1: lying[1]}
    play("nowhere")
    assert stage.sent == [] and things.lying[0] == lying[0]
    things.table = {}
    play("far")
    assert stage.sent == [] and things.lying[0] == lying[0]


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_radio_of_africa5_as_recorded() -> None:
    """Recorded on 2026-12-26: what the first player is told, and the roster of the second."""
    # The position, the yaw and that there is no pitch.
    recorded = {2: (70694, 5537, 58804, 94), 3: (64379, 5100, 77418, 94)}
    with GameFiles(GAME_DIR) as files:
        points = playable(load_objects(MapModels(files, "africa5_mp_zone")), "africa5_mp_zone")
        table = read_items(files.read(ITEM_TABLE))
    stage = Stage(players=2)
    stage.occupation.set_world(points.world, front_line=False)
    stage.fight.things.table = table
    drawn = set()
    for _ in range(60):
        stage.sent.clear()
        stage.set_points(points)
        assert list(stage.fight.things.lying.values()) == list(points.world.lying)
        stage.play(1)
        (radio,) = stage.fight.things.lying.values()
        (number,) = (
            n for n in range(1, 5) if stage.sent == [messages.thing_moved(0, f"teleport{n}")]
        )
        drawn.add(number)
        if number in recorded:
            place = points.geometry.quantize(radio.position)
            assert (*place, radio.yaw) == recorded[number] and radio.pitch is None
    assert drawn == {1, 2, 3, 4}


def test_message_of_the_radio_as_recorded() -> None:
    for number, body in ((2, "0c004657c65606f7264727033021"), (3, "0c004657c65606f7264737033001")):
        used = (
            5 + 2 + 10 + 3 + 8 * len("teleport2\0") + 5
        )  # The rest of the last byte is left over.
        own = int.from_bytes(messages.thing_moved(0, f"teleport{number}"), "little")
        assert own == int.from_bytes(bytes.fromhex(body), "little") & ((1 << used) - 1)
