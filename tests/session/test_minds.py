"""How soldiers of the map shoot; times and numbers are those recorded on the original."""

from __future__ import annotations

import logging
import random
from dataclasses import replace
from math import pi, radians

import pytest

from hd2server.gamefiles.game_map import GameMap
from hd2server.gamefiles.items import Firearm, FirearmClass, Item, Kind
from hd2server.gamefiles.script_language import read_code
from hd2server.session import combat, messages
from hd2server.session.loadout import IN_BAGS, ON_SHOULDER
from hd2server.session.map_soldiers import Carried, MapSoldier, Stationed
from hd2server.session.maps import AFRICA1, SpawnPoints
from hd2server.session.peer import Peer
from hd2server.session.snapshot import LOADED, LOWERS, RAISES, SHOOTS, Shot
from hd2server.session.troops import MapBody
from stage import Stage, run_action

_P08, _KAR98, _MP40, _CLIP, _MAGAZINE = 0, 4, 18, 193, 199
_WEAPON, _LOAD = 500, 501  # Objects.
_ITEMS = {
    _P08: Item(1.0, 1, Kind.WEAPON, _CLIP, firearm=Firearm(FirearmClass.PISTOL, 0.2, 2.0, 1.0)),
    _KAR98: Item(4.0, 2, Kind.WEAPON, _CLIP, firearm=Firearm(FirearmClass.RIFLE, 1.4, 3.8, 0.18)),
    _MP40: Item(
        4.0, 2, Kind.WEAPON, _MAGAZINE, firearm=Firearm(FirearmClass.SUBMACHINE_GUN, 0.1, 2.4, 2.5)
    ),
    _CLIP: Item(0.1, 0, Kind.OTHER, rounds=5),
    _MAGAZINE: Item(0.7, 1, Kind.OTHER, rounds=32),
}
_READY = 4.2  # Seconds until everybody looks.


def _points(item: int, party: int, mode: str) -> SpawnPoints:
    load = _ITEMS[item].ammunition
    assert load is not None
    place = IN_BAGS if item == _P08 else ON_SHOULDER
    carried = (Carried(1, _LOAD, load), Carried(place, _WEAPON, item))
    soldier = MapSoldier(95, messages.AXIS, 0xFF, 400, carried)
    return replace(
        AFRICA1,
        world=replace(AFRICA1.world, things=(soldier,)),
        posts=(Stationed("guard", soldier, (0.0, 0.0, 0.0), 0.0, party, 200.0, 0.0, 100),),
        programs={"guard": read_code(f"{mode} OnAlarm() {{ EndScript(); }}")},
        entities={"guard": 95},
    )


def _stage(
    away: float, item: int = _KAR98, mode: str = "Human_SetAiMode_Aggressive();", party: int = 2
) -> Stage:
    stage = Stage(players=1)
    stage.set_points(_points(item, party, mode))
    stage.fight.things.table = dict(_ITEMS)
    stage.fight.random = random.Random(1)
    _player(stage).position = away, 0.0, 0.0
    _player(stage).yaw = 0.0  # He looks away from the soldier.
    return stage


def _player(stage: Stage) -> Peer:
    return stage.peers[0]


def _guard(stage: Stage) -> MapBody:
    return stage.fight.troops.bodies[95]


def _deeds(stage: Stage, seconds: float) -> list[tuple[float, int]]:
    """Let the soldier go on and return what he does and when, until the player is dead."""
    done = []

    def go_on() -> None:
        for number in range(round(seconds * 10)):
            stage.fight.scripts.go_through()
            body = _guard(stage)
            done.extend((round(number / 10, 1), deed.action) for deed in body.deeds)
            body.deeds.clear()
            _player(stage).health = 585

    run_action(go_on)
    return done


def _wall() -> GameMap:
    """Return a wall 10 m before the soldier."""
    wall = GameMap()
    corners = [(10.0, -5.0, -20.0), (10.0, 9.0, -20.0), (10.0, 9.0, 20.0), (10.0, -5.0, 20.0)]
    wall.add_face((corners[0], corners[1], corners[2]))
    wall.add_face((corners[0], corners[2], corners[3]))
    return wall


def _shots(deeds: list[tuple[float, int]]) -> list[float]:
    return [at for at, action in deeds if action == SHOOTS]


def test_he_takes_the_weapon_lies_down_and_shoots() -> None:
    stage = _stage(30.0)
    deeds = _deeds(stage, _READY + 4)
    raised = next(at for at, action in deeds if action == RAISES)
    first = _shots(deeds)[0]
    assert deeds[0] == (raised, RAISES)
    assert first - raised == pytest.approx(1.0, abs=0.11)
    assert _guard(stage).stance == 1  # Lying.
    assert _guard(stage).held == _WEAPON


def test_the_rifle_shoots_once_in_1_4_seconds_and_is_loaded_after_five() -> None:
    deeds = _deeds(_stage(50.0), 25)
    shots = _shots(deeds)
    assert min(b - a for a, b in zip(shots, shots[1:], strict=False)) >= 1.4 - 1e-6
    loaded = [at for at, action in deeds if action == LOADED]
    assert len([at for at in shots if at < loaded[0]]) == 5
    before = max(at for at in shots if at < loaded[0])
    after = min(at for at in shots if at > loaded[0])
    assert loaded[0] - before == pytest.approx(1.4, abs=0.11)  # Without a breath.
    assert after - before == pytest.approx(5.4, abs=0.21)  # The original: 5.34 to 5.44.


def test_a_submachine_gun_shoots_in_bursts() -> None:
    shots = _shots(_deeds(_stage(20.0, _MP40), 30))
    bursts = [1]
    for before, now in zip(shots, shots[1:], strict=False):
        if now - before < 0.15:
            bursts[-1] += 1
        else:
            assert now - before >= 0.5
            bursts.append(1)
    assert set(bursts[1:-1]) <= {3, 4}


@pytest.mark.parametrize(
    ("mode", "away", "shoots"),
    [
        ("Human_SetAiMode_Zombie();", 60.0, True),  # A third of 200 metres.
        ("Human_SetAiMode_Zombie();", 70.0, False),
        ("Human_SetAiMode_Defensive();", 95.0, True),  # Half of them.
        ("", 95.0, True),
        ("Human_SetAiMode_Aggressive();", 95.0, True),
    ],
)
def test_who_holds_his_fire(mode: str, away: float, shoots: bool) -> None:
    assert bool(_deeds(_stage(away, mode=mode), 12)) is shoots


def test_he_shoots_at_somebody_far_away_who_looks_at_him() -> None:
    stage = _stage(80.0, mode="Human_SetAiMode_Zombie();")
    _player(stage).yaw = pi - radians(12)
    assert not _deeds(stage, 8)
    _player(stage).yaw = pi - radians(8)
    assert _shots(_deeds(stage, 5))


def test_he_lowers_the_weapon_when_the_enemy_is_gone() -> None:
    stage = _stage(30.0)
    assert _shots(_deeds(stage, _READY + 4))
    free, stage.fight.walls = stage.fight.walls, _wall()
    after = _deeds(stage, 10)  # He looks at one point after the other.
    assert [action for _, action in after if action != SHOOTS] == [LOWERS]
    assert after[-1][1] == LOWERS and after[-1][0] - max([0.0, *_shots(after)]) >= 0.4
    stage.fight.walls = free
    again = _deeds(stage, 9)  # He may have to load.
    assert again[0][1] == RAISES and _shots(again)


def test_comrades_and_hidden_soldiers_do_not_fight() -> None:
    assert not _deeds(_stage(20.0, party=4), 12)
    stage = _stage(20.0)
    _guard(stage).is_hidden = True
    assert not _deeds(stage, 12)


def test_he_does_not_shoot_at_who_is_behind_a_wall() -> None:
    stage = _stage(20.0)
    assert _shots(_deeds(stage, 8))
    wall = _wall()
    stage.fight.walls = wall
    _deeds(stage, 5)  # He looks at one point after the other.
    assert not _shots(_deeds(stage, 8))


@pytest.mark.parametrize(("difficulty", "lost"), [(1, 0.2), (2, 0.4), (3, 1.0), (4, 1.2)])
def test_what_a_hit_costs_a_player(difficulty: int, lost: float) -> None:
    normal = _cost(3)
    assert normal > 100
    assert _cost(difficulty) == pytest.approx(normal * lost, abs=1.2)


def _cost(difficulty: int) -> int:
    """Return what the breast of a player loses by one shot of a soldier."""
    stage = _stage(20.0)
    stage.fight.troops.set_difficulty(difficulty)
    stage.fight.clear()
    player, guard = _player(stage), _guard(stage)
    player.health = 585
    shot = Shot((1.0, 0.0, 0.0), (0.0, 1.2, 0.0))
    run_action(lambda: stage.fight.soldier_shoots(guard, shot, combat.WEAPONS[_MP40]))
    return 585 - player.health


def test_nobody_gains_when_a_soldier_kills_a_player() -> None:
    stage = _stage(20.0)
    player = _player(stage)
    before = player.score.points, player.score.deaths
    player.health = 0
    stage.fight.deaths.count(_guard(stage), player)
    assert (player.score.points, player.score.deaths) == (before[0], before[1] + 1)


def test_a_walk_that_the_fight_ends_lets_the_script_go_on() -> None:
    stage = _stage(30.0)
    points = _points(_KAR98, 2, "")
    source = """OnAlarm() { EndScript(); }
        OnSignal(1) { HUMAN_MoveFromFrame(Post, 60); SaveGameValue(1, 7); }"""
    stage.set_points(replace(points, programs={"guard": read_code(source)}))
    _deeds(stage, _READY + 2)
    scripts = stage.fight.scripts
    machine = scripts._machine
    assert machine is not None
    script = machine.scripts["guard"]
    event = script.event("onsignal")
    assert event is not None
    script.is_over = False  # As one that did not end with the alarm.
    script.begin(event)
    _deeds(stage, 3)
    assert scripts._saved[1] == 7
    assert _guard(stage).walk is None


def test_the_nearer_player_is_the_target() -> None:
    stage = _stage(30.0)
    far = _player(stage)
    near = stage.peers[1] = Peer(1, 1001, b"Bert", "127.0.0.1", 0.0)
    near.health = 585
    far.position, near.position = (30.0, 0.0, 0.0), (-500.0, 0.0, 0.0)
    _deeds(stage, _READY + 1)
    assert _guard(stage).yaw == pytest.approx(0.0, abs=0.05)
    near.position = 10.0, 0.0, 5.0  # Far from the line to the other one.
    _deeds(stage, 9)  # He takes a new target when he is through with shooting at the old one.
    assert near.health < 585


def test_a_player_who_leaves_is_no_target_any_more() -> None:
    stage = _stage(20.0, _MP40)
    _deeds(stage, _READY + 2)
    del stage.fight.peers[0]
    run_action(lambda: [stage.fight.scripts.go_through() for _ in range(20)] and None)
    assert SHOOTS not in [deed.action for deed in _guard(stage).deeds][1:]


def test_a_new_round_ends_the_fight() -> None:
    stage = _stage(20.0)
    assert _deeds(stage, _READY + 2)
    stage.fight.clear()
    assert not _deeds(stage, 3)  # Nobody looks yet.
    assert _guard(stage).shouldered == _WEAPON


def _with_comrade(party: int, side: int) -> Stage:
    stage = _stage(30.0)
    points = _points(_KAR98, 2, "Human_SetAiMode_Aggressive();")
    guard = points.world.things[0]
    assert isinstance(guard, MapSoldier)
    other = replace(guard, entity=96, side=side, items=())
    post = Stationed("other", other, (10.0, 0.0, 0.0), 0.0, party, 1.0, 0.0, 100)
    stage.set_points(
        replace(
            points,
            world=replace(points.world, things=(guard, other)),
            posts=(*points.posts, post),
            entities={"guard": 95, "other": 96},
        )
    )
    return stage


def test_a_real_shot_alarms_a_comrade_and_tells_him_whom() -> None:
    """From the first shot of the one to the mind of the other, who sees and hears nothing himself."""
    points = _points(_KAR98, 2, "Human_SetAiMode_Aggressive();")
    guard = points.world.things[0]
    assert isinstance(guard, MapSoldier)
    # He looks away, and cannot see as far as the player.
    post = Stationed("other", replace(guard, entity=96), (-20.0, 0.0, 0.0), pi, 2, 1.0, 90.0, 100)
    stage = _stage(30.0)
    stage.set_points(
        replace(
            points,
            world=replace(points.world, things=(guard, post.soldier)),
            posts=(*points.posts, post),
            programs=dict.fromkeys(("guard", "other"), points.programs["guard"]),
            entities={"guard": 95, "other": 96},
        )
    )
    stage.fight.things.table[_KAR98] = replace(_ITEMS[_KAR98], heard=200.0)
    other = stage.fight.troops.bodies[96]

    def go_on() -> None:
        for _ in range(round((_READY + 4) * 10)):
            stage.fight.scripts.advance(stage.now)
            stage.now += 0.1
            _player(stage).health = 585

    run_action(go_on)
    assert other.alarm == 0x100
    assert other.alarmed_by is not None
    assert other.alarmed_by[0] is _player(stage)
    news = stage.fight.minds._minds[96].tactics._news[0]
    assert (news.about, news.weight) == (_player(stage), 2)


def test_a_player_whom_a_soldier_kills_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    stage = _stage(20.0)
    victim, guard = _player(stage), _guard(stage)
    victim.health = 1
    shot = Shot((1.0, 0.0, 0.0), (0.0, 1.2, 0.0))
    with caplog.at_level(logging.INFO):
        run_action(lambda: stage.fight.soldier_shoots(guard, shot, combat.WEAPONS[_KAR98]))
    assert not victim.health
    told = [vars(record) for record in caplog.records if record.msg == "player killed"]
    assert [(record["slot"], record["by"]) for record in told] == [(0, 95)]


def test_he_does_not_shoot_through_a_comrade() -> None:
    stage = _with_comrade(2, messages.AXIS)
    assert not _shots(_deeds(stage, _READY + 6))
    stage.fight.troops.bodies[96].position = 10.0, 0.0, 10.0
    assert _shots(_deeds(stage, 4))


@pytest.mark.parametrize(("side", "is_hurt"), [(messages.AXIS, False), (messages.ALLIES, True)])
def test_a_bullet_does_not_hurt_his_own_side(side: int, is_hurt: bool) -> None:
    stage = _with_comrade(2 if side == messages.AXIS else 4, side)
    other, guard = stage.fight.troops.bodies[96], _guard(stage)
    before = other.health
    shot = Shot((1.0, 0.0, 0.0), (0.0, 1.2, 0.0))
    run_action(lambda: stage.fight.soldier_shoots(guard, shot, combat.WEAPONS[_MP40]))
    assert (other.health < before) is is_hurt


def test_he_loads_without_a_magazine_too() -> None:
    stage = _stage(30.0)
    magazines = []

    def go_on() -> None:
        for _ in range(400):
            stage.fight.scripts.go_through()
            deeds = _guard(stage).deeds
            magazines.extend(deed.magazine for deed in deeds if deed.action == LOADED)
            deeds.clear()
            _player(stage).health = 585

    run_action(go_on)
    assert magazines[:3] == [_LOAD, 0xFFFF, 0xFFFF]


def test_scatter_grows_with_a_lower_difficulty() -> None:
    widest = []
    for difficulty in (1, 2, 3):
        stage = _stage(30.0)
        stage.fight.troops.set_difficulty(difficulty)
        stage.fight.clear()
        minds, guard = stage.fight.minds, _guard(stage)
        guard.shooting = 100.0
        minds.begin(guard)
        mind = minds._minds[95]
        aims = [
            minds._scattered(mind, (1.0, 0.0, 0.0), Firearm(4, 1.4, 3.8, 0.2)) for _ in range(3000)
        ]
        assert {y for _, y, _ in aims} == {0.0}
        widest.append(max(abs(z) for _, _, z in aims))
    # Standing: at most 1 m by the stance and 0.5 m more, at 100 m.
    assert widest == [pytest.approx(0.015 * times, rel=0.12) for times in (2, 1.5, 1)]


@pytest.mark.parametrize("kind", [8, 77])
def test_a_weapon_of_an_unknown_class_does_not_stop_the_server(kind: int) -> None:
    stage = _stage(20.0)
    odd = replace(_ITEMS[_KAR98], firearm=Firearm(kind, 0.1, 2.0, 1.0))
    stage.fight.things.table = _ITEMS | {_KAR98: odd}
    assert _shots(_deeds(stage, 12))


def test_a_weapon_without_known_rounds_is_not_used() -> None:
    stage = _stage(20.0)
    stage.fight.things.table = _ITEMS | {_CLIP: Item(0.1, 0, Kind.OTHER)}
    assert not _deeds(stage, 12)


def test_a_pistol_comes_out_of_the_holsters() -> None:
    """As the guard ``budka2`` of Brest did on the original, 10 m before the player."""
    stage = _stage(10.0, _P08)
    deeds = _deeds(stage, _READY + 3)
    raised, first = deeds[0][0], _shots(deeds)[0]
    assert deeds[0][1] == RAISES and first - raised == pytest.approx(1.0, abs=0.15)
    assert _guard(stage).held == _WEAPON and _guard(stage).stance == combat.CROUCHING


def test_a_soldier_without_a_firearm_does_nothing() -> None:
    stage = _stage(10.0, _P08)
    stage.fight.things.table = _ITEMS | {_P08: replace(_ITEMS[_P08], firearm=None)}
    assert not _deeds(stage, _READY + 5)
