"""Soldiers of the map at mounted machine guns; places and times are those recorded on the original."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import replace
from math import atan2, degrees, dist, hypot, pi

import pytest
from test_tactics import _load, _play, _soldier, _stage

from conftest import GAME_DIR
from hd2server.gamefiles.items import FirearmClass
from hd2server.gamefiles.scene import Vector
from hd2server.session import combat, messages, reports
from hd2server.session.gunners import Gunner, _State, sit_down
from hd2server.session.senses import Sight
from hd2server.session.snapshot import GunEvents, Shot, gun_state
from hd2server.session.troops import MapBody
from hd2server.session.world import Gun
from stage import Stage, run_action

pytestmark = pytest.mark.skipif(
    not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present"
)

_GUN = 104
_SEAT = (-45.98, 2.08, 86.34)
_BOARDS = '\nHUMAN_BoardVehicle("w_mg42stand_", true, 0);'
_LEAVES = '\nDelay(2000);\nHUMAN_BoardVehicle("w_mg42stand_", false, 0);'
_FAR_AHEAD = (-45.96, 4.65, 157.3)
_AHEAD = (-45.96, 2.3, 122.8)
_TOO_LOW = (-45.96, 1.1, 105.3)
_OUT = messages.rode(80, reports.Riding(reports.GET_OUT, 0, 0))


def _manned(script: str = _BOARDS, mode: str = "Defensive") -> tuple[Stage, MapBody]:
    stage = _stage(mode, script=script)
    _play(stage, 2)
    return stage, _soldier(stage)


def _gunner(stage: Stage, body: MapBody) -> Gunner:
    return stage.fight.minds._minds[body.number].tactics.gunner


def _shots(
    stage: Stage, seconds: float, until: Callable[[], bool] = lambda: False, entity: int = _GUN
) -> list[float]:
    """Return when the gun fired, by what it had left."""
    guns, gun = stage.fight.guns, stage.fight.vehicles.gun(entity)
    assert gun is not None
    times, left = [], [guns.rounds(gun)]

    def look() -> bool:
        if guns.rounds(gun) < left[0]:
            times.append(stage.now)
        left[0] = guns.rounds(gun)
        return until()

    _play(stage, seconds, look)
    return times


def test_a_script_puts_him_at_the_gun_at_once() -> None:
    stage, body = _manned()
    assert body.seat == (_GUN, 0)
    assert dist(body.position, _SEAT) < 0.01
    assert degrees(body.yaw) == pytest.approx(89, abs=1)
    assert messages.rode(80, reports.Riding(reports.GET_IN, _GUN, 0)) in stage.sent
    assert stage.fight.guns.states() is not None
    assert stage.fight.guns.states() is None


def test_a_script_takes_him_away() -> None:
    stage, body = _manned(_BOARDS + _LEAVES)
    _play(stage, 3)
    assert body.seat is None
    assert _OUT in stage.sent


def test_a_walk_does_not_take_him_away_and_holds_the_script() -> None:
    """Recorded: neither the walk nor the order to get out behind it was seen for 24 seconds."""
    stage, body = _manned(_BOARDS + '\nHUMAN_Move("39_01");' + _LEAVES)
    _play(stage, 20)
    assert body.seat == (_GUN, 0)
    assert body.walk is None
    assert dist(body.position, _SEAT) < 0.01
    assert _OUT not in stage.sent


def test_boarding_twice_tells_nothing_new() -> None:
    stage, body = _manned(_BOARDS + _BOARDS)
    _play(stage, 2)
    assert body.seat == (_GUN, 0)
    ride = messages.rode(80, reports.Riding(reports.GET_IN, _GUN, 0))
    assert stage.sent.count(ride) == 1


def test_a_gunner_who_dies_leaves_the_seat() -> None:
    stage, body = _manned()
    player = stage.peers[0]
    body.pitch = 0.1
    x, y, z = _SEAT
    shot = Shot((0.0, 0.0, 1.0), (x, y + 1.5, z - 1.5))
    for _ in range(10):
        run_action(lambda: stage.fight.shoot(player, shot))
        run_action(lambda: stage.fight._strike(player, shot, combat.MOUNTED[216], None))
    assert not body.health
    assert (body.seat, body.pitch) == (None, 0.0)
    assert stage.fight.vehicles.is_free((_GUN, 0))


def test_a_new_round_empties_the_seat_and_fills_the_gun() -> None:
    stage, _ = _manned()
    guns, gun = stage.fight.guns, stage.fight.vehicles.gun(_GUN)
    assert gun is not None
    guns.fire(gun)
    stage.fight.vehicles.clear()
    stage.fight.guns.clear()
    assert stage.fight.vehicles.is_free((_GUN, 0))
    guns.take(gun)
    assert guns.rounds(gun) == 75


def test_a_gun_without_magazines_begins_full_and_he_leaves_it_when_it_is_spent() -> None:
    """Recorded on Libya3: 75 shots, no word about the end, and he gets up 44 seconds later."""
    stage, body = _manned("")
    vehicles, guns = stage.fight.vehicles, stage.fight.guns
    gun = vehicles.gun(_GUN)
    assert gun is not None
    bare = replace(gun, item=0, magazines=())
    vehicles._guns[_GUN] = bare
    assert guns.ammunition(bare) == 216
    assert sit_down(stage.fight, body, bare, 0)
    assert guns.rounds(bare) == 75
    run_action(lambda: stage.fight.minds.begin(body))
    guns._rounds[_GUN, 0] = 3
    stage.peers[0].position = _FAR_AHEAD
    assert len(_shots(stage, 20)) == 3
    took = _play(stage, 60, lambda: body.seat is None)
    assert 24 < took < 45
    assert guns.is_spent(bare)
    sight = Sight(stage.peers[0], (0, 1, 2), is_last_free=True)
    points = stage.fight.points
    assert points is not None
    assert _gunner(stage, body).find([sight], tuple(range(len(points.ways.points)))) is None


def test_he_boards_only_a_whole_gun_and_only_beside_it() -> None:
    stage, body = _manned("")
    run_action(lambda: stage.fight.minds.begin(body))
    gunner, gun = _gunner(stage, body), stage.fight.vehicles.gun(_GUN)
    assert gun is not None
    x, y, z = _SEAT
    body.position = x, y, z - 4.0
    assert not gunner.board(gun)
    body.position = x, y, z - 1.0
    stage.fight.charges.set_state(_GUN, 2)
    assert not gunner.is_usable(gun)
    assert not gunner.board(gun)


def test_he_leaves_a_gun_that_is_blown_up() -> None:
    stage, body = _manned()
    stage.peers[0].position = _AHEAD
    _play(stage, 3)
    stage.fight.charges.set_state(_GUN, 2)
    _play(stage, 1)
    assert body.seat is None


def test_who_came_by_himself_leaves_when_nobody_comes_any_more() -> None:
    stage, body = _manned("")
    body.position, body.yaw = (_SEAT[0], _SEAT[1], _SEAT[2] - 1.0), pi / 2
    stage.peers[0].position = _AHEAD
    run_action(lambda: stage.fight.minds.begin(body))
    _play(stage, 12, lambda: body.seat is not None)
    stage.peers[0].position = (-45.96, -30.0, 60.0)
    took = _play(stage, 60, lambda: body.seat is None)
    assert 14 < took < 45


def test_a_seat_that_is_taken() -> None:
    stage, body = _manned()
    vehicles, player = stage.fight.vehicles, stage.peers[0]
    ride = reports.Riding(reports.GET_IN, _GUN, 0)
    vehicles.act(player, ride)
    assert player.seat is None
    body.health = 0
    vehicles.act(player, ride)
    assert player.seat == (_GUN, 0)
    body.health, body.seat = 100, None
    assert not vehicles.board(body, (_GUN, 0))


def test_he_fires_bursts_and_loads() -> None:
    stage, _ = _manned()
    stage.peers[0].position = _FAR_AHEAD
    times = _shots(stage, 90)
    gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
    in_burst = [gap for gap in gaps if gap < 0.35]
    # Recorded: 0.15 s between two shots, pauses of 0.4 to 6.9 s, 75 shots in 24 to 26 s.
    assert sum(in_burst) / len(in_burst) == pytest.approx(0.15, abs=0.02)
    assert all(gap < 7.6 for gap in gaps)
    assert len(times) > 75
    assert times[75] - times[74] >= 4.5
    assert 15 < times[74] - times[0] < 80


def test_the_scatter_and_the_reach_of_the_gun() -> None:
    stage, body = _manned()
    gun = stage.fight.vehicles.gun(_GUN)
    assert gun is not None and gun.mount is not None
    mount = gun.mount
    assert [round(degrees(n)) for n in (mount.up, mount.down, mount.left, mount.right)] == [
        *(15, 5, 30, 30)
    ]
    assert degrees(mount.yaw) == pytest.approx(89, abs=1)
    x, y, z = mount.origin
    assert mount.reaches((x, y, z + 20))
    assert not mount.reaches((x, y - 2, z + 20))
    assert mount.reaches((x, y + 5, z + 20))
    assert not mount.reaches((x, y + 6, z + 20))
    assert mount.reaches((x + 11, y, z + 20))
    assert not mount.reaches((x + 12.5, y, z + 20))
    assert not mount.reaches((x, y, z - 20))
    assert mount.held((0.0, -1.0, 1.0))[1] == pytest.approx(-0.087, abs=0.001)
    stage.peers[0].position = _AHEAD
    yaws = []
    for _ in range(40):
        _play(stage, 0.5)
        yaws.append(degrees(body.yaw))
    assert max(yaws) - min(yaws) > 3  # Recorded: 84 to 94 degrees.
    assert 81 < min(yaws) < max(yaws) < 99


@pytest.mark.parametrize("place", [_TOO_LOW, (-45.96, 2.7, 93.3)])
def test_he_leaves_when_somebody_is_too_near(place: tuple[float, float, float]) -> None:
    stage, body = _manned()
    stage.peers[0].position = place
    _play(stage, 4, lambda: body.seat is None)
    assert body.seat is None
    assert _OUT in stage.sent
    assert not _shots(stage, 0.1)


def test_a_zombie_fires_too() -> None:
    """Recorded: the first shot 1.7 seconds after the player came, although this kind never leaves."""
    stage, body = _manned(mode="Zombie")
    stage.peers[0].position = _AHEAD
    assert _shots(stage, 6)
    assert body.seat is not None


def test_when_nobody_comes_any_more_he_stays_there() -> None:
    stage, body = _manned()
    stage.peers[0].position = _AHEAD
    _play(stage, 6)
    assert body.number in stage.fight.minds._minds
    stage.peers[0].position = (-45.96, -30.0, 60.0)
    took = _play(stage, 60, lambda: body.number not in stage.fight.minds._minds)
    assert 14 < took < 45
    assert body.seat is not None


def test_he_goes_to_a_free_gun_by_himself() -> None:
    stage, body = _manned("")
    x, y, z = _SEAT
    body.position, body.yaw = (x, y, z - 1.0), pi / 2
    player = stage.peers[0]
    player.position = _AHEAD
    run_action(lambda: stage.fight.minds.begin(body))
    assert _play(stage, 12, lambda: body.seat is not None) < 11
    assert _shots(stage, 6)


def test_a_gun_far_away_or_near_the_enemy_is_of_no_use() -> None:
    stage, body = _manned("")
    run_action(lambda: stage.fight.minds.begin(body))
    gunner, points = _gunner(stage, body), stage.fight.points
    assert points is not None
    places = tuple(range(len(points.ways.points)))
    player = stage.peers[0]
    x, y, z = _SEAT

    def is_found(place: tuple[float, float, float], metres: float) -> bool:
        body.position, player.position = (x, y, z - metres), place
        return gunner.find([Sight(player, (0, 1, 2), is_last_free=True)], places) is not None

    assert is_found(_AHEAD, 1.0)
    assert not is_found((_AHEAD[0], y, z + 10), 1.0)  # Nearer than 12 m.
    assert is_found(_AHEAD, 8.0)
    assert not is_found((x, y, z + 21), 8.0)  # Nearer than 30 m.
    assert not is_found(_AHEAD, 10.5)
    vehicles = stage.fight.vehicles
    vehicles.act(player, reports.Riding(reports.GET_IN, _GUN, 0))
    assert not is_found(_AHEAD, 1.0)


def test_a_player_who_joins_is_told_of_his_seat() -> None:
    stage, body = _manned()
    points = stage.fight.points
    assert points is not None
    told = stage.fight.troops.now(points.world)
    (soldier,) = [thing for thing in told.things if thing.entity == body.number]
    assert soldier == replace(soldier, seat=(_GUN, 0))


def test_the_state_of_a_gun() -> None:
    """The bits of recorded states: how full it is, one shot, and the last one."""
    value, width = gun_state(GunEvents(rounds=75))
    assert width == 2 + 3 + 3 + 10 + 3
    assert value >> 8 & 1023 == 75
    assert gun_state(GunEvents(0, 1)) == (0b100_00_000_000_10, 13)
    assert gun_state(GunEvents(0, 1, is_empty=True))[1] == 19
    crew = GunEvents(1, 1), GunEvents(2, rounds=1)
    assert gun_state(*crew, is_on_car=True)[1] == 2 + 8 + 16 + 3 + 1


@pytest.mark.parametrize("mode", ["Zombie", "Defensive", "Aggressive"])
def test_he_ends_his_burst_when_the_target_dies(mode: str) -> None:
    stage, body = _manned(mode=mode)
    peer = stage.peers[0]
    peer.position, peer.has_soldier = _AHEAD, True
    assert _shots(stage, 6)
    gunner = _gunner(stage, body)
    _play(stage, 10, lambda: gunner._state is _State.FIRES)
    gunner._left = 2.0
    guns, gun = stage.fight.guns, stage.fight.vehicles.gun(_GUN)
    assert gun is not None
    peer.health, before = 0, guns.rounds(gun)

    def go_on() -> None:
        for _ in range(20):
            stage.fight.scripts.advance(stage.now)
            stage.now += 0.1

    run_action(go_on)
    assert before - guns.rounds(gun) >= 10


# --- Cannons ---------------------------------------------------------------------

_FLAK, _PAK = 111, 113
_BEFORE_FLAK, _BEFORE_PAK = (55.1, 10.45, 44.1), (26.63, 4.87, 146.1)


def _at_a_cannon(name: str, cannon: int, place: Vector) -> tuple[Stage, MapBody, Gun]:
    """Return Sicily 1 with one soldier and his script, who goes to a cannon by himself, and a player before it."""
    points, walls, items, figures = _load("co_sicily1")
    stage = Stage(players=1)
    stage.fight.walls, stage.fight.figures = walls, figures
    stage.fight.random = random.Random(3)
    stage.set_points(replace(points, programs={name: points.programs[name]}))
    stage.fight.things.table = items
    body = stage.fight.troops.named(name)
    assert body is not None
    for other in stage.fight.troops.bodies.values():
        other.is_hidden = other is not body
    stage.peers[0].position = place
    # On the original he stood at the Flak with his back to them; the shots of others told him.
    body.yaw = atan2(place[2] - body.position[2], place[0] - body.position[0])
    gun = stage.fight.vehicles.gun(cannon)
    assert gun is not None
    _play(stage, 15, lambda: body.seat is not None)
    assert body.seat == (cannon, 0)
    return stage, body, gun


def test_a_flak_fires_at_the_player() -> None:
    stage, body, gun = _at_a_cannon("it_23", _FLAK, _BEFORE_FLAK)
    assert stage.fight.guns.rounds(gun) == 20
    assert len(_shots(stage, 5, entity=_FLAK)) > 5
    assert body.seat == (_FLAK, 0)


def test_a_shell_of_a_soldier_explodes_in_his_name() -> None:
    stage, body, gun = _at_a_cannon("it_23", _FLAK, _BEFORE_FLAK)
    peer = stage.peers[0]
    peer.health, peer.protected_until = 585, 0.0
    assert gun.mount is not None
    x, y, z = gun.mount.origin
    way = _BEFORE_FLAK[0] - x, _BEFORE_FLAK[1] + 1.2 - y, _BEFORE_FLAK[2] - z
    stage.sent.clear()
    direction = way[0] / hypot(*way), way[1] / hypot(*way), way[2] / hypot(*way)
    shot = Shot(direction, gun.mount.muzzle(direction))
    run_action(lambda: stage.fight.fire(body, shot, stage.fight.guns.ammunition(gun), gun.weapon))
    assert peer.health == 0
    told = messages.blown_up(0, 0, body.number, ())
    assert any(record[:6] == told[:6] for record in stage.sent)


def test_who_sits_at_a_pak_aims_but_never_fires() -> None:
    stage, body, gun = _at_a_cannon("it_10", _PAK, _BEFORE_PAK)
    _play(stage, 25)
    x, _, z = body.position
    way = atan2(_BEFORE_PAK[2] - z, _BEFORE_PAK[0] - x)
    assert degrees(body.yaw) == pytest.approx(degrees(way), abs=2)
    assert body.seat == (_PAK, 0)
    assert stage.fight.guns.rounds(gun) == 1


def test_cannons_have_their_times_from_the_table() -> None:
    items = _load("co_sicily1")[2]
    flak, pak = items[46].firearm, items[259].firearm
    assert flak is not None and pak is not None
    assert (flak.kind, flak.interval, flak.loading) == (FirearmClass.CANNON, 0.3, 3.5)
    assert (pak.kind, pak.interval, pak.loading) == (FirearmClass.CANNON, 3.0, 3.0)
    assert all(items[number].firearm is None for number in (39, 62, 264))
