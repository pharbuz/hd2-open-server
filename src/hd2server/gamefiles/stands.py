"""Where everything is that a script of a map can name, and how long its spoken lines take.

A thing without a model is only a place, such as the sound of a bird; some of them are boxes that a
script asks about. Evidence: docs/reference/cooperative.md, "What the scripts ask and do".
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import product
from struct import iter_unpack

from hd2server.gamefiles.game_map import MapModels
from hd2server.gamefiles.scene import (
    CHUNK_HEADER,
    NAME,
    POSITION,
    SCALE,
    Node,
    Place,
    Vector,
    chunks,
    floats,
    rotate,
    scene_records,
)

_KIND, _CORNERS = 0x4011, 0x4050  # Of a place: what it is, and the corners of a box.
_SOUND, _BOX = 4, 6
_INNER = re.compile(r'"([^".]+\.[^"]+)"')  # A thing on the map and a node of its model.
_TABLE, _LENGTHS = "tables\\ingamesounds.def", 1050
# [CONFIRMED: static, 0x45D0C0] Milliseconds; and the seconds of a line that has no length.
_SHORTEST, NO_SPEECH_LENGTH = 100, 2.0
_AHEAD = 0.0, 0.0, 1.0
_NOT_TURNED = 0.0, 0.0, 0.0, 1.0


@dataclass(frozen=True, slots=True)
class Stand:
    name: str  # As it is written on the map; clients are told so.
    position: Vector
    box: tuple[Vector, Vector] | None = None  # The lowest and highest corner in map coordinates.
    is_sound: bool = False
    ahead: Vector = _AHEAD  # Where its front points, on the map; one metre long.

    def holds(self, position: Vector) -> bool:
        """Tell whether something is inside the box; not on its sides."""
        if self.box is None:
            return False
        low, high = self.box
        return all(a < x < b for a, x, b in zip(low, position, high, strict=True))


def load_stands(models: MapModels, placed: bytes, sources: Iterable[str]) -> dict[str, Stand]:
    """Return all things, and the parts of models that a script names, by names in lower case."""
    stands: dict[str, Stand] = {}
    for data in (placed, models.scenery, _sounds(models)):
        for fields in scene_records(data):
            if POSITION in fields:
                # The clients get the capitals of the file [CONFIRMED: experiment].
                name = fields.get(NAME, b"").split(b"\0")[0].decode("cp1250", "replace")
                stands.setdefault(name.lower(), _stand(models, name, fields))
    for node in models.scene.nodes:
        if node.name.lower() not in stands:
            stands[node.name.lower()] = _part(node.name, node, models.scene.places(node))
    for name in {name for source in sources for name in _INNER.findall(source)}:
        owner, _, part = name.lower().partition(".")
        thing = models.objects.get(owner)
        model = None if thing is None else models.model(thing.model)
        if thing is None or model is None:
            continue
        for node in model.nodes:
            if node.name.lower() == part:
                full = f"{stands[owner].name}.{node.name}"
                stands[name.lower()] = _part(full, node, [*model.places(node), thing.place])
    return stands


def _part(name: str, node: Node, places: list[Place]) -> Stand:
    box = None if node.box is None else _around(places, *node.box)
    ahead = _AHEAD
    for place in places:
        ahead = rotate(place.rotation, ahead)
    return Stand(name, _through(places, (0.0, 0.0, 0.0)), box, ahead=ahead)


def _sounds(models: MapModels) -> bytes:
    try:
        return models.files.read(f"{models.folder}\\sounds.bin")
    except FileNotFoundError:
        return b""


def _stand(models: MapModels, name: str, fields: dict[int, bytes]) -> Stand:
    x, y, z = floats(fields, POSITION, (0.0, 0.0, 0.0))
    kind = int.from_bytes(fields.get(_KIND, b""), "little")
    ahead = rotate(models.turned.get(name.lower(), _NOT_TURNED), _AHEAD)
    if kind != _BOX or _CORNERS not in fields:
        return Stand(name, (x, y, z), is_sound=kind == _SOUND, ahead=ahead)
    sx, sy, sz = floats(fields, SCALE, (1.0, 1.0, 1.0))
    a, b, c, d, e, f = floats(fields, _CORNERS, (0.0,) * 6)
    place = Place((x, y, z), models.turned[name.lower()], (sx, sy, sz))
    return Stand(name, (x, y, z), _around([place], (a, b, c), (d, e, f)), ahead=ahead)


def _through(places: Iterable[Place], point: Vector) -> Vector:
    for place in places:
        point = place.apply(point)
    return point


def _around(places: Iterable[Place], low: Vector, high: Vector) -> tuple[Vector, Vector]:
    """[CONFIRMED: static, 0x43F320] The box is not turned: it is what the turned one reaches."""
    places = list(places)
    (a, b, c), (d, e, f) = low, high
    corners = [_through(places, corner) for corner in product((a, d), (b, e), (c, f))]
    xs, ys, zs = zip(*corners, strict=True)
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def load_speech_lengths(models: MapModels) -> dict[int, float]:
    """Return the seconds of every spoken line by its number."""
    data = models.files.read(_TABLE)
    lengths = {}
    for number, start, end in chunks(data, CHUNK_HEADER, len(data)):
        if number == _LENGTHS:
            for line, milliseconds in iter_unpack("<II", data[start:end]):
                if milliseconds >= _SHORTEST:
                    lengths[line] = milliseconds / 1000
    return lengths
