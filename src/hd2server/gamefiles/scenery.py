"""The windows, lamps, radios and furniture of a map that fall apart, read from the operator's own files.

A node of a model with ``version<n>`` in its properties breaks when it has lost n points of health. The model
``d`` + name holds what takes its place: the node of the same name, whose first visible child comes next, and
so on. All such nodes of one thing on the map are a group. Evidence: docs/reference/map-objects.md,
"Scenery that breaks".
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass

from hd2server.gamefiles.game_map import GameMap, MapModels
from hd2server.gamefiles.map_bombs import Part, around
from hd2server.gamefiles.obstacles import Shapes, Skin
from hd2server.gamefiles.scene import (
    NAME,
    Model,
    Node,
    SceneObject,
    Vector,
    parent_of,
    scene_records,
    text,
)

_VERSION = re.compile(r"version\s*(\d*)", re.IGNORECASE)
_HEALTH = 100.0  # Of a node that names none [CONFIRMED: static, 0x4611C0, 0x462FAD].
_LIGHT = 0x4090  # The field of a record that says how light falls on a node.
_CHAIN_END = 16  # More steps than any model has.


@dataclass(frozen=True, slots=True)
class Piece:
    """One node that breaks: whole, then broken more and more. The last version stays as it is.

    Only one: the game has no model of the pieces, and the node is gone once it breaks.
    """

    skins: tuple[Skin, ...]  # What bullets meet, in the coordinates of the map,
    healths: tuple[float, ...]  # and what it stands, by version.


@dataclass(frozen=True, slots=True)
class Scenery:
    """A thing on the map that breaks; the messages call it a group, and count its pieces."""

    thing: str  # Its name in lower case, as the scripts know it.
    parts: tuple[Part, ...]  # What explosions find.
    pieces: tuple[Piece, ...]
    corners: tuple[Vector, Vector]  # Of a box around all versions of the pieces.


def breaks(node: Node) -> bool:
    return "version" in node.properties.lower()


def load_scenery(
    models: MapModels, shapes: Shapes, placed: bytes, places: Mapping[str, SceneObject]
) -> Iterator[Scenery]:
    """Yield what breaks, in the order in which the messages count it."""
    found: dict[str, tuple[SceneObject, Model]] = {}
    for name, thing in places.items():
        model = models.model(thing.model.removesuffix(".i3d"))
        if model is not None and any(breaks(node) for node in model.nodes):
            found[name] = thing, model
    if not found:
        return
    order, moved = _in_order(models, placed)
    whole: dict[str, Model] = {}  # With the faces,
    broken: dict[str, Model | None] = {}  # as well as the pieces.
    for name in (it for it in order if it in found):
        thing, model = found[name]
        base = thing.model.removesuffix(".i3d")
        if base not in whole:
            whole[base] = models.with_faces(base) or model
            broken[base] = models.with_faces(f"d{base}")
        model = whole[base]
        nodes = (model.nodes[at] for at in _nodes_in_order(model, moved.get(name, ())))
        points: list[Vector] = []
        pieces = tuple(
            Piece(
                tuple(_skin(shapes, thing, *step, points) for step in steps),
                tuple(_health(step[1]) for step in steps),
            )
            for node in nodes
            if breaks(node)
            for steps in ([(model, node), *_versions(broken[base], node.name)],)
        )
        yield Scenery(name, tuple(_parts(thing, model)), pieces, _corners(points))


def _health(node: Node) -> float:
    found = _VERSION.search(node.properties)
    return float(found[1]) if found and found[1] else _HEALTH


def _versions(model: Model | None, name: str) -> Iterator[tuple[Model, Node]]:
    """Yield what takes the place of a node, one after the other."""
    if model is None:
        return
    at = next((n for n, it in enumerate(model.nodes) if it.name.lower() == name.lower()), None)
    for _ in range(_CHAIN_END):
        if at is None:
            return
        yield model, model.nodes[at]
        parent = at + 1
        at = next(
            (n for n, it in enumerate(model.nodes) if it.parent == parent and it.vertices), None
        )


def _skin(
    shapes: Shapes, thing: SceneObject, model: Model, node: Node, everything: list[Vector]
) -> Skin:
    points = list(node.vertices)
    for place in (*model.places(node), thing.place):
        points = [place.apply(point) for point in points]
    everything += points
    shape = GameMap()
    for a, b, c in node.faces:
        shape.add_face((points[a], points[b], points[c]))
    return Skin(shape, *shapes.materials.of(node))


def _corners(points: Sequence[Vector]) -> tuple[Vector, Vector]:
    if not points:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    xs, ys, zs = zip(*points, strict=True)
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def _parts(thing: SceneObject, model: Model) -> Iterator[Part]:
    for node in model.nodes:
        if node.vertices:
            yield around(node, (*model.places(node), thing.place), in_metres=False)


def _in_order(models: MapModels, placed: bytes) -> tuple[list[str], dict[str, list[str]]]:
    """Return the names of all things in the order in which the program finds them.

    [CONFIRMED: experiment on Libya1 and Sicily1, 2026-12-27] It goes through the tree of the scene and
    begins with the last child everywhere. A record of ``scene2.bin`` with the light on a node that is there
    already makes that node the last child of its parent. Such nodes of the things follow, by thing.
    """
    moved: dict[str, list[str]] = {}
    children: dict[str, list[str]] = {"": []}
    parents: dict[str, str] = {}
    keys: list[str] = []
    for number, node in enumerate(models.scene.nodes):
        name = node.name.lower()
        key = (
            f"{name}\n{number}" if name in parents else name
        )  # Only the first one is found by name.
        keys.append(key)
        parents[key] = keys[node.parent - 1] if node.parent else ""
        children.setdefault(parents[key], []).append(key)
    for data in (models.scenery, placed):
        for fields in scene_records(data):
            name, parent = text(fields.get(NAME, b"")), parent_of(fields)
            thing, dot, node_name = name.partition(".")
            if dot and name not in parents and thing in parents:
                moved.setdefault(thing, []).append(node_name)
                continue
            if parent not in parents and "." in parent:
                # It hangs on a node of another thing, and comes after what that thing holds itself.
                parent = parent.partition(".")[0]
                if name not in parents and parent in parents:
                    parents[name] = parent
                    children.setdefault(parent, []).insert(0, name)
                    continue
            if parent not in parents:
                parent = ""
            if name in parents and _LIGHT not in fields:
                continue
            if name in parents:
                children[parents[name]].remove(name)
                parent = parent or parents[name]
            parents[name] = parent
            children.setdefault(parent, []).append(name)
    order: list[str] = []
    waiting = list(children[""])
    while waiting:
        name = waiting.pop()
        order.append(name)
        waiting += children.get(name, ())
    return order, moved


def _nodes_in_order(model: Model, moved: Sequence[str]) -> list[int]:
    """Return the places of the nodes of one thing in the order in which the program finds them."""
    children: dict[int, list[int]] = {}
    for at, node in enumerate(model.nodes):
        children.setdefault(node.parent, []).append(at)
    for name in moved:
        at = next((n for n, node in enumerate(model.nodes) if node.name.lower() == name), -1)
        if at >= 0:
            siblings = children[model.nodes[at].parent]
            siblings.remove(at)
            siblings.append(at)
    order = []
    waiting = list(children.get(0, ()))
    while waiting:
        order.append(at := waiting.pop())
        waiting += children.get(at + 1, ())
    return order
