"""Start positions and position scale of the maps recorded from the original server."""

from __future__ import annotations

from dataclasses import dataclass

from hd2server.net.messages import Spawn
from hd2server.net.snapshot import Geometry


@dataclass(frozen=True, slots=True)
class SpawnPoints:
    geometry: Geometry
    spawns: tuple[Spawn, ...]


# [CONFIRMED: experiment] Fitted to 31 rosters of the original server that hold the same
# position as numbers; the largest error is 4 mm. The start positions are the ones it chose.
# How it picks one is [UNKNOWN]; this server gives the first free one.
AFRICA1 = SpawnPoints(
    Geometry(
        widths=(16, 15, 16),
        origin=(-154.084865, -3.195478, -339.293604),
        step=(0.0061330896, 0.0010146970, 0.0086741177),
    ),
    (
        Spawn(25596, 3376, 49057, 33),
        Spawn(27529, 3685, 48811, 127),
        Spawn(16574, 2545, 39334, 164),
        Spawn(20708, 3363, 40898, 89),
        Spawn(20803, 3397, 39241, 89),
        Spawn(21034, 2357, 27887, 217),
        Spawn(21868, 3386, 43259, 185),
        Spawn(25928, 3346, 49667, 210),
        Spawn(26259, 3701, 47663, 96),
        Spawn(29540, 2283, 33905, 191),
        Spawn(31970, 3516, 48460, 128),
        Spawn(32935, 3390, 39186, 191),
        Spawn(34070, 3532, 50219, 31),
        Spawn(43054, 161, 24072, 157),
        Spawn(43072, 1980, 39277, 191),
        Spawn(43695, 3516, 47590, 2),
    ),
)
