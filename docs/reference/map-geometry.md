# Map geometry: what stops a shot (2026-12-22)

Read by `src/hd2server/gamefiles/game_map.py` (what stops a shot) and `scene.py` (models, and where things stand) from the operator's own game copy. Little-endian. Labels as in
`AGENTS.md`. The container is `docs/reverse-engineering.md` §10. The names of the fields come from the
community descriptions of the older formats of the same engine
(<https://github.com/RoadTrain/mafia-formats>, <https://4ds.readthedocs.io>); the differences for this
game were found by reading its files to their last byte.

## Checks

* `tree.klz` and `SCENE.4ds` of Africa1 are read to the end: 18,252 triangles, 454 + 4 boxes, 673 nodes.
* A triangle stores its plane, but its corners come from the other file: all 18,252 have their
  corners on the plane (tolerance 5 cm). This also proves the order of the transformations.
* All 16 known start positions are on a floor of the map (largest difference 5 cm).
* 21 of 22 multiplayer maps load in 0.6 to 3.3 s; 0 to 6 % of their triangles are not found
  (Normandy2 and Normandy3 most). `normandy3_mp_zone` is refused: its `scene2.bin` has a chunk that
  does not fit [UNKNOWN]. The server uses the eight deathmatch maps.

## What a shot loses [CONFIRMED: experiment]

Scripted clients fired at the original server with one thing of a known material between the muzzle
and the victim (`captures/original-walls-*-2026-12-22.log`, local).

* `Tables\hdmaterials.def` has records of 256 bytes: name (32), `i32` ×2, two `i32` at 40 and 44, ... The
  number at **44** is the power that a shot loses; -1 stops every shot.
* The loss counts **once for each thing that the shot enters**, whatever the thickness (4 cm and 1 m of the same
  material cost the same). Leaving costs nothing, nor does a shot that starts inside.
* damage = (power - loss by distance - losses) x factor of the part; nothing when no power is left.

| Material | Loss | Bren 550 | BAR 480 | MP 40 340 | PPSh 320 | MP 44 333 |
|---|---|---|---|---|---|---|
| tent canvas (67) | 40 | 510 | | 300 | 280 | |
| wood 0-10 cm (25) | 90 | 460 | | 250 | 230 | |
| wood 10-30 cm (26) | 260 | 290 | 220 | 80 | 60 | 73 |
| sheet metal 2-6 mm (12) | 300 | 250 | | 40 | 20 | |
| house wall 15 cm (56) | 350 | 200 | 130 | 0 | 0 | 0 |
| wood 30-50 cm (27) | 380 | 170 | | 0 | 0 | |
| house wall 30-45 cm, sandbags (57, 45) | 500 | 50 | | 0 | 0 | |
| armour, masonry of 1 m, pier (13, 60, 30) | 600, -1, -1 | 0 | | | | |

* [UNKNOWN]: about one shot in ten of the BAR, MP 40, PPSh and MP 44 did no damage although power was
  left; none of the Bren's did. A repeat at the same place hurt. This server does not copy that.
* [UNKNOWN]: the number at 40 (100 for wood 10-30 cm); no measurement depended on it.
* [UNKNOWN]: what the original does when the muzzle itself is behind a thin wall. This server believes the
  muzzle that the client reports, up to 4 m from the player, so such a shot is free.
* Doors, vehicles and what breaks are not in the static shape: `session-transport-31568.md`, "Doors in the way", and there for the others.

## `tree.klz`

| Offset | Content |
|---|---|
| 0 | `GifC`, `u32` version 0x10005, `u32` start of the grid *g*, `u32` number of links, 8 bytes [UNKNOWN] |
| 24 | `u32` offsets of the links; a link is `u32` kind (1 mesh, 2 object) and a name with NUL |
| g | `f32` min x, min z, max x, max z, cell width, cell length; `u32` columns, rows; 16 bytes; `u32` layers at g + 48 |
| g + 72 | pairs of `u32` count and pointer: triangles, boxes, plain boxes, spheres, turned boxes, cylinders |
| g + 164 | `f32` borders of the cells: columns + 1, rows + 1, layers + 1; 16 bytes |
| next | triangles (32 bytes each), plain boxes (32), boxes (192), cylinders (32), turned boxes (160), spheres (32) |
| next | 16 bytes, then the cells: `u32` count, pointer, `f32` highest, lowest, then for each thing a `u32`, the kind (0 for triangles, else the first byte of its record) << 24 and the offset in its table. Order: columns, then layers, then rows. Fits four maps to the last byte; this server builds its own grid |

* Triangle: `u8` kind (main axis), `u8` [UNKNOWN], `u8` flags, `u8` material; three times `u16` vertex and
  `u16` link; plane `f32` ×4. **The normal points into the thing** [CONFIRMED: experiment]. Flag 4 means
  that both sides count; only tent canvas has it on Africa1. Flag 0x10: soldiers look through it (`soldiers.md`), as through barbed wire; boxes have it too.
* Box: `u8` 0x80, `u8` [UNKNOWN], `u8` flags, `u8` material, `u32` link; min and max at 32 and 48; matrix to the map at
  64 and its inverse at 128 (row vectors). Turned box: the same with 0x83, 8, 20, 32 and 96.
* Plain box: 0x81 and the same first 8 bytes, then min and max on the map as six `f32`. Brest has 61, among them walls of buildings [CONFIRMED: game files; a real client was stopped by one of them, `Object334`].
  Cylinder: 0x84 and the same 8 bytes, then `f32` x, z, radius (Burma1, 7). It has no ends: each lies in all layers of the grid. Sphere: 0x82, the 8 bytes, `f32` radius, 0 and the centre: bushes (Sicily1, material paper), street lamps (London), buffers of engines (Czech1). Columns of Libya1 are cylinders.
  Both stop shots and looks like the rest, where the ray enters them and not from inside [CONFIRMED: static, 0x7422B0, 0x741A00; game files; not tried on the original].
* The vertices are those of the finest mesh of the node with the link's name in `scene.4ds`. A name `a.b`
  is node `b` of the model of object `a` in `scene2.bin`.

## `.4ds`, version 41

Header, materials, then nodes: `u8` type (a visual node has `u8` kind and 2 flags more), `u16` parent (from 1),
position ×3, rotation x, y, z, w, scale ×3, `f32`, `u8`, name and properties (`u8` length + text), body.
A point is scaled, turned by the **inverse** of the stored rotation and moved, then the same for each parent.
Mesh: `u16` instance (another node's mesh) or 0, `u8` levels; each has `f32` distance, `u32` extra, `u16`
count, vertices of 32 bytes (position first), `4 x extra x count` bytes, then the groups of triangles.
The sizes of the other bodies are in `Model`.

## `scene2.bin`

After 6 bytes chunks of `u16` number, `u32` size with this header, data. 0x4000 holds the objects 0x4010 with
0x10 name, 0x2C position on the map, 0x22 rotation w, x, y, z, 0x2D scale, 0x4020 parent (a chunk 0x10
with its name), 0x2012 model. The rotation is relative to the parent.
