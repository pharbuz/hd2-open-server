"""UDP tests of grenades, mines, things on the ground, guns and cars."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from math import inf, pi
from random import Random
from struct import pack
from typing import Any

import pytest
from test_snapshot import looking

from hd2server.bits import BitWriter
from hd2server.gamefiles.armour import Armour, Plate, Shape, Wheel
from hd2server.gamefiles.bodywork import Bodywork, Branch
from hd2server.gamefiles.cars import CarModel
from hd2server.gamefiles.game_map import GameMap, _Triangle
from hd2server.gamefiles.items import Item, Kind
from hd2server.gamefiles.map_bombs import ANIMATION, MapBomb, Part, Wreck
from hd2server.gamefiles.obstacles import BARREL, Obstacle, Skin
from hd2server.gamefiles.scene import Place
from hd2server.gamefiles.turrets import Step
from hd2server.session import explosions, fight, messages, reports
from hd2server.session import host as gs
from hd2server.session import things as things_module
from hd2server.session.explosions import Mine
from hd2server.session.loadout import IN_HANDS, ON_HEAD, ON_SHOULDER
from hd2server.session.maps import AFRICA1
from hd2server.session.peer import Peer
from hd2server.session.snapshot import (
    Shot,
    Throw,
    VehicleState,
)
from hd2server.session.world import Car, Ground, Gun, Lying, World, car_fuel
from scripted_players import (
    ScriptedClient,
    duel,
    hits_seen,
    hosting,
    roster_entries,
    run_exchange,
    shoot_record,
    to_hands,
    wall_at,
)


def _throw(client: ScriptedClient, direction: tuple[float, float, float], strength: int) -> bytes:
    """A state that throws the grenade in the hands from 1.5 m above the feet."""
    x, y, z = client.host._peers[client.number].position
    cells = AFRICA1.geometry.quantize((x, y + 1.5, z))
    assert cells[1] is not None
    value, width = 1 | client.number << 1, 10
    aim = int.from_bytes(pack("<3f", *direction), "little")
    fields = ((0, 1), (1, 1), (0, 2), (6, 5), (aim, 96), (cells[0], 16), (1, 1), (cells[1], 15))
    for field, size in (
        *fields,
        *((cells[2], 16), (0, 8), (1, 1), (strength, 4), (3, 2), (1, 1), (12, 9), (511, 9)),
    ):
        value |= field << width
        width += size
    return value.to_bytes((width + 7) // 8, "little")


def _ground(height: float) -> GameMap:
    ground = GameMap()
    corners = ((-2000.0, height, -2000.0), (6000.0, height, -2000.0), (-2000.0, height, 6000.0))
    edges = (8000.0, 0.0, 0.0), (0.0, 0.0, 8000.0)
    triangle = _Triangle(corners[0], *edges, (0.0, -1.0, 0.0), False, inf, 0)
    ground.triangles.append(triangle)
    ground._cells = _Everywhere(triangle)
    return ground


class _Everywhere(dict[tuple[int, int], Any]):
    """Every cell of the map holds the same thing."""

    def __init__(self, thing: _Triangle) -> None:
        self._thing = thing

    def get(self, _cell: tuple[int, int], _default: Any = None) -> Any:
        return [self._thing]


def test_grenade_hurts_everybody_near(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)
    monkeypatch.setattr(fight.explosions, "GRENADES", {60: fight.explosions.Explosive(1500, 5)})

    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            carl = ScriptedClient(host, "Carl", 1003)
            await carl.join()
            thrower, near, far = (host._peers[n] for n in range(3))
            x, y, z = thrower.position
            host._fight.walls = _ground(y)
            near.position, far.position = (x + 2, y, z), (x, y, z + 4.5)
            near.worn, far.worn = {}, {}
            await shoot_record(anna, _throw(anna, (0.0, -1.0, 0.0), 1))
            assert (near.health, far.health) == (585, 585)  # The gun is in the hands.
            await anna.say(to_hands(anna, 60))
            await anna.settle()
            grenade = thrower.held
            assert grenade is not None
            await shoot_record(anna, _throw(anna, (0.0, -1.0, 0.0), 1))
            assert (thrower.held, grenade in thrower.items) == (None, False)
            await bert.until(lambda: len(hits_seen(bert)) == 2)
            # The farthest one stretches the radius and loses nothing.
            assert far.health == 585
            assert (thrower.health, near.health) == (0, 0)
            assert {hit[:1] + hit[3:] for hit in hits_seen(bert)} == {(0, 0), (1, 0)}
            assert thrower.score == messages.Score(points=0, kills=1, deaths=1)
            assert near.score == messages.Score(deaths=1)
            soldier = thrower.soldier()
            assert soldier is not None
            assert grenade not in soldier.items

    run_exchange(exchange)


def test_wall_protects_from_a_grenade_and_a_restart_removes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with hosting() as host:
            _, _ = await duel(host)
            thrower, victim = host._peers[0], host._peers[1]
            x, y, z = thrower.position
            victim.position = (x + 3, y, z)
            thrower.position = (x + 200, y, z)
            wall = wall_at(x + 1.5, inf)
            host._fight.walls = GameMap()
            top = tuple(p + q for p, q in zip(wall.corner, wall.edge2, strict=True))
            side = tuple(p + q for p, q in zip(wall.corner, wall.edge1, strict=True))
            host._fight.walls.add(wall, [wall.corner, side, top])  # type: ignore[list-item]
            mighty = fight.explosions.Explosive(1999, 10)
            host._fight.blasts.explode((x, y + 0.2, z), mighty, thrower)
            assert victim.health == 585
            host._fight.walls = _ground(y)

            def fly(restarts: int) -> None:
                thrower.flying = 1
                falling = fight.explosions.Grenade(mighty, (x, y + 0.2, z), (0, -5, 0))
                host._fight.grenades.fly(falling, thrower, restarts, 0)
                assert thrower.flying == 0

            fly(host._fight.restarts - 1)
            del host._peers[0]  # The thrower leaves.
            fly(host._fight.restarts)
            host._peers[0] = thrower
            assert victim.health == 585
            worn = victim.worn
            fly(host._fight.restarts)
            assert victim.health == 0
            victim.health, victim.worn, thrower.score = 585, worn, messages.Score()
            victim.items = victim.loadout.objects(victim.first_object) if victim.loadout else {}
            host._fight.walls = None
            host._fight.blasts.explode((x, y + 0.2, z), mighty, thrower)
            assert victim.health == 0
            assert thrower.score == messages.Score(points=1, kills=1)

    run_exchange(exchange)


def _bomb(entity: int, kind: int, at: tuple[float, float, float], power: float) -> MapBomb:
    place = Place(at, (0, 0, 0, 1), (1, 1, 1))
    part = Part((place,), (-1, -1, -1), (1, 1, 1), in_metres=False)
    return MapBomb(entity - 32, kind, at, 1500, power, 10, (part,))


def test_destroyed_tank_explodes_and_takes_others_along(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with hosting() as host:
            _, bert = await duel(host)
            thrower, victim = host._peers[0], host._peers[1]
            assert host._spawn_points is not None
            tank = _bomb(48, ANIMATION, (0.0, 0.0, 0.0), 2000)
            barrel = _bomb(45, BARREL, (-4.0, 0.0, 0.0), 1999)
            host._spawn_points = host._fight.points = replace(
                host._spawn_points, bombs=(tank, barrel)
            )
            host._fight.clear()
            thrower.position, victim.position = (300.0, 0.0, 0.0), (-6.5, 0.0, 0.0)
            victim.worn = {}
            grenade = fight.explosions.Explosive(1000, 5)
            host._fight.blasts.explode((2.0, 0.0, 0.0), grenade, thrower)
            assert not host._fight.used  # One such grenade is not enough.
            host._fight.blasts.explode((2.0, 0.0, 0.0), grenade, thrower)
            assert host._fight.used == {48}
            assert victim.health == 585  # The farthest one from the tank, but near the barrel.
            await bert.until(lambda: victim.health == 0)
            assert bytes.fromhex("0d0613") in bert.reliable  # As recorded.
            assert host._fight.used == {48}  # The clients work out the barrel on their own.
            # As recorded for the plane of Africa1: it is an explosion of the map.
            assert (thrower.score, victim.score.deaths) == (messages.Score(), 1)
            late = ScriptedClient(host, "Late", 1003)
            await late.join()
            world = host._spawn_points.world
            with_tank, before = BitWriter(), BitWriter()
            world.write(with_tank, (None, None), {48})
            world.write(before, (None, None))
            assert with_tank.value != before.value
            host._fight.clear()
            assert not host._fight.used
            assert not any(target.lost for target in host._fight.targets)

    run_exchange(exchange)


def test_wreck_of_a_tank_makes_an_explosion_worse(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Arctic3: its boxes raise the reach, so the thrower farther off dies too."""

    async def exchange() -> None:
        async with hosting() as host:
            await duel(host)
            thrower, victim = host._peers[0], host._peers[1]
            victim.protected_until = 0
            thrower.position, victim.position = (300.0, 0.0, 0.0), (0.0, 0.0, 0.0)
            tank = _bomb(48, ANIMATION, (-5.0, 0.0, 0.0), 0)
            far = Place((-5.0, 0.0, 0.0), (0, 0, 0, 1), (0.1, 0.1, 0.1))
            piece = Part((far,), (-1, -1, -1), (1, 1, 1), in_metres=False)
            target = explosions.Target(replace(tank, wreck=Wreck((piece,), 6.4)))
            host._fight.targets, host._fight.walls = [target], None
            now = 1000.0
            for module in ("fight", "explosions", "blasts"):
                monkeypatch.setattr(f"hd2server.session.{module}.monotonic", lambda: now)
            host._fight.destroy(48)
            grenade, place = explosions.GRENADES[60], (-5.2, 1.0, 0.0)
            now += 6.0
            host._fight.blasts.explode(place, grenade, thrower)
            assert victim.health == 585  # The farthest one on the list loses nothing.
            host._fight.destroy(48)  # Told twice, it does not fall apart again.
            now += 0.5
            host._fight.blasts.clear()  # As if they had come there after the wreck.
            host._fight.blasts.explode(place, grenade, thrower)
            assert victim.health == 0

    run_exchange(exchange)


def test_bullets_stop_at_a_tank_and_destroy_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Arctic3 and Africa1: 250 of a bullet's 550, until more than 1200 are lost."""
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with hosting() as host:
            _, bert = await duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shape = GameMap()
            shape.add_face(((-1.0, -9.0, -9.0), (-1.0, 9.0, 0.0), (-1.0, -9.0, 9.0)))
            tank = replace(
                _bomb(48, ANIMATION, (0.0, 0.0, 0.0), 0),
                health=1200,
                skins=(Skin(shape, 300, 600),),
            )
            assert host._spawn_points is not None
            host._spawn_points = host._fight.points = replace(host._spawn_points, bombs=(tank,))
            host._fight.clear()
            host._fight.walls = None
            shooter.position, victim.position = (-5.0, 0.0, 0.0), (3.0, 0.0, 0.0)
            monkeypatch.setattr(fight.combat.Weapon, "damage", lambda weapon, distance: 550.0)
            for lost in (250, 500, 750, 1000, 1250):
                host._fight.shoot(shooter, Shot((1.0, 0.0, 0.0), (-4.5, 1.3, 0.0)))
                assert [target.lost for target in host._fight.targets] == [lost]
            assert victim.health == 585
            assert host._fight.used == {48}
            await bert.until(lambda: bytes.fromhex("0d0613") in bert.reliable)
            host._fight.shoot(shooter, Shot((1.0, 0.0, 0.0), (-4.5, 1.3, 0.0)))
            assert victim.health < 585

    run_exchange(exchange)


def test_grenade_passes_the_body_in_which_it_begins() -> None:
    """Recorded with two players in the same place: it went off at the tank in front of them."""

    async def exchange() -> None:
        async with hosting() as host:
            await duel(host)
            thrower, other = host._peers[0], host._peers[1]
            x, y, z = other.position = thrower.position
            throw = fight.explosions.Grenade.thrown
            for ahead, meets in ((0.0, False), (-1.5, True)):
                start = (x + ahead, y + 1.2, z)
                grenade = throw(fight.explosions.GRENADES[60], start, (1.0, 0.0, 0.0), 15)
                host._fight.walls = None
                assert host._fight.grenades.touches_player(grenade, thrower) is meets

    run_exchange(exchange)


def test_barrel_explodes_for_nobody_and_not_in_the_next_round() -> None:
    """As recorded on Normandy: the one who shot it died of an explosion of the map."""

    async def exchange() -> None:
        async with hosting() as host:
            _, _ = await duel(host)
            thrower, victim = host._peers[0], host._peers[1]
            victim.protected_until = 0
            thrower.position = (300.0, 0.0, 0.0)
            target = fight.explosions.Target(_bomb(48, BARREL, victim.position, 2000))
            host._fight._blow_up(target, host._fight.restarts - 1)
            assert victim.health == 585
            other = fight.explosions.Target(_bomb(49, ANIMATION, victim.position, 2000))
            host._fight.targets = [other]
            host._fight._blow_up(target, host._fight.restarts)
            assert victim.health == 0
            assert other.is_gone
            assert (thrower.score, victim.score.deaths) == (messages.Score(), 1)

    run_exchange(exchange)


def _wall_at(x: float) -> GameMap:
    shape = GameMap()
    shape.add_face(((x, -9.0, -9.0), (x, 9.0, 0.0), (x, -9.0, 9.0)))
    return shape


def test_second_shot_destroys_a_barrel(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Normandy: its material keeps 50 of 550, and 1000 lost of 1000 are enough."""

    async def exchange() -> None:
        async with hosting() as host:
            await duel(host)
            shooter = host._peers[0]
            skin = Skin(_wall_at(-1.0), 50, 120)
            barrel = replace(_bomb(48, BARREL, (0.0, 0.0, 0.0), 0), health=1000, skins=(skin,))
            assert host._spawn_points is not None
            host._fight.points = replace(host._spawn_points, bombs=(barrel,))
            host._fight.clear()
            host._fight.walls = None
            shooter.position = (-5.0, 0.0, 0.0)
            monkeypatch.setattr(fight.combat.Weapon, "damage", lambda weapon, distance: 550.0)
            (target,) = host._fight.targets
            for lost, is_gone in ((500, False), (1000, True)):
                host._fight.shoot(shooter, Shot((1.0, 0.0, 0.0), (-4.5, 1.3, 0.0)))
                assert (target.lost, target.is_gone) == (lost, is_gone)

    run_exchange(exchange)


def test_mounted_gun_weakens_shots_but_not_of_or_at_its_gunner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def exchange() -> None:
        async with hosting() as host:
            await duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            victim.protected_until = 0
            assert host._spawn_points is not None
            gun = Obstacle(48 - 32, (Skin(_wall_at(-1.0), 50, 120),))
            host._fight.points = replace(host._spawn_points, bombs=(), obstacles=(gun,))
            host._fight.clear()
            host._fight.walls = None
            shooter.position, victim.position = (-5.0, 0.0, 0.0), (3.0, 0.0, 0.0)
            monkeypatch.setattr(fight.combat.Weapon, "damage", lambda weapon, distance: 550.0)
            at_gun, elsewhere = (48, 0), (49, 0)
            for seats, left in (
                ((None, None), 155),
                ((at_gun, None), 35),
                ((None, at_gun), 35),  # As recorded on Africa1.
                ((elsewhere, elsewhere), 155),
            ):
                victim.health, (shooter.seat, victim.seat) = 585, seats
                host._fight.shoot(shooter, Shot((1.0, 0.0, 0.0), (-4.5, 1.3, 0.0)))
                assert victim.health == left

    run_exchange(exchange)


def test_shell_goes_off_at_a_thing_but_not_at_the_gun_that_fires_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def exchange() -> None:
        async with hosting() as host:
            await duel(host)
            gunner, other = host._peers[0], host._peers[1]
            assert host._spawn_points is not None
            things = tuple(Obstacle(n - 32, (Skin(_wall_at(x), 50, 120),)) for n, x in _GUNS)
            host._fight.points = replace(host._spawn_points, bombs=(), obstacles=things)
            host._fight.clear()
            host._fight.walls = None
            gunner.position, other.position = (-5.0, 0.0, 0.0), (-5.0, 0.0, 90.0)
            gunner.seat = (48, 0)
            places: list[float] = []
            monkeypatch.setattr(
                host._fight.blasts, "explode", lambda at, what, by: places.append(at[0])
            )
            host._fight.fire(gunner, Shot((1.0, 0.0, 0.0), (-4.5, 1.3, 0.0)), 209)
            assert places == [pytest.approx(20, abs=0.1)]

    run_exchange(exchange)


_GUNS = ((48, -4.0), (49, 20.0))


def test_mine_kills_whoever_steps_on_it_but_not_its_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)
    monkeypatch.setattr(fight.explosions, "MINE_LAID_AFTER", 0)
    monkeypatch.setattr(fight.explosions, "MINE_ARMED_AFTER", 0)

    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            owner, victim = host._peers[0], host._peers[1]
            await anna.say(messages.laying_mine(0))
            await anna.settle()
            assert not host._fight.things.mines  # There is none in the hands.
            gun = owner.held
            assert gun is not None
            owner.items[gun] = 70
            await anna.say(messages.laying_mine(0))
            await anna.until(lambda: bool(host._fight.things.mines))
            (mine, _), *_ = host._fight.things.mines
            assert owner.held is None
            await anna.until(lambda: messages.laying_mine(0) in anna.reliable)
            late = ScriptedClient(host, "Carl", 1003)
            await late.load()
            players = roster_entries(host)
            assert AFRICA1.world is not None
            ground = Ground(mine.number + 1, (), AFRICA1.geometry, (mine,))
            assert messages.roster(players, AFRICA1.world, (), ground) in late.reliable
            assert messages.mine_laid(mine, AFRICA1.geometry) not in late.reliable
            for peer in (owner, victim):
                peer.position = (mine.position[0] + 3, *mine.position[1:])
            owner.position = mine.position
            host._fight.mines.step_on(owner)
            host._fight.mines.step_on(victim)
            assert (owner.health, victim.health, len(host._fight.things.mines)) == (585, 585, 1)
            owner.position = (mine.position[0] + 300, *mine.position[1:])
            victim.position = (mine.position[0] + 0.4, *mine.position[1:])
            host._fight.mines.step_on(victim)
            assert (victim.health, host._fight.things.mines) == (0, [])
            assert owner.score == messages.Score(points=1, kills=1)
            await bert.until(lambda: messages.mine_gone(mine.number) in bert.reliable)

    run_exchange(exchange)


def test_mines_wait_to_be_armed_and_leave_with_their_owner() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            owner, victim = host._peers[0], host._peers[1]
            gun = owner.held
            assert gun is not None
            owner.items[gun] = 70
            laying = reports.LayingMine()
            count = len(owner.unacked)
            host._handle_report(owner, laying)
            host._handle_report(owner, laying)  # Once is enough.
            assert len(owner.unacked) == count + 1
            for start, end in ((3, 1), (1, 3)):  # Taking it out of the hands stops the work.
                host._handle_report(owner, reports.Handling(gun, None, start, end, 0, None))
            host._fight.mines.lay(owner, gun, host._fight.restarts)
            assert not host._fight.things.mines
            host._handle_report(owner, laying)
            host._fight.mines.lay(owner, gun, host._fight.restarts - 1)
            owner.health = 0
            host._fight.mines.lay(owner, gun, host._fight.restarts)
            assert not host._fight.things.mines
            owner.health = 585
            host._fight.mines.lay(owner, gun, host._fight.restarts)
            (mine, _), *_ = host._fight.things.mines
            victim.position, victim.protected_until = mine.position, 0
            host._fight.mines.step_on(victim)
            assert (victim.health, len(host._fight.things.mines)) == (585, 1)
            host._remove([owner], "test")
            assert not host._fight.things.mines
            await bert.until(lambda: messages.mine_taken_away(mine.number) in bert.reliable)

    run_exchange(exchange)


def test_quick_throws_are_counted_but_not_guessed() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            await duel(host)
            peer = host._peers[0]
            grenades = peer.bagged_grenades()
            assert len(grenades) >= 2
            throw = Throw((1.0, 0.0, 0.0), peer.position, 5, quick=True)
            for _ in range(len(grenades) + 1):
                host._fight.grenades.throw(peer, throw)
            assert peer.quick_throws == peer.flying == len(grenades)
            assert peer.items.keys() >= set(grenades)
            soldier = peer.soldier()
            assert soldier is not None
            assert not soldier.items.keys() & set(grenades)
            # One of them may still come into the hands: the client knows better.
            move = reports.Handling(peer.held or 0, grenades[0], 3, 1, 0, None)
            host._handle_report(peer, move)
            assert peer.held == grenades[0]
            peer.flying = 99
            host._fight.grenades.throw(peer, replace(throw, quick=False))
            assert peer.held == grenades[0]  # Too many are in the air.
            # With fewer in the bags than were thrown nothing is left either.
            peer.flying = 0
            peer.items |= {900: 60, 901: 60}
            before = peer.quick_throws = len(peer.bagged_grenades()) + 1
            host._fight.grenades.throw(peer, throw)
            assert (peer.flying, peer.quick_throws) == (0, before)

    run_exchange(exchange)


_CARRIED = {
    29: Item(10.0, 2, Kind.WEAPON),
    1: Item(1.0, 1, Kind.WEAPON),
    69: Item(2.0, 2, Kind.HEAD_GEAR),
    56: Item(0.5, 1, Kind.KNIFE),
}


def _drop(slot: int, number: int, force: int = 4) -> bytes:
    """What a real client sends to drop something straight ahead, along x."""
    value = 13 | slot << 5 | 10 << 15 | number << 20 | 127 << 36 | 1 << 44 | 127 << 45
    return (value | force << 53 | 24 << 58 | 19 << 63).to_bytes(9, "little")


def _take(slot: int, number: int) -> bytes:
    value = 13 | slot << 5 | 9 << 15 | number << 20 | 7 << 36 | 24 << 39 | 19 << 44
    return value.to_bytes(7, "little")


def test_a_dead_player_drops_what_objectives_are_about(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Burma1: after the gun the last one first; and these never vanish."""
    monkeypatch.setattr("hd2server.session.things._LEAST_TIME", 0.0)
    monkeypatch.setattr("hd2server.session.things._MORE_TIME", 0.0)

    async def exchange() -> None:
        async with hosting() as host:
            anna, _ = await duel(host)
            plans, papers, camera = 239, 254, 229
            host.set_items(
                {n: Item(1.0, 0, Kind.MISSION) for n in (plans, papers)}
                | {camera: Item(0.5, 0, Kind.OTHER)}
            )
            peer, things = host._peers[0], host._fight.things
            gun = peer.held
            peer.items |= {500: plans, 501: papers, 502: camera}
            peer.health = 0
            lost = things.drop_at_death(peer)
            assert [thing.object for thing in lost] == [gun, 501, 500]
            assert camera in peer.items.values()
            await anna.until(lambda: messages.thing_gone(lost[0].number) in anna.reliable)
            assert [thing.object for thing in things.lying.values()] == [501, 500]
            monkeypatch.setattr("hd2server.session.things.MAX_LYING", 3)
            peer.items |= {503: camera, 504: camera}
            for number in (503, 504):  # No room: they give way to each other.
                things._drop(peer, number, 0, None, 1)
            assert [thing.object for thing in things.lying.values()] == [501, 500, 504]

    run_exchange(exchange)


def test_dropped_gun_can_be_taken_by_somebody_else() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            host.set_items(_CARRIED)
            owner, finder = host._peers[0], host._peers[1]
            things = host._fight.things
            gun, other_gun = owner.held or 0, finder.held or 0
            owner.items[gun] = finder.items[other_gun] = 29
            await anna.say(_drop(0, other_gun))  # Somebody else's.
            await anna.settle()
            assert not things.lying
            await anna.say(_drop(0, gun))
            # The original server answers force 4 with 3 and leaves out a level pitch.
            await bert.until(
                lambda: messages.dropped(0, messages.Dropped(gun, 127, None, 3, 0)) in bert.reliable
            )
            assert (owner.held, gun in owner.items) == (None, False)
            x, y, z = owner.position
            assert things.lying[0].position == pytest.approx((x + 0.12, y + 1.2, z - 0.21))
            taken = messages.taken(1, 0, IN_HANDS)
            await bert.say(_take(1, 5))  # There is none.
            finder.worn[ON_SHOULDER] = next(n for n in finder.items if n not in finder.worn)
            await bert.say(_take(1, 0))  # No room for it.
            await bert.settle()
            assert len(things.lying) == 1
            await bert.say(_drop(1, other_gun))
            await bert.say(_take(1, 0))
            await anna.until(lambda: taken in anna.reliable)
            assert finder.held == gun
            assert finder.items[gun] == 29
            assert list(things.lying) == [1]
            # A late player learns of the gun in the other hands and of the one on the ground.
            carl = ScriptedClient(host, "Carl", 1003)
            await carl.load()
            players = roster_entries(host)
            assert AFRICA1.world is not None
            ground = Ground(2, tuple(things.lying.values()), AFRICA1.geometry)
            assert messages.roster(players, AFRICA1.world, (), ground) in carl.reliable
            # Who comes next does not get the numbers of objects that others have.
            count = owner.loadout.object_count if owner.loadout else 0
            first = host._free_objects(count) or 0
            assert not set(range(first, first + count)) & {gun, other_gun}

    run_exchange(exchange)


def test_place_of_what_is_taken() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            await duel(host)
            things, peer = host._fight.things, host._peers[0]
            things.table = _CARRIED
            peer.items, peer.worn = {}, {}
            assert [things._place(peer, item) for item in (29, 1, 69, 56)] == [
                IN_HANDS,
                IN_HANDS,
                ON_HEAD,
                IN_HANDS,
            ]
            peer.items, peer.worn = {1: 1, 2: 69}, {IN_HANDS: 1, ON_HEAD: 2}
            assert [things._place(peer, item) for item in (29, 1, 69, 56)] == [
                ON_SHOULDER,
                1,  # The holsters; a gun and a helmet are too large for them.
                None,
                1,
            ]
            peer.items |= dict.fromkeys(range(10, 16), 56)  # Two of each: they are full.
            assert things._place(peer, 56) is None
            peer.items, peer.worn = dict.fromkeys(range(10, 13), 29), {IN_HANDS: 10}
            assert things._place(peer, 56) is None  # 30.5 kg are too heavy.
            assert things._place(peer, 200) is None  # Not in the table.

    run_exchange(exchange)


def test_things_vanish_and_a_restart_takes_them_away(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(things_module, "_LEAST_TIME", 0.1)
    monkeypatch.setattr(things_module, "_MORE_TIME", 0.0)

    async def exchange() -> None:
        async with hosting() as host:
            anna, _ = await duel(host)
            things = host._fight.things
            numbers = sorted(host._peers[0].items)
            await anna.say(_drop(0, numbers[2]))
            await anna.until(lambda: messages.thing_gone(0) in anna.reliable)
            assert not things.lying
            await anna.say(_drop(0, numbers[3]))
            await anna.until(lambda: bool(things.lying))
            host._fight.clear()
            assert not things.lying
            await asyncio.sleep(0.15)
            assert anna.reliable.count(messages.thing_gone(1)) == 0

    run_exchange(exchange)


def test_numbers_of_things_skip_those_in_use(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(things_module, "_NUMBERS", 5)
    things = things_module.Things(lambda _: None, Random())
    things.clear(2)
    assert [things.new_number() for _ in range(4)] == [2, 3, 4, 2]
    place = Lying(3, 29, 1, (0.0, 0.0, 0.0), 0, None)
    things.lying[3] = place
    assert things.new_number() == 4


def test_gun_turns_before_its_gunner_looks_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    looks: list[float] = []

    def remember(_: object, peer: Peer) -> None:
        looks.append(peer.yaw)

    monkeypatch.setattr("hd2server.session.vehicles.Vehicles.before_look", remember)

    async def exchange() -> None:
        async with hosting() as host:
            await duel(host)
            gunner = host._peers[0]
            before = gunner.yaw
            looks.clear()
            host._relay_state(gunner, looking(767, 767))
            assert looks == [before] and gunner.yaw != before
            assert gunner.pitch == pytest.approx(pi / 2, abs=0.01)

    run_exchange(exchange)


def test_gun_on_the_map_and_shells(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            gunner, victim = host._peers[0], host._peers[1]
            points = host._spawn_points
            assert points is not None
            x, y, z = victim.position
            guns = tuple(
                Gun(entity, item, (), ((0, (x - 3, y, z)),))
                for entity, item in ((41, 216), (42, 209))
            )
            host._vehicles.set_world(World(guns, 200))
            fight = host._fight

            async def ride(action: int, gun: int) -> None:
                report = reports.Riding(action, gun, 0)
                await anna.say(messages.rode(0, report))
                await bert.until(lambda: messages.rode(0, report) in bert.reliable)

            # Two shots in one state count once.
            shots = (Shot((1.0, 0.0, 0.0), (x - 2, y + 0.5, z)),) * 2
            shot = gs.VehicleState(41, 0, 0b1100001, 9, shots=shots)
            await ride(reports.GET_IN, 41)
            assert gunner.position == (x - 3, y, z)
            host._relay_vehicle(gunner, shot, newest=True)
            # [CONFIRMED: experiment] An MG 42 takes 239 from a leg.
            assert victim.health == 585 - 239
            far = replace(shot.shots[0], muzzle=(x - 40, y + 0.5, z))
            fight.fire(gunner, far, 216)
            fight.fire(gunner, shot.shots[0], None)
            fight.fire(gunner, shot.shots[0], 220)  # What nobody knows.
            assert victim.health == 585 - 239
            await ride(reports.GET_IN, 42)
            host._relay_vehicle(gunner, replace(shot, entity=42), newest=True)
            assert victim.health == 0
            assert gunner.score.kills == 1
            victim.health, gunner.health = 585, 585
            fight.walls = GameMap()
            fight.fire(gunner, Shot((0.0, 1.0, 0.0), (x - 2, y + 0.5, z)), 209)  # Into the sky.
            assert victim.health == 585
            # Who dies behind a gun frees it, and keeps what was in the hands.
            gunner.health, gunner.seat = 0, (42, 0)
            things = len(fight.things.lying)
            assert fight.things.drop_at_death(gunner) == ()
            assert (gunner.seat, len(fight.things.lying)) == (None, things)

    run_exchange(exchange)


def test_driver_reports_that_the_ground_destroyed_the_car() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            await duel(host)
            driver, other = host._peers[0], host._peers[1]
            car = Car(130, CarModel(4, 50.0, 25.6, ()), (0.0, 0.0, 0.0), (0.0, -1.0, 0.0), 0.0)
            host._vehicles.set_world(World((car,), 200))
            driver.seat, driver.protected_until = (130, 0), 0.0
            for sender, is_wrecked in ((other, False), (driver, True)):
                host._handle_in_game(sender, bytes.fromhex("4d109c"), old_round=False)
                now = host._vehicles.car(130)
                assert now is not None and now.is_wrecked is is_wrecked
            assert not driver.health and other.health

    run_exchange(exchange)


def test_dead_driver_reports_the_fuel() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            await duel(host)
            driver = host._peers[0]
            seats = ((0, (0.0, 1.0, 0.0)),)
            model = CarModel(4, 450.0, 25.6, seats)
            car = Car(137, model, (0.0, 0.0, 0.0), (0.0, -1.0, 0.0), 0.0)
            host._vehicles.set_world(World((car,), 200))
            host._vehicles.act(driver, reports.Riding(reports.GET_IN, 137, 0))
            driver.lose_health(driver.health)
            host._handle_in_game(driver, bytes.fromhex("2d114db898"), old_round=False)
            now = host._vehicles.car(137)
            assert now is not None and now.fuel == pytest.approx(449.912, abs=0.001)

    run_exchange(exchange)


def test_only_the_driver_sets_off_a_heavy_mine(monkeypatch: pytest.MonkeyPatch) -> None:
    """The states of a gunner in the same car do not count against the driver's own mine."""
    now = 100.0
    monkeypatch.setattr("hd2server.session.vehicles.monotonic", lambda: now)

    async def exchange() -> None:
        nonlocal now
        async with hosting() as host:
            await duel(host)
            driver, other = host._peers[0], host._peers[1]
            size = ((-1.0, 0.0, -1.0), (1.0, 2.0, 1.0))
            place = Place((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0))
            triangle = Shape((((-1.0, 5.0, -1.0), (1.0, 5.0, -1.0), (0.0, 5.0, 1.0)),))
            armour = Armour(
                *((Plate(triangle, (0.0, 5.0, 0.0), 1, 0),), (), {}),
                Bodywork((), (), (Branch(0, Step(place), size, None),), size),
                *({}, ((0.0, 1.0, 0.0),)),
                (Wheel((0.0, 0.5, 0.0), 0.5),),
            )
            seats = ((0, (0.0, 1.0, 0.0)), (1, (0.0, 1.0, 0.0)))
            model = CarModel(4, 50.0, 25.6, seats, armour=armour)
            car = Car(130, model, (0.0, 0.0, 0.0), (0.0, -1.0, 0.0), 0.0)
            host._vehicles.set_world(World((car,), 200))
            driver.seat, other.seat = (130, 0), (130, 1)
            driver.protected_until = other.protected_until = 0.0
            mine = Mine(5, 0, 71, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 0.0)
            now += 0.1
            host._relay_vehicle(driver, VehicleState(130, 0, 0, 1), newest=True)
            for owner, seat, goes_off in ((driver, 1, False), (driver, 0, False), (other, 0, True)):
                host._fight.things.mines[:] = [(mine, owner)]
                sender = driver if seat == 0 else other
                now += 0.1
                state = VehicleState(130, seat, 0, 1)
                host._relay_vehicle(sender, state, newest=True)
                assert host._vehicles.cars and bool(host._fight.things.mines) is not goes_off
            assert driver.health == other.health == 0
            host.close()
            assert not any(car.is_wrecked for car in host._vehicles.cars)

    run_exchange(exchange)


def test_driver_on_the_wire() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            driver = host._peers[0]
            model = CarModel(4, 50.0, 25.6, ((0, (0.0, 1.0, 0.0)),))
            car = Car(130, model, (0.0, 0.0, 0.0), (0.0, -1.0, 0.0), 0.0)
            host._vehicles.set_world(World((car,), 200))
            ride = reports.Riding(reports.GET_IN, 130, 0)
            await anna.say(messages.rode(0, ride))
            await bert.until(lambda: car_fuel(130, 50.0) in bert.reliable)
            assert driver.position == (0.0, 1.0, 0.0)
            # A state with the way in the messages' own numbers, forward as far as it goes.
            writer = BitWriter()
            for value, width in (
                *((1, 1), (130, 9), (1, 1), (1, 1), (1, 1)),
                *((511, 9), (0, 1), (255, 9), (0, 1), (0, 1), (1, 2), (0, 1), (0, 1), (511, 9)),
            ):
                writer.add(value, width)
            host._relay_state(driver, writer.to_bytes())
            assert driver.position == pytest.approx((1.28, 1.0, 0.0), abs=0.01)
            for _ in range(500):
                host._relay_state(driver, writer.to_bytes())
            # What is dropped off the map lies at its edge; it must not lock anybody out.
            thing = driver.held
            assert thing is not None
            await anna.say(_drop(0, thing))
            await bert.until(lambda: len(host._fight.things.lying) == 1)
            host._send_roster(host._peers[1])
            # Another round: everybody is on foot and the car is back.
            host.rounds._restart_map(0.0)
            assert driver.seat is None
            assert host._vehicles.now(World((car,), 200)) == World((car,), 200)

    run_exchange(exchange)
