"""Fighting: what shots, blows, falls and explosions do to the players and the map.

What they do to cars is in ``wrecks``; what flies or lies there first in ``grenades``, ``shells`` and ``mines``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import replace
from math import inf
from random import Random
from time import monotonic

from hd2server.gamefiles.figures import Figures
from hd2server.gamefiles.game_map import GameMap
from hd2server.gamefiles.items import Item
from hd2server.session import combat, explosions, messages, reports
from hd2server.session.arms import Arms
from hd2server.session.attacks import Attacks
from hd2server.session.bodies import Body
from hd2server.session.charges import Charges
from hd2server.session.deaths import Deaths
from hd2server.session.doors import Doors
from hd2server.session.drivers import Drivers
from hd2server.session.grenades import Grenades
from hd2server.session.gunners import Guns
from hd2server.session.magazines import Magazines
from hd2server.session.map_scripts import MapScripts
from hd2server.session.maps import AFRICA1, SpawnPoints
from hd2server.session.minds import Minds
from hd2server.session.mines import Mines
from hd2server.session.occupation import Occupation
from hd2server.session.peer import Peer
from hd2server.session.scenery import Fragment, SceneryState
from hd2server.session.senses import Senses
from hd2server.session.settings import SessionSettings
from hd2server.session.shells import Shells
from hd2server.session.snapshot import Geometry, Shot, Vector
from hd2server.session.solids import Solids
from hd2server.session.supplies import Supplies
from hd2server.session.things import Things
from hd2server.session.troops import MapBody, Troops
from hd2server.session.vehicles import Vehicles
from hd2server.session.world import FIRST_ENTITY, Ground, World
from hd2server.session.wrecks import Met, Wrecks

_SPAWN_PROTECTION = 5  # Seconds without damage in a new life; a rule.
_MAX_BARREL_DISTANCE = 10.0  # From the seat; a tank's barrel is long.
_SHELL_REACH = 500.0  # Metres.
_MAX_STAB_DISTANCE = 2.5  # From the feet to the eyes, and the same for the last position.
# What bullets do in a cooperative mission, by ``coopdifficulty``: to players and their comrades, and to
# the soldiers of the map with the lowest one.
_TO_PLAYERS, _TO_SOLDIERS = {1: 0.2, 2: 0.4, 4: 1.2}, 1.2


type Fighter = Peer | MapBody


class Fight:
    """The damage on one map; the host tells it what the players report."""

    def __init__(
        self,
        peers: dict[int, Peer],
        broadcast: Callable[[bytes], None],
        vehicles: Vehicles,
        occupation: Occupation,
        counts: Callable[[], bool],
    ) -> None:
        self.peers = peers  # The host's own, by connection number.
        self.broadcast = broadcast
        self.vehicles = vehicles
        self.occupation = occupation
        self.points: SpawnPoints | None = None
        self.walls: GameMap | None = None
        self.figures: Figures | None = None
        self.friendly_fire = True  # Whether friends can hurt each other,
        self.inverse_damage = 100  # and the percentage of that which comes back.
        self.spawn_protection = _SPAWN_PROTECTION
        self.restarts = 0  # How often everything on the map was put back.
        self.used: set[int] = set()  # Doors and barriers not as at the start, destroyed tanks.
        self.targets: list[explosions.Target] = []
        self.random = Random()
        self.things = Things(broadcast, self.random)
        self.arms = Arms()
        self.supplies = Supplies(self.things)
        self.wrecks = Wrecks(self, vehicles)
        self.mines = Mines(self, vehicles)
        self.charges = Charges(self)
        self.troops = Troops(peers, broadcast)
        self.doors = Doors(self)
        self.senses = Senses(self)
        self.minds = Minds(self)
        self.guns = Guns(self)
        self.shells = Shells(self)
        self.grenades = Grenades(self)
        self.deaths = Deaths(self, counts)  # The latter tells whether one changes the score now.
        self.magazines = Magazines(self)
        self.attacks = Attacks(self)
        self.drivers = Drivers(self)
        vehicles.lay = self.drivers.lay
        self.scripts = MapScripts(self)
        self.scenery = SceneryState(self)

    def set_map(self, points: SpawnPoints | None, walls: GameMap | None) -> None:
        """Go to another map. The order counts: what is cleared reads the new points."""
        self.points, self.walls = points, walls
        self.troops.set_points(points)
        self.clear()
        world = None if points is None else points.world
        self.vehicles.set_world(world)
        self.supplies.set_world(world)

    def now(self, world: World) -> World:
        """Return the things of the map as they are, for somebody who joins."""
        world = self.charges.now(self.supplies.now(world, monotonic()))
        world = self.scripts.now(self.doors.now(self.troops.now(world)))
        return self.scenery.now(world)

    @property
    def ground(self) -> Ground:
        """What lies on the ground, for somebody who joins."""
        points, things = self.points or AFRICA1, self.things
        return Ground(
            things.next_number,
            tuple(things.lying.values()),
            points.geometry,
            tuple(mine for mine, _ in things.mines),
            points.world.wires,
        )

    def set_items(self, table: Mapping[int, Item]) -> None:
        self.things.table, self.arms = table, Arms(table)

    @property
    def solids(self) -> Solids:
        obstacles = self.points.obstacles if self.points else ()
        return Solids(self.walls, self.targets, obstacles, self.scenery.things)

    def in_the_way_of(self, shooter: Body, victim: Body | None = None) -> Solids:
        """Return what can stop the shots of a player.

        [CONFIRMED: experiment] A mounted gun takes nothing from them when the shooter or the one
        who is hit sits at it.
        """
        solids = self.solids
        manned = {peer.seat[0] - FIRST_ENTITY for peer in (shooter, victim) if peer and peer.seat}
        if not manned:
            return solids
        others = [obstacle for obstacle in solids.obstacles if obstacle.index not in manned]
        return replace(solids, obstacles=others)

    def set_rules(self, rules: SessionSettings) -> None:
        """Let other rules count from now on."""
        self.friendly_fire = rules.friendly_fire != 0
        self.inverse_damage = rules.inverse_damage
        # [CONFIRMED: static, 0x5AE7C4; experiment] Also in a life that has begun.
        for peer in self.peers.values():
            peer.protected_until += rules.spawn_protection - self.spawn_protection
        self.spawn_protection = rules.spawn_protection

    def clear(self) -> None:
        """Restore the map; what was timed for flying grenades and mines does nothing."""
        self.restarts += 1
        self.used.clear()
        if self.points is None:
            self.things.clear(0)
        else:
            world = self.points.world
            self.things.clear(world.own_things, world.lying)
        bombs = () if self.points is None else self.points.bombs
        self.targets = [explosions.Target(bomb) for bomb in bombs]
        self.wrecks.clear()
        self.supplies.clear()
        self.charges.clear()
        self.troops.clear()
        self.doors.clear()
        self.senses.clear()
        self.minds.clear()
        self.guns.clear()
        self.shells.clear()
        self.magazines.clear()
        self.attacks.clear()
        self.drivers.clear()
        self.scripts.clear()
        self.scenery.clear()

    def forget(self, peer: Peer) -> None:
        """Take away what belongs to a player who left."""
        self.charges.forget(peer)
        self.mines.forget(peer)

    def is_here(self, body: Fighter) -> bool:
        """Tell whether a player has not left, or is a soldier of the map."""
        return not isinstance(body, Peer) or self.peers.get(body.number) is body

    def fall(self, peer: Peer, fall: reports.Fall) -> None:
        factor = combat.PART_FACTORS.get(fall.part)
        if factor is None or monotonic() < peer.protected_until:
            return
        lost = combat.truncated(fall.damage * factor)
        if lost:
            peer.lose_health(lost)
            self.broadcast(
                messages.fallen(peer.number, peer.health, fall.part, self._lost_things(peer))
            )
            self.deaths.count(peer, peer)

    def shoot(self, shooter: Peer, shot: Shot) -> None:
        """Let a shot or a knife hurt the first living player in its way."""
        item = shooter.held_item
        if not shot.stab and combat.is_plausible(
            shot, shooter.position, combat.MAX_MUZZLE_DISTANCE
        ):
            self.senses.hear_shot(shooter, item, shot.muzzle)
        weapon = None if item is None or shot.stab else self.arms.weapons.get(item)
        blow = self.arms.knives.get(item) if item is not None and shot.stab else None
        launched = None if item is None or shot.stab else self.arms.launchers.get(item)
        if launched is not None and combat.is_plausible(
            shot, shooter.position, combat.MAX_MUZZLE_DISTANCE
        ):
            self.shells.fire(shooter, shot, launched)
        if (weapon is not None or blow is not None) and combat.is_plausible(
            shot, shooter.position, _MAX_STAB_DISTANCE if shot.stab else combat.MAX_MUZZLE_DISTANCE
        ):
            self._strike(shooter, shot, weapon, blow)

    def soldier_shoots(self, shooter: MapBody, shot: Shot, weapon: combat.Weapon) -> None:
        """Let a soldier of the map shoot with what is in the hands."""
        self.senses.hear_shot(shooter, shooter.held_item, shot.muzzle)
        self._strike(shooter, shot, weapon, None)

    def fire(
        self, gunner: Fighter, shot: Shot, ammunition: int | None, weapon: int | None = None
    ) -> None:
        """Let a mounted gun or the gun of a car fire."""
        if ammunition is None or not combat.is_plausible(
            shot, gunner.position, _MAX_BARREL_DISTANCE
        ):
            return
        self.senses.hear_shot(gunner, weapon, shot.muzzle)
        does = self.arms.of_gun(weapon, ammunition)
        if isinstance(does, combat.Weapon):
            self._strike(gunner, shot, does, None)
        elif does is not None:
            self.shells.fire(gunner, shot, does)

    def _strike(
        self, shooter: Fighter, shot: Shot, weapon: combat.Weapon | None, blow: float | None
    ) -> None:
        hits = self.traced(shot, shooter)
        met = self.wrecks.meet(shot, shooter)
        if weapon is None:
            self._strike_first(shooter, shot, weapon, blow, hits, met)
            return
        ends = [hit.reached for hit, _ in hits] + ([met.distance] if met else [])
        losses = self._losses_of_things(shooter, shot, weapon, min(ends, default=_SHELL_REACH))
        self._strike_first(shooter, shot, weapon, blow, hits, met)
        self.senses.shot_past(shooter, shot, weapon, hits, min(ends, default=_SHELL_REACH))
        # What flew apart in the meantime is not destroyed twice.
        cause = shooter if isinstance(shooter, Peer) else None
        self._damage_targets(
            [
                (thing, loss)
                for thing, loss in losses
                if isinstance(thing, explosions.Target) and not thing.is_gone
            ],
            cause,
        )
        self.scenery.hurt([(it, loss) for it, loss in losses if isinstance(it, Fragment)])

    def _losses_of_things(
        self, shooter: Fighter, shot: Shot, weapon: combat.Weapon, reach: float
    ) -> list[tuple[explosions.Target | Fragment, float]]:
        """Return what a bullet does to the things that it meets [CONFIRMED: static, experiment]."""
        solids = self.in_the_way_of(shooter)
        losses: list[tuple[explosions.Target | Fragment, float]] = []
        taken = 0.0
        for distance, skin, target in solids.struck(shot.muzzle, shot.direction, reach):
            kept = solids.power_kept(shot.muzzle, shot.direction, distance)
            power = weapon.damage(distance) - taken - kept
            if power <= skin.armour:
                break
            losses.append((target, power - skin.armour))
            taken += skin.cost
        return losses

    def _strike_first(
        self,
        shooter: Fighter,
        shot: Shot,
        weapon: combat.Weapon | None,
        blow: float | None,
        hits: list[tuple[combat.Hit, Fighter]],
        met: Met | None,
    ) -> None:
        if met is not None and all(met.distance < hit.reached for hit, _ in hits):
            if weapon is not None:
                damage = self.left_at(met.distance, shooter, shot, weapon)
                self.wrecks.mark(shot, damage, is_bullet=True, car=met.car)
                self.wrecks.hit_by_bullet(met, shot, damage, shooter)
            return  # That a car stops a knife is local policy.
        self._strike_player(shooter, shot, hits, weapon, blow)
        if weapon is not None:
            # [CONFIRMED: experiment] A bullet that meets no plate flies on, and what it met of the
            # car is told after whom it hit.
            reach = min((hit.reached for hit, _ in hits), default=inf)
            seen = self.wrecks.see(shot, shooter)
            if seen is not None and seen[1].distance < reach:
                damage = self.left_at(seen[1].distance, shooter, shot, weapon)
                self.wrecks.mark(shot, damage, is_bullet=True, car=seen[0], seen=seen[1])

    def _strike_player(
        self,
        shooter: Fighter,
        shot: Shot,
        hits: list[tuple[combat.Hit, Fighter]],
        weapon: combat.Weapon | None,
        blow: float | None,
    ) -> None:
        if not hits:
            return
        hit, victim = min(hits, key=lambda found: found[0].reached)
        if monotonic() < victim.protected_until:
            return
        solids = self.in_the_way_of(shooter, victim)
        absorbed = solids.power_lost(shot.muzzle, shot.direction, hit.reached)
        if weapon is not None:
            self._hit_by_shot(shooter, victim, shot, hit, weapon.damage(hit.distance) - absorbed)
        # That anything in the way stops a knife is local policy.
        elif (
            blow is not None
            and hit.reached <= combat.STAB_REACH
            and not absorbed
            and not self._is_spared(shooter, victim)
        ):
            lost = combat.truncated(blow * hit.factor)
            if self._comes_back(shooter, victim, lost):
                self.broadcast(
                    messages.stabbed(
                        shooter.number,
                        shooter.health,
                        hit.part,
                        shooter.number,
                        self._lost_things(shooter),
                    )
                )
                self.deaths.count(shooter, shooter)
            victim.lose_health(lost)
            self.broadcast(
                messages.stabbed(
                    victim.number,
                    victim.health,
                    hit.part,
                    shooter.number,
                    self._lost_things(victim),
                    self._lost_helmet(victim, hit, shot.direction),
                )
            )
            self.deaths.count(shooter, victim)

    def everybody(self) -> list[Fighter]:
        """Return the players and the soldiers of the map whom one can see."""
        return [*self.peers.values(), *self.troops.awake()]

    def hand_over(self, peer: Peer, move: reports.Handling, taker: int | None = None) -> None:
        """Let a player take from the dead, or put something into the equipment of the dead.

        Local policy: the other one must be dead. The original asks neither that nor how far
        away they are [CONFIRMED: experiment], so everybody could be robbed.
        """
        number = move.owner if taker is None else taker
        other = next((one for one in self._everybody_at_all() if one.number == number), None)
        if other is None or other is peer or other.health or peer.seat is not None:
            return
        if other.loadout is not None and other.loadout.only_watches:  # Not dead, but no soldier.
            return
        if {move.item, move.other} & {*peer.thrown(), *other.thrown()}:
            return
        if taker is None:
            self.things.hand_over(peer, other, move)
        else:
            self.things.hand_over(other, peer, move)

    def _everybody_at_all(self) -> list[Fighter]:
        return [*self.peers.values(), *self.troops.bodies.values()]

    def traced(self, shot: Shot, shooter: Body) -> list[tuple[combat.Hit, Fighter]]:
        """Return everybody in the line of a shot, but not who sits behind the plates of a car."""
        return [
            (hit, other)
            for other in self.everybody()
            if other is not shooter
            and other.health
            and not self.wrecks.is_shielded(other)
            and (hit := self.trace(shot, other)) is not None
        ]

    def trace(self, shot: Shot, victim: Body) -> combat.Hit | None:
        """Return where a shot hits a player, whose legs this server does not see walking."""
        if victim.seat is None:
            pose = combat.Pose(
                victim.position, victim.stance, victim.yaw, victim.held_item, victim.helmet
            )
        else:
            # [CONFIRMED: experiment] A gunner's hands are empty, and turning the gun moves nothing.
            posture = self.vehicles.posture(victim.seat[0])
            if posture is None:
                return combat.trace(shot, combat.Pose(victim.position, victim.stance))
            pose = combat.Pose(victim.position, *posture, helmet=victim.helmet)
        return combat.trace(shot, pose, self.figures)

    def left_at(self, distance: float, shooter: Body, shot: Shot, weapon: combat.Weapon) -> float:
        """Return the power of a bullet at some distance, less what was in the way took."""
        return weapon.damage(distance) - self.in_the_way_of(shooter).power_lost(
            shot.muzzle, shot.direction, distance
        )

    def hurt_inside(
        self,
        victim: Fighter,
        damage: float,
        place: Vector,
        direction: Vector,
        by: Fighter,
    ) -> None:
        """Let a bullet that came through a car hurt who sits there; it always hits the trunk."""
        lost = combat.truncated(self._by_difficulty(by, victim, damage))
        if lost <= 0 or monotonic() < victim.protected_until or self._is_spared(by, victim):
            return
        x, y, z = (a - b for a, b in zip(place, victim.position, strict=True))
        self._shot_comes_back(by, victim, lost, combat.TRUNK, (x, y, z), direction)
        victim.lose_health(lost)
        self.broadcast(
            messages.hurt(
                victim.number,
                victim.health,
                combat.TRUNK,
                by.number,
                (x, y, z),
                direction,
                self._lost_things(victim),
            )
        )
        self.deaths.count(by, victim)

    def kill_in_wreck(self, victim: Fighter, by: Fighter | None) -> None:
        """Let somebody die in a car that is destroyed.

        [CONFIRMED: static, 0x5AE520; experiment] The damage is "whatever is left", and so is what comes
        back to who did that to a friend. Without friendly fire friends die as well [static]. Who has just begun a life survives.
        """
        if monotonic() < victim.protected_until:
            return
        if by is not None and self._comes_back(by, victim, None):
            lost = self._lost_things(by)
            self.broadcast(messages.killed_in_wreck(by.number, by.number, lost))
            self.deaths.count(by, by)
        victim.lose_health(victim.health)
        self._lost_things(victim)  # Nothing in a car, but the seat is free again.
        cause = victim if by is None else by
        self.broadcast(messages.killed_in_wreck(victim.number, cause.number))
        self.deaths.count(by, victim)

    def _hit_by_shot(
        self,
        shooter: Fighter,
        victim: Fighter,
        shot: Shot,
        hit: combat.Hit,
        damage: float,
    ) -> None:
        damage = self._by_difficulty(shooter, victim, damage)
        if damage <= 0 or self._is_spared(shooter, victim):
            return
        if (
            hit.part == combat.HEAD
            and victim.has_helmet
            and self.random.random() < combat.HELMET_CHANCE
        ):
            lost = combat.through_helmet(damage)
        else:
            lost = combat.truncated(damage * hit.factor)
        if not lost:
            return
        self._shot_comes_back(shooter, victim, lost, hit.part, hit.offset, shot.direction)
        victim.lose_health(lost)
        self.broadcast(
            messages.hurt(
                victim.number,
                victim.health,
                hit.part,
                shooter.number,
                hit.offset,
                shot.direction,
                self._lost_things(victim),
                self._lost_helmet(victim, hit, shot.direction),
            )
        )
        self.deaths.count(shooter, victim)

    def _by_difficulty(self, shooter: Fighter, victim: Fighter, damage: float) -> float:
        """[CONFIRMED: static, 0x5AE520] Return what a bullet does in a cooperative mission."""
        if not self.troops.bodies:
            return damage
        difficulty = self.troops.difficulty
        if isinstance(victim, Peer) or victim.side == messages.ALLIES:
            return damage * _TO_PLAYERS.get(difficulty, 1.0)
        return damage * (_TO_SOLDIERS if difficulty == 1 and isinstance(shooter, Peer) else 1.0)

    def _are_friends(self, shooter: Fighter, victim: Fighter) -> bool:
        """[UNKNOWN] What the rules for friends say when a player shoots at a comrade: here nothing."""
        return (
            isinstance(victim, Peer)
            and isinstance(shooter, Peer)
            and self.occupation.are_friends(shooter, victim)
        )

    def _is_spared(self, shooter: Fighter, victim: Fighter) -> bool:
        """Tell whether the rules keep friends from hurting each other."""
        if isinstance(shooter, MapBody):  # [CONFIRMED: static, 0x5AE520] They never do.
            return shooter.side == victim.side
        return not self.friendly_fire and self._are_friends(shooter, victim)

    def _comes_back(self, shooter: Fighter, victim: Fighter, lost: int | None) -> bool:
        """Take health from who hurts the own side; True when that happened.

        [CONFIRMED: experiment] It comes before the damage of the victim. Of 550 the original took
        275 with ``inversedamage 50``, 164 with 30 and 54 with 10, so it counts with single precision.
        ``lost``: None for whatever is left, which no percentage but 0 changes.
        """
        share = combat.percentage(self.inverse_damage) if self.friendly_fire else 0.0
        if lost is None:
            lost = shooter.health if share > 0 else 0
        else:
            lost = combat.truncated(lost * share)
        if (
            not self._are_friends(shooter, victim)
            or lost <= 0
            or not shooter.health
            or monotonic() < shooter.protected_until
        ):
            return False
        shooter.lose_health(lost)
        return True

    def _shot_comes_back(
        self,
        shooter: Fighter,
        victim: Fighter,
        lost: int,
        part: int,
        offset: Vector,
        direction: Vector,
    ) -> None:
        if not self._comes_back(shooter, victim, lost):
            return
        # The message names the same place, seen from the shooter, and the way back.
        x, y, z = (
            a + b - c for a, b, c in zip(offset, victim.position, shooter.position, strict=True)
        )
        dx, dy, dz = direction
        self.broadcast(
            messages.hurt(
                shooter.number,
                shooter.health,
                part,
                shooter.number,
                (x, y, z),
                (-dx, -dy, -dz),
                self._lost_things(shooter),
            )
        )
        self.deaths.count(shooter, shooter)

    def _lost_things(self, victim: Body) -> tuple[messages.Dropped, ...]:
        return () if victim.health else self.things.drop_at_death(victim)

    def _lost_helmet(
        self, victim: Body, hit: combat.Hit, direction: Vector
    ) -> messages.Dropped | None:
        """[CONFIRMED: experiment] Every hit on the head tears the helmet off."""
        if hit.part != combat.HEAD:
            return None
        return self.things.drop_helmet(victim, direction)

    # --- Explosions --------------------------------------------------------

    def explode(self, place: Vector, explosive: explosions.Explosive, by: Fighter | None) -> None:
        """Hurt everybody near an explosion, the one who caused it too, and what can explode.

        When the one who caused it has left, only other things explode. None: it was the map.
        """
        near = [
            (peer, explosions.distance_squared(place, peer.position, peer.yaw, peer.held_item))
            for peer in self.everybody()
            if peer.health
            and not self.wrecks.is_shielded(peer)  # [CONFIRMED: experiment]
            and explosions.is_within(place, peer.position, explosive.radius)
        ]
        cars = self.wrecks.near(place, explosive.radius)
        things = [
            (target, parts)
            for target in self.targets
            if (parts := target.near(place, explosive.radius))
        ]
        reached = [
            (target, *nearest)
            for target, parts in things
            if not target.is_gone
            and (nearest := target.nearest(self.walls, place, parts)) is not None
        ]
        scenery = self.scenery.near(place, explosive.radius)
        fragile = [
            (thing, found[0])
            for thing, parts in scenery
            if not all(fragment.is_gone for fragment in thing.fragments)
            and (found := explosions.nearest(self.walls, place, parts)) is not None
        ]
        doors = () if self.points is None else self.points.doors
        losses = explosions.damages(
            explosive,
            [
                *(it[1] for it in near),
                *(it[1] for it in cars),
                *(it[1] for it in reached),
                *(it[1] for it in fragile),
            ],
            [
                *(square for _, parts in (*things, *scenery) for square, _ in parts),
                *(
                    door.distance_squared(place)
                    for door in doors
                    if door.is_near(place, explosive.radius)
                ),
            ],
        )
        self._damage_targets(
            [
                (target, loss - armour)
                for (target, _, armour), loss in zip(
                    reached, losses[len(near) + len(cars) :], strict=False
                )
            ],
            by if isinstance(by, Peer) else None,
        )
        # [CONFIRMED: static, experiment] Every piece of a thing loses the same.
        self.scenery.hurt(
            [
                (fragment, loss)
                for (thing, _), loss in zip(
                    fragile, losses[len(near) + len(cars) + len(reached) :], strict=True
                )
                for fragment in reversed(thing.fragments)
            ]
        )
        for (car, _), loss in zip(cars, losses[len(near) :], strict=False):
            if self.wrecks.is_open(self.walls, car, place):
                self.wrecks.hit_by_blast(car, place, loss * explosive.to_people, by)
        if isinstance(by, Peer) and self.peers.get(by.number) is not by:
            return
        for (victim, _), damage in zip(near, losses[: len(near)], strict=True):
            if explosions.is_open(self.walls, place, victim.position):
                self.hurt_by_blast(
                    victim, damage * explosive.to_people, by, is_of_the_map=by is None
                )

    def hurt_by_blast(
        self,
        victim: Fighter,
        damage: float,
        by: Fighter | None,
        *,
        is_of_the_map: bool = False,
    ) -> None:
        """Let an explosion hurt a player, who may have died of a wreck a moment before."""
        lost = combat.truncated(damage)
        if lost <= 0 or not victim.health or monotonic() < victim.protected_until:
            return
        if by is not None and self._is_spared(by, victim):
            return
        if by is not None and self._comes_back(by, victim, lost):
            self.broadcast(
                messages.blown_up(by.number, by.health, by.number, self._lost_things(by))
            )
            self.deaths.count(by, by)
        victim.lose_health(lost)
        cause = messages.NOBODY if is_of_the_map else (by or victim).number
        self.broadcast(
            messages.blown_up(victim.number, victim.health, cause, self._lost_things(victim))
        )
        self.deaths.count(by, victim)

    def _damage_targets(self, hits: list[tuple[explosions.Target, float]], by: Peer | None) -> None:
        loop = asyncio.get_running_loop()
        for target, loss in hits:
            if loss <= 0:
                continue
            target.lost += loss
            if target.is_gone:
                entity = FIRST_ENTITY + target.bomb.index
                if target.is_announced:
                    self.destroy(entity)
                self.charges.thing_destroyed(entity)
                if target.bomb.power:
                    loop.call_later(target.delay, self._blow_up, target, self.restarts)

    def destroy(self, entity: int) -> None:
        """Show everybody that a thing is destroyed, unless they know; it stops nothing any more."""
        for target in self.targets:
            if FIRST_ENTITY + target.bomb.index == entity and target.removed_at is None:
                target.removed_at = monotonic()
        if entity not in self.used:
            self.used.add(entity)
            self.broadcast(messages.destroyed(entity))

    def _blow_up(self, target: explosions.Target, restarts: int) -> None:
        """Let a destroyed thing explode.

        [CONFIRMED: experiment] It is one of the map and counts for nobody.
        """
        if restarts == self.restarts:
            self.explode(target.bomb.position, target.explosive, None)

    @property
    def geometry(self) -> Geometry:
        return (self.points or AFRICA1).geometry

    def kill(self, victim: Fighter) -> None:
        """Let somebody die because a script says so [CONFIRMED: static, 0x435E50]."""
        victim.lose_health(victim.health)
        self.broadcast(
            messages.blown_up(victim.number, 0, messages.NOBODY, self._lost_things(victim))
        )
        self.deaths.count(None, victim)
