"""The language of the scripts: what becomes of a text."""

from __future__ import annotations

import pytest

from hd2server.gamefiles.script_language import (
    Brace,
    Call,
    Jump,
    Name,
    Not,
    Operation,
    Set,
    Skip,
    Stop,
    Together,
    read_code,
)
from hd2server.gamefiles.script_language import Test as Check


def test_program_with_an_event() -> None:
    code = read_code("""
        Integer a = 1, b;  Frame me;  FRM_GetMyFrame(me);
        OnSignal(10) { GoTo End; }
        Whenever "near" (!_X(me) and a + 1 >= 2.5;) { }
        if (a==!b) { Do("Some Text"); } else a = -1;
        Block { }
        Label End:
    """)
    assert code.instructions == (
        Set("a", 1),
        Call("frm_getmyframe", (Name("me"),)),
        Skip(7),
        Brace(),
        Jump("end", to=20),
        Brace(),
        Stop(),
        Skip(11),
        Brace(),
        Brace(),
        Stop(),
        Check(Operation("==", Name("a"), Not(Name("b"))), 16),
        Brace(),
        Call("do", ("Some Text",)),
        Brace(),
        Skip(17),
        Set("a", Operation("-", 0, 1)),
        Together(20),
        Brace(),
        Brace(),
    )
    signal, near = code.handlers
    assert (signal.name, signal.start, signal.arguments, signal.condition) == (
        "onsignal",
        3,
        (10,),
        None,
    )
    assert (near.name, near.start) == ("near", 8)
    enough = Operation(">=", Operation("+", Name("a"), 1), 2.5)
    assert near.condition == Operation("and", Not(Call("_x", (Name("me"),))), enough)


@pytest.mark.parametrize(
    "source",
    ["Do(", "goto nowhere;", "if (1 { }", "Block { Do();", ") x", "a = ;", "(" * 200, "{" * 200],
)
def test_damaged_text_is_refused(source: str) -> None:
    with pytest.raises(ValueError, match="a script"):
        read_code(source)


def test_deep_values_are_refused() -> None:
    with pytest.raises(ValueError, match="too deep"):
        read_code("a = " + "!" * 5000 + "1;")
