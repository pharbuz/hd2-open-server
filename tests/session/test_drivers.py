"""Soldiers of the map who drive; what it is compared with was recorded in December 2026."""

from __future__ import annotations

from dataclasses import replace
from math import cos, dist, hypot, pi, sin

import pytest

from conftest import GAME_DIR
from hd2dev import decode
from hd2server.gamefiles.cars import CarModel, Gear
from hd2server.gamefiles.game_map import GameFiles, MapModels, Surface, load_map
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.scene import Vector
from hd2server.gamefiles.script_language import read_code
from hd2server.gamefiles.ways import Ways
from hd2server.session import messages, reports
from hd2server.session.drivers import _lying, handling
from hd2server.session.driving import Curve, Drive, Handling, Pose, roll, stop, through
from hd2server.session.map_soldiers import MapSoldier, Stationed
from hd2server.session.maps import AFRICA1, playable
from hd2server.session.snapshot import Engine, Geometry, VehicleState, car_under_way
from hd2server.session.world import Car, World
from stage import CAR, Stage

_HANDLING = Handling(push=4.0, drag=0.15, scrub=1.0, brakes=5.0, bend=0.3, lock_time=0.2)
_FLAT = 0.0, 1.0, 0.0
_DRIVER, _RIDER = 95, 96


def _go(drive: Drive, pose: Pose, seconds: float = 60) -> tuple[Pose, float]:
    """Drive until he is there; return where that is and how long it took."""
    for tick in range(round(seconds * 20)):
        if drive.is_over:
            return pose, tick / 20
        pose = drive.go(pose, _HANDLING, 0.05)
    return pose, seconds


def test_curve_goes_through_its_points() -> None:
    curve = Curve([(0.0, 0.0, 0.0), (10.0, 2.0, 0.0), (10.0, 2.0, 10.0)])
    assert (curve.at(0, 0.0)[0], curve.at(0, 1.0)[0]) == (curve.points[0], curve.points[1])
    assert curve.at(0, 1.0) == curve.at(1, 0.0) == ((10.0, 2.0, 0.0), (5.0, 1.0, 5.0))
    assert curve.at(0, 0.0)[1] == (5.0, 1.0, 0.0)  # Half the way to the next.
    assert curve.nearest((4.0, 2.0, 1.0), 0)[0] == 0
    assert curve.nearest((11.0, 2.0, 1.0), 0)[0] == 1  # Past the first piece.
    assert curve.nearest((-1.0, 0.0, 0.0), 0)[1] < 0


def test_bends_are_cut_by_their_radii() -> None:
    corner = (10.0, 0.0, 0.0)
    cut = through([(corner, 2.0)], (0.0, 0.0, 0.0), (10.0, 0.0, 10.0)).points[1]
    assert dist(cut, corner) == pytest.approx(2.0)
    assert cut[0] == pytest.approx(10 - 2**0.5)
    assert cut[2] == pytest.approx(2**0.5)
    straight = through([((5.0, 0.0, 0.0), 2.0)], (0.0, 0.0, 0.0), corner)
    assert straight.points == [(0.0, 0.0, 0.0), (5.0, 0.0, 0.0), corner]
    assert through([(corner, 2.0)], (0.0, 0.0, 0.0), corner).pieces == 1  # No point comes twice.


def test_driver_keeps_his_speed_and_stops_at_the_end() -> None:
    curve = Curve([(0.0, 0.0, 0.0), (60.0, 0.0, 0.0), (120.0, 0.0, 0.0)])
    pose, drive, fastest = Pose((0.0, 0.0, 0.0), 0.0), Drive(curve, 8.0), 0.0
    while not drive.is_over:
        pose = drive.go(pose, _HANDLING, 0.05)
        fastest = max(fastest, pose.speed)
    assert 6.0 < fastest < 8.0  # Against what holds the car back he never quite gets there.
    assert dist(pose.position, (120.0, 0.0, 0.0)) < 2.1
    for _ in range(60):
        pose = stop(pose, _HANDLING, 0.05)
    assert pose.speed == 0


def test_driver_goes_round_a_bend_more_slowly() -> None:
    curve = Curve([(0.0, 0.0, 0.0), (40.0, 0.0, 0.0), (40.0, 0.0, 40.0)])
    pose, drive = Pose((0.0, 0.0, 0.0), 0.0), Drive(curve, 10.0)
    while not drive.is_over:
        pose = drive.go(pose, _HANDLING, 0.05)
        assert pose.position[0] < 45
    assert hypot(pose.position[0] - 40, pose.position[2] - 40) < 2.1
    assert pose.heading == pytest.approx(pi / 2, abs=0.2)


def test_driver_goes_backwards_when_the_speed_is_below_zero() -> None:
    pose, _ = _go(Drive(Curve([(0.0, 0.0, 0.0), (-20.0, 0.0, 0.0)]), -3.0), Pose((0, 0, 0), 0.0))
    assert pose.position[0] < -17
    assert pose.heading == pytest.approx(0.0, abs=0.01)


def test_driver_who_stands_backs_out() -> None:
    wall = replace(_HANDLING, push=0.0)
    drive, pose = Drive(Curve([(0.0, 0.0, 0.0), (20.0, 0.0, 0.0)]), 5.0), Pose((0, 0, 0), 0.0)
    for _ in range(64):  # Something holds the car for 3.2 seconds;
        pose = drive.go(pose, wall, 0.05)
    assert pose.speed == 0
    pose = drive.go(pose, _HANDLING, 0.05)
    assert pose.speed < 0


def test_driver_gives_up_a_piece_after_a_while() -> None:
    wall = replace(_HANDLING, push=0.0)
    drive, pose = Drive(Curve([(0.0, 0.0, 0.0), (20.0, 0.0, 0.0)]), 5.0), Pose((0, 0, 0), 0.0)
    for _ in range(95):
        pose = drive.go(pose, wall, 0.05)
    assert not drive.is_over
    for _ in range(10):
        pose = drive.go(pose, wall, 0.05)
    assert drive.is_over


def test_slopes_slow_down() -> None:
    level, up = (
        Drive(Curve([(0, 0, 0), (50, 0, 0)]), 8.0).go(pose, _HANDLING, 0.05)
        for pose in (Pose((0, 0, 0), 0.0, 5.0), Pose((0, 0, 0), 0.0, 5.0, climb=0.2))
    )
    assert level.speed - up.speed == pytest.approx(9.81 * 0.05 * 0.2 / hypot(1, 0.2))


def test_car_that_shall_stand_does_not_creep_downhill() -> None:
    for climb in (-0.4, 0.4):
        pose = Pose((0, 0, 0), 0.0, climb=climb)
        for _ in range(100):
            pose = stop(pose, _HANDLING, 0.05)
        assert pose.position == (0, 0, 0)


def test_car_without_known_gears_has_an_engine_that_says_nothing() -> None:
    model = CarModel(4, 50.0, 0.0, ())
    assert (model.gear(3.0, 1), model.engine(3.0, 1), model.gear(-1.0, 1)) == (1, 0.0, -1)


def test_handling_follows_the_power_for_the_weight() -> None:
    truck = CarModel(4, 50.0, 23.0, (), mass=4000.0, power=110.0)
    jeep = CarModel(4, 50.0, 23.4, (), mass=1200.0, power=55.0)
    tank = CarModel(4, 50.0, 7.0, (), mass=19500.0, power=250.0)
    assert handling(jeep).push > handling(truck).push
    assert handling(tank).bend == 0.35


def test_state_of_a_car_that_is_driven_is_understood() -> None:
    geometry = Geometry.of_map((-100.0, -10.0, -100.0), (100.0, 40.0, 100.0))
    engine = Engine(wheels=6, gear=2, steering=0.0, speed=196 / 255)
    body = car_under_way(130, ((1.0, 0.0, 2.0), _FLAT, 0.5), (0.5, -0.25), engine, geometry)
    car = replace(CAR, model=replace(CAR.model, wheels=6))
    points = replace(AFRICA1, geometry=geometry, world=World((car,), 200))
    session = decode.Session(points=points)
    _, text, understood = decode.describe(body, session, from_client=False, state=True)
    assert understood, text
    assert "gear=2 " in text
    assert "engine=196" in text


# --- With a script ---------------------------------------------------------

_ROADS = Ways(
    ((2.0, 0.0, 0.0), (40.0, 0.0, 0.0), (40.0, 0.0, 40.0)),
    (((1, 38 * 224),), ((0, 38 * 224), (2, 40 * 224)), ((1, 40 * 224),)),
    {"end": 2, "near": 1},
    (2.0, 2.0, 2.0),
)
_CAR = replace(
    CAR,
    axis=(0.0, 1.0, 0.0),
    angle=-pi / 2,  # It looks to where x grows.
    model=replace(CAR.model, gears=(Gear(4.0, 80.0, 30.0), Gear(1.0, 101.0, 30.0)), reverse=4.0),
)


def _stage(script: str) -> Stage:
    soldiers = [MapSoldier(number, messages.AXIS, 0xFF, 400) for number in (_DRIVER, _RIDER)]
    stage = Stage(players=1)
    begin = 'frame c; FRM_FindFrame(c, "car"); HUMAN_BoardVehicle(c, 1, %d);'
    programs = {"driver": begin % 0 + script, "rider": begin % 1}
    stage.set_points(
        replace(
            AFRICA1,
            world=World((*soldiers, _CAR), 200),
            posts=tuple(
                Stationed(name, soldier, (3.0, 0.0, 3.0), 0.0)
                for name, soldier in zip(programs, soldiers, strict=True)
            ),
            programs={name: read_code(text) for name, text in programs.items()},
            entities={"car": 130, "driver": _DRIVER, "rider": _RIDER},
            roads=_ROADS,
        )
    )
    stage.sent.clear()
    return stage


def _place(stage: Stage) -> Vector:
    car = stage.vehicles.car(130)
    assert car is not None
    return car.position


def _saved(stage: Stage) -> object:
    return stage.fight.scripts._saved.get(1)


def test_script_waits_until_the_driver_is_there() -> None:
    stage = _stage('HUMAN_Drive("end", 40); SaveGameValue(1, 1);')
    stage.play(5)
    assert not _saved(stage)
    assert stage.fight.drivers.under_way == {130}
    for number in (_DRIVER, _RIDER):  # Both go along.
        assert dist(stage.fight.troops.bodies[number].position, _place(stage)) < 1.5
    stage.play(20)
    assert _saved(stage)
    assert dist(_place(stage), _ROADS.points[2]) < 3
    car = stage.vehicles.car(130)
    assert car is not None
    ahead = car.locate((0.0, 0.0, 1.0))
    assert ahead[2] - car.position[2] > 0.95  # It looks to where it came.


def test_riders_look_to_where_the_car_goes() -> None:
    stage = _stage('HUMAN_Drive("end", 40);')
    stage.play(1)
    riders = [stage.fight.troops.bodies[number] for number in (_DRIVER, _RIDER)]
    assert [body.yaw for body in riders] == pytest.approx([0.0, 0.0], abs=0.3)
    stage.play(24)
    assert [body.yaw for body in riders] == pytest.approx([pi / 2] * 2, abs=0.2)


@pytest.mark.parametrize("heading", [-2.9, -pi / 2, -0.4, 0.0, 1.0, pi / 2, 3.0])
@pytest.mark.parametrize("up", [_FLAT, (0.6, 0.8, 0.0), (0.0, 0.8, -0.6)])
def test_car_lies_on_its_slope_and_looks_ahead(heading: float, up: Vector) -> None:
    axis, angle = _lying(heading, up)
    car = replace(CAR, axis=axis, angle=angle)
    assert car.locate((0.0, 1.0, 0.0)) == pytest.approx(up, abs=1e-6)
    ahead = car.locate((0.0, 0.0, 1.0))
    if up == _FLAT:
        assert ahead == pytest.approx((cos(heading), 0.0, sin(heading)), abs=1e-6)
    assert ahead[0] * cos(heading) + ahead[2] * sin(heading) > 0.6
    assert sum(a * b for a, b in zip(ahead, up, strict=True)) == pytest.approx(0, abs=1e-6)


def test_car_that_stands_is_not_under_way() -> None:
    """Then it is told of once a second like every other one; the driver may still sit in it."""
    stage = _stage(
        'HUMAN_Drive("near", 40); SaveGameValue(1, 1); Delay(9000);' + 'HUMAN_Drive("end", 40);'
    )
    while not _saved(stage):
        stage.play(1)
    stage.play(5)
    assert not stage.fight.drivers.under_way
    assert stage.fight.troops.bodies[_DRIVER].seat == (130, 0)
    stage.play(25)
    assert dist(_place(stage), _ROADS.points[2]) < 3


def test_driver_stops_without_a_name() -> None:
    stage = _stage('HUMAN_Drive("near", 40); HUMAN_Drive("", 0); SaveGameValue(1, 1);')
    stage.play(15)
    assert _saved(stage)
    before = _place(stage)
    stage.play(2)
    assert _place(stage) == before


def test_only_a_driver_drives() -> None:
    stage = _stage('HUMAN_BoardVehicle(c, 0, 0); HUMAN_Drive("end", 40); SaveGameValue(1, 1);')
    stage.play(2)
    assert _saved(stage)
    assert not stage.fight.drivers.under_way


def test_car_rolls_out_when_the_driver_dies() -> None:
    stage = _stage('HUMAN_Drive("end", 40);')
    stage.play(3)
    stage.fight.troops.bodies[_DRIVER].health = 0
    stage.play(4)
    before = _place(stage)
    assert before[0] < 38
    assert not stage.fight.drivers.under_way
    stage.play(1)
    assert _place(stage) == before


def _leave(speed: float, *, mass: float = 1000, wall: Wall | None = None) -> Stage:
    """Let a player drive the car of the stage towards larger x and get out."""
    stage = Stage(replace(_CAR, model=replace(_CAR.model, mass=mass, top_speed=30.0)), players=2)
    stage.fight.walls = wall
    stage.ride(0, 0)
    stage.vehicles.follow(VehicleState(130, 0, 0, 0, (5.0, 0.0, 0.0), velocity=(speed, 0.0)))
    stage.play(0.1)
    assert _place(stage) == (5.0, 0.0, 0.0)  # So long only his client moves it.
    stage.vehicles.act(stage.peers[0], reports.Riding(reports.GET_OUT, 130, 0))
    return stage


class Wall:
    """One wall across the way, at a place along x."""

    lost = 0

    def __init__(self, x: float) -> None:
        self.x = x

    def first_surface(self, origin: Vector, way: Vector, length: float) -> Surface | None:
        if way[1] < -0.9:
            return Surface(origin[1], (0.0, 1.0, 0.0))  # The ground is at 0.
        away = (self.x - origin[0]) / way[0]
        return Surface(away, (-1.0, 0.0, 0.0)) if 0 <= away <= length else None


@pytest.mark.parametrize(
    ("mass", "speed", "recorded"),
    [
        (1000, 3.0, (1.49, 1.89)),
        (1000, 8.0, (1.87, 3.10)),
        (1000, 11.0, (4.82, 6.02)),
        (1000, 14.0, (6.06, 8.58)),
        (1000, 18.0, (14.42, 14.61)),
        (20000, 3.5, (2.20, 2.00)),
        (20000, 5.0, (0.45, 0.51)),
        (20000, 8.0, (1.40, 1.40)),
    ],
)
def test_car_without_a_driver_brakes(
    mass: float, speed: float, recorded: tuple[float, float]
) -> None:
    """The ways of a jeep, a Kuebelwagen, a Sherman and a Panzer III on the original."""
    stage = _leave(speed, mass=mass)
    stage.play(0.2)
    assert stage.fight.drivers.under_way == {130}
    stage.play(3)
    assert not stage.fight.drivers.under_way
    way = _place(stage)[0] - 5
    assert min(recorded) - 1.3 < way < max(recorded) + 1.3
    stage.play(1)
    assert _place(stage)[0] - 5 == way


class Slope:
    """Ground that rises along x, and nothing else."""

    lost = 0

    def __init__(self, rise: float) -> None:
        self.rise = rise

    def first_surface(self, origin: Vector, way: Vector, length: float) -> Surface | None:
        above, nearer = origin[1] - self.rise * origin[0], self.rise * way[0] - way[1]
        away = above / nearer if nearer > 1e-9 else -1.0
        size = hypot(1, self.rise)
        normal = -self.rise / size, 1 / size, 0.0
        return Surface(away, normal) if 0 <= away <= length else None


def _hand_over(stage: Stage, number: int, place: Vector, speed: float) -> None:
    """Let a player drive the car to a place and get out there."""
    stage.ride(number, 0)
    state = VehicleState(130, 0, 0, 0, place, velocity=(speed, 0.0))
    stage.vehicles.follow(state)
    stage.vehicles.act(stage.peers[number], reports.Riding(reports.GET_OUT, 130, 0))


def test_car_left_in_a_jump_comes_down() -> None:
    stage = Stage(_CAR, players=2)
    stage.fight.walls = Slope(0.0)
    _hand_over(stage, 0, (5.0, 1.9, 0.0), 15.0)
    stage.play(0.2)
    assert 1.5 < _place(stage)[1] < 1.9
    stage.play(3)
    assert _place(stage)[1] == pytest.approx(0.13)
    assert not stage.fight.drivers.under_way
    # The next driver's car stays on the ground.
    _hand_over(stage, 1, (5.0, 0.13, 0.0), 8.0)
    for _ in range(40):
        stage.play(0.05)
        assert _place(stage)[1] == pytest.approx(0.13)


@pytest.mark.parametrize("rise", [-0.6, 0.36, 0.6])
def test_steep_ground_is_no_wall(rise: float) -> None:
    stage = Stage(_CAR, players=1)
    stage.fight.walls = Slope(rise)
    _hand_over(stage, 0, (5.0, 5 * rise + 0.13, 0.0), 10.0)
    stage.play(3)
    x, y, _ = _place(stage)
    assert x - 5 == pytest.approx(10**2 / 23, abs=0.1)
    assert y == pytest.approx(x * rise + 0.13, abs=0.01)


def test_car_on_its_roof_stays() -> None:
    stage = Stage(replace(_CAR, axis=(1.0, 0.0, 0.0), angle=pi), players=1)
    _hand_over(stage, 0, (5.0, 0.5, 0.0), 5.0)
    stage.play(1)
    assert _place(stage) == (5.0, 0.5, 0.0)
    assert not stage.fight.drivers.under_way


def test_car_rolls_backwards_too() -> None:
    pose = roll(Pose((0.0, 0.0, 0.0), 0.0, -4.0), 2.0, 1.0)
    assert (pose.position[0], pose.speed) == pytest.approx((-3.0, -2.0))
    pose = roll(pose, 2.0, 5.0)  # It stands after one second of them.
    assert (pose.position[0], pose.speed) == pytest.approx((-4.0, 0.0))


def test_wall_stops_a_car_without_a_driver() -> None:
    stage = _leave(18.0, wall=Wall(12.0))
    stage.play(3)
    assert 8 < _place(stage)[0] < 10.1
    assert not stage.fight.drivers.under_way


def test_who_gets_in_again_drives_himself() -> None:
    stage = _leave(18.0)
    stage.play(0.2)
    stage.ride(0, 0)
    before = _place(stage)
    stage.play(1)
    assert _place(stage) == before
    assert not stage.fight.drivers.under_way


def test_car_of_a_silent_driver_stays() -> None:
    stage = Stage(_CAR, players=1)
    stage.ride(0, 0)
    stage.vehicles.follow(VehicleState(130, 0, 0, 0, velocity=(9.0, 0.0)))
    stage.vehicles._followed_at[130] -= 5
    stage.peers[0].seat = None
    stage.play(1)
    assert _place(stage) == _CAR.position


def test_car_without_a_driver_says_nothing_of_its_engine() -> None:
    """As in the recordings: the mode of a car that goes, and no wheels, gear and steering."""
    stage = _leave(14.0)
    stage.play(0.1)
    (state,) = stage.fight.drivers.states(100.0)
    points = stage.fight.points
    assert points is not None
    session = decode.Session(points=replace(points, world=World((_CAR,), 200)))
    _, text, understood = decode.describe(state, session, from_client=False, state=True)
    assert understood, text
    assert "mode=1" in text
    assert "gear" not in text


def test_driver_goes_to_a_player() -> None:
    stage = _stage("HUMAN_DriveNearPlayer(15);")
    stage.peers[0].position = (45.0, 0.0, 41.0)
    stage.play(30)
    assert dist(_place(stage), _ROADS.points[2]) < 3
    far = _stage("HUMAN_DriveNearPlayer(15); SaveGameValue(1, 1);")
    far.play(1)
    assert _saved(far)  # No road is within 20 metres of anybody.


def test_wreck_kills_soldiers_inside() -> None:
    stage = _stage('HUMAN_Drive("end", 40);')
    stage.play(3)
    car = stage.vehicles.car(130)
    assert car is not None
    stage.fight.wrecks._wreck(car, None)
    assert [stage.fight.troops.bodies[n].health for n in (_DRIVER, _RIDER)] == [0, 0]
    stage.play(1)
    assert not stage.fight.drivers.under_way


def test_states_come_ten_times_a_second() -> None:
    stage = _stage('HUMAN_Drive("end", 40);')
    stage.play(2)
    drivers = stage.fight.drivers
    told = [len(list(drivers.states(100 + tick / 16))) for tick in range(16)]
    assert sum(told) == 8  # Every other time
    stage.fight.clear()
    assert not drivers.under_way


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_truck_of_burgundy1_drives_its_road() -> None:
    """The original was at (-51.8, -131.0) 12 s after it began, and at the sharp bend after 26 s."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        models = MapModels(files, "co_burgundy1")
        points, walls = playable(load_objects(models), "co_burgundy1"), load_map(models)
    assert points is not None
    name = "bu1_driver01"
    stage = Stage(players=1)
    stage.fight.walls = walls
    program = """HUMAN_BoardVehicle("La_OpelE_02", 1, 0); HUMAN_Drive("path01_02", 70);
        HUMAN_Drive("path01_03", 30); HUMAN_Drive("path01_04", 60);"""
    stage.set_points(replace(points, programs={name: read_code(program)}))
    seat = None
    trail = []
    for _ in range(45):
        stage.play(1)
        body = stage.fight.troops.named(name)
        assert body is not None
        seat = seat or body.seat
        assert seat is not None
        car = stage.vehicles.car(seat[0])
        assert isinstance(car, Car)
        trail.append(car.position)
    for place in ((-51.8, 0.0, -131.0), (-52.7, 0.0, -100.9), (-55.9, 0.0, 19.3)):
        assert min(hypot(x - place[0], z - place[2]) for x, _, z in trail) < 6
    bend = min(range(len(trail)), key=lambda i: dist(trail[i], (-55.9, trail[i][1], 19.3)))
    assert 25 <= bend + 1 <= 31
    x, y, z = trail[-1]
    assert x > -40
    assert z == pytest.approx(23.5, abs=3)
    assert abs(y) < 1  # On the ground all the way.
