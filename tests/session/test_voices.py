"""Who is heard when he is hurt, and what the soldiers of the map say."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest

from hd2server.gamefiles.script_language import read_code
from hd2server.gamefiles.stands import Stand
from hd2server.session import combat, messages, voices
from hd2server.session.map_soldiers import MapSoldier, Stationed
from hd2server.session.maps import AFRICA1
from hd2server.session.nerves import _State
from hd2server.session.reports import Fall
from hd2server.session.troops import MapBody
from stage import BREN, Stage, run_action

_SOLDIERS = [MapSoldier(n, messages.AXIS, 0xFF, 400, ()) for n in (95, 96)]
_SPOKEN = messages.spoken(95, messages.SEEN_VOICE)
_KNIFE = 56
_FIGHTS = "OnAlarm() { EndScript(); }"


def _stage(monkeypatch: pytest.MonkeyPatch, *players: int, script: str = "") -> Stage:
    """Give the players these voices, and both soldiers of the map the sixth."""
    clock = [300.0]
    monkeypatch.setattr(voices, "monotonic", lambda: clock[0])
    stage = Stage(players=len(players))
    stage.set_points(
        replace(
            AFRICA1,
            world=replace(AFRICA1.world, things=tuple(_SOLDIERS)),
            posts=tuple(
                Stationed(f"s{s.entity}", s, (0.0, 0.0, 0.0), 0.0, 2, 200.0, 0.0, voices=5)
                for s in _SOLDIERS
            ),
            programs={"s95": read_code(script)} if script else {},
            stands={"s95": Stand("s95", (0.0, 0.0, 0.0))},
            entities={"s95": 95},
            voices=(
                {},
                *({115: 15.0, 117: 15.0},) * 4,
                {115: 30.0, 117: 30.0, 121: 30.0, 122: 30.0},
            ),
        )
    )
    turns = iter(players)
    stage.fight.random.randint = lambda *_: next(turns)  # type: ignore[method-assign]
    stage.clock = clock  # type: ignore[attr-defined]
    return stage


def _wait(stage: Stage, seconds: float) -> None:
    stage.clock[0] += seconds  # type: ignore[attr-defined]


def _cries(stage: Stage, number: int, health: int = 100, part: int = combat.TRUNK) -> bool:
    body = stage.peers[number] if number < 32 else _soldier(stage, number)
    body.health = health
    return stage.fight.voices.cries(body, part)


def _soldier(stage: Stage, number: int = 95) -> MapBody:
    return stage.fight.troops.bodies[number]


def test_nobody_is_heard_twice_in_a_second(monkeypatch: pytest.MonkeyPatch) -> None:
    def action() -> None:
        stage = _stage(monkeypatch, 1)
        assert _cries(stage, 0)
        _wait(stage, 0.9)
        assert not _cries(stage, 0) and not _cries(stage, 0, 0)
        _wait(stage, 0.2)  # What was not heard does not count.
        assert _cries(stage, 0, 0)

    run_action(action)


def test_who_dies_of_a_hit_in_the_neck_is_silent(monkeypatch: pytest.MonkeyPatch) -> None:
    def action() -> None:
        stage = _stage(monkeypatch, 1)
        assert not _cries(stage, 0, 0, combat.NECK)
        assert _cries(stage, 0, 1, combat.NECK)

    run_action(action)


def test_the_same_voice_is_heard_once_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """As in the recordings: three died in one moment and two of them were heard."""

    def action() -> None:
        stage = _stage(monkeypatch, 3, 3, 1)
        assert [_cries(stage, n, 0) for n in range(3)] == [True, False, True]
        assert _cries(stage, 1)  # Another line, and he has not been heard yet.
        _wait(stage, 0.25)
        stage.peers[1].first_object += 1  # A new life: the next voice, but there is none.
        with pytest.raises(StopIteration):
            _cries(stage, 1)

    run_action(action)


def test_only_who_is_near_hears_a_soldier_of_the_map(monkeypatch: pytest.MonkeyPatch) -> None:
    def action() -> None:
        stage = _stage(monkeypatch, 1)
        stage.peers[0].position = (60.5, 0.0, 0.0)
        assert not _cries(stage, 95)
        _wait(stage, 1.5)
        stage.peers[0].position = (59.5, 0.0, 0.0)
        assert _cries(stage, 95)
        assert not _cries(stage, 96)  # The same voice.
        _wait(stage, 1.5)
        stage.peers[0].health = 0
        assert not _cries(stage, 95)

    run_action(action)


def test_who_sees_somebody_says_so_every_ten_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    def action() -> None:
        stage = _stage(monkeypatch, 1)
        stage.peers[0].position = (30.0, 0.0, 0.0)
        for number in (95, 96):
            stage.fight.minds.begin(_soldier(stage, number))

        def says(number: int = 95) -> None:
            stage.fight.voices.says(_soldier(stage, number), messages.SEEN_VOICE)

        says()
        says(96)
        _wait(stage, 9.9)
        says()
        assert stage.sent.count(_SPOKEN) == 1
        _wait(stage, 0.2)
        says()
        assert stage.sent.count(_SPOKEN) == 2

    run_action(action)


@pytest.mark.parametrize("fights", [True, False])
def test_a_soldier_speaks_when_he_begins_to_fight(
    monkeypatch: pytest.MonkeyPatch, fights: bool
) -> None:
    def action() -> None:
        script = _FIGHTS if fights else "OnAlarm() { }"
        stage = _stage(monkeypatch, 1, script=script)
        stage.peers[0].position = (30.0, 0.0, 0.0)
        stage.play(6)
        assert stage.sent.count(_SPOKEN) == fights

    run_action(action)


@pytest.mark.parametrize(
    "state", ["fights", "drops his weapon", "has his hands up", "does not fight"]
)
def test_a_soldier_speaks_when_a_shot_just_misses_him(
    monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    """As in the recordings: 122 comes with the shot, for one who fights."""
    spoken = messages.spoken(95, messages.MISSED_VOICE)

    def action() -> None:
        stage = _stage(monkeypatch, 1)
        if state != "does not fight":
            stage.fight.minds.begin(_soldier(stage))
        gives_up = {"drops his weapon": _State.LETS_FALL, "has his hands up": _State.SURRENDERED}
        if state in gives_up:
            stage.fight.minds._minds[95].tactics.giving_up._state = gives_up[state]
        for seconds in (0.0, 4.5, 1.0):
            _wait(stage, seconds)
            stage.shoot((30.0, 1.4, 0.5), (-1.0, 0.0, 0.0), by=0)
        assert stage.sent.count(spoken) == (2 if state in ("fights", "drops his weapon") else 0)

    run_action(action)


def test_a_new_round_forgets_who_spoke(monkeypatch: pytest.MonkeyPatch) -> None:
    def action() -> None:
        stage = _stage(monkeypatch, 1, 1)
        assert _cries(stage, 0)
        stage.fight.clear()
        assert _cries(stage, 0)

    run_action(action)


def test_who_leaves_is_forgotten(monkeypatch: pytest.MonkeyPatch) -> None:
    def action() -> None:
        stage = _stage(monkeypatch, 1, 2)
        assert _cries(stage, 0)
        stage.fight.forget(stage.peers[0])
        assert _cries(stage, 0, 0)  # The next one with this number.

    run_action(action)


def _is_hit(stage: Stage, item: int, *, stab: bool) -> None:
    x, y, z = stage.peers[0].position
    stage.shoot((x - 0.9, y + 1.4, z), (1.0, 0.0, 0.0), by=1, item=item, stab=stab)


@pytest.mark.parametrize(
    "wound",
    [
        lambda stage: _is_hit(stage, BREN, stab=False),
        lambda stage: _is_hit(stage, _KNIFE, stab=True),
        lambda stage: stage.fight.fall(stage.peers[0], Fall(100, 0)),
        lambda stage: stage.fight.hurt_by_blast(stage.peers[0], 100, None),
        lambda stage: stage.fight.kill(stage.peers[0]),
        lambda stage: stage.fight.kill_in_wreck(stage.peers[0], None),
    ],
)
def test_every_wound_asks_whether_it_is_heard(
    monkeypatch: pytest.MonkeyPatch, wound: Callable[[Stage], None]
) -> None:
    def record(is_heard: bool) -> bytes:
        stage = Stage(players=2)
        monkeypatch.setattr(voices.Voices, "cries", lambda *_: is_heard)
        wound(stage)
        assert stage.peers[0].health < 585
        return stage.sent[0]

    def action() -> None:
        assert len(record(True)) - len(record(False)) in (1, 2)  # 14 bits.

    run_action(action)
