# Occupation: zones, points and rounds (2026-12-24)

`mpmaplist.txt` calls the style `teamplay`, the program and its readme `occupation`; its number in the settings is 1.
Code: `session/occupation.py` (zones, points, side and place of a start), `session/rounds.py` (end of a round, clock),
`gamefiles/map_objects.py` (zones), `session/settings.py`.

**Evidence.** The program of the original server (addresses of `HD2DS.exe`), the files of all 12 maps (106 zones), and the original server recorded
with scripted clients: two on each of the 12 maps, and up to six in three longer games on Burma1 and Alps1. Everything here is [CONFIRMED: static] and, where a number
or an order of messages is given, [CONFIRMED: experiment], unless it says something else.

Sides: 0 Axis, 1 Allied, 2 nobody.

## Zones in the map files

A zone is a thing of kind 37 (`actors.bin`), so it has a number like every thing (`map-objects.md`). Data, 77 bytes: `u32` 0x8001, `u32` place in
the front line, `u32` shape, `u32` owner at the start, `u32` text with its name, 3 x 16 bytes names of the three flags (Axis, Allied,
nobody), `s32` objective (-1 none; `objectives.md`), `u32` seconds, `u8` a player of the owner there keeps it. On all 12 maps: no objective, 15 seconds, 1.

* **Shape** (0x60D610). The object with the zone's name gives position, rotation and scale. A point is turned into its coordinates; its box is
  from -0.5 to 0.5 (chunk 0x4050). Shape 0: inside the box. Shape 1: nearer to the middle than the corner of the box, 0.866.
* **Start positions** (0x60E3C0). The children of the object `<zone>spawn` in `scene2.bin`. Each zone goes through its own list, **from the last to
  the first**, and begins again at the end; a new round begins with the last again. A place that is taken is passed over, at most 32 times. All 29 recorded
  starts are at these places, bit for bit.

## Settings without other commands

`pointlimit` 0, `roundlimit` 30, `respawntime` 30, `friendlyfire` 1, `autoteambalance` 1; the others as in deathmatch. The `u8` mode of the map is 1 for
`mode="FRONTLINE"`. Up to 32 players.

## Taking a zone (0x60CB20, 0x60DA40)

Every second the server looks which sides have living players in the zone. How many does not matter.

1. Nothing begins before the clock of the map shows `warmup` + 5 seconds.
2. If exactly one side is there, and it is not the owner, the taking begins.
3. It stops when a player of the owner comes back, when both sides are there, or when nobody is. The next time it begins from zero.
4. A zone with an owner belongs to nobody after half of its seconds (recorded: 7.6 s); every living player there gets 2 points. The second half begins in
   the same datagram. After it the zone belongs to the side that is there, and every living player there gets 5 points. A zone that belongs to nobody needs only the
   second half. The end of the first half goes by the last look, up to a second ago. At the end of the second the server looks again, and gives the zone to the Axis if both
   sides are there: possible only if one came since the last look.
5. **Front line** (0x60E4E0). The Axis can only take the zone after one of theirs, the Allies only the one before one of
   theirs. A side without any zone can take one that belongs to nobody.

[UNKNOWN]: whom the condition in 0x5B3EB0 leaves out of the counting.

## Points and the end of a round

* Each zone gives its owner 0.0125 points per second (0x60CB20, 0x78ACE0), from the start of the round until the next one. They decide the round.
* The *score* of a side in the clock is another thing: only fights count. A kill gives 1 point and 1 kill, a friend killed -10, a death 1 death. The points
  for zones and the -1 for a suicide are not in it.
* A round ends (0x6DA820, looked at once a second) when a side has `pointlimit` points, after `roundlimit` minutes, when one side has all zones, or when a side has
  no zone and no living player. The Allies win if they have all zones, or have at least one zone and more whole points than the Axis; otherwise the Axis,
  also with 0 to 0.
* The next round is announced 9.3 s later and begins 10.2 s after that (0x6DC030). A zone gets back its first owner (0x60E5F0); no message says so. The rounds won
  stay until the next map. This server also forgets them when the last player leaves; the original was not looked at.

## Friends (0x788E80)

Damage to a friend comes back: the one who shot gets the same hit with the same damage, in the same datagram, before the friend's. The one who kills a friend gets
-10; the third time that player has to leave, reason 1 [CONFIRMED: static]. This is the same in all styles but deathmatch.

Who destroys a car with a friend in it dies too: the damage in a wreck is "all that is left", and so is what comes back [CONFIRMED: static, 0x5AE520; experiment,
Czech4]. One datagram has the one who did it (cause 5, own slot, with the weapon that falls), the friend, then the wreck; the points are -11.
Here a player whose protection after the start still lasts survives that, as with other damage to a friend; local policy, [UNKNOWN] on the original in a car.

## Start of a player (0x6DEAB0)

* **Choosing the side.** When a side is refused, what the automatic choice gives and who is moved: `sides.md`. The answer to a refused choice is message 14 with the
  side of before (2 none).
* A player can choose again at any time, dead or alive ("Ustawienia gracza" in the menu of the Polish client). The answer comes at once by the same rule; the other side counts
  from the next life with new equipment on [CONFIRMED: experiment]. A real client was seen to do so, 2026-12-24.
* The original takes the side from the equipment, also when the player was given the other one [CONFIRMED: experiment]: who changes sides and has not accepted new
  equipment before the wave comes back on the old side. This server does the same, but takes no side that is neither the given one nor that of the life before (local policy).
* The client names the zone (`u10` in *soldier*, `message-fields.md`). If it does not belong to the player's side, the server takes the only zone of that
  side; if the side has none or more than one, everybody gets message 15 with the player's slot and `u1` 1 (0 when it was a respawn), and the player does not start.
* The player looks along the ground towards an end of the front line: the Allies to the first zone, the Axis to the last (0x6DF350).
* Every `respawntime` + 1 seconds of play all get message 16: the clients then let dead players start. The time goes on in the next round where it was. The server
  itself accepts a respawn at any time.

## Boxes with supplies

Code: `session/supplies.py`, `session/maps.py`. Recorded on Burma1 with two scripted players, who emptied a box while others joined every 1.2 seconds.

* **Data** (kind 9 in `actors.bin`, 105 bytes): `u8`, `u32` 1 if it has lists, `u32` flags, `u32` [UNKNOWN] (2 to 10), `u32` supplies, `u32` seconds until the next box, 10 `u32`
  items for the Axis, 10 for the Allies (-1 none), `u32` text. The boxes with grenades have lists (54 the medical kit, 60 to 62 grenades), those with ammunition do not.
* **Taking** (0x5B0440). The client sends part 11 with the box and the place in the list. The server gives the item at that place of the list of the player's
  side (the one of this life: who has chosen the other side gets its things only after a new life with new equipment [CONFIRMED: experiment]), or without lists one piece of ammunition for the weapon in the hands (`items.sav`), whatever place the client names. It goes where a thing from the ground would go, with the same limits of weight
  and room (`session-transport-31568.md`, "Dropped things"); if it does not fit nothing happens and nothing is said. Everybody gets the same part with `u1` 1, the number of the new object (the next
  free one) and its place. The server does not ask how far away the box is.
* Who joins while a box is away sees it standing there open, on the original too [CONFIRMED: experiment, HD2.exe on both servers, 2026-12-24].
* Magazines that are used up make room again: `session-transport-31568.md`, action 5.
* Every piece takes 1 of the supplies. **An empty box** (0x40BCB2, 0x621550) vanishes in 2.4 s, stays away for its seconds, falls on a parachute with 5 m/s, and can be used 4 s
  after it has landed. It begins 85 m above its place, or as many metres above it as the `y` of the map's upper corner less 0.1 if that is less (0x61DEB0; Burma1: 57.07 m, recorded). No message tells
  about it: every program works it out. Its clock goes in steps of 0.1 s, and was up to 0.3 s behind a real one after 40 s.
* A box whose seconds are not above 0 never comes back; the roster then has flags 4, supplies 0, moves 5, phase 2, no time and 2400 ms moved for good [CONFIRMED: static, 0x40BCB2; experiment on Brest, 2026-12-27, where all but one have -1].
* A new round fills the boxes and puts them back (0x620DE0).
* **Roster**: `u6` flags (recorded: 1 usable or falling, 4 away; the other bits [UNKNOWN]), `u32` supplies left, `u32` 6000, `u1` 1 while the aeroplane is heard (from 5 s before the drop until the landing), 64 bits 0, `u4` what
  moves (1 it opens, 2 it vanishes, 3 the parachute folds, for 1.2 s, 5 nothing), `u4` phase (0 usable, 1 vanishes, 2 away, 3 falls, 4 parachute folds, 2 s, 5 parachute vanishes, 1 s, 6 opens, 1 s), `u32` ms left (-1 none), two
  positions (the box and none; while it falls the parachute and the box, 3 m below), `u32` ms of the movement. Phase 1 is [CONFIRMED: static] only.

## Messages

* **Zone** (record class 13, like the other things: `u10` number), 0x60DEE0: `u2` 0 the taking begins, 1 it stops, 2 the zone has a new owner and `u2` the owner. A body can hold
  several.
* **Roster**: `u2` owner per zone (0x60DE70).
* **Clock** (type 8): `u10` and `u10` points of the Axis and of the Allies for zones, `u8` and `u8` rounds they have won.
* **Round over** (type 13): the winner. A clock stands before it.

## The radio of Africa5

[CONFIRMED: experiment, two runs of the original with two scripted clients, 2026-12-26; static, 0x5CA0B0 and 0x5CA3D0] With the map a
script begins that draws one of four places and calls `ITEM_Teleport(d_radio, teleport1 to 4)`. `d_radio` is the model of item 243 in
the table of items, not the name of a thing on the map. The radio lies at the place then, turned like it.

* **Message** about the item on the map (type 12): `u2` 0, `u10` its number, `u3` 3, the name of the place with a zero at the end. It came 0.3 and 0.4 s after the roster, which still has the old place.
* **Who joins later** gets the new place and direction in the roster, and no message; the 120 bits of the entry are the same as those of this server.
* Only this map uses the call in multiplayer: Burma2 with objectives has a script with it too (`burma2_mp_mrtvoly.scr`), but its `mpscripts.dta` gives it to nothing. If somebody has the radio in the bags the call does nothing here, and a new round puts it back and draws again [HYPOTHESIS, both; not recorded].

## What this server does not do yet

* A box swings on its parachute: on the original it landed 0.43 m beside its place, both times. Who joins later sees it at its place here; the others see it where their own program let it land.
  A roof or a hill in the way would stop it earlier; this server counts the time to its place.
* Who changes sides and goes on sending the old equipment stays on the old side, while the balance counts that player on the new one. A client that is modified to do so for
  ever could let one player more join the old side; accepted, because the original does the same.
* Whether a start position is taken is decided by the distance of the other players; the original looks with a ray. The player who starts stands in nobody's way, neither here nor there
  [CONFIRMED: experiment, Arctic3, 2026-12-25].
