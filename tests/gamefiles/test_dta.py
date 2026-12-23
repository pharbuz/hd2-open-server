"""Tests for the ``.dta`` (ISD0) archive reader."""

from __future__ import annotations

import os
import struct
from pathlib import Path

import pytest

from archives import write_archive
from conftest import GAME_DIR
from hd2server.gamefiles.dta import (
    BLOCK_SIZE,
    ISD0_KEYS,
    ISD1_KEYS,
    DtaArchive,
    DtaUnsupportedError,
    crypt,
    decompress_block,
)

type Block = tuple[int, bytes]  # block type, plain (still compressed) data


def _write_isd1(path: Path, files: dict[str, tuple[int, list[Block]]]) -> tuple[int, int]:
    """Write a synthetic ISD1 archive from ``{name: (size, blocks)}``."""
    keys = (0xA0A0A0A0, 0xA0A0A0A1)
    body, table = bytearray(), bytearray()
    for name, (size, blocks) in files.items():
        raw_name = name.encode("latin-1")
        header = struct.pack("<7IB3s", 0, 0x20, 0, 0, size, len(blocks), 0, len(raw_name), b"")
        table += struct.pack("<3I16s", 0, 24 + len(body), 0, raw_name[:16])
        body += crypt(header, *keys) + crypt(raw_name, *keys)
        # The high half of each size word is not part of the length.
        body += b"".join(struct.pack("<HH", len(data), 0xBEEF) for _, data in blocks)
        body += crypt(bytes(kind for kind, _ in blocks), *keys)
        body += b"".join(crypt(data, *keys) for _, data in blocks)
    head = struct.pack("<5I", len(files), 24 + len(body), len(table), 0, 0)
    path.write_bytes(b"ISD1" + crypt(head, *keys) + body + crypt(bytes(table), *keys))
    return keys


def test_crypt_is_symmetric() -> None:
    key1, key2 = 0x65F7AB23, 0xEA85902A
    data = bytes(range(256)) * 5  # multiple of 8 + remainder coverage via length
    for length in (0, 1, 7, 8, 9, 15, 16, 100):
        chunk = data[:length]
        assert crypt(crypt(chunk, key1, key2), key1, key2) == chunk


def test_crypt_chunk_layout() -> None:
    # First dword XORs key2, second dword XORs key1, within each 8-byte chunk.
    key1, key2 = 0x11223344, 0x55667788
    plain = bytes.fromhex("0102030405060708")
    out = crypt(plain, key1, key2)
    assert out[:4] == (0x04030201 ^ key2).to_bytes(4, "little")
    assert out[4:8] == (0x08070605 ^ key1).to_bytes(4, "little")


def test_roundtrip_archive(tmp_path: object) -> None:
    key1, key2 = 0xA1B2C3D4, 0x0F1E2D3C
    files = {
        "dir/alpha.bin": b"\x00\x01\x02\x03" * 10,
        "dir/beta.txt": b"hello, hidden & dangerous",
        "gamma": b"",
    }
    path = os.path.join(tmp_path, "test.dta")
    write_archive(path, files, key1, key2)
    with DtaArchive.open(path, key1, key2) as archive:
        assert archive.names() == sorted(files)
        for name, data in files.items():
            assert archive.read(name) == data


def test_bad_magic(tmp_path: object) -> None:
    path = os.path.join(tmp_path, "bad.dta")
    with open(path, "wb") as fh:
        fh.write(b"NOPE")
    with pytest.raises(ValueError, match="magic"):
        DtaArchive.open(path, 1, 2)
    Path(path).write_bytes(b"ISD0" + bytes(9))
    with pytest.raises(ValueError, match="truncated archive header"):
        DtaArchive.open(path, 1, 2)


@pytest.mark.skipif(not (GAME_DIR / "Others.DTA").exists(), reason="game dir not present")
def test_real_others_archive() -> None:
    with DtaArchive.open(GAME_DIR / "Others.DTA", *ISD0_KEYS["others.dta"]) as archive:
        names = archive.names()
        assert "TABLES\\anim.sav" in names
        anim = archive.read("TABLES\\anim.sav")
        assert len(anim) == 111624
        assert anim[8:16] == b"!dvereST"


def test_decompress_literals_and_back_reference() -> None:
    # Fourteen literals, one more literal, then offset 5 / length 3 copies "mrd".
    data = b"\x00\x01" + b"\r\ninteger mrd;\t" + b"\x00\x50"
    assert decompress_block(data, 18) == b"\r\ninteger mrd;\tmrd"


def test_decompress_overlapping_copy() -> None:
    assert decompress_block(b"\x40\x00A\x00\x17", 11) == b"A" * 11


def test_decompress_run_uses_twelve_bit_count() -> None:
    assert decompress_block(b"\x80\x00\x00\x00\x00z", 16) == b"z" * 16
    assert decompress_block(b"\x80\x00\x00\x04\x28\x00", 0x428 + 16) == bytes(0x428 + 16)


@pytest.mark.parametrize(
    ("data", "size"),
    [
        (b"", 1),
        (b"\x00", 1),
        (b"\x00\x00ab", 3),  # Input ends before the declared size.
        (b"\x80\x00\x00\x10", 3),  # Back-reference before the start.
        (b"\x80\x00\x00\x00\x00z", 15),  # Run overshoots the declared size.
        (b"\x00\x00abc", 2),  # Unconsumed input.
    ],
)
def test_decompress_rejects_malformed(data: bytes, size: int) -> None:
    with pytest.raises(ValueError, match="compressed block"):
        decompress_block(data, size)


def test_isd0_file_in_blocks(tmp_path: Path) -> None:
    """The shipped ISD0 archives keep a size and a type before every block."""
    keys = (0xA1B2C3D4, 0x0F1E2D3C)
    size = BLOCK_SIZE + 3
    zeros = b"\xff\x00" + b"\x00\x0f\xef\x00" * 8 + bytes(8)
    blocks = (b"\x01" + zeros, b"\x00end")
    data = b"".join(
        struct.pack("<HH", len(block), 0xBEEF) + crypt(block, *keys) for block in blocks
    )
    header = crypt(struct.pack("<6IB7s", 0, 0x20, 0, 0, size, 2, 7, b""), *keys)
    table = crypt(struct.pack("<3I16s", 0, 20 + 28, 0, b"big.bin"), *keys)
    body = header + crypt(b"big.bin", *keys) + data
    head = crypt(struct.pack("<4I", 1, 20, len(table), 0), *keys)
    path = tmp_path / "x.dta"
    path.write_bytes(b"ISD0" + head + table + body)
    with DtaArchive.open(path, *keys) as archive:
        assert archive.read("big.bin") == bytes(BLOCK_SIZE) + b"end"
    for lost in (2, 8):  # Inside the last block and before it.
        path.write_bytes(b"ISD0" + head + table + body[:-lost])
        with (
            DtaArchive.open(path, *keys) as archive,
            pytest.raises(ValueError, match="truncated data block"),
        ):
            archive.read("big.bin")


def test_isd1_archive(tmp_path: Path) -> None:
    path = tmp_path / "x.dta"
    zeros = b"\xff\x00" + b"\x00\x0f\xef\x00" * 8 + bytes(8)  # 8 runs of 4095 + 8 literals
    keys = _write_isd1(
        path,
        {
            "a.txt": (5, [(0, b"hello")]),
            "big.bin": (BLOCK_SIZE + 3, [(1, zeros), (0, b"end")]),
            "empty": (0, []),
            "empty-block": (0, [(1, b"")]),
            "voice.wav": (100, [(28, b"??")]),
        },
    )
    with DtaArchive.open(path, *keys) as archive:
        assert archive.names() == ["a.txt", "big.bin", "empty", "empty-block", "voice.wav"]
        assert archive.read("a.txt") == b"hello"
        assert archive.read("big.bin") == bytes(BLOCK_SIZE) + b"end"
        assert archive.read("empty") == archive.read("empty-block") == b""
        with pytest.raises(DtaUnsupportedError, match="block type 28"):
            archive.read("voice.wav")


@pytest.mark.parametrize(
    ("size", "blocks", "message"),
    [
        (BLOCK_SIZE + 1, [(0, b"x")], "block count"),
        (5, [(0, b"four")], "stored block"),
    ],
)
def test_isd1_rejects_inconsistent_sizes(
    tmp_path: Path, size: int, blocks: list[Block], message: str
) -> None:
    keys = _write_isd1(tmp_path / "x.dta", {"f": (size, blocks)})
    with pytest.raises(ValueError, match=message):
        with DtaArchive.open(tmp_path / "x.dta", *keys) as archive:
            archive.read("f")


@pytest.mark.skipif(not (GAME_DIR / "PatchX01.dta").exists(), reason="game dir not present")
def test_real_isd1_archives() -> None:
    with DtaArchive.open(GAME_DIR / "PatchX01.dta", *ISD1_KEYS["patchx01.dta"]) as archive:
        assert archive.names() == ["Tables\\items.sav"]
        patched = archive.read("Tables\\items.sav")
    with DtaArchive.open(
        GAME_DIR / "SabreSquadron.dta", *ISD1_KEYS["sabresquadron.dta"]
    ) as archive:
        base = archive.read("Tables\\items.sav")
        assert len(archive.names()) == 9736
    # The patch replaces the same table, so both decode to the same record layout.
    assert len(patched) == len(base) == 252_000
    assert patched[:8] == base[:8]
    with DtaArchive.open(GAME_DIR / "Patch.dta", *ISD1_KEYS["patch.dta"]) as archive:
        assert archive.read("GAMEDATA\\mpmaplist.txt").lstrip().startswith(b"<")


@pytest.mark.skipif(not (GAME_DIR / "Scripts.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize(
    ("archive_name", "count"), [("Scripts.dta", 3182), ("Sounds.dta", 4673), ("Maps_U.dta", 3229)]
)
def test_other_real_archives(archive_name: str, count: int) -> None:
    keys = ISD0_KEYS[archive_name.lower()]
    with DtaArchive.open(GAME_DIR / archive_name, *keys) as archive:
        names = archive.names()
        assert len(names) == count
        if archive_name == "Scripts.dta":
            script = next(name for name in names if name.lower().endswith("af1_mp_letadlo.scr"))
            assert b"MakeExplosion" in archive.read(script)
