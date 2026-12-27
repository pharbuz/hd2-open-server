"""The soldiers of a map while a round runs."""

from __future__ import annotations

from dataclasses import replace
from math import pi

import pytest

from conftest import GAME_DIR
from hd2server.bits import BitReader, BitWriter
from hd2server.gamefiles.figures import LYING
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.script_language import read_code
from hd2server.gamefiles.stands import Stand
from hd2server.session import messages
from hd2server.session.loadout import IN_HANDS, ON_HEAD
from hd2server.session.map_soldiers import Carried, MapSoldier, Stationed
from hd2server.session.maps import AFRICA1, SpawnPoints, playable
from hd2server.session.peer import Peer
from hd2server.session.snapshot import (
    LOADED,
    SHOOTS,
    Deed,
    encode_snapshots,
    soldier_state,
)
from hd2server.session.troops import Troops
from stage import Stage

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
        stands={"guard": Stand("Guard", _PLACE)},
        entities={"guard": _GUARD.entity},
    )


def _player(x: float) -> Peer:
    return Peer(0, dpnid=1, name=b"Anna", ip="", last_seen=0.0, position=(x, 0.0, 0.0), health=850)


def _stage(points: SpawnPoints) -> Stage:
    stage = Stage(players=0)
    stage.set_points(points)
    return stage


def test_soldier_is_hidden_until_somebody_comes_near() -> None:
    points = _points(
        "Whenever near (_PlayerInRange(50)) { HUMAN_Suspend(false); EndScript(); } HUMAN_Suspend(1);"
    )
    stage = _stage(points)
    troops, peers, sent = stage.fight.troops, stage.peers, stage.sent
    assert [body.number for body in troops.awake()] == [95]
    first = troops.states()
    assert first is not None
    stage.play(2)
    assert sent == [messages.hidden({95: True})]
    assert (troops.awake(), troops.states()) == ([], None)
    (shown,) = troops.now(points.world).things
    assert shown == replace(_GUARD, is_hidden=True)

    peers[0] = _player(50.5)
    stage.play(2)
    assert len(sent) == 1
    peers[0].position = (49.5, 0.0, 0.0)
    peers[0].health = 0
    stage.play(2)
    assert len(sent) == 1
    peers[0].health = 1
    stage.play(2)
    assert sent[1:] == [messages.hidden({95: False})]
    (shown,) = troops.now(points.world).things
    assert shown == replace(_GUARD, was_woken=True)

    troops.clear()
    assert troops.now(points.world) == points.world


def test_animations_and_faces() -> None:
    points = _points("""HUMAN_SetAnim("%%kouka", 300, 400, 1); frame me; FRM_GetMyFrame(me);
        FRM_SwitchFaceTexture(me, "e_f059"); Delay(1000); HUMAN_SetAnim("%%nuda", 300, 300, 0);
        Delay(1000); HUMAN_SetAnim("%%kouka", 300, 300, 1);""")
    stage = _stage(points)
    troops = stage.fight.troops
    stage.play(0.8)
    goes_on = messages.Animation("%kouka", (300, 400), goes_on=True)
    assert stage.sent == [messages.animations([(95, goes_on)])]
    (shown,) = troops.now(points.world).things
    assert shown == replace(_GUARD, face="e_f059", animation=("%kouka", 400))
    stage.sent.clear()
    stage.play(1)
    # One that does not go on is not kept for those who join later.
    once = messages.Animation("%nuda", (300, 300), goes_on=False)
    assert stage.sent == [messages.animations([(95, once)])]
    (shown,) = troops.now(points.world).things
    assert shown == replace(_GUARD, face="e_f059")
    stage.sent.clear()
    troops.bodies[95].health = 0
    stage.play(3)
    assert not stage.sent
    troops.clear()
    assert troops.now(points.world) == points.world


@pytest.mark.parametrize("text", ["a\0b", "a" * 64])
def test_text_that_no_message_holds_is_refused(text: str) -> None:
    stage = _stage(_points("Delay(1000);"))
    troops = stage.fight.troops
    name = troops.bodies[95].post.name
    with pytest.raises(ValueError):
        troops.play(name, messages.Animation(text, (1, 2), goes_on=True))
    with pytest.raises(ValueError):
        troops.set_face(name, text)
    troops.tell()
    assert not stage.sent
    assert troops.bodies[95].animation == ("", 0)


def test_animation_as_recorded() -> None:
    # Brest, soldier 159, 2026-12-26.
    recorded = int.from_bytes(bytes.fromhex("ed1359b2f656b71606c012c012104f"), "little")
    ours = messages.animations([(159, messages.Animation("%kouka", (300, 300), goes_on=True))])
    known = (1 << 5 + 10 + 5 + 56 + 33 + 5) - 1
    assert int.from_bytes(ours, "little") & known == recorded & known


def test_roster_with_an_animation() -> None:
    """The face and an animation that goes on stand behind the soldier in the roster."""
    writers = [BitWriter(), BitWriter()]
    _GUARD.write(writers[0], ())
    replace(_GUARD, face="e_f059", animation=("%nuda", 300)).write(writers[1], ())
    # The texts, and the length of the empty one that stood there before.
    assert writers[1].width - writers[0].width == 8 * 7 + 8 * 5


def test_waking_as_recorded() -> None:
    # Libya1, 1.2 s after the first player started, 2026-12-25.
    recorded = int.from_bytes(bytes.fromhex("cd120bb74b2c3c31"), "little")
    ours = int.from_bytes(messages.hidden({150: False, 151: False}), "little")
    # Two soldiers with 26 bits each, and the end; the bits after that mean nothing.
    assert ours == recorded & (1 << 57) - 1


def test_states_as_recorded() -> None:
    # The first three of the first state on Libya1, 2026-12-26.
    recorded = int.from_bytes(bytes.fromhex("be84320013ca404c288331a1"), "little")
    ours = encode_snapshots((entity, *soldier_state(0)) for entity in (95, 96, 98))
    known = 1 + 3 * 26
    assert int.from_bytes(ours, "little") & (1 << known) - 1 == recorded & (1 << known) - 1


def test_what_he_does_with_the_weapon_is_in_the_state() -> None:
    idle, width = soldier_state(LYING)
    value, longer = soldier_state(LYING, deeds=[Deed(SHOOTS), Deed(LOADED, 209, 5)])
    # The end is the same: a 1, the gait and the stance; before it one bit tells of events.
    before = width - 10 - 1
    assert longer == width + (2 + 5) + (2 + 5 + 16 + 8) + 2
    assert value >> longer - 10 == idle >> width - 10
    reader = BitReader(value.to_bytes(16, "little"))
    assert reader.take(before) == idle & (1 << before) - 1
    assert [reader.take(width) for width in (1, 2, 5)] == [1, 0, SHOOTS]
    assert [reader.take(width) for width in (2, 5, 16, 8, 2)] == [0, LOADED, 209, 5, 3]


def test_dead_soldier() -> None:
    points = _points("OnDeath() { HUMAN_Suspend(true); SaveGameValue(1, 7); }")
    stage = _stage(points)
    troops, sent = stage.fight.troops, stage.sent
    stage.play(1)
    (body,) = troops.awake()
    body.lose_health(500)
    body.use_up(1)
    stage.fight.scripts.happen(body.number, "ondeath")
    stage.play(1)
    assert (sent, troops.awake()) == ([], [])
    (shown,) = troops.now(points.world).things
    assert isinstance(shown, MapSoldier)
    assert (shown.health, shown.items) == (0, _GUARD.items[:1])
    assert shown.body is not None


def test_map_without_soldiers() -> None:
    troops = Troops({}, lambda body: None)
    for points in (None, AFRICA1):
        troops.set_points(points)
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
    stage = _stage(points)
    stage.play(passes / 10)
    troops = stage.fight.troops
    assert sum(body.is_hidden for body in troops.bodies.values()) == count
    for told, thing in zip(troops.now(points.world).things, points.world.things, strict=True):
        if isinstance(thing, MapSoldier) and thing.entity in troops.bodies:
            assert isinstance(told, MapSoldier) and told.items == thing.items


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_who_wakes_when_a_player_comes_as_recorded() -> None:
    """Libya1 with the lowest difficulty, 2026-12-26; one was shot dead in both games."""
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "co_libye1")), "co_libye1")
    stage = Stage(players=0)
    troops, peers = stage.fight.troops, stage.peers
    troops.set_difficulty(1)
    stage.set_points(points)
    stage.play(3)
    assert not troops.awake()

    def awake() -> list[int]:
        return sorted(body.number for body in troops.awake())

    peers[0] = _player(0.0)
    peers[0].position = (-17.86, 0.13, -73.24)
    stage.play(3)
    assert awake() == [102, 104, 106, 107]
    # The last of these waits for the signal of a frame without a model, 27 metres away.
    peers[0].position = (50.46, 0.0, 33.58)
    stage.play(3)
    assert awake() == [102, 104, 106, 107, 108, 115, 161, 163, 172]
