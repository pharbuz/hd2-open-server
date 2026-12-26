"""Fighting: what shots, blows, falls, grenades and mines do to the players and the map.

What they do to cars is in ``wrecks``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from math import inf
from random import Random
from time import monotonic

from hd2server.gamefiles.figures import Figures
from hd2server.gamefiles.game_map import GameMap
from hd2server.session import combat, explosions, messages, reports
from hd2server.session.bodies import Body
from hd2server.session.charges import Charges
from hd2server.session.doors import Doors
from hd2server.session.map_scripts import MapScripts
from hd2server.session.maps import AFRICA1, SpawnPoints
from hd2server.session.occupation import FOR_FRIEND, Occupation
from hd2server.session.peer import Peer
from hd2server.session.settings import SessionSettings
from hd2server.session.snapshot import Geometry, Shot, Throw, Vector
from hd2server.session.solids import Solids
from hd2server.session.supplies import Supplies
from hd2server.session.things import Things
from hd2server.session.troops import MapBody, Troops
from hd2server.session.vehicles import Vehicles
from hd2server.session.world import FIRST_ENTITY, Car
from hd2server.session.wrecks import Met, Wrecks, stands_on

# Local policy. Every mine is one record for whoever joins, and those may not pile up.
_MAX_MINES = 64
_MAX_TEAM_KILLS = 3  # In a round. [CONFIRMED: static] Then a player has to leave.
_SPAWN_PROTECTION = 5  # Seconds without damage in a new life; a rule.
_MAX_FLYING = 8  # Grenades of one player.
# Metres between a shooter and the muzzle: the weapon's height and length, and what the last
# known position may be behind.
_MAX_MUZZLE_DISTANCE = 4.0
_MAX_BARREL_DISTANCE = 10.0  # From the seat; a tank's barrel is long.
_SHELL_REACH = 500.0  # Metres.
_BEFORE_SURFACE = 0.01  # Metres.
_MAX_STAB_DISTANCE = 2.5  # From the feet to the eyes, and the same for the last position.
_LOG = logging.getLogger(__name__)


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
        self._vehicles = vehicles
        self.occupation = occupation
        self._counts = counts  # Whether a death changes the score now.
        self.points: SpawnPoints | None = None
        self.walls: GameMap | None = None
        self.figures: Figures | None = None
        self.friendly_fire = True  # Whether friends can hurt each other,
        self.inverse_damage = 100  # and the percentage of that which comes back.
        self.spawn_protection = _SPAWN_PROTECTION
        self.restarts = 0  # How often everything on the map was put back.
        self.used: set[int] = set()  # Doors not as at the start and destroyed tanks, by entity.
        self.targets: list[explosions.Target] = []
        self.random = Random()
        self.things = Things(broadcast, self.random)
        self.supplies = Supplies(self.things)
        self.wrecks = Wrecks(self, vehicles)
        self.charges = Charges(self)
        self.troops = Troops(peers, broadcast)
        self.doors = Doors(self)
        self.scripts = MapScripts(self)

    @property
    def solids(self) -> Solids:
        return Solids(self.walls, self.targets, self.points.obstacles if self.points else ())

    def _in_the_way_of(self, shooter: Peer, victim: Body | None = None) -> Solids:
        """Return what can stop the shots of a player.

        [CONFIRMED: experiment] A mounted gun takes nothing from them when the shooter or the one
        who is hit sits at it.
        """
        solids = self.solids
        manned = {peer.seat[0] - FIRST_ENTITY for peer in (shooter, victim) if peer and peer.seat}
        if not manned:
            return solids
        others = [obstacle for obstacle in solids.obstacles if obstacle.index not in manned]
        return Solids(solids.walls, solids.targets, others)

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
        self.scripts.clear()

    def forget(self, peer: Peer) -> None:
        """Take away the mines of a player who left.

        Local policy: the next player with this number must not own these.
        """
        self.charges.forget(peer)
        for entry in [entry for entry in self.things.mines if entry[1] is peer]:
            self.things.mines.remove(entry)
            self.broadcast(messages.mine_gone(entry[0].number))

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
            self.count_death(peer, peer)

    def begin_laying(self, peer: Peer) -> None:
        if peer.held_item in explosions.MINES and peer.laying is None and peer.seat is None:
            peer.laying = peer.held
            self.broadcast(messages.laying_mine(peer.number))
            asyncio.get_running_loop().call_later(
                explosions.MINE_LAID_AFTER, self._lay_mine, peer, peer.held, self.restarts
            )

    def shoot(self, shooter: Peer, shot: Shot) -> None:
        """Let a shot or a knife hurt the first living player in its way."""
        item = shooter.held_item
        weapon = None if item is None or shot.stab else combat.WEAPONS.get(item)
        blow = combat.KNIVES.get(item) if item is not None and shot.stab else None
        if (weapon is not None or blow is not None) and combat.is_plausible(
            shot, shooter.position, _MAX_STAB_DISTANCE if shot.stab else _MAX_MUZZLE_DISTANCE
        ):
            self._strike(shooter, shot, weapon, blow)

    def fire(self, gunner: Peer, shot: Shot, ammunition: int | None) -> None:
        """Let a mounted gun or the gun of a car fire."""
        if ammunition is None or not combat.is_plausible(
            shot, gunner.position, _MAX_BARREL_DISTANCE
        ):
            return
        if ammunition in combat.MOUNTED:
            self._strike(gunner, shot, combat.MOUNTED[ammunition], None)
        elif ammunition in explosions.SHELLS:
            self._hit_by_shell(gunner, shot, explosions.SHELLS[ammunition])

    def _hit_by_shell(self, gunner: Peer, shot: Shot, shell: explosions.Explosive) -> None:
        """Let a shell go off at the first thing in its way, without the time that it flies."""
        reached = [hit.reached for hit, _ in self._traced(shot, gunner)]
        met = self.wrecks.meet(shot, gunner)
        if self.walls is not None:
            surface = self.walls.first_surface(shot.muzzle, shot.direction, _SHELL_REACH)
            if surface is not None:
                reached.append(surface.distance)
        # [HYPOTHESIS] It meets a thing as a bullet does.
        thing = self._in_the_way_of(gunner).first_seen(shot.muzzle, shot.direction, _SHELL_REACH)
        if thing is not None:
            reached.append(thing)
        if met is not None and met.distance < min(reached, default=_SHELL_REACH):
            reached = [met.distance]
            self.wrecks.mark(shot, shell.power, is_bullet=False, car=met.car)
            shell = self.wrecks.hit_by_shell(met, shell, gunner)
        if reached:
            # Just before what it hits, which would hide everything otherwise.
            way = min(reached) - _BEFORE_SURFACE
            x, y, z = (a + b * way for a, b in zip(shot.muzzle, shot.direction, strict=True))
            self.explode((x, y, z), shell, gunner)

    def _strike(
        self, shooter: Peer, shot: Shot, weapon: combat.Weapon | None, blow: float | None
    ) -> None:
        hits = self._traced(shot, shooter)
        met = self.wrecks.meet(shot, shooter)
        if weapon is None:
            self._strike_first(shooter, shot, weapon, blow, hits, met)
            return
        ends = [hit.reached for hit, _ in hits] + ([met.distance] if met else [])
        losses = self._losses_of_things(shooter, shot, weapon, min(ends, default=_SHELL_REACH))
        self._strike_first(shooter, shot, weapon, blow, hits, met)
        # What flew apart in the meantime is not destroyed twice.
        self._damage_targets([found for found in losses if not found[0].is_gone], shooter)

    def _losses_of_things(
        self, shooter: Peer, shot: Shot, weapon: combat.Weapon, reach: float
    ) -> list[tuple[explosions.Target, float]]:
        """Return what a bullet does to the things that it meets [CONFIRMED: static, experiment]."""
        solids = self._in_the_way_of(shooter)
        losses = []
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
        shooter: Peer,
        shot: Shot,
        weapon: combat.Weapon | None,
        blow: float | None,
        hits: list[tuple[combat.Hit, Peer | MapBody]],
        met: Met | None,
    ) -> None:
        if met is not None and all(met.distance < hit.reached for hit, _ in hits):
            if weapon is not None:
                damage = self._left_at(met.distance, shooter, shot, weapon)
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
                damage = self._left_at(seen[1].distance, shooter, shot, weapon)
                self.wrecks.mark(shot, damage, is_bullet=True, car=seen[0], seen=seen[1])

    def _strike_player(
        self,
        shooter: Peer,
        shot: Shot,
        hits: list[tuple[combat.Hit, Peer | MapBody]],
        weapon: combat.Weapon | None,
        blow: float | None,
    ) -> None:
        if not hits:
            return
        hit, victim = min(hits, key=lambda found: found[0].reached)
        if monotonic() < victim.protected_until:
            return
        solids = self._in_the_way_of(shooter, victim)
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
                self.count_death(shooter, shooter)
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
            self.count_death(shooter, victim)

    def everybody(self) -> list[Peer | MapBody]:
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

    def _everybody_at_all(self) -> list[Peer | MapBody]:
        return [*self.peers.values(), *self.troops.bodies.values()]

    def _traced(self, shot: Shot, shooter: Peer) -> list[tuple[combat.Hit, Peer | MapBody]]:
        """Return everybody in the line of a shot, but not who sits behind the plates of a car."""
        return [
            (hit, other)
            for other in self.everybody()
            if other is not shooter
            and other.health
            and not self.wrecks.is_shielded(other)
            and (hit := self._trace(shot, other)) is not None
        ]

    def _trace(self, shot: Shot, victim: Body) -> combat.Hit | None:
        """Return where a shot hits a player, whose legs this server does not see walking."""
        if victim.seat is None:
            pose = combat.Pose(
                victim.position, victim.stance, victim.yaw, victim.held_item, victim.helmet
            )
        else:
            # [CONFIRMED: experiment] A gunner's hands are empty, and turning the gun moves nothing.
            posture = self._vehicles.posture(victim.seat[0])
            if posture is None:
                return combat.trace(shot, combat.Pose(victim.position, victim.stance))
            pose = combat.Pose(victim.position, *posture, helmet=victim.helmet)
        return combat.trace(shot, pose, self.figures)

    def _left_at(self, distance: float, shooter: Peer, shot: Shot, weapon: combat.Weapon) -> float:
        """Return the power of a bullet at some distance, less what was in the way took."""
        return weapon.damage(distance) - self._in_the_way_of(shooter).power_lost(
            shot.muzzle, shot.direction, distance
        )

    def hurt_inside(
        self, victim: Peer | MapBody, damage: float, place: Vector, direction: Vector, by: Peer
    ) -> None:
        """Let a bullet that came through a car hurt who sits there; it always hits the trunk."""
        lost = combat.truncated(damage)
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
        self.count_death(by, victim)

    def kill_in_wreck(self, victim: Peer, by: Peer | None) -> None:
        """Let somebody die in a car that is destroyed.

        [CONFIRMED: static, 0x5AE520; experiment] The damage is "whatever is left", and so is what comes
        back to who did that to a friend. Without friendly fire friends die as well [static]. Who has just begun a life survives.
        """
        if monotonic() < victim.protected_until:
            return
        if by is not None and self._comes_back(by, victim, None):
            lost = self._lost_things(by)
            self.broadcast(messages.killed_in_wreck(by.number, by.number, lost))
            self.count_death(by, by)
        victim.lose_health(victim.health)
        self._lost_things(victim)  # Nothing in a car, but the seat is free again.
        cause = victim if by is None else by
        self.broadcast(messages.killed_in_wreck(victim.number, cause.number))
        self.count_death(by, victim)

    def _hit_by_shot(
        self, shooter: Peer, victim: Peer | MapBody, shot: Shot, hit: combat.Hit, damage: float
    ) -> None:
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
        self.count_death(shooter, victim)

    def _are_friends(self, shooter: Peer, victim: Peer | MapBody) -> bool:
        """[UNKNOWN] What the rules for friends say about soldiers of the map: here nothing."""
        return isinstance(victim, Peer) and self.occupation.are_friends(shooter, victim)

    def _is_spared(self, shooter: Peer, victim: Peer | MapBody) -> bool:
        """Tell whether the rules keep friends from hurting each other."""
        return not self.friendly_fire and self._are_friends(shooter, victim)

    def _comes_back(self, shooter: Peer, victim: Peer | MapBody, lost: int | None) -> bool:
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
        shooter: Peer,
        victim: Peer | MapBody,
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
        self.count_death(shooter, shooter)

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

    def throw(self, peer: Peer, throw: Throw) -> None:
        """Let a grenade fly that the player really has."""
        bagged = peer.bagged_grenades()
        if throw.quick:
            # Which one the client takes is not known, so none leaves the list: a wrong guess
            # would make the server ignore the client's next move of that one.
            left = bagged[: max(0, len(bagged) - peer.quick_throws)]
            number = left[-1] if left else None
        else:
            number = peer.held if peer.held_item in explosions.GRENADES else None
        start = Shot(throw.direction, throw.hand)
        if (
            number is None
            or peer.flying >= _MAX_FLYING
            or not combat.is_plausible(start, peer.position, _MAX_MUZZLE_DISTANCE)
        ):
            return
        explosive = explosions.GRENADES[peer.items[number]]
        if throw.quick:
            peer.quick_throws += 1
        else:
            peer.use_up(number)
        peer.flying += 1
        grenade = explosions.Grenade.thrown(explosive, throw.hand, throw.direction, throw.strength)
        now = asyncio.get_running_loop().time()
        self._fly_later(grenade, peer, self.restarts, now)

    def _fly_later(
        self, grenade: explosions.Grenade, thrower: Peer, restarts: int, now: float
    ) -> None:
        asyncio.get_running_loop().call_at(
            now + explosions.THROW_STEP, self._fly, grenade, thrower, restarts, now
        )

    def _fly(
        self, grenade: explosions.Grenade, thrower: Peer, restarts: int, before: float
    ) -> None:
        if (
            restarts != self.restarts
            or self.peers.get(thrower.number) is not thrower  # Nobody to name as the cause.
            or grenade.is_lost
        ):
            thrower.flying -= 1
            return
        touched = grenade.explosive.fuse is None and self._touches_player(grenade, thrower)
        if touched or grenade.advance(self.solids):
            thrower.flying -= 1
            self.explode(grenade.position, grenade.explosive, thrower)
        else:
            self._fly_later(grenade, thrower, restarts, before + explosions.THROW_STEP)

    def _touches_player(self, grenade: explosions.Grenade, thrower: Peer) -> bool:
        """Stop a grenade without a fuse at the first player in its next step.

        [CONFIRMED: experiment] One that begins in the body of somebody else passes that body too.
        """
        is_new = grenade.age < explosions.LEAVES_THROWER_AFTER
        direction, length = grenade.way(explosions.THROW_STEP)
        start = Shot(direction, grenade.position)
        surface = self.solids.first_surface(grenade.position, direction, length)
        length = length if surface is None else surface.distance
        reached = [
            hit.reached
            for other in self.everybody()
            if other.health
            and not self.wrecks.is_shielded(other)
            and not (is_new and other is thrower)
            and not (is_new and explosions.is_within(grenade.position, other.position, 0))
            and (hit := self._trace(start, other)) is not None
            and hit.reached <= length
        ]
        met = self.wrecks.meet(start)
        if met is not None and met.distance <= length:
            reached.append(met.distance)
        if reached:
            grenade.go(direction, min(reached))
        return bool(reached)

    def explode(self, place: Vector, explosive: explosions.Explosive, by: Peer | None) -> None:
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
        doors = () if self.points is None else self.points.doors
        losses = explosions.damages(
            explosive,
            [*(it[1] for it in near), *(it[1] for it in cars), *(it[1] for it in reached)],
            [
                *(square for _, parts in things for square, _ in parts),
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
                    reached, losses[len(near) + len(cars) :], strict=True
                )
            ],
            by,
        )
        for (car, _), loss in zip(cars, losses[len(near) :], strict=False):
            if self.wrecks.is_open(self.walls, car, place):
                self.wrecks.hit_by_blast(car, place, loss * explosive.to_people, by)
        if by is not None and self.peers.get(by.number) is not by:
            return
        for (victim, _), damage in zip(near, losses[: len(near)], strict=True):
            if explosions.is_open(self.walls, place, victim.position):
                self.hurt_by_blast(
                    victim, damage * explosive.to_people, by, is_of_the_map=by is None
                )

    def hurt_by_blast(
        self, victim: Peer | MapBody, damage: float, by: Peer | None, *, is_of_the_map: bool = False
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
            self.count_death(by, by)
        victim.lose_health(lost)
        cause = messages.NOBODY if is_of_the_map else (by or victim).number
        self.broadcast(
            messages.blown_up(victim.number, victim.health, cause, self._lost_things(victim))
        )
        self.count_death(by, victim)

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

    def car(self, entity: int) -> Car | None:
        return self._vehicles.car(entity)

    @property
    def geometry(self) -> Geometry:
        return (self.points or AFRICA1).geometry

    def _lay_mine(self, peer: Peer, number: int | None, restarts: int) -> None:
        """Put the mine from the player's hands on the ground."""
        if (
            restarts != self.restarts
            or self.peers.get(peer.number) is not peer
            or not peer.health
            or number is None
            or not number == peer.laying == peer.held
            or self.points is None
        ):
            return
        peer.laying = None
        position, normal = explosions.mine_place(self.walls, peer.position, peer.yaw)
        geometry = self.points.geometry
        if not geometry.holds(*geometry.quantize(position)) or len(self.things.mines) >= _MAX_MINES:
            return
        mine = explosions.Mine(
            self.things.new_number(),
            peer.number,
            peer.items[number],
            position,
            normal,
            monotonic() + explosions.MINE_ARMED_AFTER,
        )
        peer.use_up(number)
        self.things.mines.append((mine, peer))
        self.broadcast(messages.mine_laid(mine, geometry))

    def step_on_mine(self, peer: Peer) -> None:
        now = monotonic()
        for mine, owner in self.things.mines:
            if (
                mine.item == explosions.PLAYER_MINE
                and owner is not peer
                and now >= mine.armed_at
                and mine.is_touched(peer.position)
            ):
                self._set_off(mine, owner)
                return

    def drive_over_mine(self, driver: Peer, car: Car) -> bool:
        """Let a heavy mine go off under a wheel of a car that anybody but the owner drives.

        The car can be a moment older than where the driver has it now; it stays there then.
        """
        now = monotonic()
        for mine, owner in self.things.mines:
            if (
                mine.item == explosions.CAR_MINE
                and owner is not driver
                and now >= mine.armed_at
                and stands_on(car, mine.position)
            ):
                newest = self._vehicles.car(car.entity)
                self._vehicles.put(car.entity, car.position)
                self._set_off(mine, owner)
                after = self._vehicles.car(car.entity)
                if newest is not None and after is not None and not after.is_wrecked:
                    self._vehicles.put(car.entity, newest.position)
                return True
        return False

    def _set_off(self, mine: explosions.Mine, owner: Peer) -> None:
        self.things.mines.remove((mine, owner))
        self.broadcast(messages.mine_gone(mine.number))
        self.explode(mine.blast, explosions.MINES[mine.item], owner)

    def kill(self, victim: Peer | MapBody) -> None:
        """Let somebody die because a script says so [CONFIRMED: static, 0x435E50]."""
        victim.lose_health(victim.health)
        self.broadcast(
            messages.blown_up(victim.number, 0, messages.NOBODY, self._lost_things(victim))
        )
        self.count_death(None, victim)

    def set_fuel(self, entity: int, litres: float) -> None:
        self._vehicles.set_fuel(entity, litres)

    def _count_soldier(self, shooter: Peer | None, victim: MapBody) -> None:
        """Count the death of a soldier of the map.

        [CONFIRMED: experiment] An enemy is a point and a kill. What a comrade costs is [UNKNOWN], and
        here it is nothing.
        """
        self.scripts.happen(victim.number, "ondeath")
        if shooter is None or not self._counts() or victim.side == shooter.side:
            return
        rank = shooter.score.rank
        shooter.score.kills += 1
        shooter.score.points += 1
        if shooter.score.rank != rank:
            self.broadcast(messages.promoted(shooter.number, shooter.score.rank))

    def count_death(self, shooter: Peer | None, victim: Peer | MapBody) -> None:
        """Count a death; nobody gains from it when the one who caused it has left."""
        if victim.health:
            return
        if isinstance(victim, MapBody):
            self._count_soldier(shooter, victim)
            return
        self.occupation.died(victim)
        if not self._counts():
            return
        is_friend = shooter is not None and self.occupation.are_friends(shooter, victim)
        self.occupation.count_death(shooter, victim)
        if shooter is None:
            victim.score.deaths += 1
        else:
            rank = shooter.score.rank
            victim.score.deaths += 1
            if shooter is victim:
                victim.score.points -= 1
            elif is_friend:
                shooter.score.points -= FOR_FRIEND
                shooter.team_kills += 1
                if shooter.team_kills == _MAX_TEAM_KILLS:
                    self.broadcast(messages.removed(shooter.number, messages.TEAM_KILLS))
            else:
                shooter.score.kills += 1
                shooter.score.points += 1
            if shooter.score.rank != rank:
                self.broadcast(messages.promoted(shooter.number, shooter.score.rank))
            _LOG.info("player killed", extra={"slot": victim.number, "by": shooter.number})
