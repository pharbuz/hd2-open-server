"""Illusion Softworks ``.dta`` archive reader (``ISD0``/``ISD1``) and ``ISD0`` writer.

``ISD0`` format facts (each confirmed against the real HD2 files and the community
``DTAUnpacker`` reference — see ``docs/reverse-engineering.md``):

* 4-byte magic ``ISD0``.
* 16-byte header, XOR-obfuscated: ``num_files``, ``content_offset``,
  ``content_size``, ``extra`` (all little-endian ``u32``).
* Content table of ``num_files`` x 28 bytes, XOR-obfuscated:
  ``extra1``, ``file_offset``, ``extra2``, ``name_hint[16]``.
* Each file, at ``file_offset``: 32-byte header (``extra1..4``, ``file_size``,
  ``extra5``, ``name_len``, ``pad[7]``) + ``name_len`` obfuscated filename
  bytes + the data. ``extra2`` is the ``flags`` field of ``ISD1``.
* All files in the shipped archives have the flag 0x20: their data are blocks of 32 KiB, each
  a ``u32`` (low 16 bits = stored size) and an obfuscated type byte with the block, the same
  types as in ``ISD1``. Without the flag the data are ``file_size`` raw bytes.

Obfuscation is symmetric XOR: 8-byte chunks become
``[dword0 ^ key2, dword1 ^ key1]``; trailing bytes XOR with ``key2`` then
``key1`` little-endian byte order. (Equivalent to the original
``~((~x) ^ key)`` since ``~(a ^ b) == ~a ^ b``.)

``ISD1`` keeps the obfuscation and content table but stores file data in blocks of
32 KiB (evidence: ``docs/reverse-engineering.md`` section 10.1):

* The archive header has a fifth ``u32``; the 32-byte file header is
  ``table_distance``, ``flags``, ``FILETIME`` (2 x ``u32``), ``file_size``,
  ``block_count``, ``extra``, ``name_len``, ``pad[3]``.
* After the name: ``block_count`` plain ``u32`` values (low 16 bits = stored size, high
  bits [UNKNOWN]), then ``block_count`` obfuscated block-type bytes, then the
  individually obfuscated blocks.
* Block type 0 is stored, 1 is LZSS with run-length tokens. Types 8..32 occur only in
  audio files; their codec is not decoded and reading them raises ``DtaUnsupportedError``.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

MAGIC = b"ISD0"
MAGIC_ISD1 = b"ISD1"
BLOCK_SIZE = 32768

# Per-archive (key1, key2). Those of the ISD0 archives are community knowledge, the others derived from the header arithmetic
# (content table = 28 bytes per file and ends at the end of the archive).
ISD0_KEYS = {
    "maps.dta": (0xF26527FA, 0xB438D0A5),
    "maps_u.dta": (0xF26520FA, 0xB038D1A1),
    "missions.dta": (0x22BCDA98, 0x7654A3F0),
    "models.dta": (0x10ACB252, 0x5D805259),
    "others.dta": (0x65F7AB23, 0xEA85902A),
    "scripts.dta": (0xCF761298, 0x0AB4E72D),
    "sounds.dta": (0x8D2965CA, 0x4FE85106),
}
ISD1_KEYS = {
    "langenglish.dta": (0xA0A0A0A0, 0xA0A0A0A0),
    "patch.dta": (0x10ACB252, 0x5D805270),
    "patchx01.dta": (0xA0A0A0A0, 0xA0A0A0A2),
    "sabresquadron.dta": (0xA0A0A0A0, 0xA0A0A0A1),
}

_HEADER = struct.Struct("<4I")
_CONTENT = struct.Struct("<3I16s")
_FILE = struct.Struct("<6IB7s")
_FILE_ISD1 = struct.Struct("<7IB3s")
_BLOCK_STORED = 0
_BLOCK_LZSS = 1
_IN_BLOCKS = 0x20  # Flag of a file stored in blocks.


class DtaUnsupportedError(ValueError):
    """Raised for block types whose codec is not known (compressed audio)."""


@dataclass(frozen=True)
class DtaEntry:
    """A single file inside a ``.dta`` archive."""

    name: str
    size: int
    data_offset: int
    block_sizes: tuple[int, ...] = ()  # ISD1 only
    block_types: bytes = b""  # ISD1 only
    inline_blocks: bool = False  # ISD0: every block carries its size and type.


def crypt(data: bytes, key1: int, key2: int) -> bytes:
    """XOR-obfuscate (or de-obfuscate) ``data`` with the two 32-bit keys.

    Symmetric: applying it twice returns the original bytes.
    """
    size = len(data)
    keys = (key2.to_bytes(4, "little") + key1.to_bytes(4, "little")) * (size // 8 + 1)
    mixed = int.from_bytes(data, "little") ^ int.from_bytes(keys[:size], "little")
    return mixed.to_bytes(size, "little")


def decompress_block(data: bytes, size: int) -> bytes:
    """Decompress one de-obfuscated ISD1 LZSS block to exactly ``size`` bytes.

    A big-endian ``u16`` announces the next 16 items, most significant bit first: 0 is a
    literal byte, 1 a token ``oooooooo oooollll``. A nonzero 12-bit offset copies ``l + 3``
    bytes from that far back; offset 0 repeats one byte ``(l << 8 | next) + 16`` times.
    """
    out = bytearray()
    pos = 0
    try:
        while len(out) < size:
            flags = data[pos] << 8 | data[pos + 1]
            pos += 2
            for bit in range(15, -1, -1):
                if len(out) >= size:
                    break
                if not flags >> bit & 1:
                    out.append(data[pos])
                    pos += 1
                    continue
                offset = data[pos] << 4 | data[pos + 1] >> 4
                length = data[pos + 1] & 0x0F
                pos += 2
                if offset == 0:
                    out += bytes((data[pos + 1],)) * ((length << 8 | data[pos]) + 16)
                    pos += 2
                    continue
                if offset > len(out):
                    raise ValueError("invalid back-reference in compressed block")
                length += 3
                start = len(out) - offset
                chunk = out[start : start + length]
                out += (chunk * (length // len(chunk) + 1))[:length]
    except IndexError:
        raise ValueError("truncated compressed block") from None
    if len(out) != size or pos != len(data):
        raise ValueError("compressed block does not match its declared size")
    return bytes(out)


class DtaArchive:
    """Read access to an ``ISD0`` or ``ISD1`` archive, given the per-archive keys.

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
        stream = Path(path).open("rb")
        try:
            return cls(stream, key1, key2)
        except BaseException:
            stream.close()
            raise

    def __enter__(self) -> DtaArchive:
        return self

    def __exit__(self, *exc: object) -> None:
        self._stream.close()

    def _load_index(self) -> None:
        stream = self._stream
        stream.seek(0)
        magic = stream.read(4)
        if magic not in (MAGIC, MAGIC_ISD1):
            raise ValueError("not an ISD0/ISD1 archive (bad magic)")
        read_entry = self._read_file_entry if magic == MAGIC else self._read_isd1_entry
        header = crypt(stream.read(_HEADER.size), self._key1, self._key2)
        if len(header) != _HEADER.size:
            raise ValueError("truncated archive header")
        num_files, content_offset, content_size, _extra = _HEADER.unpack(header)
        stream.seek(content_offset)
        table = crypt(stream.read(content_size), self._key1, self._key2)
        for i in range(num_files):
            raw = table[i * _CONTENT.size : (i + 1) * _CONTENT.size]
            if len(raw) != _CONTENT.size:
                raise ValueError("truncated content table")
            _extra1, file_offset, _extra2, _hint = _CONTENT.unpack(raw)
            entry = read_entry(file_offset)
            self._entries[entry.name] = entry

    def _read_file_entry(self, file_offset: int) -> DtaEntry:
        stream = self._stream
        stream.seek(file_offset)
        header = crypt(stream.read(_FILE.size), self._key1, self._key2)
        if len(header) != _FILE.size:
            raise ValueError("truncated file header")
        _, flags, _, _, file_size, *_ = _FILE.unpack(header)
        name_len = header[24]
        name = crypt(stream.read(name_len), self._key1, self._key2)
        data_offset = file_offset + _FILE.size + name_len
        return DtaEntry(
            name.decode("latin-1"), file_size, data_offset, inline_blocks=bool(flags & _IN_BLOCKS)
        )

    def _read_isd1_entry(self, file_offset: int) -> DtaEntry:
        stream = self._stream
        stream.seek(file_offset)
        raw = stream.read(_FILE_ISD1.size)
        if len(raw) != _FILE_ISD1.size:
            raise ValueError("truncated file header")
        fields = _FILE_ISD1.unpack(crypt(raw, self._key1, self._key2))
        file_size, block_count, name_len = fields[4], fields[5], fields[7]
        # Two empty files in Patch.dta carry a single zero-length block.
        if block_count != -(-file_size // BLOCK_SIZE) and (file_size, block_count) != (0, 1):
            raise ValueError("block count does not match the file size")
        name = crypt(stream.read(name_len), self._key1, self._key2)
        table = stream.read(4 * block_count)
        types = crypt(stream.read(block_count), self._key1, self._key2)
        if len(name) != name_len or len(table) != 4 * block_count or len(types) != block_count:
            raise ValueError("truncated block table")
        sizes = tuple(word & 0xFFFF for (word,) in struct.iter_unpack("<I", table))
        data_offset = file_offset + _FILE_ISD1.size + name_len + 5 * block_count
        return DtaEntry(name.decode("latin-1"), file_size, data_offset, sizes, types)

    def names(self) -> list[str]:
        return sorted(self._entries)

    def _blocks(self, entry: DtaEntry) -> Iterator[tuple[int, int, bytes]]:
        """Yield the stored size, the type and the de-obfuscated data of each block."""
        if entry.block_types:
            for size, block_type in zip(entry.block_sizes, entry.block_types, strict=True):
                yield size, block_type, crypt(self._stream.read(size), self._key1, self._key2)
            return
        for _ in range(-(-entry.size // BLOCK_SIZE)):
            size = int.from_bytes(self._stream.read(4), "little") & 0xFFFF
            block = crypt(self._stream.read(size), self._key1, self._key2)
            if not block:
                raise ValueError("truncated data block")
            yield size - 1, block[0], block[1:]

    def read(self, name: str) -> bytes:
        """Return the contents of ``name``.

        Raises ``DtaUnsupportedError`` for ISD1 audio stored with an unknown codec.
        """
        entry = self._entries[name]
        self._stream.seek(entry.data_offset)
        if not entry.block_types and not entry.inline_blocks:
            return self._stream.read(entry.size)
        out = bytearray()
        for stored_size, block_type, data in self._blocks(entry):
            size = min(BLOCK_SIZE, entry.size - len(out))
            if block_type not in (_BLOCK_STORED, _BLOCK_LZSS):
                raise DtaUnsupportedError(f"unsupported block type {block_type} in {name!r}")
            if len(data) != stored_size:
                raise ValueError("truncated data block")
            if block_type == _BLOCK_LZSS:
                data = decompress_block(data, size)
            elif stored_size != size:
                raise ValueError("stored block does not match its declared size")
            out += data
        return bytes(out)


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
