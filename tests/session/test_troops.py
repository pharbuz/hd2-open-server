"""The soldiers of a map while a round runs."""

from __future__ import annotations

from dataclasses import replace
from math import pi

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.script_language import read_code
from hd2server.session import messages
from hd2server.session.loadout import IN_HANDS, ON_HEAD
from hd2server.session.map_soldiers import Carried, MapSoldier, Stationed
from hd2server.session.maps import AFRICA1, SpawnPoints, playable
from hd2server.session.peer import Peer
from hd2server.session.snapshot import encode_snapshots, standing
from hd2server.session.troops import Troops

_PLACE = (0.0, 0.0, 0.0)
_GUARD = MapSoldier(
    95, messages.AXIS, 0xFF, 400, (Carried(ON_HEAD, 0, 93), Carried(IN_HANDS, 1, 18))
)


def _points(script: str) -> SpawnPoints:
    return replace(
        AFRICA1,
        world=replace(AFRICA1.world, things=(_GUARD,)),
        posts=(Stationed("guard", _GUARD, _PLACE, pi / 2),),
        programs={"guard": read_code(script), "door": read_code("SendSignal(door, 1);")},
        stands={"guard": _PLACE},
    )


def _player(x: float) -> Peer:
    return Peer(0, dpnid=1, name=b"Anna", ip="", last_seen=0.0, position=(x, 0.0, 0.0), health=850)


def _run(troops: Troops, seconds: float, start: float = 0.0) -> None:
    for step in range(round(seconds * 20) + 1):
        troops.advance(start + step / 20)


def test_soldier_is_hidden_until_somebody_comes_near() -> None:
    sent: list[bytes] = []
    peers: dict[int, Peer] = {}
    points = _points(
        "Whenever near (_PlayerInRange(50)) { HUMAN_Suspend(false); } HUMAN_Suspend(1);"
    )
    troops = Troops(peers, sent.append)
    troops.set_points(points)
    assert [body.number for body in troops.awake()] == [95]
    first = troops.states()
    assert first is not None
    _run(troops, 2)
    assert sent == [messages.hidden({95: True})]
    assert (troops.awake(), troops.states()) == ([], None)
    (shown,) = troops.now(points.world).things
    assert shown == replace(_GUARD, is_hidden=True)

    peers[0] = _player(50.5)
    _run(troops, 2, 2.1)
    assert len(sent) == 1
    peers[0].position = (49.5, 0.0, 0.0)
    peers[0].health = 0
    _run(troops, 2, 4.2)
    assert len(sent) == 1
    peers[0].health = 1
    _run(troops, 2, 6.3)
    assert sent[1:] == [messages.hidden({95: False})]
    (shown,) = troops.now(points.world).things
    assert shown == replace(_GUARD, was_woken=True)

    troops.clear()
    assert troops.now(points.world) == points.world


def test_waking_as_recorded() -> None:
    # Libya1, 1.2 s after the first player started, 2026-12-25.
    recorded = int.from_bytes(bytes.fromhex("cd120bb74b2c3c31"), "little")
    ours = int.from_bytes(messages.hidden({150: False, 151: False}), "little")
    # Two soldiers with 26 bits each, and the end; the bits after that mean nothing.
    assert ours == recorded & (1 << 57) - 1


def test_states_as_recorded() -> None:
    # The first three of the first state on Libya1, 2026-12-26.
    recorded = int.from_bytes(bytes.fromhex("be84320013ca404c288331a1"), "little")
    ours = encode_snapshots((entity, *standing(0)) for entity in (95, 96, 98))
    known = 1 + 3 * 26
    assert int.from_bytes(ours, "little") & (1 << known) - 1 == recorded & (1 << known) - 1


def test_dead_soldier() -> None:
    sent: list[bytes] = []
    troops = Troops({}, sent.append)
    points = _points("OnDeath() { HUMAN_Suspend(true); SaveGameValue(1, 7); }")
    troops.set_points(points)
    _run(troops, 1)
    (body,) = troops.awake()
    body.lose_health(500)
    body.use_up(1)
    troops.died(body)
    _run(troops, 1, 1.1)
    assert (sent, troops.awake()) == ([], [])
    (shown,) = troops.now(points.world).things
    assert isinstance(shown, MapSoldier)
    assert (shown.health, shown.items) == (0, _GUARD.items[:1])
    assert shown.body is not None


def test_map_without_soldiers() -> None:
    troops = Troops({}, lambda body: None)
    for points in (None, AFRICA1):
        troops.set_points(points)
        _run(troops, 1)
        assert troops.states() is None
        assert troops.now(AFRICA1.world) is AFRICA1.world


# How many are hidden at the start, and passes until the last recorded one is.
_MISSIONS = {
    "co_brest": (107, 4),
    "co_burgundy1": (62, 11),
    "co_burgundy2": (50, 6),
    "co_burgundy3": (45, 15),
    "co_libye1": (81, 13),
    "co_libye2": (91, 11),
    "co_libye3": (65, 16),
    "co_sicily1": (85, 5),
    "co_sicily2": (69, 8),
}


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize("directory", _MISSIONS)
def test_who_is_hidden_as_recorded(directory: str) -> None:
    """Recorded on the original on 2026-12-26: as many, each in the same pass."""
    count, passes = _MISSIONS[directory]
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, directory)), directory)
    troops = Troops({}, lambda body: None)
    troops.set_points(points)
    _run(troops, (passes - 1) / 10 + 0.05)
    assert sum(body.is_hidden for body in troops.bodies.values()) == count


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_who_wakes_when_a_player_comes_as_recorded() -> None:
    """Libya1 with the lowest difficulty, 2026-12-26; one was shot dead in both games."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "co_libye1")), "co_libye1")
    peers: dict[int, Peer] = {}
    troops = Troops(peers, lambda body: None)
    troops.set_difficulty(1)
    troops.set_points(points)
    _run(troops, 3)
    assert not troops.awake()

    def awake() -> list[int]:
        return sorted(body.number for body in troops.awake())

    peers[0] = _player(0.0)
    peers[0].position = (-17.86, 0.13, -73.24)
    _run(troops, 3, 3.1)
    assert awake() == [102, 104, 106, 107]
    # The last of these waits for the signal of a frame without a model, 27 metres away.
    peers[0].position = (50.46, 0.0, 33.58)
    _run(troops, 3, 6.2)
    assert awake() == [102, 104, 106, 107, 108, 115, 161, 163, 172]
