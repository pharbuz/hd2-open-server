# What a map holds besides its walls (2026-12-22)

Read by `src/hd2server/gamefiles/map_objects.py` from the operator's own game copy; `session/maps.py` and `session/world.py`
turn it into messages. Labels as in `AGENTS.md`; the chunks are described in `map-geometry.md`.

**Evidence.** The original server was recorded with two scripted clients on all eight deathmatch maps of
`mpmaplist.txt`. From the files alone the server rebuilds every start position that was used (52 of 52
per map, Africa5 48 of 52: one place differs by one step, 5 mm, from rounding) and, bit for bit, the state
of the map in the roster (Africa5 except the places of its four cars). The tests hold a few of these
numbers. Real client: Burma1 and Africa5, see `STATUS.md`.
2026-12-24: the same with the 12 maps of the occupation style. The state of the map is bit for bit the same on seven; on the five with cars only their places
differ, by up to 0.6 m: the original lets them come to rest, this server leaves them as in the files.

## Things and their numbers [CONFIRMED: experiment]

`scene2.bin` and `actors.bin` hold chunk 0xAE20 with chunks 0xAE21: 0xAE22 kind (`u32`), 0xAE23 name, 0xAE24
data, and again 0xAE21 for things that belong to this one. Position and model are in the 0x4010 object with
the same name. The number of a thing in the messages is 32 + its place in the list of `scene2.bin`, then
`actors.bin`, children right after their parent. The client reports the number of things when it has loaded
the map; the original server ignores a client with another number.

| Kind | Thing | Data that is used | In the roster |
|---|---|---|---|
| 4 | car | — | 3 `f32` position, 4 `f32` axis and angle, magazines like a gun, `f32` condition (100, a wreck 0), `u1` destroyed, `u1` lost per wheel, `u16` fuel x 65535 / 5000 (a wreck 0) |
| 6 | door | `u32` at 4: 0 or 3 closed, 1 or 2 open; `u8` at 32: locked | `u1` locked, `u3` 1 closed, 0 open |
| 9 | box with supplies | — | see "Roster" in `occupation.md`, "Boxes with supplies" |
| 10 | start | sub-chunks 1: kind (1 multiplayer), 2: team (0 any, 1, 2) | — |
| 13 | switch (`cooperative.md`, "What players can do") | sub-chunk 0: state | `u8` state |
| 21 | gun | `items.dat` | `u2` 1, per magazine `u16` object and `u8` item, `ffff` |
| 25 | animation | — | `u1` runs |
| 28 | barrier ("Pike" in the program) | — | `u2` 1 closed |
| 37 | zone | `occupation.md` | `u2` owner |
| 22 | place for a charge | `objectives.md` | `u2` state |
| 7, 15 | place, place for a photograph (`objectives.md`) | — | nothing |
| 5, 8, 29, 32, 33 | barrel, ladder, birds, fish, spectator | — | — |

* Deathmatch starts are those of kind 1 with team 0 or 2: 32 on every map. The original server chooses at random
  and tries again while the place is taken [CONFIRMED: static]; this server chooses a random free one.
* **Cars** [CONFIRMED: static, experiment]. A car's data in `actors.bin` are its definition: `u32` 3, `u32` size, `COMP`,
  `u32` size unpacked, `u32` packed, a mark, then bytes in which mark, value, count is a run. `f32` at 0 mass in kg, 4 power
  (110 for the truck, 550 for the Tiger; unit [UNKNOWN]), 0x10 maximum rpm,
  0x4C number of gears, 0x50 ratio of the reverse gear, from 0x5C three per gear: ratio, and at how many percent of the maximum rpm the
  next and the one before is taken; 0x154 fuel in litres. The parts are the wheels: nodes
  `DWHLnn` and `DWHRnn` of the model. Top speed = circumference of the largest wheel x rpm / 60 / ratio of the last gear.
  What each kind of visible part does not feel of a hit is an `f32` in percent: body 0x776, bumper 0x792, glass 0x7AE, lamp 0x7F2,
  number plate 0x80E, mirror 0x82A, wing 0x846, door 0x862, roof 0x87E, spare wheel 0x89A (all cars: 30, 30, 0, then 20; the Kübelwagen's
  bumper 40). Seats and guns: nodes `SEATnn` and `BARRELnn_mm`, on mounted guns too. The server
  reads all this from the game copy (`gamefiles/cars.py`).
* The name "locked" is a [HYPOTHESIS]. A map with a kind of thing that is not in this table is refused: nobody can start there.
* `items.dat`: `u32` 16, then per item `u32` length and name of the owner, `u8` [UNKNOWN], `u8` the place on the owner (`cooperative.md`), 3 bytes [UNKNOWN], `u32` item,
  `u32` object number, `u32` 1 if it lies on the map, 8 bytes. One that lies has 32 bytes more: 3 `f32` position, `f32` scale, 4 `f32` rotation. The players' objects
  begin behind these numbers. The original numbers the items by their order: on `africa2_mp_zone` and `africa5_mp_zone` the numbers in the file are others
  [CONFIRMED: experiment]. What lies on the map is a dropped item (kind 11) of the roster and of session message 20.
* **Boxes with supplies** [CONFIRMED: experiment]: `occupation.md`. In the first second after the map has loaded the original sends other values (6 for 5, 500 or 800 for -1, 200 or 500 for 1000), later
  these; this server always sends these.
* **Barrier.** Players cannot move it: the original answers action 27 with "stays" (parameters 0 to 4, and a player 1 m away on either side) and shows it unmoved
  to who joins later [CONFIRMED: experiment, Czech4, 2026-12-24]; HD2.exe offers no action at it. The two moves in the program (0 up, 1 down) are only for scripts
  [CONFIRMED: static, 0x436AFA]. Czech4 has none for it; that of Burgundy1 (`la_zavora_.zavora`) goes up at signal 1, when the guard lets the car through, and down at signal 2, which no script sends.
  `SetActorState(barrier, 1)` sends `u5` 13, `u10` barrier, **`u2`** 0 up, `SetActorState(barrier, 0)` `u2` 1 down, each time, also if it stands so already [CONFIRMED: experiment, 2026-12-27].

## Scale of the positions [CONFIRMED: experiment]

The messages hold positions as steps between two corners of the map. The corners are those of the box around the
turned boxes of all visual nodes of `scene.4ds` and of the models of `scene2.bin` and `actors.bin`, without
those below "Backdrop sector" (the sky), and 0.05 m more on each side. A lamp's glow counts as a cube of ±0.05.

    bits  = floor(log2(size / precision)) + 1      precision 0.01, 0.0013, 0.01 (x, y, z)
    value = trunc((position - low) * (2^bits - 1) / size)

A height below 0.0013 is left out (`u1` 0). Heading: `trunc((a + 3.145) * 255 / 6.29)` with a = atan2(z, x) of the
direction in which the start looks, the rotation of its parent included.

Arctic2 reaches 0.64 m farther to low z than its models; the reason is [UNKNOWN]. The value, 14.978, was
measured from the recorded positions (all fit only between 14.9776 and 14.9786). `czech5_mp_zone` reaches 1.65 m farther to high x and a little farther to low y and
z; the values, 290.94855, -0.00346 and -357.777, were measured in the same way from the places of its boxes (fit within 0.5 mm).
`Czech1_obj` reaches down to -49.105167; the reason is [UNKNOWN]. The value, like the corners of all ten maps with objectives, was read from the memory of the running
original server (six floats at 0x9D6280), and the other nine are computed right. For that a record of `scene2.bin` without a rotation must leave a node of the map's model as it is
turned (`Africa1_obj`).

## State of the map in the roster

In this order [CONFIRMED: experiment, all eight maps; meaning of the parts: static]:

1. Fallen objects, only on maps that have a node with `phobj` in its properties: `u16` number, `u8` direction
   each, end `ffff`. Arctic1, Burma1, Czech3, the mission Brest. A wire that a player cuts falls too: its number is the number of such nodes (100 on Brest) and one more for each cut one before it; the last one comes first
   [CONFIRMED: experiment]. What else falls, such as trees and poles, was not recorded; here nothing does.
2. Weather: `u1`; if 1, 13 values of 32 bits (`Weather` in `session/weather.py`) and `u1` snow. Only Burma1 and the mission Brest.
3. Sounds: `u16` count, each name, NUL, `u1` on. Only Burma1, 17 names.
4. Things that break ("Scenery that breaks" below): for each group that is broken, in the order of the groups, `s16` `-1 - group` if all of it is gone, else `u16` group, for each broken piece `u16` piece and
   `u8` version, and `u16` ffff; at the end `s16` `-32 - count` of all groups.
5. Things that change: `u16` count, each `u6` kind and its data, `u6` 0. At the start only wires that can be cut
   (kind 35: `u16` number, `u1` cut, then `u8` direction): nodes with `phobj`, `break` and `plotdir`; 114 on Arctic1, 59 on Czech3.
   **Cutting** [CONFIRMED: experiment on Brest, 2026-12-27; static, 0x58D110, 0x5B6170]: action 16 with the number of the wire. Only who has pliers (item 59) is heard: everybody gets the action and 3.9 s later the
   change of the thing (`message-fields.md`, type 12). A cut wire can be cut again, with the same messages. Another action of the player meanwhile ends the work. The place of the radio on Brest is behind such a fence.
6. `u1` 0 per player in the game, then the things of the table above in the order of their numbers, with objectives `u4` for each (`objectives.md`), `u5` 19.

Weather and sounds are set by scripts (`cooperative.md`, "What the scripts ask and do"). The sounds of Burma1 `session/maps.py` holds as values.

**Weather.** `session/weather.py` reads it from the scripts of the map; it is as in the rosters of Burma1 and Brest to the last bit [CONFIRMED: experiment]. Speed and size are in thousandths; the direction is made one long [CONFIRMED: static, 0x437770]; the space is as written. The two first numbers are 2 and 4 on both maps, whose scripts do not name them, and so are the space 25, 12 and the direction of Burma1. The clients get the calls again at a new round: seen on Burma1, on Brest taken over from it. No script of the game changes the weather later. Normandy sets one and never switches it on.

**Doors.** Action 27 opens and action 28 closes a door; the menu of the Polish client offers both ("Otwórz", "Zamknij"). When the hand has moved
(0.65 to 0.78 s) an entity message names the door with `u3` 0 open or 1 closed. A locked door and the barrier get 2 (stays as it is) for 27 and 1 for 28.
Who joins later gets the state after the last action, for a locked door closed. The distance of the player does not matter to the server
[CONFIRMED: experiment, Africa1 and Czech4]. The real client sends nothing for a locked door. **Double doors** open together, whichever wing is used: the message names the other wing first. A wing's data hold the name
of the other one: from byte 39 chunks (`u16` number, `u32` size with this header), number 0x67; letters may differ in case
[CONFIRMED: experiment, five pairs of Czech4; the files of Arctic2, Czech5 and Africa5 have such pairs too]. Each wing obeys its own lock
[CONFIRMED: static, 0x624CC0]; with both locked the message names both with 2 [CONFIRMED: experiment].

**To which side a door opens** [CONFIRMED: experiment, four doors of Burgundy3, 2026-12-28, by the side to which soldiers step back; two real clients saw one of them open]. Three `f32` at 16 of a door's data are its axis in the coordinates of its node, 0, 1 or -1, 0. With 1 the
closed leaf, seen on the map as an arrow x, z from the hinge (the origin of the node), turns towards -z, x; with -1 towards z, -x. Where the node stands on its head, as with nine of the fifteen doors of Co_Sicily1, it is the other way round
[CONFIRMED: static, the map's files: so no leaf of Sicily1 runs into a wall on its way, otherwise eight do; not recorded].

**Doors that close by themselves** [CONFIRMED: static, 0x624CC0, 0x625AB0; experiment, 2026-12-26]. Chunk 0x68 of a door's data, one byte, says whether it does (0x627B70). If so it closes 15 s after it was opened, whoever opened it,
a player or a script: 15.06 to 15.12 s between the two messages in five recordings on Burgundy1, Burgundy2 and Burgundy3, one of them counted from a second opening; a pair on Burgundy2 with 0 was still open after 37 s. The message is the same as for a player's use, and the script of the door gets its `OnUse`.
Nearly all houses have such doors (161 of 167 on Normandy). A door that is open when the map begins is told to open once more then, which is the message at the start of Czech4 (0x626AE0), and stays open: its time is set to nothing afterwards. After a restart of the round the program does not do that (0x628740), so
it may close such a door 15 s later [HYPOTHESIS, not recorded; this server leaves it open].

**Locks.** Action 0 locks a door that stands closed and 1 unlocks a locked one, both wings at once. The door names its key: `i32` at 28, an item, -1 none. If the player has that item in any
place (0x5B5A00), or the door names none, `u3` 4 (locked) or 3 (unlocked) stands before the action in the same record, else 5, the wrong key. A door that is open or moves, or that is
already so, gets the action alone [CONFIRMED: experiment, Czech4, and Brest with and without the key, 2026-12-26; static, 0x58D110, 0x624EA0, 0x624E20]. This server does the same [`session/doors.py`].

* **Which doors have a key** [CONFIRMED: game files]: `mesh24` (item 240) and `mesh271` (241) of Brest, `f_bunk_door_28` (241) of Burgundy1, `f_door_wood08` (240) of Burgundy3, and box143 of Africa1
  (240), whose key is nowhere on the maps that have it. All are locked when the map begins.
* **Where the keys are**: the soldier `bu1_31` of Burgundy1 (241) and `bur03_21` of Burgundy3 (240) have one, on Brest the box `bednakey` gives 240 to the Allies. The key of `mesh271` was not found on
  Brest [UNKNOWN whether a script gives it]. A player takes the key from the dead soldier
  (`session-transport-31568.md`, "Things of the dead").
* The other doors of the maps in `mpmaplist.txt` name no key, so the server obeys whoever asks. HD2.exe had the entries of the menu grey at the doors of Czech4 that were tried.
* From the program only, not recorded: that both wings of a double door get the lock of the one that was named. That a new round puts the locks back here without a message is the same as with doors that
  stood open; what the clients do with locks then was not looked at [UNKNOWN].
* Action 14 picks a lock. It takes 0.5 s and 5 s less the player's lock picking in hundredths of that: 4.5 s for the 20 of soldier 1 [CONFIRMED: static, 0x58D437]. At the end the door opens its lock
  if that names no key, and its script gets `OnUse` [CONFIRMED: experiment, 2026-12-28, the cells of Libya1 on the original, `hv01_174` and `hv01_164`: no key, no script, unlocked 4.79 s after the action, then action 27 opens them; `mesh24` of Brest names a key and stays locked].
  In the program a byte says whether a lock can be picked (`+0x235`, 1 for a new door; 0x624F30); where it is set to 0 was not found. Until 2026-12-28 this server took a byte of the file for it, and nobody could reach the prisoners of Libya1. On Brest the scripts open gates too: those of nine doors, such as
  `Object67` and `fencestake88`, unlock them then. Recorded: 4.72 and 4.66 s from the action to message 3; nothing at `mesh24`, whose script has no `OnUse`; nothing either when the player did something else meanwhile (opened a door, picked another lock)
  [CONFIRMED: experiment, 2026-12-27]. To open such a locked gate (action 27, which HD2.exe does not send there) begins the script too: "stays as it is", 0.16 s later unlocked. The same here (`session/doors.py`). [UNKNOWN]: whether the script begins at a door that is not locked.

**After a round** guns and cars are filled: per gun `u5` 13, `u10` number, `u2` 0, its magazines, per car
`u5` 13, `u10` number, `u4` 7, its magazines, at the end `u5` 19 [CONFIRMED: experiment]; rebuilt exactly for Africa1,
Burma1, Normandy and Africa5 (four cars).

## Scenery that breaks

`gamefiles/scenery.py`, `session/scenery.py` [CONFIRMED: experiment, original HD2DS of Sabre Squadron, scripted players, 2026-12-27; three recordings of Czech1, 2026-12-24; game files]. Windows, chairs, vases, cupboards
and the like: a thing whose model has nodes with `version` in their properties is a *group*, each such node a *piece*.

* **Versions.** The number after `version` is the health, 100 if there is none. The model with a `d` before its name holds a node of the same name, whose child follows it, and so on: versions 1, 2 and more. When a version has lost
  its health the next one stands there, with a new health; what is over from a hit goes on to it. After the last one nothing is left (255 in the roster). Everybody gets type 7, `u16` group, `u8` piece, `u8` version (`message-fields.md`).
* **Groups** are counted from 0, from the end of the scene's tree: depth first, the last child first. A record of `scene2.bin` with light on a node that is there makes it the last child of its parent. The pieces of a group are counted in the
  same way within the model. All 16 groups of Libya1 and the first 14 things shot at on Sicily1 have the number, the pieces and the versions of the recordings.
* **Bullets** pay the material of the piece and go on, and the piece loses what the bullet still has less the threshold of the material. A shell with a cost below its own passes, else it goes off [CONFIRMED: static, 0x4655A0].
* **Explosions** hurt every piece of a group by the same, by the distance to its nearest part with a free line. The distance is in the units of the node, so a thing that the map makes larger counts as nearer: the toilet of
  Czech1 (1.19) breaks after 1.1 s, 223 of the 200 m² per second of the front, not after 1.6. The line begins at the origin of the node, not in the middle of its box [CONFIRMED: static, 0x727640]; with the middle a wall would shelter that toilet.
  The farthest part within the radius raises `R` (`session-transport-31568.md`, "Explosions"): a basket on Libya1 was the farthest and lost nothing.
  Things that are gone count for `R` here too [UNKNOWN] on the original. A piece without a second version, one on all maps (London), breaks without a message (0x45ED20).
* **Czech1**: the rails (thing 85) explode at the origin of the map, (0, 0, 0), because the thing has no place of its own, and break group 166, a toilet in a house 18 m away. The rails themselves do not send type 7.
* **Scripts.** The first break of a group is the `OnDeath` of its script: the radio of Libya1 reaches its objective so.
* **A new round** makes everything whole without a message, and who joins then hears of no broken group [CONFIRMED: experiment, Libya1].
* Each thing breaks when the front of the explosion arrives (`session-transport-31568.md`, "One after the other"). In one recording of a chair that was shot to pieces the roster left out one of its five pieces, which this server calls gone too [UNKNOWN] why.
  Grenades fly through these things, and soldiers see through them [UNKNOWN] what the original does.

## Scripts [CONFIRMED: shipped files, 2026-12-22]

`MISSIONS\<map>_mp\mpscripts.dta` names the scripts of a multiplayer map: `u16` 0, `u32` size, then pairs of chunks, each
`u16` 1, `u32` size with this header and a string with NUL: the object, the script. The scripts are plain
text, `SCRIPTS\<MAP>\*.scr`. The server runs them all (`cooperative.md`, "How they run"); what they do in deathmatch:

| Map | Scripts |
|---|---|
| Africa1 | five fuel tanks and a plane that explode when they are destroyed (`MakeExplosion`: power 2000 within 10 m, 150 within 15 m) |
| Africa5, Arctic1 | fuel tanks |
| Burma1 | rain, whose values are the ones in `session/maps.py`; 17 sounds that follow doors |
| Burgundy3 (Sabre Squadron) | `dummy_expl` explodes as soon as the map runs and destroys `animation76`: destroyed in the first roster of the original, and here |
| Normandy | barrels (1500 within 5 m), lighthouse, switch, weather that is defined but not switched on |
| Africa3, Arctic2, Czech3 | none |

**Sabre Squadron** (2026-12-25, `HD2DS_SabreSquadron.exe` in LAN mode, scripted clients; `--sabre-squadron` here). Its maps are in `SabreSquadron.dta`, its item table in `PatchX01.dta`: 272 items instead of
246. These archives come before the others, since some folders have the same name and other contents (`ardens1_obj`, `london_mp`). Its `mpmaplist.txt` is inside the archive; the original prefers a loose file
of that name in the game folder, which is that of the base game. Libya1, Burgundy3, Poland, Ardennes2, Alps3 and Normandy4 were played on both servers with the same script: the same messages but for the
known differences (time of the first supply boxes, parked cars that settle). Two things are new:

* *Scale of a parent.* A thing's scale is multiplied by that of its parent, turned into its axes. On Poland a lamp with 49.23 stands in something with 0.0203; without that the map would be 252 m high and
  every position in a message wrong.
* *Kind 38, an explosion that only a script sets off* (Alps3 2, Ardennes1 6). Data: `u8` 1, `s32` -1, `s32` a delay, `s32` an effect, `f32` radius (15), `f32` power (2500), two `s32` sounds, `u32` 0. Roster: `u1`, 1 once
  it went off. Message: `u5` 13, `u10` entity, nothing more. It goes off one metre above its place (0x639820). The delay is not used here: 100 at one of them, and nothing was seen of it [UNKNOWN].

The bit of a scripted thing (kind 25) is 1 once it is destroyed; barrels have none
(`session-transport-31568.md`, "Things that explode").
