"""Tests for the ``.dta`` (ISD0) archive reader/writer."""

from __future__ import annotations

import os

import pytest

from conftest import GAME_DIR
from hd2server.dta import DtaArchive, crypt, write_archive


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


@pytest.mark.skipif(not (GAME_DIR / "Others.DTA").exists(), reason="game dir not present")
def test_real_others_archive() -> None:
    key1, key2 = 0x65F7AB23, 0xEA85902A
    with DtaArchive.open(GAME_DIR / "Others.DTA", key1, key2) as archive:
        names = archive.names()
        assert "TABLES\\anim.sav" in names
        anim = archive.read("TABLES\\anim.sav")
        assert len(anim) > 0
        assert anim[:4] == b"\x00\x15\x00\x00"
