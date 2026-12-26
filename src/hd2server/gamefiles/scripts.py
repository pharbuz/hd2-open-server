"""The scripts of a map: which thing has which one, read from the game copy.

``mpscripts.dta`` names the script of each thing, a text in the folder ``scripts``. What such a text
says is read in ``script_language``.
"""

from __future__ import annotations

import re

from hd2server.gamefiles.game_map import MapModels
from hd2server.gamefiles.scene import CHUNK_HEADER, chunks, text

_COMMENT = re.compile(r"//.*|/\*.*?\*/", re.DOTALL)
_LINE_COMMENT = re.compile(r"//.*")
_INCLUDE = re.compile(r'(#include\s+"([^"\n]*)")', re.IGNORECASE)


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
            source = _read(models, folder, script)
            # Two scripts of Burgundy1 begin with the text of another file.
            for whole, other in _INCLUDE.findall(source):
                source = source.replace(whole, _read(models, folder, other))
        except FileNotFoundError:
            continue
        found[thing] = source
    return found


def _read(models: MapModels, folder: str, script: str) -> str:
    source = models.files.read(f"scripts\\{folder}\\{script}")
    return without_comments(source.decode("cp1250", "replace"))
