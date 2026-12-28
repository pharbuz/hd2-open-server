"""Whole programs of scripts, pass by pass."""

from __future__ import annotations

import pytest

from hd2server.gamefiles.script_language import Value, read_code
from hd2server.session.script_machine import FOREVER, Machine, Script


class Notes:
    """A game that writes down what the scripts do."""

    def __init__(self) -> None:
        self.done: list[tuple[int, str, tuple[Value, ...]]] = []
        self.answers: dict[str, Value] = {}
        self.passes = 0

    def call(self, script: Script, name: str, arguments: tuple[Value, ...]) -> Value | None:
        if name.startswith("_"):
            return self.answers.get(name)
        if name == "endscript":
            return None
        self.done.append((self.passes, name, arguments))
        return None

    def seconds(self, script: Script, name: str, arguments: tuple[Value, ...]) -> float:
        if name == "delay" and isinstance(arguments[0], int):
            return arguments[0] / 1000
        return FOREVER if name == "walk" else 0.0

    def run(self, machine: Machine, passes: int) -> list[tuple[int, str]]:
        self.done.clear()
        for _ in range(passes):
            self.passes += 1
            machine.go_through()
        return [(at, name) for at, name, _ in self.done]


def _machine(game: Notes, **sources: str) -> Machine:
    return Machine({thing: read_code(source) for thing, source in sources.items()}, game)


def test_every_step_takes_a_pass() -> None:
    game = Notes()
    machine = _machine(
        game,
        a="A(); { B(); } Block { C(); D(); } Delay(300); E(); GoSub sub; G(); goto end;"
        "Label sub: F(); return; Label end: if (0) { H(); } I(true, 2.5, x);",
    )
    assert game.run(machine, 30) == [
        (1, "a"),
        (3, "b"),
        (5, "c"),
        (5, "d"),
        (6, "delay"),
        (9, "e"),
        (11, "f"),
        (13, "g"),
        (16, "i"),
    ]
    assert game.done[-1][2] == (1, 2.5, "x")


def test_whenever_comes_once_and_ends_what_the_script_does() -> None:
    game = Notes()
    source = """
        SetWheneverTime(slow, 2000);
        Whenever near (_Near()) { Near(); SetWhenever(near, 1); goto end; }
        Whenever slow (_Slow()) { Slow(); goto end; }
        Label again: Walk(); goto again; Label end:
    """
    machine = _machine(game, a=source)
    assert game.run(machine, 6) == [(4, "walk")]
    game.answers = {"_near": 1, "_slow": 0}
    # Looked at in passes 7, 12, 17 ...; the first time is not enough for the usual 0.5 s.
    assert game.run(machine, 20) == [(13, "near"), (18, "near"), (23, "near")]
    game.answers = {"_near": 0, "_slow": 1}
    # Five looks are the first to be more than 2 s.
    assert game.run(machine, 30) == [(28, "slow")]


def test_one_condition_is_met_in_each_look() -> None:
    game = Notes()
    machine = _machine(game, a="Whenever x (1) { X(); } Whenever y (1) { Y(); }")
    assert game.run(machine, 60) == [(13, "y"), (18, "x")]


def test_signals() -> None:
    game = Notes()
    receiver = """
        EnableSignal(3, false);
        OnSignal(1) { One(); goto end; }
        OnSignal(3) { Three(); }
        Whenever two (_SignalReceived(2)) { Two(); }
        Label end:
    """
    machine = _machine(game, a='Frame b; FRM_FindFrame(b, "B");', b=receiver)
    game.run(machine, 5)
    machine.signal("b", 1)
    assert game.run(machine, 4) == [(7, "one")]
    machine.signal("b", 3)
    assert game.run(machine, 4) == []
    machine.signal("nobody", 1)
    machine.signal("b", 2)
    assert game.run(machine, 7) == [(18, "two")]
    assert machine.scripts["b"].received == set()
    assert machine.scripts["a"].values == {"b": "b"}


def test_signals_that_are_switched_off_are_lost() -> None:
    game = Notes()
    source = "OnSignal(1) { One(); } DisableSignals(1); Delay(1000); DisableSignals(0);"
    machine = _machine(game, a=source)
    game.run(machine, 4)
    machine.signal("a", 1)
    machine.signal("a", 2)
    assert game.run(machine, 20) == []
    machine.signal("a", 1)
    assert game.run(machine, 3) == [(26, "one")]


def test_what_stands_behind_an_event_is_done_after_it() -> None:
    """As recorded on Burgundy3, 2026-12-26, with a ``Whenever`` and an ``OnSignal``."""
    game = Notes()
    behind = "goto end; OnSignal(1) { One(); } Whenever w (_W()) { W(); } Behind(); Label end:"
    machine = _machine(game, a=behind, b=behind)
    assert game.run(machine, 20) == []
    machine.signal("a", 1)
    assert [name for _, name in game.run(machine, 9)] == ["one", "behind"]
    game.answers["_w"] = 1
    assert [name for _, name in game.run(machine, 20)] == ["w", "w", "behind", "behind"]


@pytest.mark.parametrize("event", ["", "onalarm", "ondeath"])
def test_ended_script_hears_no_signal(event: str) -> None:
    """As recorded on Burgundy3, 2026-12-28, of a living and of a dead one."""
    game = Notes()
    source = "OnDeath() { EndScript(); } OnAlarm() { EndScript(); } OnAlarmDone() { goto rest; }"
    source += "OnSignal(1) { One(); goto rest; } "
    source += "goto rest; Label rest:" if event else "EndScript(); Label rest:"
    machine = _machine(game, a=source)
    game.run(machine, 5)
    if event:
        machine.happen("a", event)
    game.run(machine, 5)
    machine.signal("a", 1)
    assert game.run(machine, 5) == []
    machine.happen("a", "onalarmdone")
    game.run(machine, 5)
    machine.signal("a", 1)
    assert [name for _, name in game.run(machine, 5)] == ["one"]


def test_only_death_wakes_an_ended_script() -> None:
    """As recorded on Burgundy3, 2026-12-28, of soldiers and of the radio."""
    game = Notes()
    script = "Whenever w (_W()) { W(); goto rest; } OnDeath() { Dead(); } "
    ended = script + "Delay(300); EndScript(); Label rest:"
    other = script + "Delay(300); goto rest; Label rest:"
    machine = _machine(game, a=ended, b=other)
    game.run(machine, 10)
    for thing in ("a", "b"):
        machine.happen(thing, "ondeath")
    assert [name for _, name in game.run(machine, 10)] == ["dead", "dead", "delay", "delay"]
    game.answers["_w"] = 1
    assert [name for _, name in game.run(machine, 20)] == ["w"]  # Of the other one.


def test_death_comes_before_a_signal() -> None:
    game = Notes()
    machine = _machine(game, a="OnDeath() { Dead(); EndScript(); } OnSignal(1) { One(); } Walk();")
    game.run(machine, 4)
    machine.happen("a", "ondeath")
    machine.signal("a", 1)
    machine.happen("a", "onalarm")
    assert game.run(machine, 5) == [(6, "dead")]


@pytest.mark.parametrize(
    ("condition", "holds"),
    [
        ("_Unknown()", False),
        ("!_Unknown()", False),
        ("_Unknown() == 0", False),
        ("1 or _Unknown()", True),
        ("_Unknown() or 1", True),
        ("0 and _Unknown()", False),
        ("(2 * 3 - 1 > 4) and (7 / 2 == 3) and (1 / 0 == 0)", True),
        ('"a" < 1', False),
        ("(1 != 2) and (1 <= 1) and (2 >= 3)", False),
    ],
)
def test_conditions(condition: str, holds: bool) -> None:
    game = Notes()
    machine = _machine(game, a=f"if ({condition}) Yes();")
    assert game.run(machine, 5) == ([(2, "yes")] if holds else [])


def test_endless_block_is_left() -> None:
    game = Notes()
    machine = _machine(game, a="Block { Label x: x = 1; goto x; }", b="B();")
    assert game.run(machine, 3) == [(1, "b")]


def test_what_needs_an_unknown_answer_is_left_out() -> None:
    """Local policy: a script goes on after a question that this server cannot answer."""
    game = Notes()
    machine = _machine(
        game, a="integer x = 7; x = _Who(); A(_Who()); Block { A(1, _Who()); B(x); }"
    )
    game.run(machine, 10)
    assert [(name, arguments) for _, name, arguments in game.done] == [("b", (7,))]


@pytest.mark.parametrize(
    "source",
    [
        "Delay(0 - _Endless());",
        "Delay(_Odd());",
        "Whenever odd (_Whole(_Odd()) > 0) { A(); }",
    ],
)
def test_script_that_cannot_be_calculated_stops_alone(source: str) -> None:
    """Local policy: the other scripts and the game go on."""

    class Strict(Notes):
        def call(self, script: Script, name: str, arguments: tuple[Value, ...]) -> Value | None:
            return int(arguments[0]) if name == "_whole" else super().call(script, name, arguments)

        def seconds(self, script: Script, name: str, arguments: tuple[Value, ...]) -> float:
            return float(arguments[0]) if name == "delay" else 0.0

    game = Strict()
    game.answers = {"_odd": float("nan"), "_endless": float("inf")}
    machine = _machine(game, bad=source, good="Label again: Good(); goto again;")
    done = game.run(machine, 20)
    assert machine.scripts["bad"].at is None and machine.scripts["bad"].without_whenevers
    assert [name for _, name in done if name == "good"] == ["good"] * 10


def test_numbers_and_places_to_return_to_are_limited() -> None:
    game = Notes()
    source = "integer x = 3; Block { Label again: x = x * x; goto again; }"
    machine = _machine(game, a=source, b="Block { Label again: GoSub again; }")
    game.run(machine, 5)
    x = machine.scripts["a"].values["x"]
    assert isinstance(x, int) and abs(x) <= 0x80000000
    assert len(machine.scripts["b"].back) == 100
    with pytest.raises(ValueError, match="too long"):
        read_code("x = 1" + " + 1" * 5000 + ";")


def test_a_death_without_a_handler_ends_a_script() -> None:
    """As recorded on Arctic3: what waits for something does not come any more."""
    game = Notes()
    source = "OnUse() { Used(); } OnAlarm() { Alarm(); } Whenever it (_It()) { It(); EndScript(); } Walk();"
    machine = _machine(game, a=source, b=source + " OnDeath() { Dead(); goto end; } Label end:")
    game.run(machine, 4)
    game.answers["_it"] = 1
    for thing in "ab":
        machine.happen(thing, "ondeath")
    assert [name for _, name in game.run(machine, 20)] == ["dead", "it"]
    machine.happen("a", "onuse")
    assert game.run(machine, 20) == []
    machine.happen("a", "onalarm")
    assert game.run(machine, 20) == []


def test_an_alarm_leaves_what_the_script_does_but_not_its_death() -> None:
    game = Notes()
    source = "OnAlarm() { Alarm(); } OnDeath() { Dead(); } Delay(5000); Walk();"
    machine = _machine(game, a=source)
    game.run(machine, 4)
    machine.happen("a", "onalarm")
    assert [name for _, name in game.run(machine, 3)] == ["alarm"]
    machine.happen("a", "ondeath")
    machine.happen("a", "onalarm")
    assert [name for _, name in game.run(machine, 3)] == ["dead"]


def test_a_block_goes_on_when_its_own_thing_dies() -> None:
    """As recorded on Arctic3: the objective is told in the block that destroys the transformer."""

    class Fatal(Notes):
        def call(self, script: Script, name: str, arguments: tuple[Value, ...]) -> Value | None:
            if name == "destroy":
                machine.happen("a", "ondeath")
            return super().call(script, name, arguments)

    game = Fatal()
    machine = _machine(game, a="Block { Destroy(); Hide(); } After();")
    assert [name for _, name in game.run(machine, 9)] == ["destroy", "hide"]


def test_a_return_to_nowhere_ends_a_script() -> None:
    game = Notes()
    machine = _machine(game, a="Whenever it (_It()) { It(); } A(); return; B();")
    assert [name for _, name in game.run(machine, 4)] == ["a"]
    game.answers["_it"] = 1
    assert game.run(machine, 20) == []
