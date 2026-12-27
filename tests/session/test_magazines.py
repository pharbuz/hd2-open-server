"""Shots that come too fast or out of an empty weapon do not count."""

from __future__ import annotations

import asyncio

import pytest

from hd2server.gamefiles.items import Firearm, FirearmClass, Item, Kind
from hd2server.session import fight
from hd2server.session.loadout import IN_HANDS
from hd2server.session.snapshot import NO_MAGAZINE, Load, Shot
from scripted_players import aim_at, duel, hosting, round_again, run_exchange, shoot_record
from stage import Stage

_RIFLE, _CLIP, _BREN, _BOX, _FIST, _GRENADE = 4, 174, 29, 198, 38, 60
# The numbers of the game's table, but for the grenade.
_TABLE = {
    _RIFLE: Item(
        4.0,
        2,
        Kind.WEAPON,
        _CLIP,
        firearm=Firearm(FirearmClass.RIFLE, 1.4, 3.8, 0.18),
        pause=1.4,
    ),
    _CLIP: Item(0.1, 0, Kind.OTHER, rounds=5),
    _BREN: Item(10.13, 2, Kind.WEAPON, _BOX, pause=0.1),
    _BOX: Item(0.75, 0, Kind.OTHER, rounds=30),
    _FIST: Item(6.8, 2, Kind.GRENADE, pause=1.0, launch=(45.0, 99.0)),
    _GRENADE: Item(6.8, 2, Kind.GRENADE, pause=1.0),
}
_GUN, _SPARE = 7, 8  # Objects.
# The time since the last shot as the game itself gave it, in tenths of a second, for a rifle fired as
# fast as it went; recorded on this server, 2026-12-24. 5: the rounds after loading.
_PLAYED = [255, 16, 16, 18, 5, 255, 19, 18, 20, 5, 216, 22, 20, 20, 22, 5, 76, 21, 20, 22, 20, 5]


def _stage(weapon: int = _RIFLE) -> Stage:
    stage = Stage(players=2)
    stage.fight.set_items(_TABLE)
    peer = stage.peers[0]
    peer.items, peer.worn = {_GUN: weapon, _SPARE: _CLIP}, {IN_HANDS: _GUN}
    return stage


def _count(stage: Stage, tenths: int, times: int, by: int = 0) -> int:
    shot = Shot((1.0, 0.0, 0.0), (0.0, 0.0, 0.0), tenths=tenths)
    magazines = stage.fight.magazines
    return sum(magazines.takes_shot(stage.peers[by], shot) for _ in range(times))


def test_weapon_fires_what_is_in_it() -> None:
    stage = _stage()
    magazines, peer = stage.fight.magazines, stage.peers[0]
    assert _count(stage, 20, 9) == 5
    for nothing in (_GUN, 99):  # What he has in the hands, and what he does not have.
        magazines.load(peer, Load(nothing, 5))
        assert _count(stage, 20, 9) == 5
    assert peer.items == {_GUN: _RIFLE, _SPARE: _CLIP}
    magazines.load(peer, Load(_SPARE, 200))
    assert _SPARE not in peer.items
    assert _count(stage, 20, 9) == 5
    magazines.load(peer, Load(NO_MAGAZINE, 2))
    assert _count(stage, 20, 9) == 2


def test_pause_of_the_weapon_counts() -> None:
    stage = _stage()
    assert _count(stage, 13, 9) == 0
    assert _count(stage, 14, 9) == 5  # The others have taken nothing.
    stage = _stage(_BREN)
    assert _count(stage, 0, 3) == 0
    assert _count(stage, 1, 40) == 30


def test_rounds_stay_in_the_weapon() -> None:
    stage = _stage()
    assert _count(stage, 20, 3) == 3
    first, second = stage.peers[0], stage.peers[1]
    second.items, second.worn = first.items, first.worn
    assert _count(stage, 20, 9, by=1) == 2
    stage.fight.magazines.forget(range(_GUN + 1, _GUN + 5))
    assert _count(stage, 20, 1) == 0
    stage.fight.magazines.forget(range(_GUN, _GUN + 1))
    assert _count(stage, 20, 9) == 5
    stage.fight.clear()
    assert _count(stage, 20, 9) == 5


def test_weapon_without_known_ammunition_only_has_its_pause() -> None:
    stage = _stage(_FIST)
    assert _count(stage, 9, 2) == 0
    assert _count(stage, 10, 2) == 1  # A Panzerfaust,
    stage.fight.magazines.load(stage.peers[0], Load(NO_MAGAZINE, 1))
    assert _count(stage, 10, 2) == 0  # which cannot be loaded.
    stage = _stage(_GRENADE)
    assert _count(stage, 10, 2) == 2
    stage.fight.set_items({})
    assert _count(stage, 0, 9) == 9
    stage.peers[0].worn = {}
    assert _count(stage, 0, 1) == 1


def test_no_shot_of_the_game_itself_is_lost() -> None:
    stage = _stage()
    for tenths in _PLAYED:
        if tenths == 5:
            stage.fight.magazines.load(stage.peers[0], Load(NO_MAGAZINE, 5))
        else:
            assert _count(stage, tenths, 1) == 1


def test_host_asks_before_a_shot_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)
    monkeypatch.setattr(fight.combat, "WEAPONS", {_BREN: fight.combat.Weapon(1, 100, 0)})

    async def exchange() -> None:
        async with hosting() as host:
            host._fight.set_items(_TABLE)
            anna, _ = await duel(host)
            shooter, victim = host._peers[0], host._peers[1]
            shot = aim_at(anna, victim.position)
            host._fight.magazines._left[shooter.worn[IN_HANDS]] = 2
            for _ in range(4):
                await shoot_record(anna, shot)
            await asyncio.sleep(0.05)
            assert victim.health == 583

            # The next life has full weapons, also with numbers that were used before.
            host._fight.magazines._left.update(dict.fromkeys(range(200), 0))
            shooter.health = 0
            await anna.say(round_again(0))
            await anna.until(lambda: shooter.health > 0)
            assert shooter.worn[IN_HANDS] not in host._fight.magazines._left

    run_exchange(exchange)
