"""The language of the scripts of a map: a text becomes a row of instructions.

The row keeps one instruction for each thing that the original does in a pass of its own
(``session/script_machine.py``): a call, an assignment, a jump, an ``if``, each brace, a whole
``block``. Names have no upper and lower case. Evidence: docs/reference/cooperative.md, "Scripts".
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

_TOKEN = re.compile(
    r'\s+|(?P<text>"[^"\n]*"?)|(?P<number>\d+\.\d*|\.\d+|\d+)|(?P<name>[^\W\d]\w*)'
    r"|(?P<sign>==|!=|<>|<=|>=|&&|\|\||\S)"
)
_TYPES = frozenset({"integer", "float", "frame", "string"})
# From the weakest to the strongest.
_OPERATORS = (
    {"or": "or", "||": "or"},
    {"and": "and", "&&": "and"},
    {"==": "==", "!=": "!=", "<>": "!=", "<": "<", ">": ">", "<=": "<=", ">=": ">="},
    {"+": "+", "-": "-"},
    {"*": "*", "/": "/"},
)
_DEEPEST = 60  # Braces within each other; the files of the game have fewer than ten.

type Value = int | float | str


@dataclass(frozen=True, slots=True)
class Name:
    """A variable of the script."""

    name: str


@dataclass(frozen=True, slots=True)
class Call:
    name: str
    arguments: tuple[Expression, ...] = ()


@dataclass(frozen=True, slots=True)
class Operation:
    sign: str
    left: Expression
    right: Expression


@dataclass(frozen=True, slots=True)
class Not:
    of: Expression


type Expression = Value | Name | Call | Operation | Not


@dataclass(frozen=True, slots=True)
class Set:
    name: str
    value: Expression


@dataclass(slots=True)
class Jump:
    """Go on at another place; ``comes_back`` when a ``return`` leads here again."""

    label: str
    comes_back: bool = False
    to: int = 0


@dataclass(slots=True)
class Test:
    condition: Expression
    otherwise: int = 0  # Where it goes on when that does not hold.


@dataclass(slots=True)
class Together:
    """Everything up to ``end`` happens in one pass."""

    end: int = 0


@dataclass(slots=True)
class Skip:
    """Leave out what belongs to an event or to the other half of an ``if``."""

    to: int = 0


@dataclass(frozen=True, slots=True)
class Brace:
    """Nothing but time."""


@dataclass(frozen=True, slots=True)
class Return:
    pass


@dataclass(frozen=True, slots=True)
class Stop:
    """The end of an event."""


type Instruction = Call | Set | Jump | Test | Together | Skip | Brace | Return | Stop


@dataclass(frozen=True, slots=True)
class Handler:
    """What happens on an event such as ``OnSignal(10)`` or when a ``Whenever`` holds."""

    name: str  # Of the event, or the one that the script gives its ``Whenever``.
    start: int
    arguments: tuple[Expression, ...] = ()
    condition: Expression | None = None  # None: not a ``Whenever``.


@dataclass(frozen=True, slots=True)
class Code:
    instructions: tuple[Instruction, ...]
    labels: dict[str, int]
    handlers: tuple[Handler, ...]

    def calls(self) -> Iterator[Call]:
        """Yield everything that is called or asked anywhere in the script."""
        for step in self.instructions:
            match step:
                case Call():
                    yield from _calls(step)
                case Set():
                    yield from _calls(step.value)
                case Test():
                    yield from _calls(step.condition)
        for handler in self.handlers:
            if handler.condition is not None:
                yield from _calls(handler.condition)


def _calls(given: Expression) -> Iterator[Call]:
    match given:
        case Call():
            yield given
            for argument in given.arguments:
                yield from _calls(argument)
        case Operation():
            yield from _calls(given.left)
            yield from _calls(given.right)
        case Not():
            yield from _calls(given.of)


@dataclass(slots=True)
class _Reader:
    tokens: list[tuple[str, str]]
    at: int = 0
    depth: int = 0
    code: list[Instruction] = field(default_factory=list)
    labels: dict[str, int] = field(default_factory=dict)
    handlers: list[Handler] = field(default_factory=list)

    def peek(self, ahead: int = 0) -> str:
        at = self.at + ahead
        return self.tokens[at][1] if at < len(self.tokens) else ""

    def kind(self) -> str:
        return self.tokens[self.at][0] if self.at < len(self.tokens) else ""

    def take(self) -> str:
        token = self.peek()
        if not token:
            raise ValueError("a script ends in the middle of something")
        self.at += 1
        return token

    def accept(self, *signs: str) -> bool:
        if self.peek() in signs:
            self.at += 1
            return True
        return False

    def expect(self, sign: str) -> None:
        if not self.accept(sign):
            near = " ".join(token for _, token in self.tokens[max(0, self.at - 5) : self.at + 4])
            raise ValueError(f"a script needs {sign!r} near {near!r}")

    # --- Expressions -------------------------------------------------------

    def expression(self, level: int = 0) -> Expression:
        if level == len(_OPERATORS):
            return self.single()
        left, terms = self.expression(level + 1), 0
        while (sign := _OPERATORS[level].get(self.peek())) is not None:
            self.at += 1
            terms += 1
            if terms > _DEEPEST:
                raise ValueError("a script has too long a calculation")
            left = Operation(sign, left, self.expression(level + 1))
        return left

    def single(self) -> Expression:
        self.depth += 1
        if self.depth > _DEEPEST:
            raise ValueError("a script is too deep")
        kind = self.kind()
        token = self.take()
        found: Expression
        if token in ("!", "not"):
            found = Not(self.single())
        elif token == "-":
            found = Operation("-", 0, self.single())
        elif token == "(":
            found = self.expression()
            self.expect(")")
        elif kind == "text":
            found = token.strip('"')
        elif kind == "number":
            found = float(token) if "." in token else int(token)
        elif kind == "name":
            found = Call(token, self.arguments()) if self.peek() == "(" else Name(token)
        else:
            raise ValueError(f"a script has {token!r} in place of a value")
        self.depth -= 1
        return found

    def arguments(self) -> tuple[Expression, ...]:
        self.expect("(")
        found: list[Expression] = []
        while not self.accept(")"):
            if not self.accept(","):
                found.append(self.expression())
        return tuple(found)

    # --- Statements --------------------------------------------------------

    def statement(self) -> None:
        self.depth += 1
        if self.depth > _DEEPEST:
            raise ValueError("a script is too deep")
        word = self.peek()
        if self.accept(";"):
            pass
        elif word == "{":
            self.braces()
        elif self.accept("label"):
            self.label()
        elif self.accept("goto", "gosub"):
            self.code.append(Jump(self.take(), word == "gosub"))
        elif self.accept("return"):
            self.code.append(Return())
        elif self.accept("if"):
            self.condition()
        elif self.accept("block"):
            together = Together()
            self.code.append(together)
            self.braces()
            together.end = len(self.code)
        elif word == "whenever" or (word.startswith("on") and self.is_handler()):
            self.handler()
        elif word in _TYPES:
            self.declaration()
        elif self.kind() == "name":
            self.at += 1
            if self.accept("="):
                self.code.append(Set(word, self.expression()))
            else:
                self.code.append(Call(word, self.arguments()))
        else:
            self.expect("a statement")
        self.depth -= 1

    def braces(self) -> None:
        self.expect("{")
        self.code.append(Brace())
        while not self.accept("}"):
            self.statement()
        self.code.append(Brace())

    def label(self) -> None:
        name = self.take()
        self.accept(":")
        self.labels.setdefault(name, len(self.code))

    def condition(self) -> None:
        self.expect("(")
        test = Test(self.expression())
        self.expect(")")
        self.code.append(test)
        self.statement()
        while self.peek() == ";" and self.peek(1) == "else":
            self.at += 1
        if self.accept("else"):
            skip = Skip()
            self.code.append(skip)
            test.otherwise = len(self.code)
            self.statement()
            skip.to = len(self.code)
        else:
            test.otherwise = len(self.code)

    def is_handler(self) -> bool:
        """Tell whether braces follow the parentheses."""
        if self.peek(1) != "(":
            return False
        at = self.at + 1
        while at < len(self.tokens) and self.tokens[at][1] != ")":
            at += 1
        return at + 1 < len(self.tokens) and self.tokens[at + 1][1] == "{"

    def handler(self) -> None:
        is_whenever = self.accept("whenever")
        name = self.take().strip('"')
        condition: Expression | None = None
        arguments: tuple[Expression, ...] = ()
        if is_whenever:
            self.expect("(")
            condition = self.expression()
            self.accept(";")  # Five scripts of Sicily2 have it.
            self.expect(")")
        else:
            arguments = self.arguments()
        skip = Skip()
        self.code.append(skip)
        self.handlers.append(Handler(name, len(self.code), arguments, condition))
        self.braces()
        self.code.append(Stop())
        skip.to = len(self.code)

    def declaration(self) -> None:
        self.at += 1
        while True:
            name = self.take()
            if self.accept("="):
                self.code.append(Set(name, self.expression()))
            if not self.accept(","):
                return


def read_code(source: str) -> Code:
    """Read the text of a script without its comments.

    Raises ``ValueError`` for a text that is not understood.
    """
    tokens = [
        (match.lastgroup or "", match[0] if match.lastgroup == "text" else match[0].lower())
        for match in _TOKEN.finditer(source)
        if match.lastgroup is not None
    ]
    reader = _Reader(tokens)
    while reader.peek():
        reader.statement()
    for step in reader.code:
        if isinstance(step, Jump):
            if step.label not in reader.labels:
                raise ValueError(f"a script has no label {step.label!r}")
            step.to = reader.labels[step.label]
    return Code(tuple(reader.code), reader.labels, tuple(reader.handlers))
