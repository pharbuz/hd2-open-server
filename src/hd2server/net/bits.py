"""LSB-first bit streams, the form of every game-session message body."""

from __future__ import annotations


class BitWriter:
    """Append fields, lowest bit first."""

    def __init__(self) -> None:
        self.value = 0
        self.width = 0

    def add(self, value: int, width: int) -> None:
        if not 0 <= value < 1 << width:
            raise ValueError(f"{value} does not fit in {width} bits")
        self.value |= value << self.width
        self.width += width

    def text(self, raw: bytes) -> None:
        """Append a NUL-terminated string."""
        if b"\0" in raw:
            raise ValueError("text contains NUL")
        self.add(int.from_bytes(raw, "little"), 8 * len(raw) + 8)

    def to_bytes(self) -> bytes:
        return self.value.to_bytes((self.width + 7) // 8, "little")


class BitReader:
    """Take fields, lowest bit first; ``EOFError`` when the body is too short."""

    def __init__(self, body: bytes, offset: int = 0) -> None:
        self._value = int.from_bytes(body, "little") >> offset
        self.left = 8 * len(body) - offset

    def take(self, width: int) -> int:
        if width > self.left:
            raise EOFError
        field = self._value & ((1 << width) - 1)
        self._value >>= width
        self.left -= width
        return field
