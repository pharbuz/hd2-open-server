"""Models and the things of a map: ``*.4ds``, ``scene2.bin`` and what is built like them.

Where every node of a model and every thing on the map stands (docs/reference/map-geometry.md).
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from struct import Struct, unpack_from

Vector = tuple[float, float, float]
Quaternion = tuple[float, float, float, float]  # x, y, z, w

_GLOW = 6  # The kind of a visual node that is only a lamp's glow.
_DUMMY = 6  # The kind of a node that is only a box.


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


def node_rotations(scene: Model) -> dict[str, Quaternion]:
    """Return how the nodes of the map's model are turned on the map, by name."""
    turned: dict[str, Quaternion] = {}
    for node in scene.nodes:
        rotation = node.place.rotation
        for place in scene.places(node)[1:]:
            rotation = combined(place.rotation, rotation)
        turned.setdefault(node.name.lower(), rotation)
    return turned


def node_scales(scene: Model) -> dict[str, Vector]:
    """Return how the nodes of the map's model are stretched on the map, by name."""
    stretched: dict[str, Vector] = {}
    for node in scene.nodes:
        scale, rotation = node.place.scale, node.place.rotation
        for place in scene.places(node)[1:]:
            scale = _scaled(place.scale, rotation, scale)
            rotation = combined(place.rotation, rotation)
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
            rotation = combined(above, rotation)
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


def combined(outer: Quaternion, inner: Quaternion) -> Quaternion:
    a, b, c, d = outer
    x, y, z, w = inner
    return (
        d * x + a * w + b * z - c * y,
        d * y - a * z + b * w + c * x,
        d * z + a * y - b * x + c * w,
        d * w - a * x - b * y - c * z,
    )
