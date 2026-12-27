"""What bullets, shells and explosions break on the map, and who is told."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from math import inf

import pytest

from conftest import GAME_DIR
from hd2server.bits import BitWriter
from hd2server.gamefiles.game_map import GameFiles, GameMap, MapModels, _Triangle, load_map
from hd2server.gamefiles.map_bombs import Part
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.obstacles import Skin
from hd2server.gamefiles.scene import Place, Vector
from hd2server.gamefiles.scenery import Piece, Scenery
from hd2server.gamefiles.script_language import read_code
from hd2server.session import messages
from hd2server.session.explosions import GRENADES, Explosive
from hd2server.session.maps import AFRICA1, playable
from hd2server.session.shells import Shells
from hd2server.session.snapshot import Shot
from hd2server.session.world import GONE, World
from stage import Stage, run_action

_GRENADE = Explosive(2000, 5)
_START, _AHEAD = (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)


def _plate(x: float, cost: float = 90, armour: float = 0) -> Skin:
    """Return two metres of glass across the way."""
    shape = GameMap()
    a, b, c, d = (x, 0.0, -1.0), (x, 2.0, -1.0), (x, 2.0, 1.0), (x, 0.0, 1.0)
    for corners in ((a, b, c), (a, c, d), (c, b, a), (d, c, a)):
        shape.add_face(corners)
    return Skin(shape, armour, cost)


def _thing(
    x: float, *healths: tuple[float, ...], name: str = "", cost: float = 90, armour: float = 0
) -> Scenery:
    corners = (x, 0.0, -1.0), (x, 2.0, 1.0)
    pieces = tuple(Piece((_plate(x, cost, armour),) * len(those), those) for those in healths)
    node = Place((x, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0))
    part = Part((node,), (0.0, -1.0, -1.0), (0.0, 1.0, 1.0), in_metres=False)
    return Scenery(name or f"thing{x:g}", (part,), pieces, corners)


def _stage(*things: Scenery, script: str = "") -> Stage:
    stage = Stage()
    programs = {} if not script else {things[0].thing: read_code(script)}
    world = World((), 200, groups=len(things))
    stage.set_points(replace(AFRICA1, world=world, scenery=things, programs=programs))
    stage.play(0.5)
    stage.sent.clear()
    return stage


def _shoot(stage: Stage) -> None:
    run_action(lambda: stage.shoot(_START, _AHEAD))


def _versions(stage: Stage) -> list[list[int]]:
    return [[it.version for it in thing.fragments] for thing in stage.fight.scenery.things]


def test_bullet_breaks_what_it_goes_through() -> None:
    """A Bren has 550; each plate costs 300, and its material keeps 50 of what is left."""
    stage = _stage(*(_thing(x, (400, 100), cost=300, armour=50) for x in (2, 4, 6)))
    _shoot(stage)
    assert _versions(stage) == [
        [1],
        [0],
        [0],
    ]  # The second one loses 200 now, and 200 with the next shot.
    assert stage.sent == [messages.broken([(0, 0, 1)])]
    _shoot(stage)
    assert _versions(stage) == [[1], [1], [0]]  # What is left there still costs.
    assert stage.sent[1:] == [messages.broken([(1, 0, 1)])]


def test_message_has_the_fields_of_the_original() -> None:
    # The program writes u16, u8, u8 behind the number of the message (0x461350).
    writer = BitWriter()
    for value, width in ((7, 5), (15, 16), (2, 8), (1, 8)):
        writer.add(value, width)
    assert messages.broken([(15, 2, 1)])[:4] == writer.to_bytes()[:4]


def test_damage_that_is_left_breaks_the_next_versions() -> None:
    """[CONFIRMED: experiment] 550 take a cupboard of 300, 300 and 100 to its last version."""
    for loss, expected in ((299, 0), (300, 1), (399, 1), (400, 2), (550, 2)):
        stage = _stage(_thing(2, (300, 300, 100)))
        (fragment,) = stage.fight.scenery.things[0].fragments
        fragment.hurt(loss)
        assert (fragment.version, fragment.is_gone) == (expected, expected == 2)
        assert not fragment.is_gone or not fragment.hurt(9999)


def test_a_thing_without_a_model_of_its_pieces_vanishes_without_a_message() -> None:
    stage = _stage(_thing(2, (100,)), _thing(4, (100, 100)))
    _shoot(stage)
    (first,), (_,) = (thing.fragments for thing in stage.fight.scenery.things)
    assert first.is_gone and not first.skins
    assert stage.sent == [messages.broken([(1, 0, 1)])]


def test_glass_takes_power_from_a_bullet_and_does_not_hide_anybody() -> None:
    for things, lost in (((), 550), ((_thing(5, (1, 100), cost=500),), 50)):
        stage = _stage(*things)
        victim = stage.peers[1]
        victim.position, victim.team, stage.peers[3].team = (10.0, 0.0, 0.0), 1, 2
        victim.health = 1000
        _shoot(stage)
        assert 1000 - victim.health == pytest.approx(lost, rel=0.1)
    assert stage.fight.solids.is_clear(_START, _AHEAD, 9.0)


def test_explosion_breaks_every_piece_and_the_farthest_thing_loses_nothing() -> None:
    """[CONFIRMED: experiment] Both chairs of Libya1 lost all their pieces, the last one first."""
    stage = _stage(_thing(2, (200, 100), (200, 100)), _thing(5, (50, 100)))
    at = (0.0, 1.0, 0.0)
    asyncio.run(_explode(stage, at))
    assert _versions(stage) == [[1, 1], [0]]
    assert stage.sent == [messages.broken([(0, 1, 1), (0, 0, 1)])]


async def _explode(stage: Stage, at: Vector, what: Explosive = _GRENADE, wait: float = 0.0) -> None:
    stage.fight.blasts.explode(at, what, None)
    await asyncio.sleep(wait)


def test_wall_shields_scenery_from_an_explosion() -> None:
    stage = _stage(_thing(2, (200, 100)), _thing(5, (50, 100)))
    walls = GameMap()
    corner, up, aside = (1.0, -99.0, -99.0), (0.0, 400.0, 0.0), (0.0, 0.0, 400.0)
    wall = _Triangle(corner, up, aside, (1.0, 0.0, 0.0), True, inf, 0)
    walls.add(wall, (corner, (1.0, 301.0, -99.0), (1.0, -99.0, 301.0)))
    stage.fight.walls = walls
    asyncio.run(_explode(stage, (0.0, 1.0, 0.0)))
    assert _versions(stage) == [[0], [0]]


def test_first_break_begins_the_end_in_the_script() -> None:
    stage = _stage(
        _thing(2, (100, 9999, 9999), name="radio"),
        script="OnDeath() { SetObjectiveStatus(3, 1); }",
    )
    news: list[tuple[int, int]] = []
    stage.fight.occupation.set_objective = (  # type: ignore[method-assign]
        lambda number, status: news.append((number, status))
    )
    for _ in range(2):
        stage.fight.scenery.hurt([(stage.fight.scenery.things[0].fragments[0], 100)])
        stage.play(1)
    assert news == [(3, 1)]


def test_joiner_is_told_what_is_broken() -> None:
    whole, gone, touched = _thing(2, (100, 100)), _thing(4, (100, 100)), _thing(6, *[(9, 9, 9)] * 3)
    stage = _stage(whole, gone, touched)
    scenery = stage.fight.scenery
    scenery.things[1].fragments[0].hurt(100)
    scenery.things[2].fragments[0].hurt(9)
    scenery.things[2].fragments[2].hurt(99)
    world = scenery.now(World((), 200, groups=3))
    assert world.versions == ((0,), (GONE,), (1, 0, GONE))
    expected = BitWriter()
    expected.add(0, 1)  # No weather,
    expected.add(0, 16)  # no sounds.
    for value, width in (
        (-2 & 0xFFFF, 16),  # As the radio of Libya1, the group 15, was -16.
        (2, 16),
        (0, 16),
        (1, 8),
        (2, 16),
        (0xFF, 8),
        (0xFFFF, 16),
        (-35 & 0xFFFF, 16),
    ):
        expected.add(value, width)
    writer = BitWriter()
    world.write(writer, ())
    size = expected.width // 8
    assert writer.to_bytes()[:size] == expected.to_bytes()[:size]


def test_everything_is_whole_when_the_map_begins_again() -> None:
    stage = _stage(_thing(2, (100, 100)))
    _shoot(stage)
    stage.fight.clear()
    assert _versions(stage) == [[0]]


@pytest.mark.parametrize(("passes", "at"), [(99, 4.0), (300, None), (89, 2.0)])
def test_shell_breaks_scenery_and_goes_off_at_what_it_cannot_pass(
    monkeypatch: pytest.MonkeyPatch, passes: float, at: float | None
) -> None:
    stage = _stage(_thing(2, (100, 100)), _thing(4, (100, 100)))
    places: list[Vector] = []
    monkeypatch.setattr(stage.fight.blasts, "explode", lambda place, what, by: places.append(place))
    monkeypatch.setattr(Shells, "_later", lambda _, shell: stage.fight.shells._go_on(shell))
    shooter = stage.peers[3]
    shooter.position = (0.0, 0.0, 0.0)
    stage.fight.shells.fire(
        shooter, Shot(_AHEAD, _START), Explosive(2400, 4.5, speed=100, passes=passes)
    )
    assert [round(x, 1) for x, _, _ in places] == ([] if at is None else [at])
    assert _versions(stage) == [[1], [0 if at == 2 else 1]]


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_grenades_break_on_libya1_what_they_broke_on_the_original() -> None:
    """Recorded on 2026-12-27; a basket was the farthest thing within reach two times."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        models = MapModels(files, "co_libye1")
        points = playable(load_objects(models), "co_libye1")
        walls = load_map(models)
    for at, expected in (
        ((60.5, 0.35, 39.4), {(6, 0, 2), (7, 0, 2), (9, 0, 2)}),
        (
            (-35.0, -4.35, 129.5),
            {(4, n, 2 if n == 1 else 1) for n in range(5)}
            | {(5, n, 2 if n == 2 else 1) for n in range(5)},
        ),
        ((59.5, 5.35, 122.7), {(1, 0, 2), (2, 0, 2), (3, 0, 2)}),
    ):
        stage = _stage()
        stage.set_points(replace(points, programs={}, posts=()))
        stage.fight.walls = walls
        asyncio.run(_explode(stage, at, GRENADES[60]))
        assert {
            (it.group, it.number, it.version)
            for thing in stage.fight.scenery.things
            for it in thing.fragments
            if it.version
        } == expected


@pytest.mark.skipif(not (GAME_DIR / "Maps.dta").exists(), reason="game dir not present")
def test_rails_of_czech1_break_what_they_broke_on_the_original() -> None:
    """Three recordings of 2026-12-24: a toilet that was made larger, and none of the windows beside it."""
    with GameFiles(GAME_DIR) as files:
        models = MapModels(files, "czech1_obj")
        points = playable(load_objects(models), "czech1_obj")
        walls = load_map(models)
    stage = _stage()
    stage.set_points(replace(points, programs={}, posts=()))
    stage.fight.walls = walls
    asyncio.run(_explode(stage, (0.0, 0.0, 0.0), Explosive(1000, 20), wait=2.0))
    assert stage.sent == [messages.broken([(166, 1, 2), (166, 0, 2)])]
