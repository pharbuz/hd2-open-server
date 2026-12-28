"""How soldiers of the map walk."""

from __future__ import annotations

from dataclasses import replace
from itertools import pairwise
from math import cos, dist, pi, radians, sin

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.figures import CROUCHING, STANDING
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.scene import Vector
from hd2server.gamefiles.script_language import read_code
from hd2server.gamefiles.stands import Stand
from hd2server.gamefiles.ways import Ways
from hd2server.session import messages
from hd2server.session.map_soldiers import MapSoldier, Stationed
from hd2server.session.maps import AFRICA1, SpawnPoints, playable
from hd2server.session.peer import Peer
from hd2server.session.snapshot import (
    Motion,
    encode_snapshots,
    soldier_state,
    step_between,
)
from hd2server.session.walking import Gait, Walk, speed
from hd2server.session.world import Door
from stage import Stage

_GUARD = MapSoldier(95, messages.AXIS, 0xFF, 400, ())
# Points 5 metres from each other, the third one 5 metres higher.
_WAYS = Ways(
    ((0.0, 0.0, 0.0), (5.0, 0.0, 0.0), (5.0, 5.0, 5.0), (90.0, 0.0, 0.0)),
    (((1, 1120),), ((0, 1120), (2, 1120)), ((1, 1120),), ()),
    {"near": 1, "far": 2, "start": 0, "away": 3},
    (0.0,) * 4,
)


def _points(script: str) -> SpawnPoints:
    return replace(
        AFRICA1,
        world=replace(AFRICA1.world, things=(_GUARD,)),
        posts=(Stationed("guard", _GUARD, (0.0, 0.0, 0.0), 0.0),),
        programs={"guard": read_code(script)},
        stands={
            "guard": Stand("Guard", (0.0, 0.0, 0.0)),
            "post": Stand("Post", (0.0, 0.0, 9.0)),
        },
        entities={"guard": _GUARD.entity},
        ways=_WAYS,
    )


def _stage(script: str) -> Stage:
    stage = Stage(players=0)
    stage.set_points(_points(script))
    return stage


def _place(stage: Stage) -> tuple[float, ...]:
    return tuple(round(one, 1) for one in stage.fight.troops.bodies[95].position)


@pytest.mark.parametrize(("bend", "is_told"), [(40, False), (-40, False), (50, True), (-50, True)])
def test_only_a_bend_over_45_degrees_turns_the_body(bend: int, is_told: bool) -> None:
    ahead = (5.0 + 5 * cos(radians(bend)), 0.0, 5 * sin(radians(bend)))
    points = _points('HUMAN_Move("far"); Delay(1000);')
    stage = Stage(players=0)
    stage.set_points(
        replace(points, ways=replace(_WAYS, points=(*_WAYS.points[:2], ahead, _WAYS.points[3])))
    )
    body = stage.fight.troops.bodies[95]
    for _ in range(100):
        stage.play(0.1)
        if body.position[0] > 5.5:
            break
    assert body.walk is not None
    assert body.yaw == pytest.approx(radians(bend) if is_told else 0.0)
    motion = body.motion(points.geometry)
    assert motion is not None
    # The velocity follows the way in either case.
    assert motion.velocity[2] / motion.velocity[0] == pytest.approx(
        sin(radians(bend)) / cos(radians(bend))
    )
    # A whole place on the way and the one at the end tell the same direction.
    told = body.yaw
    body.told = None
    motion = body.motion(points.geometry)
    assert motion is not None and motion.place is not None and motion.place[2] == told
    stage.play(10)
    assert (body.walk, body.yaw) == (None, told)


def test_small_bends_add_up() -> None:
    """The way counts against the direction told last, not against the stretch before."""
    walk = _stage('HUMAN_Move("near"); Delay(1000);')
    body = walk.fight.troops.bodies[95]
    walk.play(0.5)
    first, second = (cos(radians(30)), 0.0, sin(radians(30))), (
        cos(radians(60)),
        0.0,
        sin(radians(60)),
    )
    corner = (body.position[0] + first[0], 0.0, first[2])
    end = (corner[0] + 5 * second[0], 0.0, corner[2] + 5 * second[2])
    body.walk = Walk([(corner, 0.0), (end, 0.0)], 0.0)
    walk.play(0.3)
    assert body.yaw == 0.0
    walk.play(1.0)
    assert body.yaw == pytest.approx(radians(60))


def test_walk_goes_from_point_to_point() -> None:
    walk = Walk.begin(
        (0.0, 0.0, 0.0), 0.0, [((3.0, 0.0, 0.0), 0.0), ((3.0, 4.0, 4.0), 0.0)], Gait.WALK, STANDING
    )
    assert walk.waits == 0
    assert walk.go((0.0, 0.0, 0.0), 2.0, 1.0) == pytest.approx((2.0, 0.0, 0.0))
    here = walk.go((2.0, 0.0, 0.0), 2.0, 1.0)
    assert here == pytest.approx((3.0, 1.0, 1.0))
    assert walk.heading(here, 0.0) == pytest.approx(pi / 2)
    # It stops five centimetres before the last point.
    assert walk.go(here, 2.0, 100.0) == pytest.approx((3.0, 3.95, 3.95))
    assert not walk.route


def test_corner_is_cut_within_the_radius_of_its_point() -> None:
    """The next point is the aim as soon as the line there passes this one near enough."""
    route = [((4.0, 0.0, 0.0), 1.0), ((4.0, 0.0, 4.0), 0.0)]
    walk = Walk.begin((0.0, 0.0, 0.0), 0.0, route, Gait.WALK, STANDING)
    here, nearest = (0.0, 0.0, 0.0), 9.0
    for _ in range(80):
        here = walk.go(here, 1.0, 0.1)
        nearest = min(nearest, dist(here, (4.0, 0.0, 0.0)))
    assert not walk.route
    assert here == pytest.approx((4.0, 0.0, 3.95), abs=0.06)
    assert nearest == pytest.approx(1.0, abs=0.06)


def test_point_that_was_cut_off_is_not_gone_back_to() -> None:
    """Also when the last point is reached before the one with the large radius."""
    walk = Walk([((9.0, 0.0, 0.0), 20.0), ((3.0, 0.0, 0.0), 0.0)], 0.0)
    assert walk.go((0.0, 0.0, 0.0), 1.0, 100.0) == pytest.approx((2.95, 0.0, 0.0))
    assert not walk.route


def test_who_looks_elsewhere_turns_first() -> None:
    walk = Walk.begin((0.0, 0.0, 0.0), pi, [((3.0, 0.0, 0.0), 0.5)], Gait.GUARD, STANDING)
    assert walk.go((0.0, 0.0, 0.0), 1.0, 1.0) == (0.0, 0.0, 0.0)
    assert walk.go((0.0, 0.0, 0.0), 1.0, 1.15) == pytest.approx((1.0, 0.0, 0.0))


def test_speeds() -> None:
    assert speed(Gait.GUARD, STANDING) < speed(Gait.SILENT, STANDING) < speed(Gait.RUN, CROUCHING)


def test_script_goes_on_when_the_soldier_is_there() -> None:
    stage = _stage('HUMAN_Move("Near"); HUMAN_SETMODE_Lie(); HUMAN_TurnAt(Post);')
    body = stage.fight.troops.bodies[95]
    stage.play(2.5)
    assert (body.gait, body.stance) == (Gait.WALK, STANDING)
    assert 3.5 < body.position[0] < 4.95
    stage.play(1)
    assert _place(stage) == (5.0, 0.0, 0.0)
    assert body.stance != STANDING
    assert body.yaw == pytest.approx(2.08, abs=0.01)


@pytest.mark.parametrize("call", ['Move("start")', 'Move("nowhere")', 'Move("away")'])
def test_script_does_not_wait_for_a_walk_that_is_none(call: str) -> None:
    stage = _stage(f"HUMAN_{call}; HUMAN_SETMODE_Crouch();")
    stage.play(0.5)
    assert stage.fight.troops.bodies[95].stance == CROUCHING
    assert _place(stage) == (0.0, 0.0, 0.0)


def test_an_event_takes_the_script_away_and_the_walk_goes_on() -> None:
    stage = _stage("""OnSignal(1) { HUMAN_SETMODE_Crouch(); Delay(9000); HUMAN_SETMODE_Lie(); }
        HUMAN_Move("near"); HUMAN_SETMODE_Lie();""")
    body = stage.fight.troops.bodies[95]
    stage.play(1)
    stage.fight.scripts._machine.signal("guard", 1)  # type: ignore[union-attr]
    stage.play(8)
    assert _place(stage) == (5.0, 0.0, 0.0)
    assert body.stance == CROUCHING  # Its arrival does not end the ``Delay``.


@pytest.mark.parametrize("call", ['Move("nowhere")', "MoveFromFrame(Post, 20)"])
def test_an_order_without_a_point_does_not_wait_for_the_walk_from_before(call: str) -> None:
    stage = _stage(f"""OnSignal(1) {{ HUMAN_{call}; HUMAN_SETMODE_Crouch(); EndScript(); }}
        HUMAN_Move("near"); HUMAN_SETMODE_Lie();""")
    stage.play(1)
    stage.fight.scripts._machine.signal("guard", 1)  # type: ignore[union-attr]
    stage.play(0.5)
    assert stage.fight.troops.bodies[95].stance == CROUCHING
    stage.play(7)  # He goes back later, when his fight ends.
    assert _place(stage) == (5.0, 0.0, 0.0)
    assert stage.fight.troops.bodies[95].stance == CROUCHING


def test_walk_at_the_end_of_a_block_is_waited_for() -> None:
    stage = _stage('Block { HUMAN_Move("near"); a = 1; } HUMAN_SETMODE_Crouch();')
    body = stage.fight.troops.bodies[95]
    stage.play(1)
    assert body.stance == STANDING
    stage.play(5)
    assert body.stance == CROUCHING


def test_order_in_the_event_of_a_death() -> None:
    stage = _stage(
        'OnDeath() { HUMAN_Move("far"); SaveGameValue(1, 7); EndScript(); } HUMAN_Move("near"); SaveGameValue(1, 5);'
    )
    stage.play(1)
    scripts = stage.fight.scripts
    stage.fight.troops.bodies[95].health = 0
    scripts.happen(95, "ondeath")
    stage.play(1)
    assert scripts._saved == {1: 7}


def test_stop_hidden_and_dead() -> None:
    stage = _stage('OnSignal(1) { HUMAN_Stop(); EndScript(); } HUMAN_Move("far");')
    stage.play(1)
    troops, body = stage.fight.troops, stage.fight.troops.bodies[95]
    here = body.position
    body.is_hidden = True
    stage.play(1)
    assert body.position == here
    body.is_hidden = False
    stage.play(0.5)
    assert body.position != here
    stage.fight.scripts._machine.signal("guard", 1)  # type: ignore[union-attr]
    stage.play(0.3)
    here = body.position
    stage.play(1)
    assert body.position == here
    body.health = 0
    assert troops.send("guard", 2) is None


def test_walks_to_and_from_a_thing_and_around() -> None:
    stage = _stage("HUMAN_MoveFromFrame(Post, 5);")
    stage.play(5)
    assert _place(stage) == (0.0, 0.0, 0.0)  # The nearest point is the one where it is.
    stage = _stage("HUMAN_MoveToFrame(Post, 5);")
    stage.play(9)
    assert _place(stage) == (0.0, 0.0, 0.0)  # No point within five metres but its own.
    stage = _stage("HUMAN_MoveRandomRadius(6);")
    stage.fight.scripts._random.choice = max  # type: ignore[assignment, method-assign]
    stage.play(5)
    assert _place(stage) == (5.0, 0.0, 0.0)


def test_states_of_a_walk() -> None:
    stage = _stage('HUMAN_SETMODE_Guard(); HUMAN_Move("near");')
    troops, body = stage.fight.troops, stage.fight.troops.bodies[95]
    geometry = AFRICA1.geometry
    troops.states()
    stage.play(0.3)
    first = body.motion(geometry)
    assert first is not None
    assert first.place == (geometry, body.position, 0.0)
    told = body.told
    for _ in range(200):
        stage.play(0.05)
        motion = body.motion(geometry)
        if body.walk is not None:
            assert motion is not None
            assert motion.step is not None
            assert motion.velocity[0] == pytest.approx(0.63)
            # What the clients add up does not leave the place where the soldier is.
            assert body.told is not None
            assert dist(body.told, body.position) < 0.02
    assert body.told != told
    assert body.motion(geometry) is not None or body.walk is None


def test_a_step_that_is_too_long_becomes_a_place() -> None:
    assert step_between((0.0, 0.0, 0.0), (0.5, 0.0, 0.0)) is None
    found = step_between((0.0, 0.0, 0.0), (0.1, 0.0, 0.0))
    assert found is not None
    assert found[0][1] is None


def test_states_as_recorded() -> None:
    """Two guards of Brest who walk along x and along z on the original, 2026-12-26."""
    recorded = int.from_bytes(bytes.fromhex("3efde857d11f45e0ec3fc77f142982"), "little")
    rate = speed(Gait.GUARD, STANDING)
    ours = encode_snapshots(
        (
            (159, *soldier_state(0, Gait.GUARD, Motion((rate, 0.0, 0.0), (71, None, 63)))),
            (206, *soldier_state(0, Gait.GUARD, Motion((0.0, 0.0, rate), (63, None, 71)))),
        )
    )
    known = (1 << 119) - 1
    assert int.from_bytes(ours, "little") & known == recorded & known


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_corner_as_recorded() -> None:
    """The original on Libya3, 2026-12-26: a guard who was 1.5 metres off without the radii."""
    recorded = ((0.3, -161.97, 4.69), (1.32, -162.42, 4.25), (2.33, -162.87, 3.79))
    with GameFiles(GAME_DIR, sabre=True) as files:
        ways = load_objects(MapModels(files, "co_libye3")).ways
    here, end = (-161.81, 3.43, 4.85), ways.named("opel_guard_1_1")
    start = ways.nearest(here)
    assert start is not None and end is not None
    route = [(ways.points[point], ways.radii[point]) for point in ways.between(start, end)[1:]]
    walk, now = Walk(route, 0.0), 0.0
    for time, x, z in recorded:
        here, now = walk.go(here, speed(Gait.GUARD, STANDING), time - now), time
        assert dist((here[0], here[2]), (x, z)) < 0.05


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_guards_on_the_walls_of_libya1_as_recorded() -> None:
    """The original, 2026-12-26: seconds since the first guard started, x and z."""
    recorded = {
        102: ((7.0, -42.06, -2.82), (30.7, -46.49, -2.62), (55.5, -62.12, -2.64)),
        104: ((7.0, -22.12, -2.75), (31.7, -33.79, -2.6), (56.6, -18.14, -2.6)),
        106: ((7.0, 11.76, -2.7), (31.7, 19.03, -2.54), (56.6, 9.17, -2.6)),
        107: ((7.0, 29.51, -2.65), (31.7, 36.53, -2.51), (56.6, 27.56, -2.49)),
    }
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "co_libye1")), "co_libye1")
    stage = Stage(players=0)
    stage.set_points(points)
    stage.play(1)
    stage.peers[0] = Peer(
        0, dpnid=1, name=b"Anna", ip="", last_seen=0.0, position=(-20.0, 0.0, -40.0), health=850
    )
    bodies = stage.fight.troops.bodies
    start = bodies[102].position
    while bodies[102].position == start:
        stage.play(0.05)
    begun = stage.now
    for moment in sorted({time for track in recorded.values() for time, _, _ in track}):
        stage.play(begun + moment - stage.now)
        for number, track in recorded.items():
            for time, x, z in track:
                if time == moment:
                    at_x, _, at_z = bodies[number].position
                    # At most a metre beside the track, and a second late.
                    assert dist((at_x, at_z), (x, z)) < 1.0


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_soldier_opens_the_doors_on_his_way_as_recorded() -> None:
    """The original on Burgundy3, 2026-12-28: the second door was locked, and stayed so."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "co_burgundy3")), "co_burgundy3")
    names = {points.entities[name]: name for name in ("f_door_wood09", "f_door_wood06")}
    names |= {points.entities[name]: name for name in ("f_door_wood07", "f_door_wood10")}
    script = 'Door_Lock("f_door_wood06", true); Delay(500); HUMAN_Move("19_ad");'
    stage = Stage(players=0)
    stage.set_points(replace(points, programs={"bur03_20": read_code(script)}))
    fight, opened = stage.fight, dict[int, float]()
    soldier = next(b for b in fight.troops.bodies.values() if b.post.name == "bur03_20")
    stood: dict[int, tuple[float, float]] = {}
    steps = dict.fromkeys(names, 0.0)  # How far back from each door.
    for _ in range(50 * 20):
        stage.play(0.05)
        if opened and stage.now - max(opened.values()) < 1:
            last = [*opened][-1]
            place = (soldier.position[0], soldier.position[2])
            steps[last] = max(steps[last], dist(place, stood[last]))
        for entity in names:
            if entity in fight.used and entity not in opened:
                opened[entity] = stage.now
                stood[entity] = (soldier.position[0], soldier.position[2])
    assert [names[entity] for entity in opened] == list(names.values())
    first, *later = opened.values()
    # 15.6, 21.7 and 29.8 seconds after the first one there.
    assert [time - first for time in later] == pytest.approx([15.6, 21.7, 29.8], abs=1.6)
    # Only the first two open to his side. Recorded: 0.55 metres back from the second.
    assert list(steps.values()) == pytest.approx([0.55, 0.55, 0.0, 0.0], abs=0.06)
    assert list(stood.values())[1:] == [
        pytest.approx(place, abs=0.2) for place in ((-3.18, 1.52), (0.06, -3.99), (5.9, 2.19))
    ]
    second = points.entities["f_door_wood06"]
    assert next(d for d in fight.doors.now(points.world).things if d.entity == second).locked  # type: ignore[union-attr]
    end = points.ways.named("19_ad")
    assert end is not None and dist(soldier.position, points.ways.points[end]) < 0.1


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize(
    ("name", "way", "door"),
    [
        ("co_burgundy1", (5059, 5061, 5063), "f_dr_door26"),
        ("co_brest", (6472, 6478, 6475), "object42"),
    ],
)
def test_who_passes_by_a_door_leaves_it_shut(
    name: str, way: tuple[int, int, int], door: str
) -> None:
    """The point in the middle is nearer to the door than where somebody stops who goes through."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, name)), name)
    ways, stage = points.ways, Stage(players=0)
    start, beside, end = way
    assert beside in ways.between(start, end)[1:-1]
    assert door not in map(ways.doors.get, pairwise(ways.between(start, end)))
    assert door in {n for (a, _), n in ways.doors.items() if a == beside}
    stage.set_points(replace(points, programs={}))
    troops = stage.fight.troops
    soldier = next(body for body in troops.bodies.values() if not body.is_hidden)
    for goal, there in ((end, None), (beside, (0.3, 0.0, 0.3))):
        soldier.position = ways.points[start]
        x, y, z = ways.points[goal]
        place = (x, y, z) if there is None else (x + there[0], y, z + there[2])
        assert troops.lead(soldier, place, Gait.WALK, to_the_place=there is not None)
        stage.play(30)
        assert soldier.walk is None
        assert points.entities[door] not in stage.fight.used


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_new_order_does_not_end_the_step_back() -> None:
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "co_burgundy3")), "co_burgundy3")
    script = 'HUMAN_Move("19_ad");'
    stage = Stage(players=0)
    stage.set_points(replace(points, programs={"bur03_20": read_code(script)}))
    fight, second = stage.fight, points.entities["f_door_wood06"]
    soldier = next(b for b in fight.troops.bodies.values() if b.post.name == "bur03_20")
    while second not in fight.used:
        stage.play(0.05)
    start, farthest = soldier.position, 0.0
    end = points.ways.points[points.ways.named("19_ad") or 0]
    for _ in range(19):
        assert fight.troops.lead(soldier, end, Gait.RUN, to_the_place=False)
        stage.play(0.05)
        farthest = max(farthest, dist(soldier.position, start))
    assert farthest == pytest.approx(0.55, abs=0.06)
    stage.play(20)
    assert dist(soldier.position, end) < 0.1


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_door_whose_node_stands_on_its_head() -> None:
    """Opened to the other side, it would run into a wall; from the files, not recorded."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "co_sicily1")), "co_sicily1")
    assert sum(leaf.is_upside_down for leaf in points.doors) == 9
    name = "b_dvere_02"
    leaf = next(leaf for leaf in points.doors if leaf.owner == name)
    door = next(
        thing
        for thing in points.world.things
        if isinstance(thing, Door) and thing.entity == points.entities[name]
    )
    sides = [points.ways.points[a] for (a, _), owner in points.ways.doors.items() if owner == name]
    assert {side[2] > leaf.middle[2]: leaf.opens_to(side, door.axis) for side in sides} == {
        True: True,
        False: False,
    }


# --- Comrades ------------------------------------------------------------------


def _pass_by(others: list[Vector], route: list[Vector], *, is_open: bool = True) -> list[Vector]:
    """Return the places of somebody who walks from the start for ten seconds."""
    walk, position = Walk([(point, 0.0) for point in route], 0.0), (0.0, 0.0, 0.0)
    places = [position]
    for _ in range(200):
        walk.aside = None
        walk.make_way(position, others, lambda _place: is_open)
        position = walk.go(position, speed(Gait.WALK, STANDING), 0.05)
        places.append(position)
        if not walk.route:
            break
    return places


def test_somebody_goes_round_who_stands_in_the_way() -> None:
    """As recorded on Burgundy3, 2026-12-28: 0.53 m beside him, and on to the end."""
    for x in (-0.1, 0.0, 0.1):
        places = _pass_by([(x, 0.0, 4.0)], [(0.0, 0.0, 9.0)])
        assert 0.4 < min(dist(place, (x, 0.0, 4.0)) for place in places) < 0.6
        assert places[-1] == pytest.approx((0.0, 0.0, 8.95), abs=0.01)
        assert max(abs(place[0]) for place in places) < 0.75
    # On another floor he is not in the way, and between walls nobody can go round.
    for others, is_open in (([(0.0, 3.0, 4.0)], True), ([(0.0, 0.0, 4.0)], False)):
        assert all(place[0] == 0 for place in _pass_by(others, [(0.0, 0.0, 9.0)], is_open=is_open))


def test_a_taken_place_ends_the_way_beside_it() -> None:
    """As recorded on Burgundy3, 2026-12-28: they stand 0.55 to 0.85 m from each other."""
    there = (0.0, 0.0, 5.0)
    assert 0.55 < dist(_pass_by([there], [there])[-1], there) < 0.85
    # Who only walks through it does not end it, and a server that stood still leads nobody too far.
    walk = Walk([(there, 0.0)], 0.0)
    walk.make_way((0.0, 0.0, 4.4), [], lambda _place: True, [there])
    assert walk.route
    walk = Walk([((0.0, 0.0, 9.0), 0.0)], 0.0)
    walk.make_way((0.0, 0.0, 4.0), [there], lambda _place: True)
    assert walk.aside is not None
    assert walk.go((0.0, 0.0, 4.0), speed(Gait.RUN, STANDING), 1.0) == walk.aside
    # A point on the way is left out if somebody stands there.
    assert _pass_by([there], [there, (0.0, 0.0, 9.0)])[-1][2] == pytest.approx(8.95, abs=0.01)


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_soldiers_of_burgundy3_meet_as_recorded() -> None:
    """Scripts of our own on the original, 2026-12-28, two recordings."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "co_burgundy3")), "co_burgundy3")
    orders = {
        "bur03_07": 'HUMAN_Move("07_02"); Delay(16000); HUMAN_Move("07_03");',
        "bur03_08": 'Delay(8000); HUMAN_Move("07_03"); Delay(1500); HUMAN_Move("07_01");',
        "bur03_34": 'HUMAN_Move("05_03");',
        "bur03_35": 'Delay(7000); HUMAN_Move("05_03");',
    }
    programs = {name: read_code(f"HUMAN_SETMODE_Stand(); {code}") for name, code in orders.items()}
    stage = Stage(players=0)
    stage.set_points(replace(points, programs=programs))
    bodies = stage.fight.troops.bodies
    nearest = 9.0
    for _ in range(1000):
        stage.play(0.05)
        nearest = min(nearest, dist(bodies[61].position, bodies[62].position))
    # He passes the one who stands, meets him again head-on, and goes home.
    assert 0.4 < nearest < 0.7
    assert dist(bodies[61].position, (58.09, -2.2, -34.2)) < 0.3
    assert dist(bodies[62].position, (60.4, -2.1, -17.2)) < 0.3
    # The first one stands where the original's did, the second one beside him.
    assert dist(bodies[88].position[::2], (-64.97, -54.16)) < 0.05
    assert 0.55 < dist(bodies[88].position, bodies[89].position) < 0.85


def test_of_two_who_go_side_by_side_one_lets_the_other_ahead() -> None:
    other = replace(_GUARD, entity=96)
    points = replace(
        _points('HUMAN_Move("far");'),
        posts=(
            Stationed("guard", _GUARD, (0.0, 0.0, 0.0), 0.0),
            Stationed("other", other, (0.0, 0.0, 0.3), 0.0),
        ),
        programs={name: read_code('HUMAN_Move("far");') for name in ("guard", "other")},
        entities={"guard": 95, "other": 96},
        stands={"guard": Stand("Guard", (0.0, 0.0, 0.0)), "other": Stand("Other", (0.0, 0.0, 0.3))},
    )
    points = replace(points, world=replace(points.world, things=(_GUARD, other)))
    stage = Stage(players=0)
    stage.set_points(points)
    stage.play(3)
    first, second = stage.fight.troops.bodies.values()
    assert dist(first.position, second.position) > 0.5
    stage.play(12)
    assert first.walk is second.walk is None
    assert 0.55 < dist(first.position[::2], second.position[::2]) < 0.85  # It is a slope.


@pytest.mark.parametrize("later", [0.0, 0.05, 0.3, 0.6])
def test_two_who_come_to_one_place_from_both_sides_end_beside_each_other(later: float) -> None:
    other = replace(_GUARD, entity=96)
    ends = {"guard": (5.0, 0.0, 0.0), "other": (5.0, 0.0, 10.0 + later)}
    points = _points("")
    points = replace(
        points,
        programs={},
        posts=tuple(
            Stationed(name, soldier, ends[name], 0.0)
            for name, soldier in (("guard", _GUARD), ("other", other))
        ),
        entities={"guard": 95, "other": 96},
        stands={name: Stand(name.title(), place) for name, place in ends.items()},
        world=replace(points.world, things=(_GUARD, other)),
    )
    stage = Stage(players=0)
    stage.set_points(points)
    first, second = stage.fight.troops.bodies.values()
    for body in (first, second):
        body.walk = Walk([((5.0, 0.0, 5.0), 0.0)], 0.0)
    stage.play(10)
    assert first.walk is second.walk is None
    assert 0.5 < dist(first.position[::2], second.position[::2]) < 0.85  # Two may step at once.
