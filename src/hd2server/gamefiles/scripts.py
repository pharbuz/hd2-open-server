"""What the scripts of a map do when something on it changes, read from the game copy.

``mpscripts.dta`` names the script of each thing, a text such as::

    FRAME expl;  FRM_FindFrame(expl, "w_explosive_01");
    OnDeath(){ SetActorState(expl, 3); SetObjectiveStatus(1, 1); EndScript(); }
    Whenever gone (!_ACTOR_GetState(expl)) { SetObjectiveStatus(2, 1); }
    OnSignal(10){ if(_LoadGameValue(1)) { goto END; } SetObjectiveStatus(3, 1); }
    Whenever has (_MP_IsItemInTeamInventory(1, 254, who)) { SetObjectiveStatus(2, 1); }
    Whenever back ((_FrameInRange(who) < 30) AND (_LoadGameValue(10))) { SetObjectiveStatus(3, 1); }
    Whenever near (_FrameInRange(tank) < 15) { SetObjectiveStatus(3, 1); goto END; }

Only these kinds of blocks are read, and of what is outside them only the values that a script
saves at once. A block becomes a row of steps, one for each thing that the original does in a pass
of its own (``session/script_runs.py``): a call, an ``if``, a brace, or a whole ``block``.
Of the conditions those that ask for one saved value or the state of one thing are understood;
what stands under any other, and in a ``block`` under every one, is read as if it always happened,
and ``else`` is left out; no script of the maps that are played reaches an objective wrongly by that.
A jump ends the row. What only the clients show, such as lights, is not known here but takes its time.
Evidence: docs/reference/objectives.md.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from hd2server.gamefiles.game_map import CHUNK_HEADER, MapModels, chunks, text

_COMMENT = re.compile(r"//.*|/\*.*?\*/", re.DOTALL)
_LINE_COMMENT = re.compile(r"//.*")
_INCLUDE = re.compile(r'(#include\s+"([^"\n]*)")', re.IGNORECASE)
_FRAME = re.compile(r'\bFRM_FindFrame\s*\(\s*(\w+)\s*,\s*"([^"]*)"\s*\)', re.IGNORECASE)
_DEATH = re.compile(r"\bOnDeath\s*\(\s*\)\s*\{", re.IGNORECASE)
_WATCH = re.compile(
    r"\bWhenever\s+\w+\s*\(\s*(!?)\s*_ACTOR_GetState\s*\(\s*(\w+)\s*\)\s*(?:==\s*(\d+)\s*)?\)\s*\{",
    re.IGNORECASE,
)
_CARRIED = re.compile(
    r"\bWhenever\s+\w+\s*\(\s*_MP_IsItemInTeamInventory\s*\("
    r"\s*(\d+)\s*,\s*(\d+)\s*,\s*(\w+)\s*\)\s*\)\s*\{",
    re.IGNORECASE,
)
_BROUGHT = re.compile(
    r"\bWhenever\s+\w+\s*\(\s*\(\s*_FrameInRange\s*\(\s*(\w+)\s*\)\s*<\s*(\d+)\s*\)"
    r"\s*AND\s*\(\s*_LoadGameValue\s*\(\s*(\d+)\s*\)\s*\)\s*\)\s*\{",
    re.IGNORECASE,
)
_NEAR = re.compile(
    r"\bWhenever\s+\w+\s*\(\s*_FrameInRange\s*\(\s*(\w+)\s*\)\s*<\s*(\d+)\s*\)\s*\{",
    re.IGNORECASE,
)
_CONDITION = re.compile(
    r"\(\s*(!?)\s*(_LoadGameValue|_ACTOR_GetState)\s*\(\s*(\w+)\s*\)\s*(==\s*0\s*)?\)",
    re.IGNORECASE,
)
_IF = re.compile(
    r"if\s*(\([^{};]*\))\s*\{", re.IGNORECASE
)  # Without a brace: a call like any other.
_ELSE = re.compile(r"\s*else\s*\{", re.IGNORECASE)
_AT_ONCE = re.compile(r"block\s*\{", re.IGNORECASE)
_JUMP = re.compile(r"goto\b", re.IGNORECASE)
_BETWEEN = re.compile(r"[\s;]+")
_SIGNAL = re.compile(r"\bOnSignal\s*\(\s*(\d+)\s*\)\s*\{", re.IGNORECASE)
_BLOCK = re.compile(r"\b(?:On\w+|Whenever\s+\w+)\s*\([^{]*\{", re.IGNORECASE)
_SELF = re.compile(r"\bFRM_GetMyFrame\s*\(\s*(\w+)\s*\)", re.IGNORECASE)
SAVE_VALUE = "savegamevalue"
_CHANGES = ("setactorstate", "setobjectivestatus", "sendsignal")
_CALL = re.compile(r"\b(\w+)\s*\(([^()]*)\)")


@dataclass(frozen=True, slots=True)
class Call:
    name: str  # In lower case.
    arguments: tuple[str, ...]  # Names of things in lower case instead of the script's own.


@dataclass(frozen=True, slots=True)
class Step:
    """What a script does in one pass."""

    calls: tuple[Call, ...] = ()
    question: Call | None = None  # It asks for a saved value or a state, and
    wanted: bool = True  # leaves out the next ones if that is 0, or if it is not.
    skip: int = 0
    ends: bool = False  # A jump: nothing of this block follows.


type Steps = tuple[Step, ...]


@dataclass(frozen=True, slots=True)
class Watch:
    """What happens when a thing gets a state."""

    thing: str
    state: int
    is_other: bool  # Every state but this one.
    steps: Steps


@dataclass(frozen=True, slots=True)
class Approach:
    """What happens when a thing comes near the script's own."""

    thing: str
    within: int  # Metres.
    steps: Steps


@dataclass(frozen=True, slots=True)
class Answer:
    """What happens when another script sends a signal."""

    signal: int
    steps: Steps


@dataclass(frozen=True, slots=True)
class Carried:
    """What happens when somebody of a side has an item, perhaps only near the script's thing."""

    side: int
    item: int
    steps: Steps
    within: int | None = None  # Metres.
    value: int | None = None  # The number of a saved value that must not be 0.


@dataclass(frozen=True, slots=True)
class Script:
    thing: str  # The one that it belongs to, in lower case.
    on_death: Steps | None  # None: it does not wait for the end of its thing.
    watches: tuple[Watch, ...] = ()
    answers: tuple[Answer, ...] = ()
    at_start: tuple[Call, ...] = ()  # The values that it saves when the map begins.
    carried: tuple[Carried, ...] = ()
    approaches: tuple[Approach, ...] = ()

    @property
    def changes_something(self) -> bool:
        """Whether the end of its thing matters for the charges or the objectives."""
        return any(call.name in _CHANGES for call in calls_of(self.on_death or ()))

    @property
    def uses(self) -> frozenset[str]:
        """The things whose state it asks for or sets when something else changes."""
        calls = (call for watch in self.watches for call in calls_of(watch.steps))
        set_states = {call.arguments[0] for call in calls if call.name == "setactorstate"}
        return frozenset(set_states | {watch.thing for watch in self.watches})


def read_bindings(data: bytes) -> dict[str, str]:
    """Return the script of each thing in ``mpscripts.dta``, both names in lower case."""
    names = [text(data[a:b]).lower() for _, a, b in chunks(data, CHUNK_HEADER, len(data))]
    return dict(zip(names[::2], names[1::2], strict=True))


def without_comments(source: str) -> str:
    # A line comment can hold the marks of the other kind.
    return _COMMENT.sub("", _LINE_COMMENT.sub("", source))


def load_sources(models: MapModels) -> dict[str, str]:
    """Return the text of the script of each thing on the map that has one."""
    try:
        bindings = read_bindings(models.files.read(f"{models.folder}\\mpscripts.dta"))
    except FileNotFoundError:
        return {}
    folder = models.folder.partition("\\")[2]
    found = {}
    for thing, script in bindings.items():
        try:
            source = _read(models, folder, script)
            # Two scripts of Burgundy1 begin with the text of another file.
            for whole, other in _INCLUDE.findall(source):
                source = source.replace(whole, _read(models, folder, other))
        except FileNotFoundError:
            continue
        found[thing] = source
    return found


def _read(models: MapModels, folder: str, script: str) -> str:
    source = models.files.read(f"scripts\\{folder}\\{script}")
    return without_comments(source.decode("cp1250", "replace"))


def parse_script(thing: str, source: str) -> Script:
    """Read a script without comments."""
    frames = {name.lower(): thing for name in _SELF.findall(source)}
    frames |= {name.lower(): place.lower() for name, place in _FRAME.findall(source)}
    death = _DEATH.search(source)
    watches = []
    for found in _WATCH.finditer(source):
        isnt, frame, state = found.groups()
        name = frames.get(frame.lower())
        if name is None or (isnt and state is not None):
            continue
        # Alone it means any state but 0, with "!" 0 itself.
        steps = _steps(source, found.end(), frames)
        watches.append(Watch(name, int(state or 0), state is None and not isnt, steps))
    calls = None if death is None else _steps(source, death.end(), frames)
    answers = [
        Answer(int(found[1]), _steps(source, found.end(), frames))
        for found in _SIGNAL.finditer(source)
    ]
    at_start = (call for call in _calls(_outside(source), frames) if call.name == SAVE_VALUE)
    carried = tuple(_carried(source, frames))
    near = tuple(_approaches(source, frames))
    return Script(thing, calls, tuple(watches), tuple(answers), tuple(at_start), carried, near)


def _approaches(source: str, frames: dict[str, str]) -> Iterator[Approach]:
    for found in _NEAR.finditer(source):
        frame, metres = found.groups()
        if (thing := frames.get(frame.lower())) is not None:
            yield Approach(thing, int(metres), _steps(source, found.end(), frames))


def _carried(source: str, frames: dict[str, str]) -> Iterator[Carried]:
    items = {}  # What the one has whom a variable of the script names.
    for found in _CARRIED.finditer(source):
        side, item, who = found.groups()
        items[who.lower()] = int(side), int(item)
        yield Carried(int(side), int(item), _steps(source, found.end(), frames))
    for found in _BROUGHT.finditer(source):
        who, metres, value = found.groups()
        if who.lower() in items:
            steps = _steps(source, found.end(), frames)
            yield Carried(*items[who.lower()], steps, int(metres), int(value))


def _outside(source: str) -> str:
    """Return a script without the blocks that wait for something."""
    while found := _BLOCK.search(source):
        rest = found.end() + len(_block(source, found.end())) + 1
        source = source[: found.start()] + source[rest:]
    return source


def _block(source: str, start: int) -> str:
    """Return what follows an opening brace up to the one that closes it."""
    depth = 1
    for at in range(start, len(source)):
        depth += {"{": 1, "}": -1}.get(source[at], 0)
        if depth == 0:
            return source[start:at]
    return source[start:]


def calls_of(steps: Steps) -> Iterator[Call]:
    return (call for step in steps for call in step.calls)


def _steps(source: str, start: int, frames: dict[str, str]) -> Steps:
    """Return what the block does that begins at ``start``, its opening brace first."""
    return (Step(), *_inside(_block(source, start), frames))


def _inside(block: str, frames: dict[str, str]) -> Iterator[Step]:
    at = 0
    while at < len(block):
        if found := _BETWEEN.match(block, at):
            at = found.end()
        elif found := _AT_ONCE.match(block, at):
            inner = _block(block, found.end())
            yield Step(tuple(_calls(inner, frames)))
            at = found.end() + len(inner) + 1
        elif found := _IF.match(block, at):
            inner = _block(block, found.end())
            below = tuple(_inside(inner, frames))
            yield _asks(found[1], len(below) + 2, frames)
            yield from (Step(), *below, Step())
            at = found.end() + len(inner) + 1
            if other := _ELSE.match(block, at):
                at = other.end() + len(_block(block, other.end())) + 1
        else:
            end = block.find(";", at)
            statement = block[at : end if end >= 0 else len(block)]
            is_jump = _JUMP.match(statement) is not None
            yield Step(tuple(_calls(statement, frames)), ends=is_jump)
            at += len(statement)


def _asks(condition: str, skip: int, frames: dict[str, str]) -> Step:
    found = _CONDITION.fullmatch(condition.strip())
    if found is None:
        return Step()
    isnt, name, argument, is_zero = found.groups()
    asked = argument.lower()
    question = Call(name.lower(), (frames.get(asked, asked),))
    return Step(question=question, wanted=bool(isnt) == bool(is_zero), skip=skip)


def _calls(statements: str, frames: dict[str, str]) -> Iterator[Call]:
    for found in _CALL.finditer(statements):
        name, arguments = found.groups()
        parts = [part.strip().lower() for part in arguments.split(",")]
        yield Call(name.lower(), tuple(frames.get(part, part) for part in parts if part))
