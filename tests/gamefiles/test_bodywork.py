"""What is seen of a car and what turns with its guns, from small models made here."""

from __future__ import annotations

from math import inf, pi, radians, sqrt

import pytest

from hd2server.gamefiles.bodywork import PartKind, Rim, read_bodywork
from hd2server.gamefiles.game_map import Model, Node, Place, Vector
from hd2server.gamefiles.turrets import Turret, read_turrets

_STILL = (0.0, 0.0, 0.0, 1.0)
_SQUARE = ((-0.5, -0.5, 0.0), (0.5, -0.5, 0.0), (0.5, 0.5, 0.0), (-0.5, 0.5, 0.0))


def _node(
    name: str,
    parent: int,
    position: Vector,
    properties: str = "",
    *,
    is_seen: bool = True,
    bounds: tuple[Vector, Vector] | None = None,
) -> Node:
    vertices = _SQUARE if is_seen else ()
    box = bounds or ((-0.5, -0.5, 0.0), (0.5, 0.5, 0.0))
    return Node(
        name,
        parent,
        Place(position, _STILL, (1.0, 1.0, 1.0)),
        vertices,
        properties=properties,
        faces=((0, 1, 2), (0, 2, 3)) if is_seen else (),
        bounds=box if is_seen else None,
    )


def _model(*nodes: Node) -> Model:
    model = Model.__new__(Model)
    model.nodes = list(nodes)
    return model


def test_numbers_of_the_parts() -> None:
    """Last child first, each before its own children, and the bumpers to the end."""
    model = _model(
        _node("body", 0, (0, 0, 0), "[DEFORM BODY]"),
        _node("door", 1, (1, 0, 0), "[+DEFORM DOOR],matid1"),
        _node("bumper", 1, (2, 0, 0), "[DEFORM BUMPER]"),
        _node("glass", 2, (3, 0, 0), "[DEFORM GLASS]"),
        _node("plain", 0, (4, 0, 0), "matid1"),
        _node("odd", 0, (5, 0, 0), "[DEFORM NOTHING]"),
    )
    parts = read_bodywork(model).parts
    # The walk gives body, bumper, door, glass; the bumper changes places with the last.
    assert [part.kind for part in parts] == [
        PartKind.BODY,
        PartKind.GLASS,
        PartKind.DOOR,
        PartKind.BUMPER,
    ]


def test_first_thing_in_the_way() -> None:
    model = _model(
        _node("far", 0, (0, 0, 0), "[DEFORM BODY]"),
        _node("near", 0, (0, 0, 3), "[DEFORM GLASS]"),
        _node("lamp", 0, (4, 0, 3)),
    )
    body = read_bodywork(model)
    seen = body.hit((0.1, 0.2, 9.0), (0.0, 0.0, -1.0), {})
    assert seen is not None and seen.distance == pytest.approx(6)
    assert seen.part == 0 and body.parts[0].kind is PartKind.GLASS and seen.tyre is None
    behind = body.hit((0.1, 0.2, 2.0), (0.0, 0.0, -1.0), {})
    assert behind is not None and behind.part == 1
    plain = body.hit((4.0, 0.0, 9.0), (0.0, 0.0, -1.0), {})
    assert plain is not None and plain.part is None
    assert body.hit((0.0, 3.0, 9.0), (0.0, 0.0, -1.0), {}) is None
    assert body.hit((0.0, 0.0, 9.0), (0.0, 0.0, 0.0), {}) is None


def test_wheels_and_tyres() -> None:
    model = _model(
        _node("DWHL01", 0, (0, 0, 0), is_seen=False),
        _node("whl", 1, (0, 0, 0)),
        _node("wide", 0, (0, 0, 0.2)),
    )
    seen = read_bodywork(model).hit((0.0, 0.0, -2.0), (0.0, 0.0, 1.0), {})
    assert seen is not None and seen.tyre is None  # In the middle.
    seen = read_bodywork(model).hit((0.0, 0.4, -2.0), (0.0, 0.0, 1.0), {})
    assert seen is not None and seen.tyre == 2
    assert Rim(0, (0, 0, 0), 1.0).is_tyre((0.8, 0, 0)) and not Rim(0, (0, 0, 0), 1.0).is_tyre(
        (0.6, 0, 0)
    )


def test_box_around_boxes() -> None:
    eighth = (0.0, -sqrt(0.5 - sqrt(0.125)), 0.0, sqrt(0.5 + sqrt(0.125)))  # 45 degrees.
    turned = Node(
        "turned",
        0,
        Place((0.0, 0.0, 0.0), eighth, (1.0, 1.0, 1.0)),
        _SQUARE,
        faces=((0, 1, 2),),
        bounds=((-1.0, 0.0, -1.0), (1.0, 1.0, 1.0)),
    )
    seat = _node("SEAT01", 0, (0, 0, 5), is_seen=False)
    body = read_bodywork(_model(turned, seat))
    low, high = body.outside
    assert low == pytest.approx((-sqrt(2), 0, -sqrt(2)))  # Also of a level of detail not shown.
    assert high == pytest.approx((sqrt(2), 1, sqrt(2)))
    assert body.box({}, {0}) == body.outside
    low, high = body.box({}, {1})
    assert high[1] == pytest.approx(2.42) and high[2] == 5


# --- Guns --------------------------------------------------------------------------------------


def _gun(limits: str) -> Turret:
    model = _model(
        _node("body", 0, (0, 1, 0), is_seen=False),
        _node("HORT02", 1, (0, 0, 0), is_seen=False),
        _node("VERT02", 2, (0, 1, 0), is_seen=False),
        _node("BARREL02_00", 3, (0, 0, 1), limits),
        _node("BARREL03_00", 1, (0, 0, 1), "up5"),
    )
    (turret,) = read_turrets(model).values()
    return turret


def test_limits_of_a_gun() -> None:
    gun = _gun("up40,down10\r\nhs180")
    assert (gun.up, gun.down) == (pytest.approx(radians(40)), pytest.approx(radians(10)))
    assert gun.left == gun.right == inf and gun.rest == (0, 0)
    assert (gun.sideways_speed, gun.upwards_speed) == (pytest.approx(pi), pytest.approx(pi / 4))


def test_gun_turns_the_short_way() -> None:
    gun, car = _gun("up40,down10,hs90,vs90"), Place((5.0, 0.0, 5.0), _STILL, (1.0, 1.0, 1.0))
    ahead = pi / 2  # Eyes along the car's own z.
    assert gun.follow((0.0, 0.0), 2, car, (ahead, 0.0), 9.0) == (0, 0)
    left, _ = gun.follow((0.0, 0.0), 2, car, (ahead + 1.0, 0.0), 0.5)
    right, _ = gun.follow((0.0, 0.0), 2, car, (ahead - 1.0, 0.0), 0.5)
    assert abs(left) == pytest.approx(pi / 4) and right == pytest.approx(-left)
    # Not further than its gunner looks, nor than it goes.
    assert abs(gun.follow((0.0, 0.0), 2, car, (ahead + 0.3, 0.0), 9.0)[0]) == pytest.approx(0.3)
    assert gun.follow((0.0, 0.0), 2, car, (ahead, 1.5), 9.0)[1] == pytest.approx(radians(40))
    assert gun.follow((0.0, 0.0), 2, car, (ahead, -1.5), 9.0)[1] == pytest.approx(-radians(10))
    # Across the back, where the angle starts again.
    back = gun.follow((3.0, 0.0), 2, car, (ahead + 3.2, 0.0), 0.1)[0]
    assert -pi <= back <= pi and abs(back) > 3


def test_gun_between_two_sides() -> None:
    gun, car = _gun("left30,right20,hs90"), Place((0.0, 0.0, 0.0), _STILL, (1.0, 1.0, 1.0))
    ends = [gun.follow((0.0, 0.0), 2, car, (pi / 2 + way, 0.0), 9.0)[0] for way in (1.0, -1.0)]
    assert sorted(ends) == [pytest.approx(-radians(30)), pytest.approx(radians(20))]


def test_nodes_without_a_size_are_refused() -> None:
    flat = Node("HORT02", 0, Place((0.0, 0.0, 0.0), _STILL, (1.0, 0.0, 1.0)), ())
    with pytest.raises(ValueError, match="no size"):
        read_turrets(_model(flat))
