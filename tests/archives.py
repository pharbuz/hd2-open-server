"""Write ``.dta`` archives, so that the tests need no files of the game."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from hd2server.gamefiles import dta


def write_archive(
    path: str | Path,
    files: Mapping[str, bytes],
    key1: int,
    key2: int,
) -> None:
    """Write an ``ISD0`` archive from ``{name: data}``.

    Produces archives readable by ``hd2server.gamefiles.dta.DtaArchive`` (round-trip). Unknown
    ``extra`` fields are zeroed, so the output is not guaranteed to be
    consumable by the original game.
    """
    entries = sorted(files.items())
    stream = Path(path).open("wb")
    try:
        stream.write(dta.MAGIC)
        # Header placeholder (16 bytes), overwritten at the end.
        stream.write(b"\x00" * dta._HEADER.size)

        offsets: list[tuple[str, int, int]] = []
        for name, data in entries:
            name_bytes = name.encode("latin-1")
            header = dta._FILE.pack(0, 0, 0, 0, len(data), 0, len(name_bytes), b"\x00" * 7)
            offset = stream.tell()
            stream.write(dta.crypt(header, key1, key2))
            stream.write(dta.crypt(name_bytes, key1, key2))
            data_offset = stream.tell()
            stream.write(data)
            offsets.append((name, offset, data_offset))

        content_offset = stream.tell()
        table = bytearray()
        for name, file_offset, _data_offset in offsets:
            table += dta._CONTENT.pack(0, file_offset, 0, name.encode("latin-1")[:16])
        stream.write(dta.crypt(bytes(table), key1, key2))

        header = dta._HEADER.pack(len(entries), content_offset, len(table), 0)
        stream.seek(4)
        stream.write(dta.crypt(header, key1, key2))
    finally:
        stream.close()
