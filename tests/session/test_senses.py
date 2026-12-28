"""What soldiers of the map notice; the distances and angles are those recorded on the original."""

from __future__ import annotations

from dataclasses import replace
from math import cos, dist, inf, pi, radians, sin

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.figures import CROUCHING, LYING, STANDING, Figures, load_figures
from hd2server.gamefiles.game_map import GameFiles, GameMap, MapModels, load_map
from hd2server.gamefiles.items import ITEM_TABLE, Item, Kind, read_items
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.scene import Vector
from hd2server.gamefiles.script_language import read_code
from hd2server.gamefiles.stands import Stand
from hd2server.session import combat, messages
from hd2server.session.loadout import IN_HANDS
from hd2server.session.map_soldiers import MapSoldier, Stationed
from hd2server.session.maps import AFRICA1, SpawnPoints, playable
from hd2server.session.peer import Peer
from hd2server.session.senses import SEEN, _passes
from hd2server.session.snapshot import Shot, VehicleState
from hd2server.session.troops import MapBody
from hd2server.session.world import Car, Door, Gun
from stage import CAR, Stage, run_action

_GUARD, _OTHER = (MapSoldier(n, messages.AXIS, 0xFF, 400, ()) for n in (95, 96))
_THOMPSON = 20
_READY = 4.2  # Seconds until everybody looks.
_AT_THE_START = (0.0, 0.0, 0.0), 0.0  # The place and the yaw.
_ONCE = "OnAlarm() { SaveGameValue(1, _LoadGameValue(1) + 1); }"


def _points(script: str, party: int = 2) -> SpawnPoints:
    return replace(
        AFRICA1,
        world=replace(AFRICA1.world, things=(_GUARD,)),
        posts=(Stationed("guard", _GUARD, (0.0, 0.0, 0.0), 0.0, party, 200.0, 250.0),),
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


_OFF = "HUMAN_SETEVENTS(0); "


def test_a_script_takes_the_senses_away_and_gives_them_back() -> None:
    stage = _stage(_OFF + "Delay(7000); HUMAN_SETEVENTS(1); " + _ONCE)
    _put(stage, 14.0)
    stage.play(6.5)
    assert not _guard(stage).is_alarmed
    stage.play(2.5)  # Then he sees who stood before him the whole time.
    assert _guard(stage).is_alarmed


def test_without_senses_only_a_wound_alarms() -> None:
    deaf = _stage(_OFF + _TYPE)
    deaf.play(0.5)
    assert not _shoot_behind(deaf, 10.0)
    stage = _stage(_OFF + _TYPE)
    stage.play(0.5)
    _behind(stage)
    _fire(stage, Shot((1.0, 0.0, 0.0), (-19.0, 1.4, 0.35)))  # Past him.
    assert _guard(stage).health == 400 and _alarm(stage) == 0
    _fire(stage, Shot((1.0, 0.0, 0.0), (-19.0, 0.5, 0.1)))
    assert _guard(stage).health < 400 and _alarm(stage) == 0x40


_WAKES = "OnAlarm() { HUMAN_Suspend(0); }"


@pytest.mark.parametrize(("switch", "wakes"), [("HUMAN_SETEVENTS(1); ", True), ("", False)])
def test_a_hidden_soldier_with_senses_sees_and_hears(switch: str, wakes: bool) -> None:
    """Recorded on Burgundy3 with scripts of our own, 2026-12-28."""
    stage = _stage("HUMAN_Suspend(1); " + switch + _WAKES)
    stage.play(0.5)
    assert _guard(stage).is_hidden
    assert _shoot_behind(stage, 10.0) == wakes
    stage.play(0.5)
    assert _guard(stage).is_hidden != wakes
    stage = _stage("HUMAN_Suspend(1); " + switch + _WAKES)
    _put(stage, 14.0)
    stage.play(_READY + 1)
    assert _guard(stage).is_hidden != wakes


def test_a_bullet_past_a_hidden_soldier_does_not_wake_him() -> None:
    """Recorded on Burgundy3: the same shot alarmed him when he was not hidden."""
    past = Shot((1.0, 0.0, 0.0), (-19.0, 1.4, 0.35))
    for hidden, alarm in (("HUMAN_Suspend(1); HUMAN_SETEVENTS(1); ", 0), ("", 1)):
        stage = _stage(hidden + _ONLY_SHOTS_PAST)
        stage.play(0.5)
        _behind(stage)
        _fire(stage, past)
        assert _alarm(stage) == alarm


def test_without_senses_nobody_dead_is_found() -> None:
    stage = _stage(_OFF + _ONLY_DEAD)
    _put(stage, 45.0)
    stage.play(_READY)
    assert _finds(stage) == 0


@pytest.mark.parametrize("wakes", ["EndScript();", "HUMAN_Suspend(1); HUMAN_Suspend(0);"])
def test_what_gives_the_senses_back_too(wakes: str) -> None:
    stage = _stage(_OFF + "Delay(500); " + wakes)
    stage.play(0.3)
    assert not _guard(stage).has_senses
    stage.play(1)
    assert _guard(stage).has_senses


@pytest.mark.parametrize("phase", range(10))
def test_nobody_waits_longer_because_others_wake_up(phase: int) -> None:
    stage = Stage(players=1)
    soldiers = [replace(_GUARD, entity=number) for number in range(95, 103)]
    points = _points("")
    posts = [Stationed(f"s{one.entity}", one, *_AT_THE_START, 2, 200.0, 0.0) for one in soldiers]
    stage.set_points(
        replace(
            points,
            world=replace(points.world, things=tuple(soldiers)),
            posts=tuple(posts),
            programs={},
            stands={},
            entities={one.name: one.soldier.entity for one in posts},
        )
    )
    others = [stage.fight.troops.bodies[number] for number in range(95, 102)]
    last = stage.fight.troops.bodies[102]
    for body in others:
        body.is_hidden, body.has_senses = True, False
    _put(stage, 500.0)
    stage.play(_READY + 2 + phase / 10)
    _put(stage, 20.0)
    stage.play(0.5)
    for body in others:
        body.is_hidden, body.has_senses = False, True
    stage.play(0.7)
    assert last.is_alarmed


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
    assert stage.fight.senses._whom_he_sees(_guard(stage))
    stage.fight.walls = _wall(low=0.0, high=3.0)
    stage.play(6)
    assert not stage.fight.senses._whom_he_sees(_guard(stage))


@pytest.mark.skipif(not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize(
    ("x", "seat", "is_seen"), [(10, None, False), (30, None, True), (10, 1, True)]
)
def test_a_car_hides_who_stands_behind_it(x: float, seat: int | None, is_seen: bool) -> None:
    """The car in which somebody sits does not hide him."""
    stage = Stage(players=1)
    points = _points(_ONCE)
    with GameFiles(GAME_DIR) as files:
        model = load_objects(MapModels(files, "Africa5_mp")).cars["opelflak01"]
    # Its cab is in the line; one sees over the bed.
    car = replace(CAR, model=model, position=(x, 0.0, -1.0))
    world = replace(points.world, things=(_GUARD, car))
    stage.set_points(replace(points, world=world))
    peer = _put(stage, 20.0)
    if seat is not None:
        stage.ride(0, seat)
        peer.position = (x, 0.0, 0.0)
    stage.play(_READY + 6)
    assert _guard(stage).is_alarmed == is_seen


def test_soldiers_see_through_some_things() -> None:
    wall = _wall(low=0.0, high=3.0)
    way = ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0))
    assert not wall.is_clear(*way, 9.0)
    assert wall.is_clear(*way, 4.0)
    fence = GameMap()
    for face in wall.triangles:
        fence.add(face._replace(is_see_through=True), [(5.0, 0.0, -9.0), (5.0, 3.0, 9.0)])
    assert fence.is_clear(*way, 9.0) and fence.power_lost(*way, 9.0) < inf


def _shoot_behind(stage: Stage, distance: float, *, stab: bool = False) -> bool:
    """Fire upwards from behind the soldier; return whether it alarmed him."""
    stage.fight.things.table = {_THOMPSON: Item(1.0, 1, Kind.WEAPON, heard=100.0)}
    start, way = (-distance, 0.25, 0.0), (0.0, 1.0, 0.0)
    run_action(lambda: stage.shoot(start, way, by=0, item=_THOMPSON, stab=stab))
    return _guard(stage).is_alarmed


@pytest.mark.parametrize(("distance", "is_heard"), [(95.0, True), (105.0, False)])
def test_a_shot_is_heard_as_far_as_its_sound(distance: float, is_heard: bool) -> None:
    stage = _stage()
    assert _shoot_behind(stage, distance) == is_heard
    assert _guard(stage).alarm == (2 if is_heard else 0)
    stage.play(_READY + 1)
    assert _guard(stage).is_alarmed == is_heard  # He does not see who is behind him.


@pytest.mark.parametrize(("distance", "is_heard"), [(48.0, True), (52.0, False)])
def test_a_script_sets_the_hearing(distance: float, is_heard: bool) -> None:
    stage = _stage("HUMAN_SETHEARRANGE(50); " + _ONCE)
    stage.play(0.5)
    assert _shoot_behind(stage, distance) == is_heard


def test_what_is_not_heard() -> None:
    assert not _shoot_behind(_stage(party=4), 10.0)  # A comrade of the players.
    assert not _shoot_behind(_stage(), 10.0, stab=True)
    unwilling = _stage("SetAlarmType(2, false); " + _ONCE)
    unwilling.play(0.5)
    assert not _shoot_behind(unwilling, 10.0)
    stage = _stage()
    # An item that nobody knows.
    run_action(lambda: stage.shoot((-30.0, 0.0, 0.0), (0.0, 1.0, 0.0), by=0))
    assert not _guard(stage).is_alarmed


@pytest.mark.parametrize(
    ("distance", "party", "has_target", "alarm"),
    # On Sicily1, where all hear 90 m: he from 88 m came, he from 91 m did not.
    [(88.0, 2, True, 0x100), (91.0, 2, True, 0), (88.0, 4, True, 2), (88.0, 2, False, 0)],
)
def test_a_shot_of_a_comrade_tells_whom_he_fights(
    distance: float,
    party: int,
    has_target: bool,
    alarm: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    points, place = _points(_ONCE), (-distance, 0.0, 0.0)
    posts = (
        replace(points.posts[0], hearing=90.0),
        Stationed("other", _OTHER, place, 0.0, party, 200.0, 90.0),
    )
    world = replace(points.world, things=(_GUARD, _OTHER))
    stage = Stage(players=1)
    stage.set_points(replace(points, world=world, posts=posts))
    peer, fight = stage.peers[0], stage.fight
    peer.position = (-300.0, 0.0, 0.0)
    fight.things.table = {_THOMPSON: Item(1.0, 1, Kind.WEAPON, heard=200.0)}
    monkeypatch.setattr(fight.minds, "target_of", lambda _: peer if has_target else None)
    comrade = fight.troops.bodies[96]
    run_action(lambda: fight.senses.hear_shot(comrade, _THOMPSON, place))
    guard = _guard(stage)
    assert guard.alarm == alarm
    if alarm == 0x100:
        assert guard.alarmed_by == (peer, peer.position)
    assert not comrade.is_alarmed


def test_a_client_cannot_invent_where_a_shot_is() -> None:
    stage = _stage()
    stage.fight.things.table = {_THOMPSON: Item(1.0, 1, Kind.WEAPON, heard=100.0)}
    shooter = stage.peers[0]
    shooter.position = (-300.0, 0.0, 0.0)
    shooter.items, shooter.worn = {7: _THOMPSON}, {IN_HANDS: 7}
    beside = Shot((0.0, 1.0, 0.0), (-2.0, 0.25, 0.0))
    run_action(lambda: stage.fight.shoot(shooter, beside))
    run_action(lambda: stage.fight.fire(shooter, beside, 216, _THOMPSON))
    assert not _guard(stage).is_alarmed


def test_a_mounted_gun_is_heard_by_its_weapon() -> None:
    stage = _stage()
    stage.fight.things.table = {33: Item(1.0, 1, Kind.WEAPON, heard=150.0)}
    gunner = stage.peers[0]
    gunner.position = (-140.0, 0.0, 0.0)
    shot = Shot((0.0, 1.0, 0.0), (-140.0, 1.0, 0.0))
    run_action(lambda: stage.fight.fire(gunner, shot, 216))
    assert not _guard(stage).is_alarmed
    run_action(lambda: stage.fight.fire(gunner, shot, 216, 33))
    assert _guard(stage).is_alarmed


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_sight_and_hearing_from_the_files() -> None:
    """The original server saw as far as this soldier of Burgundy3 has in ``actors.bin``."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "co_burgundy3")), "co_burgundy3")
    (post,) = (post for post in points.posts if post.name == "bur03_26")
    assert (post.sight, post.hearing) == (60, 80)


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


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_weapons_of_seats_from_the_files() -> None:
    with GameFiles(GAME_DIR) as files:
        points = playable(load_objects(MapModels(files, "africa5_mp")), "africa5_mp")
    vehicles = Stage(players=1).vehicles
    vehicles.set_world(points.world)
    tigers = [
        t.entity for t in points.world.things if isinstance(t, Car) and len(t.model.weapons) == 2
    ]
    flak, *_ = (t.entity for t in points.world.things if isinstance(t, Gun))
    guns = {thing.entity: thing.weapon for thing in points.world.things if isinstance(thing, Gun)}
    assert set(guns.values()) == {46}
    assert vehicles.weapon(VehicleState(flak, 0, 0, 0)) == 46
    assert len(tigers) == 3
    for tiger in tigers:  # The driver, the machine gun and the cannon.
        seats = [vehicles.weapon(VehicleState(tiger, seat, 0, 0)) for seat in range(3)]
        assert seats == [None, 48, 50]


_TYPE = "OnAlarm() { SaveGameValue(1, _GetAlarmType()); }"
_ONLY_SHOTS_PAST = "SetAlarmType(1023, false); SetAlarmType(1, true); " + _TYPE


def _alarm(stage: Stage) -> int:
    """Return the type of the alarm that the script was told, 0 for none."""
    for _ in range(3):
        stage.fight.scripts.go_through()
    return stage.fight.scripts._saved.get(1, 0)


def _behind(stage: Stage) -> Peer:
    peer = _put(stage, 20.0, 180.0)
    peer.items, peer.worn = {7: _THOMPSON}, {IN_HANDS: 7}
    return peer


def _fire(stage: Stage, shot: Shot) -> None:
    run_action(lambda: stage.fight.shoot(stage.peers[0], shot))


def test_a_wound_alarms() -> None:
    stage = _stage(_TYPE)
    _behind(stage)
    _fire(stage, Shot((1.0, 0.0, 0.0), (-19.0, 0.5, 0.1)))
    assert 0 < _guard(stage).health < 400
    assert _alarm(stage) == 0x40


def test_an_explosion_of_the_map_alarms_nobody() -> None:
    stage = _stage(_TYPE)
    run_action(lambda: stage.fight.hurt_by_blast(_guard(stage), 50.0, None, is_of_the_map=True))
    assert _guard(stage).health == 350
    assert _alarm(stage) == 0


@pytest.mark.parametrize(
    ("aside", "height", "is_noticed"),
    [  # As recorded on the original at 20 m with a Thompson.
        (0.35, 1.6, True),
        (0.5, 1.4, True),
        (0.5, 1.2, True),
        (0.38, 0.9, True),
        (-0.45, 0.4, True),
        (0.3, 1.85, True),
        (0.1, 1.9, True),
        (0.0, 2.0, True),
        (0.6, 1.6, False),
        (-0.6, 1.6, False),
        (0.5, 1.75, False),
        (0.4, 1.95, False),
        (0.0, 2.15, False),
        (0.0, 2.3, False),
        (-0.55, 0.8, False),
        (3.0, 1.6, False),
    ],
)
def test_how_near_a_bullet_has_to_pass(aside: float, height: float, is_noticed: bool) -> None:
    stage = _stage(_ONLY_SHOTS_PAST)
    _behind(stage)
    _fire(stage, Shot((1.0, 0.0, 0.0), (-19.0, height, aside)))
    if _guard(stage).health < 400:  # Without the files the body is made of cylinders.
        pytest.skip("hit")
    assert _alarm(stage) == (1 if is_noticed else 0)


@pytest.mark.parametrize(
    ("start", "end", "is_near"),
    [
        ((-5.0, 6.0, 0.3), (-0.25, 0.0, 0.3), True),
        ((-2.0, 8.0, 0.0), (-0.2, 0.0, 0.45), True),
        ((-5.0, 6.0, 0.3), (-0.8, 0.0, 0.3), False),
        ((-5.0, 6.0, 0.0), (5.0, 6.0, 0.0), False),
        ((0.0, 8.0, 0.0), (0.0, 0.0, 0.0), True),
        ((0.2, 8.0, 0.0), (0.2, 12.0, 0.0), False),
        ((-2.0, -3.0, 0.0), (0.0, -1.0, 0.0), False),  # Below his feet there.
        ((-2.0, -3.0, 0.0), (0.0, -3.0, 0.0), False),
    ],
)
def test_steep_bullets(start: Vector, end: Vector, is_near: bool) -> None:
    away = dist(start, end)
    way = tuple((b - a) / away for a, b in zip(start, end, strict=True))
    shot = Shot((way[0], way[1], way[2]), start)
    assert (_passes(shot, (0.0, 0.0, 0.0), STANDING) is not None) == is_near


def test_a_wound_by_a_grenade_alarms() -> None:
    stage = _stage(_TYPE)
    run_action(lambda: stage.fight.hurt_by_blast(_guard(stage), 50.0, _behind(stage)))
    assert _alarm(stage) == 0x40


def test_a_bullet_that_ends_before_or_flies_away_alarms_nobody(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for start, way, left in ((-19.0, 1.0, 0.0), (19.0, 1.0, 1.0), (-19.0, -1.0, 1.0)):
        stage = _stage(_ONLY_SHOTS_PAST)
        monkeypatch.setattr(stage.fight, "left_at", lambda *_, left=left: left)
        _behind(stage).position = (start, 0.0, 0.0)
        _fire(stage, Shot((way, 0.0, 0.0), (start, 1.4, 0.45)))
        assert _alarm(stage) == 0


def test_a_dead_comrade_in_sight_alarms_once() -> None:
    def found(distance: float, degrees: float) -> list[int]:
        stage = _stage(_ONCE)
        points = _points("SetAlarmType(1023, false); SetAlarmType(512, true); " + _ONCE)
        way = radians(degrees)
        place = (distance * cos(way), 0.0, distance * sin(way))
        post = Stationed("other", _OTHER, place, 0.0, 2, 1.0, 0.0)
        things = replace(points.world, things=(_GUARD, _OTHER))
        stage.set_points(replace(points, world=things, posts=(*points.posts, post)))
        times = []
        for health in (400, 0, 0):
            stage.fight.troops.bodies[96].health = health
            stage.play(_READY + 4)
            _guard(stage).is_alarmed = False
            times.append(stage.fight.scripts._saved.get(1, 0))
        return times

    assert found(38.0, 17.0) == [0, 1, 1]
    assert found(38.0, 180.0) == [0, 0, 0]
    assert found(60.0, 0.0) == [0, 0, 0]


_ONLY_DEAD = "SetAlarmType(1023, false); SetAlarmType(512, true); " + _ONCE


def _finds(stage: Stage, seconds: float = 3.0) -> int:
    """Return how often the soldier has found the player, who lies dead."""
    peer = stage.peers[0]
    peer.health, peer.has_soldier = 0, True
    stage.play(seconds)
    _guard(stage).is_alarmed = False
    return stage.fight.scripts._saved.get(1, 0)


@pytest.mark.parametrize(("distance", "found"), [(45.0, 1), (70.0, 0)])
def test_who_died_in_motion_is_not_seen_from_farther_away(distance: float, found: int) -> None:
    stage = _stage(_ONLY_DEAD)
    _put(stage, distance).is_moving = True
    assert _finds(stage, _READY + 2) == found


def test_a_player_who_dies_again_is_found_again() -> None:
    stage = _stage(_ONLY_DEAD)
    peer = _put(stage, 20.0)
    assert _finds(stage, _READY + 2) == 1
    assert _finds(stage) == 1
    peer.health = 100
    stage.play(1)
    assert _finds(stage) == 2


def test_who_leaves_dead_is_not_found() -> None:
    stage = _stage(_ONLY_DEAD)
    _put(stage, 20.0)
    peer = stage.fight.peers[0]
    peer.health, peer.has_soldier = 0, True
    del stage.peers[0]
    stage.play(_READY + 2)
    assert stage.fight.scripts._saved.get(1, 0) == 0


@pytest.mark.skipif(not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present")
def test_the_dead_of_burgundy3_as_recorded() -> None:
    """``bur03_26`` was alarmed 0.3 s after a player died there, who is hidden there when lying."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        models = MapModels(files, "co_burgundy3")
        points = playable(load_objects(models), "co_burgundy3")
        items = read_items(files.read(ITEM_TABLE))
        figures, walls = load_figures(files, items, combat.HELMETS), load_map(models)
    alarms = []
    for place, has_soldier in (
        ((-56.6, -3.2, -18.0), True),
        ((-56.6, -3.2, -18.0), False),  # Not in the game yet.
        ((-68.2, -0.3, 45.0), True),  # Behind him.
    ):
        stage = Stage(players=1)
        stage.fight.walls, stage.fight.figures = walls, figures
        script = "SetAlarmType(1023, false); SetAlarmType(512, true); " + _TYPE
        stage.set_points(replace(points, programs={"bur03_26": read_code(script)}))
        for body in stage.fight.troops.bodies.values():
            body.is_hidden = body.number != 80
        peer = stage.peers[0]
        peer.position, peer.health, peer.has_soldier = place, 0, has_soldier
        stage.play(_READY + 5)
        alarms.append(stage.fight.scripts._saved.get(1, 0))
    assert alarms == [512, 0, 0]
