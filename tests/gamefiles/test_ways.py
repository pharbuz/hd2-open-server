"""The points where soldiers walk, and how a way is chosen."""

from __future__ import annotations

from struct import pack

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles
from hd2server.gamefiles.ways import Ways, read_roads, read_ways

_MARK = 0x7ED00109


def _file(
    points: list[tuple[tuple[float, float, float], list[tuple[int, int]]]],
    names: list[tuple[int, bytes]],
    doors: list[tuple[int, bytes]] | None = None,
) -> bytes:
    body, doors = b"", doors or []
    at_doors = {point for point, _ in doors}
    for number, (place, links) in enumerate(points):
        # A radius of 1.5 metres, and a flag besides the number of links.
        kind = number in at_doors
        body += pack("<3f7xBHB9x", *place, 24, len(links) | 0x40, kind)
        body += b"".join(pack("<2H", *link) for link in links)
    body += b"".join(pack("<H16s", point, name) for point, name in names)
    body += b"".join(pack("<H", point) + name + b"\0" for point, name in doors)
    count = sum(len(links) for _, links in points)
    return pack("<7I", _MARK, 28 + len(body), len(points), count, len(names), 0, len(doors)) + body


# A square whose third side is long: 0 - 1 - 2, and 0 - 3 - 2.
_SQUARE = _file(
    [
        ((0.0, 0.0, 0.0), [(1, 224), (3, 240)]),
        ((1.0, 0.0, 0.0), [(0, 224), (2, 224)]),
        ((1.0, 2.0, 1.0), [(1, 224), (3, 240)]),
        ((0.0, 0.0, 1.0), [(0, 240), (2, 240)]),
        ((9.0, 0.0, 9.0), []),
    ],
    [(2, b"Guard_01"), (0, b"a_name_of_16_byt")],
)


def test_points_links_and_names() -> None:
    ways = read_ways(_SQUARE)
    assert ways.points[2] == (1.0, 2.0, 1.0)
    assert ways.links[0] == ((1, 224), (3, 240))
    assert ways.radii == (1.5,) * 5
    assert (ways.named("GUARD_01"), ways.named("guard_02")) == (2, None)
    # The program compares sixteen characters.
    assert ways.named("A_Name_of_16_bytes_and_more") == 0


def test_doors_between_two_points() -> None:
    line = [((x, 0.0, 0.0), [(n, 224) for n in ends]) for x, ends in ((0, [1]), (2, [0]), (9, []))]
    # The last point is beside the door too, but no way leads there from the others.
    ways = read_ways(_file(line, [], [(0, b"F_Door"), (1, b"F_Door"), (2, b"F_Door")]))
    assert ways.doors == {(0, 1): "f_door", (1, 0): "f_door"}
    assert read_ways(_SQUARE).doors == {}


def test_nearest_point() -> None:
    ways = read_ways(_SQUARE)
    assert ways.nearest((0.9, 0.0, 0.2)) == 1
    assert (ways.nearest((5.0, 0.0, 5.0), 5.0), Ways().nearest((0.0, 0.0, 0.0))) == (None, None)


def test_way_between_points() -> None:
    ways = read_ways(_SQUARE)
    assert ways.between(1, 1) == (1,)
    assert ways.between(0, 1) == (0, 1)
    assert ways.between(0, 4) == ways.between(4, 0) == ()


def test_the_way_first_seen_is_taken_though_another_is_cheaper() -> None:
    """The search ends when it sees the end from the point that looks best so far."""
    # Over 1 it costs 100 + 900, over 2 110 + 200; point 1 is nearer to the end and looked at first.
    ways = Ways(
        ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 0.0), (2.0, 0.0, 0.0)),
        (((1, 100), (2, 110)), ((3, 900),), ((3, 200),), ()),
        radii=(0.0,) * 4,
    )
    assert ways.between(0, 3) == (0, 1, 3)


def test_points_with_cover() -> None:
    data = bytearray(
        _file([((0.0, 0.0, 0.0), []), ((1.0, 0.0, 0.0), []), ((2.0, 0.0, 0.0), [])], [])
    )
    data[28 + 0x17] = 0x20  # Only for who lies.
    data[28 + 2 * 32 + 0x19] = 0x01
    assert read_ways(bytes(data)).covered == {0, 2}


def test_points_within_reach() -> None:
    ways = read_ways(_SQUARE)
    assert ways.within(0, 0.5) == (0,)
    assert set(ways.within(0, 0.9)) == {0, 1}
    assert set(ways.within(0, 3.0)) == {0, 1, 2, 3}


@pytest.mark.parametrize(
    "data",
    [
        b"",
        _SQUARE[:20],
        _SQUARE[:60],
        _SQUARE[:-1],
        b"\0" + _SQUARE[1:],
        _file([((0.0, 0.0, 0.0), [(1, 224)])], []),
        _file([((0.0, 0.0, 0.0), [])], [(1, b"nowhere")]),
        _file([((0.0, 0.0, 0.0), [])], [], [(0, b"a door without an end")])[:-1],
        _file([((0.0, float("nan"), 0.0), [])], []),
    ],
)
def test_damaged_file(data: bytes) -> None:
    with pytest.raises(ValueError, match="way|name|subsection"):
        read_ways(data)


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_ways_of_libya1() -> None:
    with GameFiles(GAME_DIR, sabre=True) as files:
        ways = read_ways(files.read("missions\\co_libye1\\check2.bin"))
    assert (len(ways.points), sum(map(len, ways.links))) == (3427, 15263)
    ends = [ways.named(name) for name in ("AF1_05_01", "AF1_05_02")]
    assert None not in ends
    way = ways.between(ends[0] or 0, ends[1] or 0)
    # One straight wall [CONFIRMED: experiment, the guard walks there], 28.8 metres.
    assert {round(ways.points[point][1], 2) for point in way} == {12.12}
    assert abs(ways.points[way[0]][0] - ways.points[way[-1]][0]) == pytest.approx(28.8, abs=0.3)


def test_points_need_radii() -> None:
    with pytest.raises(ValueError, match="radius"):
        Ways(((0.0, 0.0, 0.0),), ((),))


def test_roads_lie_behind_the_ways() -> None:
    roads = _file([((5.0, 0.0, 0.0), [(1, 9)]), ((9.0, 0.0, 0.0), [])], [(1, b"path01_02")])
    both = read_roads(_SQUARE + roads)
    assert (both.points, both.named("PATH01_02")) == (((5.0, 0.0, 0.0), (9.0, 0.0, 0.0)), 1)
    assert not read_roads(_SQUARE).points  # Brest has none.
    assert read_ways(_SQUARE + roads).points == read_ways(_SQUARE).points
