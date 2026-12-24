# Occupation: zones, points and rounds (2026-12-24)

Specification for B5. `mpmaplist.txt` calls the style `teamplay`, the program and its readme `occupation`; its number in the settings is 1.
**Evidence:** the original server's program (addresses of `HD2DS.exe`) and the files of all 12 maps (106 zones). Everything here is
[CONFIRMED: static] unless it says something else. **Nothing was recorded from the original server and nothing is implemented yet.**

Sides: 0 Axis, 1 Allied, 2 nobody.

## Zones in the map files

A zone is a thing of kind 37 (`actors.bin`), so it has a number like every thing (`map-objects.md`). Data, 77 bytes: `u32` 0x8001, `u32` place in
the front line, `u32` shape, `u32` owner at the start, `u32` text with its name, 3 x 16 bytes names of the three flags (Axis, Allied,
nobody), `s32` objective (-1 none), `u32` seconds, `u8` can be taken back. On all 12 maps: no objective, 15 seconds, 1.

* **Shape** (0x60D610). The object with the zone's name gives position, rotation and scale. A point is turned into its coordinates; its box is
  from -0.5 to 0.5 (chunk 0x4050). Shape 0: inside the box. Shape 1: nearer to the middle than the corner of the box, 0.866.
* **Start positions** (0x60E3C0). The children of the object `<zone>spawn` in `scene2.bin`, in their order; each zone goes through its own list and
  begins again at the end. A place that is taken is passed over, at most 32 times.

## Taking a zone (0x60CB20, 0x60DA40)

Every second the server counts the living players of each side in the zone.

1. Nothing begins until `warmup` + 5 seconds after the start of the round.
2. If nobody of the owner is there, and one side has more players there than the other, the taking begins.
3. It stops when a player of the owner comes back, when both sides are there, or when nobody is.
4. A zone with an owner belongs to nobody after 7.5 s; every living player there gets 2 points. After another 7.5 s it belongs to the side that is there, and every
   living player there gets 5 points. A zone that belongs to nobody needs only the second half.
5. **Front line** (`mode="FRONTLINE"` in `mpmaplist.txt`, 0x60E4E0). The Axis can only take the zone after one of theirs, the Allies only the one before one of
   theirs. A side without any zone can take one that belongs to nobody.

[UNKNOWN]: whom the condition in 0x5B3EB0 leaves out of the counting.

## Points and the end of a round

* Each zone gives its owner 0.0125 points per second (0x60CB20, 0x78ACE0). These points decide the round; they are not the *score* of the side, which adds up what its players get.
* A kill gives 1 point, also in the side's score. Killing one of the own side: -10 for the player and in the side's score; the third time the
  player has to leave, reason 1 (0x788E80). This is the same in all styles but deathmatch.
* A round ends (0x6DA820, looked at once a second) when a side has `pointlimit` points, after `roundlimit` minutes, when one side has all zones, or when a side has
  no zone and no living player. The Allies win if they have all zones, or have at least one zone and more points
  (which of the two numbers is compared with which was read from the order of the code only: [HYPOTHESIS]); otherwise the Axis.
* 4 seconds later the state changes to the one with which a round of deathmatch ends (0x6DC030). A zone gets back its first owner (0x60E5F0).

## Start of a player (0x6DEAB0)

The client names the zone (`u10` in *soldier*, `message-fields.md`). If it does not belong to the player's side, the server takes the only zone of that
side; if the side has none or more than one, the player is told so (session message 15) and does not start. The player looks along the
ground towards zone 0 or the last one: the Allies to place 0, the Axis to the highest place (0x6DF350).

Players start in waves when `spawnonstart` is on: every `respawntime` + 1 seconds (session message 16, 0x6DC030).

## Messages

* **Zone** (record class 13, like the other things: `u10` number), 0x60DEE0: `u2` 0 the taking begins, 1 it stops, 2 the zone has a new owner and `u2` the owner.
* **Roster**: `u2` owner per zone (0x60DE70).
* **Clock** (type 8): the two `u10` are the points of the Axis and of the Allies. The two `u8` after them are [UNKNOWN].
* **Settings** (record 0): style 1; the map's `u8` mode is 1 for `FRONTLINE` [HYPOTHESIS].
* **Round over** (type 13): the winner.

## Open before the code

1. `items.dat` of `africa2_mp_zone` and `africa5_mp_zone` cannot be read yet: they hold a field more than those of the deathmatch maps.
2. A thing of kind 28 on `Czech4_mp_zone` is not known.
3. The two `u8` of the clock, and the mode in the settings: compare the reader in the client.
