"""The shape of a soldier, against shots that the original server judged (recorded 2026-12-26)."""

from __future__ import annotations

from collections.abc import Iterator
from math import atan2, dist, hypot, nan
from struct import pack

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.figures import (
    CROUCHING,
    HELMET,
    LYING,
    STANDING,
    Bone,
    Figures,
    Zone,
    load_figures,
    read_animation,
    read_holds,
)
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.items import read_items
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.scene import Place, Vector
from hd2server.session import combat
from hd2server.session.snapshot import Shot

_NEEDS_GAME = pytest.mark.skipif(
    not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present"
)
_UNTURNED = (0.0, 0.0, 0.0, 1.0)
_US_HELMET = 69


def _box(part: int, at: Vector, half: float = 0.1) -> Zone:
    corner = (half, half, half)
    return Zone(part, Place(at, _UNTURNED, (1.0, 1.0, 1.0)), (-half, -half, -half), corner)


def _figures() -> Figures:
    zones = [_box(0, (0.0, 1.0, 0.0)), _box(1, (0.0, 1.5, 0.0)), _box(2, (0.0, 1.0, 1.0))]
    # One triangle above the head, in the coordinates of the helmet.
    visor = [((-1.0, 0.0, -1.0), (1.0, 0.0, -1.0), (0.0, 0.0, 2.0))]
    return Figures({(STANDING, None): zones}, {}, {_US_HELMET: visor})


def test_the_order_of_the_parts_decides_and_not_the_distance() -> None:
    met = _figures().meet((0.0, 1.0, 5.0), (0.0, 0.0, -1.0), STANDING)
    assert met is not None
    assert met.part == 0
    assert (met.enters, met.leaves) == pytest.approx((4.9, 5.1))


def test_a_helmet_comes_before_the_head() -> None:
    down = (0.0, 5.0, 0.0), (0.0, -1.0, 0.0)
    figures = _figures()
    assert [figures.meet(*down, STANDING, None, it) for it in (None, 70)] == [
        figures.meet(*down, STANDING)
    ] * 2  # Nothing is known about the shape of 70.
    aside = (0.5, 5.0, 0.0), (0.0, -1.0, 0.0)
    assert figures.meet(*aside, STANDING) is None
    met = figures.meet(*aside, STANDING, None, _US_HELMET)
    assert met is not None and met.part == HELMET


def test_nothing_behind_the_muzzle_and_no_unknown_stance() -> None:
    assert _figures().meet((0.0, 1.0, 5.0), (0.0, 0.0, 1.0), STANDING) is None
    assert _figures().meet((0.0, 1.0, 5.0), (0.0, 0.0, -1.0), LYING) is None


def test_the_yaw_turns_the_body() -> None:
    figures = Figures({(STANDING, None): [_box(3, (0.0, 1.0, 0.5))]})  # In front of the chest.
    for yaw, ahead in ((0.0, (0.5, 0.0)), (1.0, (0.2702, 0.4207)), (-2.0, (-0.2081, -0.4546))):
        shot = Shot((0.0, -1.0, 0.0), (7.0 + ahead[0], 3.0, 9.0 + ahead[1]))
        hit = combat.trace(shot, combat.Pose((7.0, 0.0, 9.0), yaw=yaw), figures)
        assert hit is not None and hit.part == 3
        assert hit.reached == pytest.approx(1.9)
        other = combat.trace(shot, combat.Pose((7.0, 0.0, 9.0), yaw=yaw + 1), figures)
        assert other is None


# --- Files -------------------------------------------------------------------


def _animation(tracks: dict[str, bytes]) -> bytes:
    """Build a file; every track has to be made for the place 16 * n + 4 after the header."""
    body = bytearray(pack("<2H", len(tracks), 10) + bytes(8 * len(tracks)))
    for number, (name, track) in enumerate(tracks.items()):
        name_at = len(body)
        body += name.encode() + b"\0"
        body += bytes(-len(body) % 16)
        body[4 + 8 * number : 12 + 8 * number] = pack("<2I", name_at, len(body))
        body += track
    return b"5DS\0" + pack("<H", 0x7A) + bytes(12) + bytes(body)


def test_keys_of_an_animation() -> None:
    # Two rotations, whose values begin at the next 16 bytes, then one position at the next 4.
    turned = pack("<I3H", 6, 2, 0, 6) + bytes(6) + pack("<8f", 0, 0, 0, 1, 0.6, 0, 0, 0.8)
    moved = pack("<2H3f", 1, 0, 1, 2, 3)
    data = _animation({"a": turned + moved, "b": pack("<I", 32)})
    assert read_animation(data, 5)["a"] == Bone((0.0, 0.0, 0.0, 1.0), (1.0, 2.0, 3.0))
    later = read_animation(data, 6)
    assert later["a"].rotation == pytest.approx((-0.6, 0.0, 0.0, 0.8))
    assert later["b"] == Bone()


@pytest.mark.parametrize("size", [0, 4, 18, 22, 30, 60, 80])
def test_damaged_animations_are_refused(size: int) -> None:
    turned = pack("<I3H", 4, 2, 0, 6) + bytes(6) + pack("<8f", 0, 0, 0, 1, 0.6, 0, 0, 0.8)
    data = _animation({"a": turned})
    assert len(data) > 80
    with pytest.raises(ValueError):
        read_animation(data[:size], 9)
    with pytest.raises(ValueError):
        read_holds(bytes(size))


@pytest.fixture(scope="module")
def figures() -> Iterator[Figures]:
    with GameFiles(GAME_DIR) as files:
        items = read_items(files.read("tables\\items.sav"))
        yield load_figures(files, items, combat.HELMETS)


# The stance, the yaw and the weapon of the one who was shot at, the muzzle from the feet, the direction,
# and the part that the original server named; None: the shot went by.
_SHOTS: list[tuple[int, float, int, Vector, Vector, int | None]] = [
    (0, 0.0, 0, (-1.486, 24.502, 40.018), (0.0276, -0.4982, -0.8666), None),
    (0, 0.0, 4, (40.915, 22.265, 0.693), (-0.885, -0.4654, -0.0117), 6),
    (0, 0.0, 0, (3.469, -0.159, 0.128), (-0.9971, 0.0753, -0.0132), 7),
    (0, 0.0, 4, (-36.923, 23.082, 15.004), (0.8017, -0.4985, -0.3298), 9),
    (0, 0.0, 0, (-41.717, 17.024, 10.608), (0.9034, -0.3591, -0.2344), 8),
    (0, 0.0, 0, (17.736, 29.677, -32.065), (-0.3829, -0.6074, 0.6961), 11),
    (0, 0.0, 4, (12.148, 20.613, -39.547), (-0.2629, -0.4446, 0.8563), 7),
    (0, 0.0, 4, (-4.432, 25.585, 38.643), (0.1023, -0.532, -0.8405), 3),
    (0, 0.0, 0, (-17.731, 23.614, 36.178), (0.3825, -0.4841, -0.787), 0),
    (0, 0.0, 4, (-25.952, 32.776, -20.663), (0.5694, -0.6909, 0.4454), 4),
    (0, 0.0, 4, (-23.372, 15.851, 37.291), (0.5057, -0.3048, -0.807), 11),
    (0, 0.0, 0, (27.316, 36.503, 11.498), (-0.5909, -0.766, -0.2531), 5),
    (0, 0.0, 0, (-27.329, 12.645, 34.929), (0.593, -0.251, -0.7651), 5),
    (2, 0.7, 0, (-22.213, 27.696, -29.95), (0.4828, -0.5829, 0.6536), 0),
    (2, 0.7, 4, (-32.952, 19.33, -25.681), (0.7224, -0.4005, 0.5637), None),
    (2, 0.7, 0, (-7.394, 32.009, -32.304), (0.1649, -0.6898, 0.705), 4),
    (2, 0.7, 0, (-36.169, 29.318, -4.945), (0.781, -0.6142, 0.1131), 2),
    (2, 0.7, 4, (-37.258, 20.793, -16.982), (0.8135, -0.4435, 0.3762), 6),
    (2, 0.7, 0, (-22.724, 11.873, -38.768), (0.4894, -0.2511, 0.8352), 7),
    (1, 0.0, 0, (-1.486, 32.344, 33.284), (0.0228, -0.6969, -0.7168), 6),
    (1, 0.0, 0, (5.249, -0.159, 0.313), (-0.995, 0.0993, -0.0132), None),
    (1, 0.0, 0, (15.209, 19.842, 38.364), (-0.343, -0.4282, -0.8361), 9),
    (1, 0.0, 0, (-20.84, 29.312, -28.94), (0.4608, -0.6332, 0.6219), 4),
    (1, 0.0, 0, (-17.855, 39.346, -16.275), (0.3956, -0.8493, 0.3496), 0),
    (1, 0.0, 0, (5.505, 38.899, 24.458), (-0.1199, -0.8391, -0.5305), 8),
]


@_NEEDS_GAME
@pytest.mark.parametrize(("stance", "yaw", "item", "muzzle", "direction", "part"), _SHOTS)
def test_the_same_parts_as_the_original(
    figures: Figures,
    stance: int,
    yaw: float,
    item: int,
    muzzle: Vector,
    direction: Vector,
    part: int | None,
) -> None:
    size = hypot(*direction)
    x, y, z = (one / size for one in direction)
    pose = combat.Pose((0.0, 0.0, 0.0), stance, yaw, item, _US_HELMET)
    hit = combat.trace(Shot((x, y, z), muzzle), pose, figures)
    assert (hit and hit.part) == part


# Bones of the running original, from the feet, with yaw 0: trunk, head, a forearm and a shin, by the stance and
# the weapon (a pistol, a rifle, a submachine gun).
_BONES: dict[tuple[int, int], dict[int, Vector]] = {
    (STANDING, 0): {
        0: (-0.079, 1.057, 0.004),
        1: (0.001, 1.584, -0.009),
        5: (-0.062, 1.186, -0.246),
    },
    (STANDING, 4): {5: (0.016, 1.267, -0.362), 9: (-0.05, 0.498, -0.119)},
    (STANDING, 18): {1: (-0.005, 1.583, -0.009), 5: (-0.095, 1.215, -0.312)},
    (CROUCHING, 0): {
        0: (-0.117, 0.572, 0.072),
        1: (0.189, 1.0, -0.061),
        5: (-0.042, 0.645, -0.244),
    },
    (CROUCHING, 4): {5: (0.105, 0.661, -0.236), 9: (0.085, 0.074, -0.198)},
    (CROUCHING, 18): {1: (0.184, 0.997, -0.063), 5: (0.127, 0.665, -0.199)},
    (LYING, 0): {0: (0.138, 0.196, 0.078), 1: (0.643, 0.251, -0.028), 5: (0.48, 0.046, -0.334)},
    (LYING, 4): {5: (0.548, 0.044, -0.314), 9: (-0.153, 0.053, -0.399)},
    (LYING, 18): {1: (0.636, 0.254, -0.027), 5: (0.54, 0.045, -0.314)},
}


@_NEEDS_GAME
@pytest.mark.parametrize(("stance", "item"), _BONES)
def test_bones_are_where_the_original_had_them(figures: Figures, stance: int, item: int) -> None:
    """A resting soldier sways; the frame that is kept is less than 2 cm from any other."""
    zones = figures.zones[stance, figures.holds.get(item)]
    for part, recorded in _BONES[stance, item].items():
        x, y, z = zones[part].place.position
        assert dist((z, y, -x), recorded) < 0.02


@_NEEDS_GAME
@pytest.mark.parametrize(("stance", "height"), [(STANDING, 1.65), (CROUCHING, 1.06), (LYING, 0.31)])
def test_points_that_others_look_at(figures: Figures, stance: int, height: float) -> None:
    points = figures.seen_at(stance)
    assert len(points) == 5 and points[1][1] == pytest.approx(height, abs=0.01)
    assert figures.seen_at(stance, 29)[1] == points[1] and figures.seen_at(stance, 29) != points


@_NEEDS_GAME
def test_where_a_soldier_aims(figures: Figures) -> None:
    head = figures.seen_at(STANDING)[1]
    assert figures.aims(STANDING, None, [1], 50.0) == [head]
    legs = [figures.aims(STANDING, None, [4], away) for away in (9.0, 11.0, 16.0)]
    assert [len(points) for points in legs] == [2, 4, 6]
    # Farther away the lower parts of the legs too.
    assert [round(min(y for _, y, _ in points), 1) for points in legs] == [0.9, 0.5, 0.1]
    assert len(figures.aims(STANDING, 29, range(5), 9.0)) == 9


@_NEEDS_GAME
def test_every_helmet_has_a_shape(figures: Figures) -> None:
    assert set(figures.helmets) == combat.HELMETS
    assert all(figures.helmets.values())


@_NEEDS_GAME
@pytest.mark.parametrize("damage", [b"", b"4DS\0\x1d", None, "nan"])
@pytest.mark.parametrize(
    "name", ["en01.4ds", "humanzones.4ds", "us_helma.4ds", "!drep1.5ds"], ids=str
)
def test_damaged_models_are_refused(
    monkeypatch: pytest.MonkeyPatch, name: str, damage: bytes | str | None
) -> None:
    """The server warns and goes on without the shapes only after a ``ValueError``."""
    with GameFiles(GAME_DIR) as files:
        items, read = read_items(files.read("tables\\items.sav")), files.read

        def damaged(wanted: str) -> bytes:
            data = read(wanted)
            if not wanted.lower().endswith(name):
                return data
            if isinstance(damage, bytes):
                return damage
            if damage is None:
                return data[: len(data) // 2]
            return data[:200] + pack("<f", nan) * ((len(data) - 200) // 4)

        monkeypatch.setattr(files, "read", damaged)
        with pytest.raises(ValueError):
            load_figures(files, items, combat.HELMETS)


@_NEEDS_GAME
def test_gunners_face_their_gun() -> None:
    with GameFiles(GAME_DIR) as files:
        burma = load_objects(MapModels(files, "burma1_obj"))
    ((name, (stance, yaw)),) = burma.postures.items()
    (seat,) = burma.gunners[name]
    x, _, z = burma.places[name].place.position
    assert (stance, yaw) == (CROUCHING, atan2(z - seat[1][2], x - seat[1][0]))
