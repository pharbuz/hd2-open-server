"""Scripts of a map that run as whole programs, one step in each pass.

[CONFIRMED: static, 0x435630, 0x43E910, 0x435410; experiment on six maps] The original goes through
all scripts ten times a second, in the order of the map's file. Every script stands at one place, and
in each pass it does the one thing that is written there: a call, an ``if``, or only a brace;
everything in a ``block`` counts as one. What a ``Whenever`` waits for is looked at every 0.5 s, and
each of them comes once. A new event takes a script away from what it was doing, and a script that has
come to its end still waits.

This module knows the language and leaves everything that a script asks about the game, or does in
it, to a ``Game``.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from math import ceil
from typing import Protocol

from hd2server.gamefiles.script_language import (
    Call,
    Code,
    Expression,
    Handler,
    Jump,
    Name,
    Not,
    Operation,
    Return,
    Set,
    Skip,
    Test,
    Together,
    Value,
)

_LOG = logging.getLogger(__name__)

PASS = 0.1  # Seconds.
_MILLISECONDS = 100  # The same.
_LOOK = 500  # Milliseconds between two looks at what a ``Whenever`` waits for.
_SIGNALS = 32  # Those from here on are not kept for ``_SignalReceived``.
# Local policy, against scripts that are not from the game: instructions of one ``block``, which
# could go round for ever, and places to come back to.
_MOST_AT_ONCE, _MOST_BACK = 10_000, 100
FOREVER = float("inf")
_MYSELF = "frm_getmyframe"
_FINDS_SOMEBODY = "_mp_isiteminteaminventory"
_WORDS = {"true": 1, "false": 0}


def _whole(number: int) -> int:
    """Return a whole number as 32 bits hold it, like the original's [CONFIRMED: static]."""
    return (number + 0x80000000) % 0x100000000 - 0x80000000


class UnansweredError(Exception):
    """This server does not know what a script asks."""


class Game(Protocol):
    """What the scripts act on."""

    def call(self, script: Script, name: str, arguments: tuple[Value, ...]) -> Value | None:
        """Do or answer something; ``None`` for what is not known."""

    def seconds(self, script: Script, name: str, arguments: tuple[Value, ...]) -> float:
        """How long the script waits after this call before it goes on."""


@dataclass(slots=True, eq=False)
class Watch:
    """A ``Whenever`` and when it is looked at. It comes once, until the script asks again."""

    handler: Handler
    is_on: bool = True
    period: int = _LOOK  # Milliseconds.
    waited: int = 0


@dataclass(slots=True, eq=False)
class Script:
    """One script and the thing that it belongs to."""

    thing: str
    code: Code
    at: int | None = 0  # None: it stands still until something happens.
    is_over: bool = False  # Then it does not even look at what it waits for.
    wait: float = 0  # Passes until the next step.
    errand: object | None = None  # What it waits for ``FOREVER``, if that has an end.
    back: list[int] = field(default_factory=list)
    values: dict[str, Value] = field(default_factory=dict)
    waited: int = 0  # Milliseconds since the last look.
    watches: list[Watch] = field(init=False)
    without_whenevers: bool = False
    without_signals: bool = False
    is_handed_over: bool = False  # Its soldier does what he wants, until his alarm is done.
    refused: set[int] = field(default_factory=set)  # Signals.
    received: set[int] = field(default_factory=set)  # Those for which it has no event.

    def __post_init__(self) -> None:
        handlers = self.code.handlers
        self.watches = [Watch(one) for one in handlers if one.condition is not None]

    def begin(self, handler: Handler) -> None:
        """Leave what it is doing for an event."""
        self.at, self.wait, self.errand = handler.start, 0, None

    def event(self, name: str) -> Handler | None:
        return next((one for one in self.code.handlers if one.name == name), None)

    @property
    def is_about_to_die(self) -> bool:
        """Tell whether it is about to begin with its death."""
        death = self.event("ondeath")
        return self.at is not None and death is not None and self.at == death.start

    @property
    def is_urgent(self) -> bool:
        """Tell whether it is about to begin with a death or an alarm."""
        urgent = [self.event("ondeath"), self.event("onalarm")]
        return self.at is not None and self.at in [one.start for one in urgent if one]


class Machine:
    """All scripts of a map [CONFIRMED: static, 0x435630, 0x435410, 0x435E50, 0x43F320].

    Local policy: an instruction that asks what this server cannot answer is left out, and a script
    that cannot be calculated stops. [UNKNOWN] Whether an event forgets where a ``GoSub`` came
    from; here it does not.
    """

    def __init__(self, codes: Mapping[str, Code], game: Game) -> None:
        self.scripts = {thing: Script(thing, code) for thing, code in codes.items()}
        self._game = game

    def go_through(self) -> None:
        """Make one pass through all scripts."""
        for script in self.scripts.values():
            try:
                self._pass(script)
            except (ArithmeticError, LookupError, ValueError, RecursionError) as error:
                script.at, script.without_whenevers = None, True
                _LOG.warning(
                    "a script of the map stopped",
                    extra={"thing": script.thing, "reason": repr(error)},
                )

    def _pass(self, script: Script) -> None:
        if script.is_over:
            return
        if not script.without_whenevers:
            if script.waited > _LOOK:
                script.waited -= _LOOK
                self._look(script)
            script.waited += _MILLISECONDS
        if script.at is not None:
            script.wait -= 1
            if script.wait <= 0:
                self._step(script)

    def happen(self, thing: str, event: str) -> None:
        """Begin an event such as ``ondeath``, if the script of this thing knows it."""
        script = self.scripts.get(thing)
        if script is None:
            return
        if script.is_urgent and event == "onuse":
            return  # [CONFIRMED: static, 0x43E590]
        if event == "onalarm" and script.is_about_to_die:
            return  # [CONFIRMED: static, 0x43E690]
        if event == "onalarmdone":
            script.is_handed_over = False
        handler = script.event(event)
        if event == "ondeath":
            # Nothing more happens, but a ``block`` is gone through to its end
            # [CONFIRMED: static, 0x43E540, 0x435DD0; experiment on Arctic3].
            script.is_over = handler is None
        if handler is not None:
            if event not in {
                "onuse",
                "onalarm",
            }:  # Like a signal, they do not wake one that is over.
                script.is_over = False  # [CONFIRMED: static, 0x43E600]
            script.begin(handler)

    def waits_for(self, thing: str, errand: object) -> bool:
        script = self.scripts.get(thing)
        return script is not None and script.errand is errand

    def go_on(self, thing: str, errand: object) -> None:
        """Let a script go on that still waits for this; an event may have taken it away."""
        script = self.scripts.get(thing)
        if script is not None and script.errand is errand:
            script.wait, script.errand = 0, None

    def signal(self, thing: str, number: int) -> None:
        """Send a signal to a script; one that is not wanted now is lost."""
        script = self.scripts.get(thing)
        if script is None or script.without_signals or number in script.refused or script.is_urgent:
            return
        for handler in script.code.handlers:
            if handler.name == "onsignal" and handler.arguments:
                if self.value(script, handler.arguments[0]) == number:
                    # [CONFIRMED: static, 0x435410; experiment on Burgundy3, a living and a dead one]
                    if not script.is_handed_over:
                        script.begin(handler)
                    return
        if 0 <= number < _SIGNALS:
            script.received.add(number)

    def _look(self, script: Script) -> None:
        # The program begins with the last one; what comes before one that holds waits for the next
        # look, and its time does not go on either.
        for watch in reversed(script.watches):
            condition = watch.handler.condition
            if not watch.is_on or condition is None:
                continue
            watch.waited += _LOOK
            if watch.waited <= watch.period:
                continue
            watch.waited -= watch.period
            if self._holds(script, condition):
                watch.is_on = False
                script.begin(watch.handler)
                return

    # --- One step ----------------------------------------------------------

    def _step(self, script: Script) -> None:
        steps = script.code.instructions
        at = script.at
        assert at is not None
        if at >= len(steps):
            script.at = None
            return
        step = steps[at]
        if isinstance(step, Together):
            script.at = at + 1
            for _ in range(_MOST_AT_ONCE):
                if script.at is None or not at < script.at < step.end:
                    return
                self._try(script)
            script.at = None
            return
        self._try(script)

    def _try(self, script: Script) -> None:
        """Do an instruction, or leave it out if it needs an answer that this server has not."""
        with suppress(UnansweredError):
            self._do(script)

    def _do(self, script: Script) -> None:
        assert script.at is not None
        step = script.code.instructions[script.at]
        script.at += 1
        match step:
            case Call(name, arguments) if not self._steer(script, name, arguments):
                values = tuple(self._argument(script, one) for one in arguments)
                script.errand = None
                self._game.call(script, name, values)
                seconds = self._game.seconds(script, name, values)
                # The pass in which the time is over does the next thing [CONFIRMED: static, 0x435630;
                # experiment on Alps3: ``Delay(200)`` between two calls makes 0.21 to 0.31 s].
                script.wait = seconds if seconds == FOREVER else ceil(round(seconds / PASS, 6))
            case Set(name, value):
                script.values[name] = self.value(script, value)
            case Jump():
                if step.comes_back:
                    script.back = [*script.back, script.at][-_MOST_BACK:]
                script.at = step.to
            case Test():
                if not self._holds(script, step.condition):
                    script.at = step.otherwise
            case Skip():
                script.at = step.to
            case Return():
                script.is_over = not script.back  # [CONFIRMED: static, 0x435630]
                script.at = script.back.pop() if script.back else None
            case _:
                pass

    def _steer(self, script: Script, name: str, arguments: tuple[Expression, ...]) -> bool:
        """Do what only concerns the script itself; False if it is something else."""
        first = self._argument(script, arguments[0]) if arguments else 0
        second = self._argument(script, arguments[1]) if len(arguments) > 1 else 0
        match name:
            case "endscript":
                script.at = None  # What it waits for still counts.
                script.is_handed_over = bool(self._game.call(script, name, ()))
            case "disablewhenevers":
                script.without_whenevers = bool(first)
            case "disablesignals":
                script.without_signals = bool(first)
                if first:
                    script.received.clear()
            case "enablesignal" if isinstance(first, int):
                (script.refused.discard if second else script.refused.add)(first)
            case "setwhenever" | "setwhenevertime":
                for watch in script.watches:
                    if watch.handler.name == first and name == "setwhenever":
                        watch.is_on = bool(second)
                    elif watch.handler.name == first and isinstance(second, int):
                        watch.period = second
            case "frm_findframe" | "frm_getmyframe" if isinstance(arguments[0], Name):
                script.values[arguments[0].name] = (
                    script.thing if name == _MYSELF else str(second).lower()
                )
            case _:
                return False
        return True

    # --- Values ------------------------------------------------------------

    def _holds(self, script: Script, condition: Expression) -> bool:
        """Tell whether something holds; what this server cannot answer does not, nor its opposite."""
        try:
            return bool(self.value(script, condition))
        except UnansweredError:
            return False

    def _argument(self, script: Script, given: Expression) -> Value:
        """Return a value, or the name of a variable that has none yet, such as of a ``Whenever``."""
        if isinstance(given, Name) and given.name not in {*script.values, *_WORDS}:
            return given.name
        return self.value(script, given)

    def value(self, script: Script, given: Expression) -> Value:
        """Return what something is; ``UnansweredError`` when the game has no answer."""
        match given:
            case Name(name):
                return _WORDS.get(name, script.values.get(name, 0))
            case Call("_signalreceived", (number,)):
                signal = self.value(script, number)
                if signal not in script.received:
                    return 0
                script.received.remove(int(signal))
                return 1
            case Call(name, arguments):
                into = arguments[-1] if name == _FINDS_SOMEBODY else None
                asked = arguments if into is None else arguments[:-1]
                values = tuple(self._argument(script, one) for one in asked)
                found = self._game.call(script, name, values)
                if isinstance(into, Name):  # The one that it found, for the next questions.
                    script.values[into.name] = found or 0
                    return int(bool(found))
                if found is None:
                    raise UnansweredError(name)
                return found
            case Not(of):
                return int(not self.value(script, of))
            case Operation("and", left, right):
                return int(bool(self.value(script, left)) and bool(self.value(script, right)))
            case Operation("or", left, right):
                return int(self._holds(script, left) or bool(self.value(script, right)))
            case Operation(sign, left, right):
                found = self._operate(sign, self.value(script, left), self.value(script, right))
                return _whole(found) if isinstance(found, int) else found
            case _:
                return given

    @staticmethod
    def _operate(sign: str, a: Value, b: Value) -> Value:
        match sign:
            case "==":
                return int(a == b)
            case "!=":
                return int(a != b)
        if isinstance(a, str) or isinstance(b, str):
            return 0
        match sign:
            case "+":
                return a + b
            case "-":
                return a - b
            case "*":
                return a * b
            case "/":
                return (
                    0
                    if not b
                    else int(a / b) if isinstance(a, int) and isinstance(b, int) else a / b
                )
            case "<":
                return int(a < b)
            case ">":
                return int(a > b)
            case "<=":
                return int(a <= b)
        return int(a >= b)
