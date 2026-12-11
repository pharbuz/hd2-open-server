"""Illusion Softworks ``.dta`` archive reader/writer (``ISD0`` format).

Format facts (each confirmed against the real HD2 files and the community
``DTAUnpacker`` reference — see ``docs/reverse-engineering.md``):

* 4-byte magic ``ISD0``.
* 16-byte header, XOR-obfuscated: ``num_files``, ``content_offset``,
  ``content_size``, ``extra`` (all little-endian ``u32``).
* Content table of ``num_files`` x 28 bytes, XOR-obfuscated:
  ``extra1``, ``file_offset``, ``extra2``, ``name_hint[16]``.
* Each file, at ``file_offset``: 32-byte header (``extra1..4``, ``file_size``,
  ``extra5``, ``name_len``, ``pad[7]``) + ``name_len`` obfuscated filename
  bytes + ``file_size`` raw data bytes (data is NOT obfuscated).

Obfuscation is symmetric XOR: 8-byte chunks become
``[dword0 ^ key2, dword1 ^ key1]``; trailing bytes XOR with ``key2`` then
``key1`` little-endian byte order. (Equivalent to the original
``~((~x) ^ key)`` since ``~(a ^ b) == ~a ^ b``.)
"""

from __future__ import annotations

import struct
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

MAGIC = b"ISD0"

_HEADER = struct.Struct("<4I")
_CONTENT = struct.Struct("<3I16s")
_FILE = struct.Struct("<6IB7s")


@dataclass(frozen=True)
class DtaEntry:
    """A single file inside a ``.dta`` archive."""

    name: str
    size: int
    data_offset: int


def crypt(data: bytes, key1: int, key2: int) -> bytes:
    """XOR-obfuscate (or de-obfuscate) ``data`` with the two 32-bit keys.

    Symmetric: applying it twice returns the original bytes.
    """
    out = bytearray(data)
    i = 0
    n = len(out)
    while i + 8 <= n:
        d0 = struct.unpack_from("<I", out, i)[0] ^ key2
        d1 = struct.unpack_from("<I", out, i + 4)[0] ^ key1
        struct.pack_into("<I", out, i, d0 & 0xFFFFFFFF)
        struct.pack_into("<I", out, i + 4, d1 & 0xFFFFFFFF)
        i += 8
    keys = key2.to_bytes(4, "little") + key1.to_bytes(4, "little")
    for j in range(n - i):
        out[i + j] ^= keys[j]
    return bytes(out)


class DtaArchive:
    """Read access to an ``ISD0`` archive, given the per-archive keys.

    The keys are hard-coded per game archive; see
    ``docs/reverse-engineering.md`` for the HD2 key table.
    """

    def __init__(self, stream: BinaryIO, key1: int, key2: int) -> None:
        self._stream = stream
        self._key1 = key1
        self._key2 = key2
        self._entries: dict[str, DtaEntry] = {}
        self._load_index()

    @classmethod
    def open(cls, path: str | Path, key1: int, key2: int) -> DtaArchive:
        """Open ``path`` as an archive. The returned handle closes the file on exit."""
        return cls(Path(path).open("rb"), key1, key2)

    def __enter__(self) -> DtaArchive:
        return self

    def __exit__(self, *exc: object) -> None:
        self._stream.close()

    def _load_index(self) -> None:
        stream = self._stream
        stream.seek(0)
        if stream.read(4) != MAGIC:
            raise ValueError("not an ISD0 archive (bad magic)")
        num_files, content_offset, content_size, _extra = _HEADER.unpack(
            crypt(stream.read(_HEADER.size), self._key1, self._key2)
        )
        stream.seek(content_offset)
        table = crypt(stream.read(content_size), self._key1, self._key2)
        for i in range(num_files):
            raw = table[i * _CONTENT.size : (i + 1) * _CONTENT.size]
            if len(raw) != _CONTENT.size:
                raise ValueError("truncated content table")
            _extra1, file_offset, _extra2, _hint = _CONTENT.unpack(raw)
            name, size, data_offset = self._read_file_entry(file_offset)
            self._entries[name] = DtaEntry(name=name, size=size, data_offset=data_offset)

    def _read_file_entry(self, file_offset: int) -> tuple[str, int, int]:
        stream = self._stream
        stream.seek(file_offset)
        header = crypt(stream.read(_FILE.size), self._key1, self._key2)
        if len(header) != _FILE.size:
            raise ValueError("truncated file header")
        file_size = _FILE.unpack(header)[4]
        name_len = header[24]
        name = crypt(stream.read(name_len), self._key1, self._key2)
        data_offset = file_offset + _FILE.size + name_len
        return name.decode("latin-1"), file_size, data_offset

    def names(self) -> list[str]:
        return sorted(self._entries)

    def read(self, name: str) -> bytes:
        """Return the raw bytes of ``name``."""
        entry = self._entries[name]
        self._stream.seek(entry.data_offset)
        return self._stream.read(entry.size)


def write_archive(
    path: str | Path,
    files: Mapping[str, bytes],
    key1: int,
    key2: int,
) -> None:
    """Write an ``ISD0`` archive from ``{name: data}``.

    Produces archives readable by :class:`DtaArchive` (round-trip). Unknown
    ``extra`` fields are zeroed, so the output is not guaranteed to be
    consumable by the original game — this helper exists for tests and tooling.
    """
    entries = sorted(files.items())
    stream = Path(path).open("wb")
    try:
        stream.write(MAGIC)
        # Header placeholder (16 bytes), overwritten at the end.
        stream.write(b"\x00" * _HEADER.size)

        offsets: list[tuple[str, int, int]] = []
        for name, data in entries:
            name_bytes = name.encode("latin-1")
            header = _FILE.pack(0, 0, 0, 0, len(data), 0, len(name_bytes), b"\x00" * 7)
            offset = stream.tell()
            stream.write(crypt(header, key1, key2))
            stream.write(crypt(name_bytes, key1, key2))
            data_offset = stream.tell()
            stream.write(data)
            offsets.append((name, offset, data_offset))

        content_offset = stream.tell()
        table = bytearray()
        for name, file_offset, _data_offset in offsets:
            table += _CONTENT.pack(0, file_offset, 0, name.encode("latin-1")[:16])
        stream.write(crypt(bytes(table), key1, key2))

        header = _HEADER.pack(len(entries), content_offset, len(table), 0)
        stream.seek(4)
        stream.write(crypt(header, key1, key2))
    finally:
        stream.close()
