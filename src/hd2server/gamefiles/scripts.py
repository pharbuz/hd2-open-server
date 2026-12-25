"""What the scripts of a map do when something on it changes, read from the game copy.

``mpscripts.dta`` names the script of each thing, a text such as::

    FRAME expl;  FRM_FindFrame(expl, "w_explosive_01");
    OnDeath(){ SetActorState(expl, 3); SetObjectiveStatus(1, 1); EndScript(); }
    Whenever gone (!_ACTOR_GetState(expl)) { SetObjectiveStatus(2, 1); }
    OnSignal(10){ if(_LoadGameValue(1)) { goto END; } SetObjectiveStatus(3, 1); }
    Whenever has (_MP_IsItemInTeamInventory(1, 254, who)) { SetObjectiveStatus(2, 1); }
    Whenever back ((_FrameInRange(who) < 30) AND (_LoadGameValue(10))) { SetObjectiveStatus(3, 1); }

    Whenever near (_FrameInRange(tank) < 15) { SetObjectiveStatus(3, 1); goto END; }

Only these kinds of blocks are read, and in them the calls with plain arguments; of what is
outside them only the values that a script saves at once. Conditions count only where a signal
is answered, when they end the block, and where they ask whether a saved value is 0. What stands under any other condition is read as if it always
happened; no script of the maps that are played reaches an objective wrongly by that. A jump
outside of a condition ends the script. Other jumps, and what only the clients show, such as lights, are not read. Evidence: docs/reference/objectives.md.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from hd2server.gamefiles.game_map import CHUNK_HEADER, MapModels, chunks, text

_COMMENT = re.compile(r"//.*|/\*.*?\*/", re.DOTALL)
_LINE_COMMENT = re.compile(r"//.*")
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
_IF_ZERO = re.compile(
    r"\bif\s*\(\s*_LoadGameValue\s*\(\s*(\d+)\s*\)\s*==\s*0\s*\)\s*\{", re.IGNORECASE
)
_JUMP = re.compile(r"\bgoto\b", re.IGNORECASE)
_SIGNAL = re.compile(r"\bOnSignal\s*\(\s*(\d+)\s*\)\s*\{", re.IGNORECASE)
_BLOCK = re.compile(r"\b(?:On\w+|Whenever\s+\w+)\s*\([^{]*\{", re.IGNORECASE)
_SELF = re.compile(r"\bFRM_GetMyFrame\s*\(\s*(\w+)\s*\)", re.IGNORECASE)
# Only a condition of one value that must not be there, and with nothing but the way out in it.
_UNLESS = re.compile(
    r"\bif\s*\(\s*((?:_LoadGameValue|_ACTOR_GetState)\s*\(\s*\w+\s*\))\s*\)\s*\{\s*goto\s+\w+\s*;\s*\}",
    re.IGNORECASE,
)
SAVE_VALUE = "savegamevalue"
_CHANGES = ("setactorstate", "setobjectivestatus", "sendsignal")
_CALL = re.compile(r"\b(\w+)\s*\(([^()]*)\)")


@dataclass(frozen=True, slots=True)
class Call:
    name: str  # In lower case.
    arguments: tuple[str, ...]  # Names of things in lower case instead of the script's own.
    unless: int | None = None  # The number of a saved value; it happens only while that is 0.


@dataclass(frozen=True, slots=True)
class Watch:
    """What happens when a thing gets a state."""

    thing: str
    state: int
    is_other: bool  # Every state but this one.
    calls: tuple[Call, ...]
    is_last: bool = False  # The script does nothing more afterwards.


@dataclass(frozen=True, slots=True)
class Approach:
    """What happens when a thing comes near the script's own."""

    thing: str
    within: int  # Metres.
    calls: tuple[Call, ...]
    is_last: bool = False


@dataclass(frozen=True, slots=True)
class Answer:
    """What happens when another script sends a signal."""

    signal: int
    unless: tuple[Call, ...]  # Nothing happens if one of these values is not 0.
    calls: tuple[Call, ...]


@dataclass(frozen=True, slots=True)
class Carried:
    """What happens when somebody of a side has an item, perhaps only near the script's thing."""

    side: int
    item: int
    calls: tuple[Call, ...]
    within: int | None = None  # Metres.
    value: int | None = None  # The number of a saved value that must not be 0.


@dataclass(frozen=True, slots=True)
class Script:
    thing: str  # The one that it belongs to, in lower case.
    on_death: tuple[Call, ...] | None  # None: it does not wait for the end of its thing.
    watches: tuple[Watch, ...] = ()
    answers: tuple[Answer, ...] = ()
    at_start: tuple[Call, ...] = ()  # The values that it saves when the map begins.
    carried: tuple[Carried, ...] = ()
    approaches: tuple[Approach, ...] = ()

    @property
    def changes_something(self) -> bool:
        """Whether the end of its thing matters for the charges or the objectives."""
        return any(call.name in _CHANGES for call in self.on_death or ())

    @property
    def uses(self) -> frozenset[str]:
        """The things whose state it asks for or sets when something else changes."""
        calls = (call for watch in self.watches for call in watch.calls)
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
            source = models.files.read(f"scripts\\{folder}\\{script}")
        except FileNotFoundError:
            continue
        found[thing] = without_comments(source.decode("cp1250", "replace"))
    return found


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
        block = _block(source, found.end())
        # Alone it means any state but 0, with "!" 0 itself.
        watches.append(
            Watch(
                name,
                int(state or 0),
                state is None and not isnt,
                tuple(_calls(block, frames)),
                _ends(block),
            )
        )
    calls = None if death is None else tuple(_calls(_block(source, death.end()), frames))
    answers = []
    for found in _SIGNAL.finditer(source):
        block = _block(source, found.end())
        unless = tuple(call for guard in _UNLESS.findall(block) for call in _calls(guard, frames))
        answers.append(Answer(int(found[1]), unless, tuple(_calls(block, frames))))
    at_start = (call for call in _calls(_outside(source), frames) if call.name == SAVE_VALUE)
    carried = tuple(_carried(source, frames))
    near = tuple(_approaches(source, frames))
    return Script(thing, calls, tuple(watches), tuple(answers), tuple(at_start), carried, near)


def _approaches(source: str, frames: dict[str, str]) -> Iterator[Approach]:
    for found in _NEAR.finditer(source):
        frame, metres = found.groups()
        if (thing := frames.get(frame.lower())) is not None:
            block = _block(source, found.end())
            yield Approach(thing, int(metres), tuple(_calls(block, frames)), _ends(block))


def _carried(source: str, frames: dict[str, str]) -> Iterator[Carried]:
    items = {}  # What the one has whom a variable of the script names.
    for found in _CARRIED.finditer(source):
        side, item, who = found.groups()
        items[who.lower()] = int(side), int(item)
        calls = tuple(_calls(_block(source, found.end()), frames))
        yield Carried(int(side), int(item), calls)
    for found in _BROUGHT.finditer(source):
        who, metres, value = found.groups()
        if who.lower() in items:
            calls = tuple(_calls(_block(source, found.end()), frames))
            yield Carried(*items[who.lower()], calls, int(metres), int(value))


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


def _ends(block: str) -> bool:
    """Tell whether a block jumps out of its script whatever happens."""
    while (start := block.find("{")) >= 0:
        block = block[:start] + block[start + len(_block(block, start + 1)) + 2 :]
    return _JUMP.search(block) is not None


def _calls(block: str, frames: dict[str, str]) -> Iterator[Call]:
    guarded = [
        (found.end(), found.end() + len(_block(block, found.end())), int(found[1]))
        for found in _IF_ZERO.finditer(block)
    ]
    for found in _CALL.finditer(block):
        name, arguments = found.groups()
        parts = [part.strip().lower() for part in arguments.split(",")]
        yield Call(
            name.lower(),
            tuple(frames.get(part, part) for part in parts if part),
            next((value for a, b, value in guarded if a <= found.start() < b), None),
        )
