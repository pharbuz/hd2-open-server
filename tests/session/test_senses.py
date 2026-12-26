"""What soldiers of the map notice; the distances and angles are those recorded on the original."""

from __future__ import annotations

from dataclasses import replace
from math import cos, inf, pi, radians, sin

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.figures import CROUCHING, LYING, STANDING, Figures
from hd2server.gamefiles.game_map import GameFiles, GameMap, MapModels
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.script_language import read_code
from hd2server.gamefiles.stands import Stand
from hd2server.session import messages
from hd2server.session.map_soldiers import MapSoldier, Stationed
from hd2server.session.maps import AFRICA1, SpawnPoints, playable
from hd2server.session.peer import Peer
from hd2server.session.senses import SEEN
from hd2server.session.troops import MapBody
from hd2server.session.world import Door
from stage import Stage

_GUARD, _OTHER = (MapSoldier(n, messages.AXIS, 0xFF, 400, ()) for n in (95, 96))
_READY = 4.2  # Seconds until everybody looks.
_ONCE = "OnAlarm() { SaveGameValue(1, _LoadGameValue(1) + 1); }"


def _points(script: str, party: int = 2) -> SpawnPoints:
    return replace(
        AFRICA1,
        world=replace(AFRICA1.world, things=(_GUARD,)),
        posts=(Stationed("guard", _GUARD, (0.0, 0.0, 0.0), 0.0, party, 200.0),),
        programs={"guard": read_code(script)},
        stands={"guard": Stand("Guard", (0.0, 0.0, 0.0))},
        entities={"guard": _GUARD.entity},
    )


def _stage(script: str = _ONCE, party: int = 2) -> Stage:
    stage = Stage(players=1)
    stage.set_points(_points(script, party))
    return stage


def _guard(stage: Stage) -> MapBody:
    return stage.fight.troops.bodies[95]


def _put(stage: Stage, distance: float, degrees: float = 0.0, stance: int = STANDING) -> Peer:
    """Put the player before the soldier, so many degrees to its left."""
    peer = stage.peers[0]
    way = radians(degrees)
    peer.position, peer.stance = (distance * cos(way), 0.0, distance * sin(way)), stance
    return peer


@pytest.mark.parametrize(
    ("distance", "stance", "is_moving", "is_seen"),
    [
        (97.7, STANDING, False, True),
        (103.2, STANDING, False, False),
        (103.2, STANDING, True, True),
        (66.3, CROUCHING, False, True),
        (71.2, CROUCHING, False, False),
        (101.1, CROUCHING, True, True),
        (113.5, CROUCHING, True, False),
        (44.6, LYING, False, True),
        (55.8, LYING, False, False),
        (78.7, LYING, True, True),
        (82.3, LYING, True, False),
    ],
)
def test_how_far_somebody_is_seen(
    distance: float, stance: int, is_moving: bool, is_seen: bool
) -> None:
    stage = _stage()
    _guard(stage).stance = stance  # Both heads at the same height.
    _put(stage, distance, stance=stance).is_moving = is_moving
    stage.play(_READY + 1)
    assert _guard(stage).is_alarmed == is_seen
    assert _guard(stage).alarm == (SEEN if is_seen else 0)


@pytest.mark.parametrize(
    ("degrees", "is_seen"), [(60, True), (64, False), (-43, True), (-45, False), (180, False)]
)
def test_how_far_to_the_side_somebody_is_seen(degrees: int, is_seen: bool) -> None:
    stage = _stage()
    _put(stage, 14.0, degrees)
    stage.play(_READY + 1)
    assert _guard(stage).is_alarmed == is_seen


@pytest.mark.parametrize(("distance", "is_seen"), [(29.0, True), (31.0, False)])
def test_a_script_sets_the_sight(distance: float, is_seen: bool) -> None:
    stage = _stage("HUMAN_SETSIGHTRANGE(30); " + _ONCE)
    _put(stage, distance)
    stage.play(_READY + 1)
    assert _guard(stage).is_alarmed == is_seen


def test_nobody_looks_in_the_first_four_seconds() -> None:
    stage = _stage()
    _put(stage, 14.0)
    stage.play(3.8)
    assert not _guard(stage).is_alarmed
    stage.play(1.4)
    assert _guard(stage).is_alarmed


def test_one_alarm_until_the_script_lets_the_next_one_in() -> None:
    script = "OnAlarm() { SendSignal(guard, 1); Delay(3000); HUMAN_SetAlarm(false); }"
    stage = _stage(script)
    _put(stage, 14.0)
    machine = stage.fight.scripts._machine
    assert machine is not None
    begun: list[str] = []
    happen = machine.happen
    machine.happen = lambda thing, event: (begun.append(event), happen(thing, event))[1]  # type: ignore[assignment,func-returns-value]
    stage.play(_READY + 2.5)
    assert begun == ["onalarm"]
    stage.play(3)  # He still sees the player when his script lets the next alarm in.
    assert begun == ["onalarm"] * 2
    _put(stage, 14.0, 180)
    stage.play(8)
    assert begun == ["onalarm"] * 2 and not _guard(stage).is_alarmed


def test_a_script_chooses_the_types_of_alarm() -> None:
    script = """OnAlarm() { SaveGameValue(1, _GetAlarmType()); }
        Whenever late (_LoadGameValue(2) == 1) { SetAlarmType(32, true); }
        SetAlarmType(1023, false); SetAlarmType(4, true); Delay(7000); SaveGameValue(2, 1);"""
    stage = _stage(script)
    _put(stage, 14.0)
    stage.play(6.5)
    assert not _guard(stage).is_alarmed and stage.fight.scripts._saved.get(1) is None
    stage.play(3)  # Whom he sees counts as soon as the type does.
    assert _guard(stage).is_alarmed and stage.fight.scripts._saved[1] == SEEN


def test_a_soldier_who_is_hidden_or_dead_sees_nobody() -> None:
    stage = _stage("HUMAN_Suspend(true); " + _ONCE)
    _put(stage, 14.0)
    stage.play(_READY + 1)
    assert not _guard(stage).is_alarmed
    stage = _stage()
    _put(stage, 14.0).health = 0
    stage.play(_READY + 1)
    assert not _guard(stage).is_alarmed


@pytest.mark.parametrize(("party", "is_enemy"), [(2, True), (3, False), (4, False), (5, True)])
def test_only_the_other_side_alarms(party: int, is_enemy: bool) -> None:
    stage = _stage(party=party)
    _put(stage, 14.0)
    stage.play(_READY + 1)
    assert _guard(stage).is_alarmed == is_enemy


def test_a_comrade_and_an_enemy_alarm_each_other() -> None:
    stage = Stage(players=0)
    points = _points(_ONCE)
    stage.set_points(
        replace(
            points,
            world=replace(points.world, things=(_GUARD, _OTHER)),
            posts=(*points.posts, Stationed("comrade", _OTHER, (20.0, 0.0, 0.0), pi, 4, 50.0)),
        )
    )
    stage.play(_READY + 1)
    assert [body.is_alarmed for body in stage.fight.troops.bodies.values()] == [True, True]


def _wall(*, low: float, high: float) -> GameMap:
    wall = GameMap()
    corners = [(5.0, low, -9.0), (5.0, high, -9.0), (5.0, high, 9.0), (5.0, low, 9.0)]
    wall.add_face((corners[0], corners[1], corners[2]))
    wall.add_face((corners[0], corners[2], corners[3]))
    return wall


@pytest.mark.parametrize(("high", "is_seen"), [(1.0, True), (3.0, False)])
def test_a_wall_hides_who_has_no_free_point(high: float, is_seen: bool) -> None:
    stage = _stage()
    body = [(0.0, 1.2, 0.0), (0.0, 1.65, 0.0), (0.2, 1.2, 0.0), (-0.2, 1.2, 0.0), (0.1, 0.1, 0.0)]
    stage.fight.figures = Figures({}, points={(STANDING, None): body})
    stage.fight.walls = _wall(low=0.0, high=high)
    _put(stage, 10.0)
    stage.play(_READY + 6)
    assert _guard(stage).is_alarmed == is_seen


def test_somebody_is_lost_when_no_point_is_free_any_more() -> None:
    stage = _stage(_ONCE + " Delay(10000); HUMAN_SetAlarm(false);")
    _put(stage, 10.0)
    stage.play(_READY + 1)
    assert stage.fight.senses._sees_somebody(_guard(stage))
    stage.fight.walls = _wall(low=0.0, high=3.0)
    stage.play(6)
    assert not stage.fight.senses._sees_somebody(_guard(stage))


def test_soldiers_see_through_some_things() -> None:
    wall = _wall(low=0.0, high=3.0)
    way = ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0))
    assert not wall.is_clear(*way, 9.0)
    assert wall.is_clear(*way, 4.0)
    fence = GameMap()
    for face in wall.triangles:
        fence.add(face._replace(is_see_through=True), [(5.0, 0.0, -9.0), (5.0, 3.0, 9.0)])
    assert fence.is_clear(*way, 9.0) and fence.power_lost(*way, 9.0) < inf


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_sight_from_the_files() -> None:
    """The original server saw as far as this soldier of Burgundy3 has in ``actors.bin``."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "co_burgundy3")), "co_burgundy3")
    assert {post.name: post.sight for post in points.posts}["bur03_26"] == 60


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_a_closed_door_hides_a_player_as_recorded() -> None:
    """Burgundy2, 2026-12-26: seen at both places only while the door between them was open."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "co_burgundy2")), "co_burgundy2")
    doors = {t.entity: t.closes for t in points.world.things if isinstance(t, Door)}
    assert (doors[40], doors[43], doors[44]) == (True, False, False)  # Recorded too.
    stage = Stage(players=1)
    stage.set_points(replace(points, programs={}))
    for place in ((-14.69, 0.0, 37.59), (-9.89, -0.23, 37.68)):
        for is_open in (False, True, False):
            stage.fight.clear()
            (body,) = (
                b for b in stage.fight.troops.bodies.values() if b.post.name == "ge_bednar_out"
            )
            stage.peers[0].position = place
            stage.fight.doors.move(points.entities["door01"], opening=is_open)
            stage.play(2)
            stage.fight.senses._played = 4.0
            stage.play(2)
            assert body.is_alarmed == is_open
