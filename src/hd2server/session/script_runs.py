"""When the scripts of a map do what they say.

[CONFIRMED: static, 0x435630, 0x43E910, 0x435410; experiment on five maps] The original goes through
all scripts ten times a second, in the order of the map's file. Every script stands at one place, and in each
pass it does the one thing that is written there: a call, an ``if``, or only a brace; everything
in a ``block`` counts as one. What a ``Whenever`` waits for is looked at every 0.5 s, and each
of them comes once. A new event takes a script away from what it was doing.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from hd2server.session.mission import Effect, Pass, Program, Question, Wait
from hd2server.session.peer import Peer

PASS = 0.1  # Seconds.
_PASSES_PER_LOOK = 5
_TOO_LATE = 1.0  # Seconds that are not made up for when the server stood still.


@dataclass(slots=True)
class _Run:
    program: Program
    by: Peer | None  # Who caused it.
    at: int = 0
    wait: int = 0  # Passes until the next thing.


class ScriptRuns:
    """What every script is doing."""

    def __init__(
        self,
        perform: Callable[[Effect, Peer | None], None],
        ask: Callable[[Question], bool],
        due: Callable[[str], tuple[Program, Peer | None] | None],
        end: Callable[[str], None],
    ) -> None:
        self._perform, self._ask, self._due, self._end = perform, ask, due, end
        self._scripts: tuple[str, ...] = ()
        self._runs: dict[str, _Run] = {}
        self._passes = 0
        self._next: float | None = None

    def begin(self, scripts: Sequence[str]) -> None:
        """Begin a round with the scripts of a map, none of which does anything yet."""
        self._scripts = tuple(scripts)
        self._runs.clear()
        self._passes = 0

    def start(self, script: str, program: Program, by: Peer | None) -> None:
        if program:
            self._runs[script] = _Run(program, by)

    def advance(self, now: float) -> None:
        """Make the passes that are due."""
        if self._next is None or now - self._next > _TOO_LATE:
            self._next = now
        while self._next <= now:
            self._next += PASS
            self.go_through()

    def go_through(self) -> None:
        """Make one pass."""
        self._passes += 1
        is_look = self._passes % _PASSES_PER_LOOK == 0
        for script in self._scripts:
            if is_look and (due := self._due(script)) is not None:
                self.start(script, *due)
            if (run := self._runs.get(script)) is not None:
                self._do_next(script, run)

    def _do_next(self, script: str, run: _Run) -> None:
        run.wait -= 1
        if run.wait > 0:
            return
        step = run.program[run.at]
        run.at += 1
        if isinstance(step, Wait):
            run.wait = max(round(step.seconds / PASS), 1)
        elif not isinstance(step, Pass):
            self._perform(step, run.by)
        elif step.ends:
            self._end(script)
            run.at = len(run.program)
        elif step.question is not None and self._ask(step.question) != step.wanted:
            run.at += step.skip
        else:
            for effect in step.effects:
                self._perform(effect, run.by)
        if run.at >= len(run.program) and self._runs.get(script) is run:
            del self._runs[script]
