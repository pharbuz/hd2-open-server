"""Messages of a client that the tests build themselves."""

from __future__ import annotations


def fall_report(
    slot: int, damage: int, part: int = 0, kind: int = 0, by: int | None = None
) -> bytes:
    """The client's report as the scripted clients sent it to the original server."""
    value = 13 | slot << 5 | 17 << 15 | damage << 20 | kind << 30 | part << 34
    value |= (slot if by is None else by) << 38 | 24 << 48 | 19 << 53
    return value.to_bytes(8, "little")
