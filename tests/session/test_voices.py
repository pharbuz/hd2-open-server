"""Who is heard when he is hurt, and what the soldiers of the map say."""

from __future__ import annotations

from dataclasses import replace

import pytest

from hd2server.gamefiles.script_language import read_code
from hd2server.gamefiles.stands import Stand
from hd2server.session import combat, messages, voices
from hd2server.session.map_soldiers import MapSoldier, Stationed
from hd2server.session.maps import AFRICA1
from hd2server.session.troops import MapBody
from stage import Stage, run_action

_SOLDIERS = [MapSoldier(n, messages.AXIS, 0xFF, 400, ()) for n in (95, 96)]
_SPOKEN = messages.spoken(95, messages.SEEN_VOICE)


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
            voices=({}, *({115: 15.0, 117: 15.0},) * 4, {115: 30.0, 117: 30.0, 121: 30.0}),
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
        said = stage.fight.voices.sees
        said(_soldier(stage))
        said(_soldier(stage, 96))
        _wait(stage, 9.9)
        said(_soldier(stage))
        assert stage.sent.count(_SPOKEN) == 1
        _wait(stage, 0.2)
        said(_soldier(stage))
        assert stage.sent.count(_SPOKEN) == 2

    run_action(action)


@pytest.mark.parametrize("fights", [True, False])
def test_a_soldier_speaks_when_he_begins_to_fight(
    monkeypatch: pytest.MonkeyPatch, fights: bool
) -> None:
    def action() -> None:
        script = "OnAlarm() { EndScript(); }" if fights else "OnAlarm() { }"
        stage = _stage(monkeypatch, 1, script=script)
        stage.peers[0].position = (30.0, 0.0, 0.0)
        stage.play(6)
        assert stage.sent.count(_SPOKEN) == fights

    run_action(action)


def test_a_new_round_forgets_who_spoke(monkeypatch: pytest.MonkeyPatch) -> None:
    def action() -> None:
        stage = _stage(monkeypatch, 1, 1)
        assert _cries(stage, 0)
        stage.fight.voices.clear()
        assert _cries(stage, 0)

    run_action(action)
