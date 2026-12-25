"""The shape of a map, read from the operator's own copy of the game.

Three files describe what stops a bullet (docs/reference/map-geometry.md):

* ``tree.klz``: the triangles and boxes of the map's collision model with their materials. A
  triangle names three vertices of a mesh, not their places;
* ``scene.4ds``: the map's model with those meshes and where they are;
* ``scene2.bin``: more objects on the map, each with the name of its own model.

``hdmaterials.def`` says how much power a shot loses by entering a material; -1 stops every shot.
Nothing of this is part of this project: without the game's files the server runs, but walls do
not stop bullets.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from math import floor, hypot, inf
from pathlib import Path
from struct import Struct, error, unpack_from
from typing import NamedTuple

from hd2server.gamefiles.dta import ISD0_KEYS, ISD1_KEYS, DtaArchive

Vector = tuple[float, float, float]
Quaternion = tuple[float, float, float, float]  # x, y, z, w

_EDGE = 0.001  # Metres; two triangles that a shot enters this close together share an edge.
_FARTHEST = 10_000.0  # Metres; the largest map is far smaller.
_ON_PLANE = 0.05  # Metres; stored planes and vertices agree within 0.02.
_GLOW = 6  # The kind of a visual node that is only a lamp's glow.
_DUMMY = 6  # The kind of a node that is only a box.
_CELL = 6.0  # Metres; the side of the cells in which triangles and boxes are looked up.
# The patch comes before the files that it replaces. The archive of Sabre Squadron has no other
# files of Africa1, and the same costs for all 98 materials of the base game.
_ARCHIVES = ("patch.dta", "missions.dta", "models.dta", "others.dta", "scripts.dta")
# The program of Sabre Squadron looks here first; its patch has only a table of items.
_SABRE_ARCHIVES = ("patchx01.dta", "sabresquadron.dta")


@contextmanager
def damage_reported(place: str) -> Iterator[None]:
    """Turn whatever a damaged map file causes into a ``ValueError`` that names the place."""
    try:
        yield
    except (error, LookupError, ArithmeticError, RecursionError) as problem:
        raise ValueError(f"invalid map files in {place}: {problem}") from problem


class GameFiles:
    """Files of the game copy, by their name inside the archives."""

    def __init__(self, directory: Path, *, sabre: bool = False) -> None:
        """Open the archives of the base game, with ``sabre`` also those of Sabre Squadron."""
        wanted = (*_SABRE_ARCHIVES, *_ARCHIVES) if sabre else _ARCHIVES
        present = {path.name.lower(): path for path in directory.iterdir()}
        for name in _SABRE_ARCHIVES if sabre else ():
            if name not in present:
                raise FileNotFoundError(f"no {name} in {directory}")
        keys = ISD0_KEYS | ISD1_KEYS
        self._archives = [
            DtaArchive.open(present[name], *keys[name]) for name in wanted if name in present
        ]
        self._names = [{name.lower(): name for name in a.names()} for a in self._archives]

    def __enter__(self) -> GameFiles:
        return self

    def __exit__(self, *exc: object) -> None:
        for archive in self._archives:
            archive.__exit__(*exc)

    def read(self, name: str) -> bytes:
        for archive, names in zip(self._archives, self._names, strict=True):
            if name.lower() in names:
                return archive.read(names[name.lower()])
        raise FileNotFoundError(name)


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.at = 0

    def skip(self, size: int) -> None:
        self.at += size

    def number(self, layout: str) -> int:
        return int(self.values(layout)[0])

    def values(self, layout: str) -> tuple[float, ...]:
        packed = Struct("<" + layout)
        found = packed.unpack_from(self.data, self.at)
        self.at += packed.size
        return found

    def text(self) -> str:
        size = self.number("B")
        self.at += size
        return self.data[self.at - size : self.at].decode("cp1250", "replace")


def rotate(q: Quaternion, v: Vector) -> Vector:
    x, y, z, w = q
    a, b, c = 2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])
    return (
        v[0] + w * a + y * c - z * b,
        v[1] + w * b + z * a - x * c,
        v[2] + w * c + x * b - y * a,
    )


@dataclass(frozen=True, slots=True)
class Place:
    """Where something is: a step from its own coordinates to its parent's."""

    position: Vector
    rotation: Quaternion
    scale: Vector

    def apply(self, point: Vector) -> Vector:
        scaled = (point[0] * self.scale[0], point[1] * self.scale[1], point[2] * self.scale[2])
        turned = rotate(self.rotation, scaled)
        return (
            turned[0] + self.position[0],
            turned[1] + self.position[1],
            turned[2] + self.position[2],
        )

    def undo(self, point: Vector) -> Vector:
        """Go back from the parent's coordinates; ``apply`` the other way round."""
        x, y, z, w = self.rotation
        moved = (
            point[0] - self.position[0],
            point[1] - self.position[1],
            point[2] - self.position[2],
        )
        back = rotate((-x, -y, -z, w), moved)
        return (back[0] / self.scale[0], back[1] / self.scale[1], back[2] / self.scale[2])


@dataclass(frozen=True, slots=True)
class Node:
    name: str
    parent: int  # Counted from 1; 0 is none.
    place: Place
    vertices: Sequence[Vector]
    is_glow: bool = False  # A lamp's glow, which has no vertices.
    properties: str = ""  # Settings that the makers of the map wrote as text.
    box: tuple[Vector, Vector] | None = None  # The corners of a node that is only a box.
    faces: Sequence[tuple[int, int, int]] = ()  # Numbers of vertices, only if they were asked for.
    # The corners around the shape in all its levels of detail; the coarse ones can be larger.
    bounds: tuple[Vector, Vector] | None = None


def stored_quaternion(w: float, x: float, y: float, z: float) -> Quaternion:
    """Return the rotation in the direction that ``rotate`` expects; the files store its inverse."""
    return (-x, -y, -z, w)


class Model:
    """The nodes of a ``.4ds`` model, version 41, with the vertices of their finest meshes."""

    def __init__(self, data: bytes, *, with_faces: bool = False) -> None:
        self._with_faces = with_faces
        reader = _Reader(data)
        if data[:4] != b"4DS\0" or unpack_from("<H", data, 4)[0] != 41:
            raise ValueError("not a version 41 4DS model")
        reader.skip(14)
        for _ in range(reader.number("H")):
            self._skip_material(reader)
        self.nodes: list[Node] = []
        for _ in range(reader.number("H")):
            self.nodes.append(self._node(reader))

    @staticmethod
    def _skip_material(reader: _Reader) -> None:
        flags = reader.number("I") >> 16
        reader.skip(72)  # Colours, gloss and opacity.
        if flags & 0x8:
            reader.skip(4)
            reader.text()
        if reader.text() and flags & 0x4000 and not flags & 0x100:
            reader.text()
        if flags & 0x600:
            reader.skip(18)

    def _node(self, reader: _Reader) -> Node:
        kind = reader.number("B")
        visual = int(reader.values("3B")[0]) if kind == 1 else None
        parent = reader.number("H")
        if parent > len(self.nodes):
            raise ValueError("a node comes before its parent")
        x, y, z, qx, qy, qz, qw, sx, sy, sz, _ = reader.values("11f")
        reader.skip(1)
        name = reader.text()
        properties = reader.text()
        vertices: Sequence[Vector] = ()
        faces: Sequence[tuple[int, int, int]] = ()
        box, bounds = None, None
        if visual == _GLOW:
            for _ in range(reader.number("B")):
                reader.skip(10)
        elif visual is not None:
            vertices, faces, bounds = self._visual(reader, visual)
        elif kind == _DUMMY:
            a, b, c, _, d, e, f, _ = reader.values("8f")
            box = (a, b, c), (d, e, f)
        else:
            self._skip_other(reader, kind)
        place = Place((x, y, z), stored_quaternion(qw, qx, qy, qz), (sx, sy, sz))
        return Node(name, parent, place, vertices, visual == _GLOW, properties, box, faces, bounds)

    def _visual(
        self, reader: _Reader, visual: int
    ) -> tuple[Sequence[Vector], Sequence[tuple[int, int, int]], tuple[Vector, Vector] | None]:
        vertices: Sequence[Vector] = ()
        corners: Sequence[tuple[int, int, int]] = ()
        bounds, levels = None, 0
        if visual <= 5:
            vertices, corners, bounds, levels = self._mesh(reader)
        if visual in (2, 3):  # Bones.
            bones = reader.number("B")
            reader.skip(32 + bones + 96 * bones)
            for _ in range(levels):
                reader.skip(2 * reader.number("I"))
        if visual in (3, 5) and (targets := reader.number("B")):
            channels, levels = (int(value) for value in reader.values("2B"))
            for _ in range(channels * levels):
                if count := reader.number("H"):
                    reader.skip(24 * count * targets)
                    if reader.number("B"):
                        reader.skip(2 * count)
            reader.skip(48)
        if visual == 4:
            reader.skip(5)
        elif visual in (7, 9):
            reader.skip(4 if visual == 7 else 5)
        elif visual == 8:
            reader.skip(132)
            points, faces = (int(value) for value in reader.values("2I"))
            reader.skip(16 * points + 6 * faces)
        elif visual > 9:
            raise ValueError(f"unknown visual node {visual}")
        return vertices, corners, bounds

    def _mesh(
        self, reader: _Reader
    ) -> tuple[Sequence[Vector], Sequence[tuple[int, int, int]], tuple[Vector, Vector] | None, int]:
        if instance := reader.number("H"):  # The same mesh as an earlier node.
            node = self.nodes[instance - 1]
            return node.vertices, node.faces, node.bounds, 0
        finest: Sequence[Vector] = ()
        lows: list[Vector] = []
        highs: list[Vector] = []
        faces: list[tuple[int, int, int]] = []
        levels = reader.number("B")
        for level in range(levels):
            reader.skip(4)
            extra, count = reader.number("I"), reader.number("H")
            points = [unpack_from("<3f", reader.data, reader.at + 32 * n) for n in range(count)]
            if level == 0:
                finest = points
            if points:
                xs, ys, zs = zip(*points, strict=True)
                lows.append((min(xs), min(ys), min(zs)))
                highs.append((max(xs), max(ys), max(zs)))
            reader.skip((32 + 4 * extra) * count)
            for _ in range(reader.number("B")):
                corners = reader.number("H")
                if level == 0 and self._with_faces:
                    faces += [
                        unpack_from("<3H", reader.data, reader.at + 6 * n) for n in range(corners)
                    ]
                reader.skip(6 * corners + 2)
        if not lows:
            return finest, faces, None, levels
        low, high = zip(*lows, strict=True), zip(*highs, strict=True)
        (a, b, c), (d, e, f) = map(min, low), map(max, high)
        return finest, faces, ((a, b, c), (d, e, f)), levels

    @staticmethod
    def _skip_other(reader: _Reader, kind: int) -> None:
        fixed = {2: 84, 10: 4}  # Light, joint.
        if kind in fixed:
            reader.skip(fixed[kind])
        elif kind == 5:  # Sector.
            reader.skip(8)
            points, faces = (int(value) for value in reader.values("2I"))
            reader.skip(32 + 16 * points + 6 * faces)
            for _ in range(reader.number("B")):
                reader.skip(16 * reader.number("B") + 32)
        elif kind == 7:  # Target.
            reader.skip(2)
            reader.skip(2 * reader.number("B"))
        elif kind == 12:  # Occluder.
            points, faces = (int(value) for value in reader.values("2I"))
            reader.skip(16 * points + 6 * faces)
        else:
            raise ValueError(f"unknown node type {kind}")

    def places(self, node: Node) -> list[Place]:
        """Return the steps from the node's coordinates to the model's."""
        found = [node.place]
        while node.parent:
            node = self.nodes[node.parent - 1]
            found.append(node.place)
        return found


@dataclass(frozen=True, slots=True)
class SceneObject:
    model: str
    place: Place
    parent: str


def chunks(data: bytes, start: int, end: int) -> Iterator[tuple[int, int, int]]:
    """Yield the number, the start and the end of each chunk in a part of a scene file."""
    while start < end:
        number, size = unpack_from("<HI", data, start)
        if size < CHUNK_HEADER or start + size > end:
            raise ValueError("invalid scene chunk")
        yield number, start + CHUNK_HEADER, start + size
        start += size


CHUNK_HEADER = 6  # Bytes; also the size of the header of the whole file.
_SCENE, _OBJECT, NAME, POSITION, _ROTATION, SCALE, _PARENT, _MODEL = (
    *(0x4000, 0x4010, 0x0010, 0x002C, 0x0022, 0x002D, 0x4020, 0x2012),
)


def scene_records(data: bytes) -> Iterator[dict[int, bytes]]:
    """Yield the fields of every object in ``scene2.bin`` or ``actors.bin``."""
    for number, start, end in chunks(data, CHUNK_HEADER, len(data)):
        if number == _SCENE:
            for kind, first, last in chunks(data, start, end):
                if kind == _OBJECT:
                    yield {n: data[a:b] for n, a, b in chunks(data, first, last)}


def _node_rotations(scene: Model) -> dict[str, Quaternion]:
    """Return how the nodes of the map's model are turned on the map, by name."""
    turned: dict[str, Quaternion] = {}
    for node in scene.nodes:
        rotation = node.place.rotation
        for place in scene.places(node)[1:]:
            rotation = _combined(place.rotation, rotation)
        turned.setdefault(node.name.lower(), rotation)
    return turned


def _node_scales(scene: Model) -> dict[str, Vector]:
    """Return how the nodes of the map's model are stretched on the map, by name."""
    stretched: dict[str, Vector] = {}
    for node in scene.nodes:
        scale, rotation = node.place.scale, node.place.rotation
        for place in scene.places(node)[1:]:
            scale = _scaled(place.scale, rotation, scale)
            rotation = _combined(place.rotation, rotation)
        stretched.setdefault(node.name.lower(), scale)
    return stretched


def read_scene(
    data: bytes, turned: dict[str, Quaternion], stretched: dict[str, Vector]
) -> dict[str, SceneObject]:
    """Return the objects of ``scene2.bin`` or ``actors.bin`` that have a model of their own.

    ``turned`` holds the rotations of what may be a parent and ``stretched`` the scales; all
    objects are added to them.
    """
    found: dict[str, SceneObject] = {}
    for fields in scene_records(data):
        name = text(fields.get(NAME, b""))
        x, y, z = floats(fields, POSITION, (0.0, 0.0, 0.0))
        w, qx, qy, qz = floats(fields, _ROTATION, (1.0, 0.0, 0.0, 0.0))
        scale = floats(fields, SCALE, (1.0, 1.0, 1.0))
        rotation = stored_quaternion(w, qx, qy, qz)
        parent = parent_of(fields)
        around = stretched.get(parent, (1.0, 1.0, 1.0))
        sx, sy, sz = _scaled(around, rotation, (scale[0], scale[1], scale[2]))
        if (above := turned.get(parent)) is not None:
            rotation = _combined(above, rotation)
        if _ROTATION in fields or name not in turned:
            turned[name] = rotation  # Otherwise it only adds to a node of the map's model.
        if SCALE in fields or name not in stretched:
            stretched[name] = sx, sy, sz
        if model := fields.get(_MODEL):
            place = Place((x, y, z), rotation, (sx, sy, sz))
            found.setdefault(name, SceneObject(text(model), place, parent))
    return found


def text(raw: bytes) -> str:
    return raw.split(b"\0")[0].decode("cp1250", "replace").lower()


def parent_of(fields: dict[int, bytes]) -> str:
    """Return the name of the object that an object of the scene belongs to."""
    return text(fields.get(_PARENT, b"")[CHUNK_HEADER:])


def floats(fields: dict[int, bytes], number: int, default: tuple[float, ...]) -> tuple[float, ...]:
    raw = fields.get(number)
    return default if raw is None else unpack_from(f"<{len(default)}f", raw)


def _scaled(outer: Vector, rotation: Quaternion, inner: Vector) -> Vector:
    """Return the scale along an object's own axes with that of its parent.

    A parent that is stretched along one axis would also bend what stands at an angle in it. That
    is left out.
    """
    if outer == (1.0, 1.0, 1.0):
        return inner
    x, y, z, w = rotation
    back = -x, -y, -z, w
    ax, ay, az = (
        rotate(back, (outer[0] * a, outer[1] * b, outer[2] * c))[axis]
        for axis, (a, b, c) in enumerate(
            rotate(rotation, one) for one in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        )
    )
    return ax * inner[0], ay * inner[1], az * inner[2]


def _combined(outer: Quaternion, inner: Quaternion) -> Quaternion:
    a, b, c, d = outer
    x, y, z, w = inner
    return (
        d * x + a * w + b * z - c * y,
        d * y - a * z + b * w + c * x,
        d * z + a * y - b * x + c * w,
        d * w - a * x - b * y - c * z,
    )


class _Triangle(NamedTuple):
    corner: Vector
    edge1: Vector
    edge2: Vector
    normal: Vector  # Points into the solid thing.
    two_sided: bool
    cost: float  # Power that a shot loses by entering; inf stops it.
    solid: int  # Which object.


class _Box(NamedTuple):
    inverse: tuple[float, ...]  # A 4 x 4 matrix for row vectors.
    low: Vector
    high: Vector
    cost: float


class Surface(NamedTuple):
    distance: float  # Metres along the ray.
    normal: Vector  # Of length one, against the ray.


@dataclass(slots=True)
class GameMap:
    """The solid things of a map."""

    triangles: list[_Triangle] = field(default_factory=list)
    boxes: list[_Box] = field(default_factory=list)
    lost: int = 0  # Triangles whose vertices were not found.
    _cells: dict[tuple[int, int], list[_Triangle | _Box]] = field(default_factory=dict)

    def add(self, thing: _Triangle | _Box, corners: Sequence[Vector]) -> None:
        if isinstance(thing, _Box):
            self.boxes.append(thing)
        else:
            self.triangles.append(thing)
        # Also refuses NaN. Damaged files must not fill the memory with cells.
        if not all(abs(value) < _FARTHEST for corner in corners for value in corner):
            raise ValueError("a part of the map is out of bounds")
        xs = [corner[0] for corner in corners]
        zs = [corner[2] for corner in corners]
        for x in range(floor(min(xs) / _CELL), floor(max(xs) / _CELL) + 1):
            for z in range(floor(min(zs) / _CELL), floor(max(zs) / _CELL) + 1):
                self._cells.setdefault((x, z), []).append(thing)

    def add_box(self, places: Sequence[Place], low: Vector, high: Vector) -> None:
        """Add a box in the coordinates of a node, from which the places lead to the map."""
        rows = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (0.0, 0.0, 0.0)]
        corners = [
            (x, y, z)
            for x in (low[0], high[0])
            for y in (low[1], high[1])
            for z in (low[2], high[2])
        ]
        for place in places:
            corners = [place.apply(corner) for corner in corners]
        for place in reversed(places):
            rows = [place.undo(row) for row in rows]
        turned = (value for row in rows[:3] for value in (*_minus(row, rows[3]), 0.0))
        self.add(_Box((*turned, *rows[3], 1.0), low, high, 0.0), corners)

    def add_face(self, corners: tuple[Vector, Vector, Vector]) -> None:
        """Add a triangle with two sides."""
        edges = _minus(corners[1], corners[0]), _minus(corners[2], corners[0])
        self.add(_Triangle(corners[0], *edges, _cross(*edges), True, 0.0, 0), corners)

    def power_lost(self, origin: Vector, direction: Vector, length: float) -> float:
        """Return what a shot loses on its way, ``inf`` when something stops it.

        It pays when it enters a thing, however thick that is, and nothing when it leaves one or
        starts inside [CONFIRMED: experiment].
        """
        lost = 0.0
        seen: set[int] = set()
        entered: list[tuple[int, float]] = []
        for cell in self._way(origin, direction, length):
            for thing in self._cells.get(cell, ()):
                if id(thing) in seen:
                    continue
                seen.add(id(thing))
                if isinstance(thing, _Box):
                    if _enters_box(thing, origin, direction, length) is not None:
                        lost += thing.cost
                elif (distance := _enters_triangle(thing, origin, direction, length)) is not None:
                    # A shot through the common edge of two triangles enters once.
                    if not any(
                        solid == thing.solid and abs(distance - other) < _EDGE
                        for solid, other in entered
                    ):
                        lost += thing.cost
                    entered.append((thing.solid, distance))
        return lost

    def first_surface(self, origin: Vector, direction: Vector, length: float) -> Surface | None:
        """Return the nearest surface that a flying thing meets from outside."""
        nearest: Surface | None = None
        for cell in self._way(origin, direction, length):
            for thing in self._cells.get(cell, ()):
                if isinstance(thing, _Box):
                    entry = _enters_box(thing, origin, direction, length)
                    if entry is None or (nearest and nearest.distance <= entry[0]):
                        continue
                    x, y, z = (thing.inverse[4 * n + entry[1]] for n in range(3))
                    nearest = Surface(entry[0], _against(direction, (x, y, z)))
                else:
                    distance = _enters_triangle(thing, origin, direction, length)
                    if distance is not None and not (nearest and nearest.distance <= distance):
                        nearest = Surface(distance, _against(direction, thing.normal))
        return nearest

    @staticmethod
    def _way(origin: Vector, direction: Vector, length: float) -> Iterator[tuple[int, int]]:
        """Yield the cells under a ray in order."""
        x, z = floor(origin[0] / _CELL), floor(origin[2] / _CELL)
        steps, nexts, gaps = [0, 0], [inf, inf], [inf, inf]
        for n, (start, way, cell) in enumerate(
            ((origin[0], direction[0], x), (origin[2], direction[2], z))
        ):
            if abs(way) > 1e-9:
                steps[n] = 1 if way > 0 else -1
                nexts[n] = ((cell + (way > 0)) * _CELL - start) / way
                gaps[n] = _CELL / abs(way)
        while True:
            yield x, z
            if min(nexts) > length:
                return
            if nexts[0] < nexts[1]:
                x += steps[0]
                nexts[0] += gaps[0]
            else:
                z += steps[1]
                nexts[1] += gaps[1]


def _dot(a: Vector, b: Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vector, b: Vector) -> Vector:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _minus(a: Vector, b: Vector) -> Vector:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _against(direction: Vector, normal: Vector) -> Vector:
    size = hypot(*normal) * (-1 if _dot(direction, normal) > 0 else 1)
    return (normal[0] / size, normal[1] / size, normal[2] / size)


def crossing(corners: tuple[Vector, Vector, Vector], origin: Vector, direction: Vector) -> float:
    """Return the distance at which a ray meets a triangle from any side; ``inf``: never."""
    corner = corners[0]
    edge1, edge2 = _minus(corners[1], corner), _minus(corners[2], corner)
    triangle = _Triangle(corner, edge1, edge2, corner, two_sided=True, cost=0.0, solid=0)
    distance = _enters_triangle(triangle, origin, direction, inf)
    return inf if distance is None else distance


def _enters_triangle(
    it: _Triangle, origin: Vector, direction: Vector, length: float
) -> float | None:
    if not it.two_sided and _dot(direction, it.normal) <= 0:
        return None
    p = _cross(direction, it.edge2)
    det = _dot(it.edge1, p)
    if abs(det) < 1e-12:
        return None
    t = _minus(origin, it.corner)
    u = _dot(t, p) / det
    if not 0 <= u <= 1:
        return None
    q = _cross(t, it.edge1)
    v = _dot(direction, q) / det
    distance = _dot(it.edge2, q) / det
    if v < 0 or u + v > 1 or not 0 <= distance <= length:
        return None
    return distance


def _enters_box(
    it: _Box, origin: Vector, direction: Vector, length: float
) -> tuple[float, int] | None:
    """Return the distance to the box and the axis of the side where the ray enters."""
    m = it.inverse
    near, far, side = -inf, inf, 0
    for axis in range(3):
        start = sum(origin[n] * m[4 * n + axis] for n in range(3)) + m[12 + axis]
        way = sum(direction[n] * m[4 * n + axis] for n in range(3))
        if abs(way) < 1e-9:
            if not it.low[axis] <= start <= it.high[axis]:
                return None
            continue
        ends = sorted(((it.low[axis] - start) / way, (it.high[axis] - start) / way))
        if ends[0] > near:
            near, side = ends[0], axis
        far = min(far, ends[1])
    return (near, side) if 0 <= near <= min(far, length) else None


_COLLISION_VERSION = 0x00010005
_TWO_SIDED = 4  # Flag of a triangle, such as the canvas of a tent.
_FACE = Struct("<4B6H4f")
_BOX_SIZE, _TURNED_BOX_SIZE, _OTHER_SIZE = 192, 160, 32


class MapModels:
    """The models of a map; also finds the vertices of the meshes that ``tree.klz`` names."""

    def __init__(self, files: GameFiles, directory: str) -> None:
        self.files = files
        self.folder = f"missions\\{directory}"
        with damage_reported(self.folder):
            self.scene = Model(files.read(f"{self.folder}\\scene.4ds"))
            self.scenery = files.read(f"{self.folder}\\scene2.bin")
            self.turned = _node_rotations(self.scene)
            self.stretched = _node_scales(self.scene)
            self.objects = read_scene(self.scenery, self.turned, self.stretched)
        self._models: dict[str, Model | None] = {}
        self._known: dict[str, list[list[Vector]]] = {}

    def named(self, name: str) -> list[list[Vector]]:
        """Return the vertices, on the map, of every mesh with this name."""
        name = name.lower()
        if name not in self._known:
            self._known[name] = list(self._find(name))
        return self._known[name]

    def _find(self, name: str) -> Iterator[list[Vector]]:
        yield from self._in(self.scene, name, None)
        owner, _, part = name.partition(".")
        if part and (thing := self.objects.get(owner)):
            model = self.model(thing.model)
            if model is not None:
                yield from self._in(model, part, thing.place)

    @staticmethod
    def _in(model: Model, name: str, outer: Place | None) -> Iterator[list[Vector]]:
        for node in model.nodes:
            if node.name.lower() == name and node.vertices:
                points = list(node.vertices)
                for place in (*model.places(node), *((outer,) if outer else ())):
                    points = [place.apply(point) for point in points]
                yield points

    def model(self, name: str) -> Model | None:
        """Return a model by its name, or None if the game copy does not have it."""
        if name not in self._models:
            try:
                self._models[name] = Model(self.files.read(f"models\\{name}.4ds"))
            except FileNotFoundError:
                self._models[name] = None
        return self._models[name]

    def with_faces(self, name: str) -> Model | None:
        """Return a model with the triangles of its meshes, which are not kept."""
        try:
            return Model(self.files.read(f"models\\{name}.4ds"), with_faces=True)
        except FileNotFoundError:
            return None


def load_map(models: MapModels) -> GameMap:
    """Read the collision model of a map."""
    with damage_reported(models.folder):
        costs = read_costs(models.files.read("tables\\hdmaterials.def"))
        return _read_map(models.files.read(f"{models.folder}\\tree.klz"), models, costs)


def _read_map(data: bytes, meshes: MapModels, costs: Sequence[float]) -> GameMap:
    magic, version, grid, count = unpack_from("<4s3I", data)
    if magic != b"GifC" or version != _COLLISION_VERSION:
        raise ValueError("not a collision file of this game")
    names = []
    for offset in unpack_from(f"<{count}I", data, 24):
        end = data.index(b"\0", offset + 4)
        names.append(data[offset + 4 : end].decode("cp1250", "replace"))
    columns, rows = unpack_from("<2I", data, grid + 24)
    (layers,) = unpack_from("<I", data, grid + 48)
    faces, boxes, plain, _spheres, turned, cylinders = unpack_from("<12I", data, grid + 72)[::2]
    at = grid + 164 + 4 * (columns + rows + layers + 3) + 16
    game_map = GameMap()
    for number in range(faces):
        _read_face(game_map, data, at + 32 * number, names, meshes, costs)
    at += _OTHER_SIZE * (faces + plain)
    for number in range(boxes):
        _read_box(game_map, data, at + _BOX_SIZE * number, costs, extents=(32, 48), matrices=64)
    at += _BOX_SIZE * boxes + _OTHER_SIZE * cylinders
    for number in range(turned):
        start = at + _TURNED_BOX_SIZE * number
        _read_box(game_map, data, start, costs, extents=(8, 20), matrices=32)
    return game_map


def _read_face(
    game_map: GameMap,
    data: bytes,
    at: int,
    names: Sequence[str],
    meshes: MapModels,
    costs: Sequence[float],
) -> None:
    _, _, flags, material, *links, a, b, c, d = _FACE.unpack_from(data, at)
    link = links[1]
    normal = (a, b, c)
    for vertices in meshes.named(names[link]):
        if max(links[::2]) >= len(vertices):
            continue
        corners = [vertices[index] for index in links[::2]]
        if all(abs(_dot(normal, corner) + d) < _ON_PLANE for corner in corners):
            first, second, third = corners
            edges = _minus(second, first), _minus(third, first)
            two_sided = bool(flags & _TWO_SIDED)
            triangle = _Triangle(first, *edges, normal, two_sided, costs[material], link)
            game_map.add(triangle, corners)
            return
    game_map.lost += 1


def _read_box(
    game_map: GameMap,
    data: bytes,
    at: int,
    costs: Sequence[float],
    *,
    extents: tuple[int, int],
    matrices: int,
) -> None:
    material = data[at + 3]
    low, high = (unpack_from("<3f", data, at + offset) for offset in extents)
    matrix = unpack_from("<16f", data, at + matrices)
    inverse = unpack_from("<16f", data, at + matrices + 64)
    corners = []
    for x in (low[0], high[0]):
        for y in (low[1], high[1]):
            for z in (low[2], high[2]):
                px, py, pz = (
                    x * matrix[n] + y * matrix[4 + n] + z * matrix[8 + n] + matrix[12 + n]
                    for n in range(3)
                )
                corners.append((px, py, pz))
    game_map.add(_Box(inverse, low, high, costs[material]), corners)


MATERIAL_SIZE, _MATERIAL_COST = 256, 44


def read_costs(data: bytes) -> tuple[float, ...]:
    """Return the power that each material of ``hdmaterials.def`` takes, by its number."""
    costs = (
        unpack_from("<i", data, at + _MATERIAL_COST)[0]
        for at in range(0, len(data) - MATERIAL_SIZE + 1, MATERIAL_SIZE)
    )
    return tuple(inf if cost < 0 else float(cost) for cost in costs)
