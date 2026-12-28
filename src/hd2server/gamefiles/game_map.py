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
from math import floor, hypot, inf, sqrt
from pathlib import Path
from struct import Struct, error, unpack_from
from typing import NamedTuple

from hd2server.gamefiles.dta import ISD0_KEYS, ISD1_KEYS, DtaArchive
from hd2server.gamefiles.scene import Model, Place, Vector, node_rotations, node_scales, read_scene

_EDGE = 0.001  # Metres; two triangles that a shot enters this close together share an edge.
_FARTHEST = 10_000.0  # Metres; the largest map is far smaller.
_ON_PLANE = 0.05  # Metres; stored planes and vertices agree within 0.02.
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


class _Triangle(NamedTuple):
    corner: Vector
    edge1: Vector
    edge2: Vector
    normal: Vector  # Points into the solid thing.
    two_sided: bool
    cost: float  # Power that a shot loses by entering; inf stops it.
    solid: int  # Which object.
    is_see_through: bool = False


class _Box(NamedTuple):
    inverse: tuple[float, ...]  # A 4 x 4 matrix for row vectors.
    low: Vector
    high: Vector
    cost: float
    is_see_through: bool = False


class _Round(NamedTuple):
    """A sphere, such as a street lamp, or a pole from the bottom of the map to its top."""

    x: float
    y: float | None  # None for a pole.
    z: float
    radius: float
    cost: float
    is_see_through: bool = False


class Surface(NamedTuple):
    distance: float  # Metres along the ray.
    normal: Vector  # Of length one, against the ray.


@dataclass(frozen=True, slots=True)
class Grid:
    """The cells in which the program keeps what is not part of the map [CONFIRMED: static, 0x739E50, 0x73B580]."""

    low: tuple[float, float] = (0.0, 0.0)  # x and z.
    side: tuple[float, float] = (inf, inf)  # Metres.
    count: tuple[int, int] = (1, 1)

    @classmethod
    def over(cls, low: tuple[float, float], high: tuple[float, float], size: float) -> Grid:
        """Return a grid with cells of about that size."""
        ways = [b - a for a, b in zip(low, high, strict=True)]
        if not size > 0 or not all(0 < way < _FARTHEST for way in ways):
            raise ValueError("the grid of the map is out of bounds")
        columns, rows = (max(1, int(way / size)) for way in ways)
        return cls(low, (ways[0] / columns, ways[1] / rows), (columns, rows))

    def cell(self, place: Vector) -> tuple[int, int]:
        """Return the row and the column of a place, the order in which the program looks."""
        at = (place[0], place[2])
        column, row = (
            max(0, min(count - 1, int((value - low) / side)))
            for value, low, side, count in zip(at, self.low, self.side, self.count, strict=True)
        )
        return row, column


@dataclass(slots=True)
class GameMap:
    """The solid things of a map."""

    triangles: list[_Triangle] = field(default_factory=list)
    boxes: list[_Box] = field(default_factory=list)
    rounds: list[_Round] = field(default_factory=list)
    lost: int = 0  # Triangles whose vertices were not found.
    grid: Grid = field(default_factory=Grid)
    _cells: dict[tuple[int, int], list[_Triangle | _Box | _Round]] = field(default_factory=dict)

    def add(self, thing: _Triangle | _Box | _Round, corners: Sequence[Vector]) -> None:
        if isinstance(thing, _Box):
            self.boxes.append(thing)
        elif isinstance(thing, _Round):
            self.rounds.append(thing)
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
                if not isinstance(thing, _Triangle):
                    if _enters(thing, origin, direction, length) is not None:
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
                elif isinstance(thing, _Round):
                    distance = _enters_round(thing, origin, direction, length)
                    if distance is not None and not (nearest and nearest.distance <= distance):
                        x, y, z = (a + distance * b for a, b in zip(origin, direction, strict=True))
                        out = (x - thing.x, 0.0 if thing.y is None else y - thing.y, z - thing.z)
                        nearest = Surface(distance, _against(direction, out))
                else:
                    distance = _enters_triangle(thing, origin, direction, length)
                    if distance is not None and not (nearest and nearest.distance <= distance):
                        nearest = Surface(distance, _against(direction, thing.normal))
        return nearest

    def is_clear(self, origin: Vector, direction: Vector, length: float) -> bool:
        """Tell whether a soldier can look along a ray."""
        for cell in self._way(origin, direction, length):
            for thing in self._cells.get(cell, ()):
                if thing.is_see_through:
                    continue
                if _enters(thing, origin, direction, length) is not None:
                    return False
        return True

    def is_free(self, origin: Vector, direction: Vector, length: float) -> bool:
        """Tell whether a shot loses nothing on its way; quicker than ``power_lost``."""
        for cell in self._way(origin, direction, length):
            for thing in self._cells.get(cell, ()):
                if thing.cost and _enters(thing, origin, direction, length) is not None:
                    return False
        return True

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


def _enters_round(it: _Round, origin: Vector, direction: Vector, length: float) -> float | None:
    """Return the distance to the surface, None also from inside [CONFIRMED: static, 0x741A00]."""
    ways = [(it.x - origin[0], direction[0]), (it.z - origin[2], direction[2])]
    if it.y is not None:
        ways.append((it.y - origin[1], direction[1]))
    size = sum(way * way for _, way in ways)
    if size < 1e-9:  # Straight up or down beside or in a pole.
        return None
    middle = sum(gap * way for gap, way in ways)
    under = middle * middle - size * (sum(gap * gap for gap, _ in ways) - it.radius * it.radius)
    if under < 0:
        return None
    distance = (middle - sqrt(under)) / size
    return distance if 0 <= distance <= length else None


def _enters(
    it: _Triangle | _Box | _Round, origin: Vector, direction: Vector, length: float
) -> float | None:
    if isinstance(it, _Triangle):
        return _enters_triangle(it, origin, direction, length)
    if isinstance(it, _Round):
        return _enters_round(it, origin, direction, length)
    entry = _enters_box(it, origin, direction, length)
    return None if entry is None else entry[0]


_COLLISION_VERSION = 0x00010005
_TWO_SIDED = 4  # Flag of a triangle, such as the canvas of a tent.
# Of a triangle or a box: soldiers see through it, such as barbed wire [CONFIRMED: static, 0x4896C0].
_SEE_THROUGH = 0x10
_SPHERE = 0x82  # The first byte; that of a pole is 0x84.
_FACE = Struct("<4B6H4f")
_BOX_SIZE, _TURNED_BOX_SIZE, _OTHER_SIZE = 192, 160, 32
_UNTURNED = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)


class MapModels:
    """The models of a map; also finds the vertices of the meshes that ``tree.klz`` names."""

    def __init__(self, files: GameFiles, directory: str) -> None:
        self.files = files
        self.folder = f"missions\\{directory}"
        with damage_reported(self.folder):
            self.scene = Model(files.read(f"{self.folder}\\scene.4ds"))
            self.scenery = files.read(f"{self.folder}\\scene2.bin")
            self.turned = node_rotations(self.scene)
            self.stretched = node_scales(self.scene)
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
    faces, boxes, plain, spheres, turned, cylinders = unpack_from("<12I", data, grid + 72)[::2]
    at = grid + 164 + 4 * (columns + rows + layers + 3) + 16
    x, z, far_x, far_z = unpack_from("<4f", data, grid)
    (size,) = unpack_from("<f", data, grid + 32)
    game_map = GameMap(grid=Grid.over((x, z), (far_x, far_z), size))
    for number in range(faces):
        _read_face(game_map, data, at + 32 * number, names, meshes, costs)
    at += _OTHER_SIZE * faces
    for number in range(plain):
        _read_plain_box(game_map, data, at + _OTHER_SIZE * number, costs)
    at += _OTHER_SIZE * plain
    for number in range(boxes):
        _read_box(game_map, data, at + _BOX_SIZE * number, costs, extents=(32, 48), matrices=64)
    at += _BOX_SIZE * boxes
    for number in range(cylinders):
        _read_round(game_map, data, at + _OTHER_SIZE * number, costs)
    at += _OTHER_SIZE * cylinders
    for number in range(turned):
        start = at + _TURNED_BOX_SIZE * number
        _read_box(game_map, data, start, costs, extents=(8, 20), matrices=32)
    at += _TURNED_BOX_SIZE * turned
    for number in range(spheres):
        _read_round(game_map, data, at + _OTHER_SIZE * number, costs)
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
            sees = bool(flags & _SEE_THROUGH)
            triangle = _Triangle(first, *edges, normal, two_sided, costs[material], link, sees)
            game_map.add(triangle, corners)
            return
    game_map.lost += 1


def _read_plain_box(game_map: GameMap, data: bytes, at: int, costs: Sequence[float]) -> None:
    """Read one whose sides go along the axes of the map, such as a straight wall."""
    a, b, c, x, y, z = unpack_from("<6f", data, at + 8)
    corners = [(p, q, r) for p in (a, x) for q in (b, y) for r in (c, z)]
    sees = bool(data[at + 2] & _SEE_THROUGH)
    game_map.add(_Box(_UNTURNED, (a, b, c), (x, y, z), costs[data[at + 3]], sees), corners)


def _read_round(game_map: GameMap, data: bytes, at: int, costs: Sequence[float]) -> None:
    y: float | None = None
    if data[at] == _SPHERE:
        radius, x, y, z = unpack_from("<f4x3f", data, at + 8)
    else:
        x, z, radius = unpack_from("<3f", data, at + 8)
    if not radius > 0:
        raise ValueError("a round thing of the map has no size")
    corners = [(x + side, y or 0.0, z + side) for side in (-radius, radius)]
    sees = bool(data[at + 2] & _SEE_THROUGH)
    game_map.add(_Round(x, y, z, radius, costs[data[at + 3]], sees), corners)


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
    sees = bool(data[at + 2] & _SEE_THROUGH)
    game_map.add(_Box(inverse, low, high, costs[material], sees), corners)


MATERIAL_SIZE, _MATERIAL_COST = 256, 44


def read_costs(data: bytes) -> tuple[float, ...]:
    """Return the power that each material of ``hdmaterials.def`` takes, by its number."""
    costs = (
        unpack_from("<i", data, at + _MATERIAL_COST)[0]
        for at in range(0, len(data) - MATERIAL_SIZE + 1, MATERIAL_SIZE)
    )
    return tuple(inf if cost < 0 else float(cost) for cost in costs)
