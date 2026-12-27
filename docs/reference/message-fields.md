# Every message of the game session, field by field

The reference for reading a packet. How a session runs, timing and recordings are in
`session-transport-31568.md`; the state of a map in `map-objects.md`. Read a recording with

```bash
uv run python -m hd2dev decode captures/original-knife-2026-12-22a.log   # .pcapng too
uv run python -m hd2dev decode --all FILE       # also states, probes and acknowledgements
uv run python -m hd2dev decode --summary FILE   # only counts what is understood
```

Names and widths come from the readers in `HD2.exe` [CONFIRMED: static] unless another label is given.
**Rec.** says whether recordings of the original server have the message; the others were never seen on the
wire. Checked on 2026-12-23 over 111 local recordings with `hd2dev decode`; what it could not read is in the last section.

Notation: all bits LSB first; `u` unsigned, `s` signed, `f32` float, text ends with NUL. *position* = x, `u1` height present,
height, z in the map's own widths. *direction* = yaw `u8`, `u1` pitch present, pitch `u8`; an angle is `(v / 127.5 - 1) * pi`.

## Envelope

Code: `session/datagram.py`; the server's messages are built in `session/messages.py`, those of the
clients read in `session/reports.py`, the states in `session/snapshot.py`.

| Part | Fields |
|---|---|
| Datagram | 3 bytes checksum, `u8` 1, `u8` connection number, two acknowledgements of `u23` number + `u1`, `u8` number of records |
| Acknowledgements | the first is always "nothing received" (`0x3fffff`), the second is that of the reliable records; numbers begin at `0x400000` |
| Record | `u2` channel (0 state, 2 reliable), `u16` length in bytes, `u6` class (1 states, 2 messages), `u23` number from `0x400000`, `u1` round, then the body |
| Probe | `u8` 2, `u8` connection number, `u1` answer, `u8` number, `u32` time in ms, 7 bits `0100000` |
| Fragment | `u8` `0x80` + index, `u31` packet number, `u1` last fragment, up to 500 bytes |

After number `0x7fffff` comes 0: the reader takes the number nearest to the last one [CONFIRMED: static] 0x7450c0. An
original client followed both a jump over 65,536 and the step to 0 [CONFIRMED: experiment, 2026-12-23].

The byte that older notes call the marker (`40`, `c0`) is the top of the `u23` with the round's `u1`. After 65,536
records it becomes `41`, about an hour of play with 20 states a second.

## A reliable body

A row of messages, each `u5` type and its fields; type 19 ends the body. The types are the numbers of the program's
modules:

| Type | Module | Message | Rec. |
|---|---|---|---|
| 0, 1, 3, 5, 6, 8-11, 15 | tracks, items, sight, sound, light maps, animations, teams and others | none known | |
| 2 | physics | part of the roster only | |
| 4 | script | `u9` function and its arguments, see below | yes |
| 7 | things that break | `u16` group, `u8` piece, `u8` version that is there now (`map-objects.md`, "Scenery that breaks") | yes |
| 12 | things on the map | see below | yes |
| 13 | entities | `u10` entity, then what its class reads, see below | yes |
| 14 | shots | position, `u8` of an explosion; the first field's width is [UNKNOWN] | no |
| 16 | heavy fire support | `u1` plane or artillery, then 4 or 8 `u32` | no |
| 17, 18 | particles; [UNKNOWN] | [UNKNOWN] | no |
| 20 | session | `u32` subtype, see the next tables | yes |

## Session messages of the server

| Subtype | Meaning | Fields | Rec. |
|---|---|---|---|
| 0 | settings | `u32` seed, `u32` [UNKNOWN] 0, *rules*, *map*, `u8` players: name, `u2` side, `u5` rank | yes |
| 1 | mission finished | none | no |
| 2 | player left | `u32` DPNID | yes |
| 3 | respawn | `u32` slot, position, direction, *soldier*, *abilities* | yes |
| 4 | chat | `u32` slot (`ffffffff` the administrator), `u32` that the client ignores, `u1` to the team, text | yes |
| 5 | debug lines | rows of `u32` 1 and 7 `f32`, `u32` 0 ends | no |
| 6 | next map | *map* | yes |
| 7 | round restart | *things* | yes |
| 8 | clock | per player `u6` slot, *score*; `u6` 33; `u32` round ms, `u32` map ms; two team *scores*, Axis first; for occupation `u10`, `u10` points and `u8`, `u8` rounds won; in cooperative games 16 signed bits, the lives used, stand before the team scores (`cooperative.md`) | yes |
| 9 | player joined | name | yes |
| 10 | objective (`objectives.md`) | `u5` objective, `u4` status | yes |
| 11 | round started | none | yes |
| 12 | teams | per player `u6` slot, `u2` team; `u6` 33 | yes |
| 13 | round over | `u2` winner, 0 Axis; shown in team styles only | yes |
| 14 | team assigned | `u5` slot, `u2` team | yes |
| 15 | the player cannot start there | `u5` slot, `u1` 1 the first start, 0 a respawn | yes |
| 16 | a wave of players may start (`occupation.md`) | none | yes |
| 17 | disconnected | `u32` reason: 0 administrator, 1 team kills, 2 ping, 3 inactivity; `u32` slot | yes |
| 18 | new rules | *rules* | yes |
| 19 | answer to the administrator's password | `u32` 0 wrong, 1 right | yes |
| 20 | things on the map | *things* | yes |
| 21 | roster | `u1` the client has as many things as the server, `u8` slots up to the highest in use, for each: `u32` DPNID, name, `u32` slot (`ffffffff` not in the game), *score*, in the game also 6 `f32` and *soldier*; who has left leaves an empty entry (DPNID 0, no name) [CONFIRMED: experiment], because the client takes the place in this list for the slot (a real client mixed the players up without it and did not with it). The list in the settings has no such entries; it goes by slot too; then the world (`map-objects.md`) | yes |
| 22 | vote | `u7` what, `u10` value | no |
| 23 | end of a vote | `u1` accepted | no |

## Session messages of the client

| Subtype | Meaning | Fields | Rec. |
|---|---|---|---|
| 0, 1 | spawn request, the same after a death | `u32` slot, *soldier* | yes |
| 2 | [UNKNOWN] | `u32` slot | no |
| 3 | chat | as the server's 4 | yes |
| 4 | suicide | `u32` slot | no |
| 5 | team choice | `u32` slot, `u32` team, 2 automatic | yes |
| 6 | a text that the server keeps with the player | `u5` slot, text up to 33 | no |
| 7 | administrator's password | `u5` slot, text | yes |
| 8 | console command of the administrator | text, 128 bytes with the zero | yes |
| 9 | map loaded | `u5` slot, `u16` number of things | yes |
| 10, 11 | call a vote, vote yes | `u7` what, `u10` value; none | no |

## The administrator

[CONFIRMED: static, 0x7A23E0, 0x77FA50, 0x789440; experiment, scripted players on the original server started with `-adminpass`, Burma1, 2026-12-25, local only.] Code: `session/administration.py`.
In the client's console `adminlogin PASSWORD` sends message 7 and `svcmd COMMAND` message 8, this one only after a right password. The answer, 19, goes to that player alone; a wrong password takes
no rights away. The client takes a word that begins with a digit or a minus for a number and does not send such a password.

| Command | Effect, sent to everybody |
|---|---|
| `kickplayer SLOT` or `NAME` | 17 with reason 0. The name is the whole one, with capitals, in quotation marks if it has spaces. The client leaves by itself; the original did nothing to scripted players who stayed |
| `restart` | what comes after a round (7 and so on), at once and without 8 and 13; the next round 10.2 s later |
| `nextmap`, `nextmap NAME` | 6 and what follows it at the end of the last round, at once; nothing for an unknown name |
| a rule and a number, as `pointlimit 7` | 18 with all rules, see below |
| `asay TEXT` | 4 from slot `ffffffff`, not to the team; the text keeps the space before it |

Without effect or answer: an unknown command, slot or name. The recording has `restart` and `nextmap` only during a round; in the break and the
warm-up, and whether the round that is left counts for `-roundcount`, is [UNKNOWN]: here both work at any time and it does not count. Five things differ here:

* The original's server does **not** ask who sends message 8: a scripted player who had given no password was obeyed (`asay`). This server obeys only players who gave the right one.
* Without `-adminpass` the original compares with an empty password, so an empty one is right [CONFIRMED: static]. Here nobody is the administrator without `--admin-password`.
* Some rules cannot be changed here, see below.
* After a wrong password this server does not look at another one for 3 s.
* If the map of `nextmap NAME` cannot be played, the one after it comes. A player who is still loading does not get 17.

### Commands for the rules

[CONFIRMED: static, 0x7A23E0; experiment, every command on the original server, Africa2 and Czech3, 2026-12-25, local only.] Code: `session/rules.py`.
One line may have several, with a number after each; each sends 18, already with all of them. The number is what a word begins with (`08x` is 8), and the command may have capitals. Without a number nothing happens.
The new rules stay for the next maps. In the message a number is cut to 16 bits, the server goes on with the whole one.

| Rule | Allowed | What the change does |
|---|---|---|
| `maxclients` | up to 32, in a cooperative game up to 6 | who comes when so many play is refused |
| `pointlimit` | any | counts at once: the round ends if somebody has that much already, so with a negative number (-3: within a second). 0: no limit. The objectives do not look at it |
| `roundlimit` | 1-99 | counts at once, in the round that runs |
| `roundcount` | any | the map ends with the round that reaches it; with 0 and less [static] with the present one |
| `warmup` | 1-5940 | also a warm-up that runs; the round began 4.15 s after `restart` with 4 |
| `respawntime` | 3-5940 | also the wait that has begun: waves 6.07 s apart with 5, the next one 10.1 s later after a change to 9 |
| `spawnprotection` | up to 15 | counts from the start of each life, also of those that run |
| `friendlyfire` | any | 0: bullets do nothing to friends or to who shot. Friends in a car that is destroyed die all the same [static] |
| `autoteambalance` | any | 0: no side is refused and nobody is moved when the map begins (again): `sides.md` |
| `inversedamage` | any | percent of the damage to a friend that comes back: of 550 with 0, 10, 30, 50, 100: 0, 54, 164, 275, all. A hundredth in single precision, therefore 54 and 164 |
| `coopdifficulty` | 1-4 in a cooperative game | counts from the next beginning of the map on |
| `cooplives`, `teamlives` | up to 99; any | `cooperative.md`, "Rules" [CONFIRMED: static, 0x7A23E0] |
| `3rdpersonview`, `allowcrosshair`, `fallingdmg` | any | only the clients follow them; the server took a fall that a client reported also with `fallingdmg 0` |
| `maxping`, `maxinactivity` | any | without 18 |

Not here, because nothing would follow them: `allowrespawn`, `floodprotect`, `allowvehicles`, `spawnonstart` and `maxfreq`. The original takes `autorestart` only before the game. `friendlyfire 0` was recorded with bullets; that knives and explosions follow the same rule is [CONFIRMED: static, 0x5AE520]. Differences here:

* The operator's `--round-count 0` means no end, and `roundcount 0` changes nothing as long as that is so.
* Who was loading the map when a rule changed gets 18 after the roster. The original tells such a player nothing, not even later, until the next change.
* A number beyond 32 bits becomes the largest one [UNKNOWN on the original].

## Shared structures

* ***rules***: `u8` flags [UNKNOWN], `u8` style (0 deathmatch, 1 occupation, 3 cooperative), then 25 `s16` in the order of the server's commands: maxclients,
  pointlimit, roundlimit, roundcount, warmup, respawntime, allowrespawn, friendlyfire, autoteambalance, 3rdpersonview,
  spawnprotection, inversedamage, fallingdmg, floodprotect, one whose command has an empty name, allowvehicles, autorestart,
  coopdifficulty, cooplives, allowcrosshair, spawnonstart, teamlives, maxfreq, maxping, maxinactivity.
* ***map***: name, directory, 4 `u8` limits of players and shares of the sides (`ff` none), `u8` mode (1 front line), `s16` limit (-1 none), presets as one
  text, `u8` objectives (`objectives.md`), `u8` items (each `u16` item, `u8` count, `u8` ammunition, `ff` none).
* ***score*** (46 bits): `s11` points, `u10` kills, `u10` deaths, `u10` ping, `u5` rank. The rank is points / 10, from 0 to 7
  [CONFIRMED: static]; 42 recorded scores of 11 points have rank 1 and all others, up to 9 points, 0
  [CONFIRMED: experiment]. The team scores of the clock always have rank 0 (recorded with 13, 20 and 25 points).
* **side** in the settings: that of the uniform (1 Allied, otherwise 0), 0 also without a uniform; before the first spawn the
  chosen team, or 2. The client puts "Pte." or "Stz." and so on before the name. [CONFIRMED: experiment, 2026-12-23] with the
  uniforms 114 and 119 (Allied), 139, 143 and 157; the item table has the side at 0x90 (`u32`, 0 Allied).
* ***soldier***: name, `u1` side (1 Allied; the original sends 0 in deathmatch),  `u8` soldier, `u10` zone (`3ff` none), `u1`, `u1` VIP, `u10` health; five places of `s16` object, `u16`
  item, `u8` count: head, uniform, back, shoulder, hands; `u8` number and as many entries for the holsters; the same for the
  backpack; eight `u32` that the server only copies.
* ***abilities***: `u10` health, then `u7` stamina, strength, reactions, shooting, morale, stealth, first aid, lock picking, and
  50, 80, 0. The names reactions and morale follow from the program's list and from which numbers grow with experience.
* ***things***: `s16` the number of the next thing, then `u6` kind and `s16` number of each, 0 ends. 2 (mine) and 11 (item): `s16` owner, `s16`
  item, position, direction. 35 (wire): `u1` cut, then `u8` the direction in which it fell.

## Things on the map (type 12)

`u2` 1: a new one: `u2` 0, `s16` number, `s16` owner, `s16` item, position, direction. `u2` 0: a change of `u10` number, read by the thing:

* mine: `u2` 0, it goes off; 1, somebody has made it harmless and it is gone;
* wire: `u8` the direction in which it falls, 0x7F in all recordings: it is cut [CONFIRMED: experiment, Brest];
* item: `u3` 0 gone; 1 it lies at a position, turned by `u8`, `u1` + `u8`, `u8` [CONFIRMED: experiment, 2,100 messages]; 2 thrown and 3 a
  sound or a model by name (never recorded).

## Entities (type 13)

Entities 0-31 are the players. The parts of a soldier follow, each with a `u5` number, 24 ends:

| Part | Meaning | Fields | Rec. |
|---|---|---|---|
| 0 | appears | none | no |
| 1 | hit | see `session-transport-31568.md`, "Hits, death and respawn" | yes |
| 2 | changes the uniform | `u16` object | no |
| 3 | action | `u6` action, `s16` target, `u8` parameter | yes |
| 4 | is placed | two positions, direction, `u9` item in the hands | no |
| 6 | [UNKNOWN], about another entity | `u10` entity | no |
| 7 | moves an item | `s16` object, `u3` from, `u3` to, `u4` which one of the place, `u1` + `u10` other entity | yes |
| 8 | exchanges items | `s16`, `s16` objects, `u3` from, `u3` to, `u1` + `u10` | yes |
| 9 | picks up | `s16` number on the map, `u3` to | yes |
| 10 | drops an item | `s16` object, direction, `u4` force, `u1` + `u16` number on the map | yes |
| 11 | takes from a box | `u10` box, `u4` which, `u1`, and if it is 1: `u16` new object, `u3` to | yes |
| 12 | effect of a shot | `f32` values and `u6` kind, not read completely | no |
| 13 | check of the whole equipment | `u3` place, `u32` object, `u32` item; place 7 ends | no |
| 14 | heals | `u10` patient, `s16` kit, `u10` health, `u1` kit used up | no |
| 15 | [UNKNOWN], a posture | `u4` | no |
| 16 | new rank; the client says "… was promoted" | `u4` | yes |
| 17 | the client reports a damage | `u10` damage, `u4` cause, `u4` part of the body, `u10` by | yes |
| 18 | animation | name, `s16`, `s16`, `u1` | no |
| 19 | voice | `u8` line, `u1` heard everywhere | yes |
| 20 | new equipment | of a soldier of the map: `cooperative.md`, "Messages" | yes |
| 21 | [UNKNOWN] | `u16` | no |
| 22, 23 | hidden; [UNKNOWN], a posture | `u1` | no |

Places: 0 head, 1 holsters, 2 shoulder, 3 hands, 4 uniform, 5 back, 6 backpack, 7 anywhere.

Lines of the voice: 0-33 orders, 34-45 tactics, 46-91 actions, 92-113 events, 114 no weapon, 115 short death, 116 long death, 117 injury,
118 enemy killed, 119-129 other calls, 130-137 affirmative, negative, enemy spotted, armor spotted, sniper spotted, need
reinforcement, need medic, need pickup.

Other entities:

| Class | Fields |
|---|---|
| start position | `u2` 0, `u8` slot, `u8` number of the soldier, position, direction, `u8` 0 number of the chosen place, name, `u32` DPNID, *soldier*, *abilities* |
| barrier, moved by a script | `u2` 0 up, 1 down |
| door, barrier used by a player | `u3` 0 open, 1 closed, 2 stays as it is, 3 unlocked, 4 locked, 6 finished |
| machine gun | `u2` 0 magazines: `u16` object, `u8` item, `ffff` ends |
| car | `u4` 7 magazines |
| place for something (kind 7) | `u2` state, 2: it was brought (`objectives.md`) |
| fuel tank and the like | `u1` 0 destroyed |
| birds | none: they fly up. This is `8d8609` of the first capture (entity 52 of Africa1, `dummy_ptaci01`), which came after a shot |

## Script calls (type 4)

95 `FRM_SetOn` name, `u1`; 184 `WEATHER_SetOn` `u1`; 185 `SetCount` `u32`; 186 `SetSpeed` `f32`; 189 `SetSize` 2 `f32`; 190 `SetColorIn`
and 191 `SetColorOut` 4 `u8`; 193 `SetMode` `u1`; 194 `SetSpace` 2 `f32`; 195 `SetDir` 3 `f32`. The other calls: `cooperative.md`, "Calls that the clients get".

## States of cars and mounted guns (state channel, object 32 and up)

[CONFIRMED: static; every such state in the 51 `original-*.log` recordings and three experiments with a scripted driver reads to its end]

| Part | Fields |
|---|---|
| motion | as for players (a gun has only the `u1` 0). Relative place of a car: x and z in `floor(log2(10 V)) + 1` bits, y in `floor(log2(0.05 V / 0.013)) + 1`, V the top speed (truck 9, 7, 9; Tiger 7, 6, 7); they cover 0.1 V for x and z and 0.05 V for y, zero in the middle. Velocity `u8`, `u7`, `u8`. Direction `u10` where the axis points, `u10` how steep, `u10` turn around the axis |
| events | `u1`, then `u3` each: 0 shot (`u3`, `u2`, from a client also 3 `f32` and a place), 1 stop (`u3`), 2 (`u3`, `u10`), 3 magazine (`u16` object, `u8` rounds), 4 end |
| car only | `u1`, `u1`, two lists of wheels (each ends with the number of wheels; meaning [UNKNOWN]), `u4` gear + 1, `u6` steering (0 the side to which the yaw grows, 63 the other), `u8` engine speed, 255 the maximum |

**Driving** [CONFIRMED: experiment]. Part 3 with action 3, target the car, parameter the seat gets in; action 5 gets out. The original
passes both on, after getting in also the fuel (`u10` car, `u4` 10, `u16` litres x 65535 / 5000; the driver's client sends the same after getting out). A taken seat gets no
answer. The driver's client works out the movement and sends the car's state after its direction bit; the server passes it on. Without a
driver, and when a soldier of the map drives (`cooperative.md`, "Driving"), the server moves the car. Of such a car the original tells the engine every 0.3 s. In the roster `in_vehicle` 1 is followed by `u10` car and `u5` seat. Rules: `session-transport-31568.md`, "Vehicles".

**Dropped things** [CONFIRMED: static, experiment]. Drop: part 10 `u16` object, `u8` yaw, `u1` and `u8` pitch, `u4` force n (1 + 4 n / 15 m/s),
`u1` has number, `u16` number; a client sends no number. The numbers are shared with the mines. Take: part 9 `u16` number, `u3` place; the server chooses
the place and does not check the distance. A thing vanishes after 30 to 40 s (`random * 10 s + 30 s`). At death the weapon in the hands falls, and
a helmet that is hit off. In the roster such a thing has kind 11, then its item *before* its object. Rules: `session-transport-31568.md`, "Dropped things".

**Damage to cars** [CONFIRMED: static, experiment]. After `u5` 13 and `u10` car comes `u4` part; `u5` 19 ends the message as usual:

| Part | Fields |
|---|---|
| 0 glass | `u10` number, `u10` health, direction of the shot (`u8` yaw, flag, `u8` pitch) |
| 1 piece | `u10` number, `u10` health; at 0 two vectors in the map's scale: zero, and the push; what does not fit the scale loses its upper bits |
| 2 wheel off | `u8` wheel, `u10` health, 100 in a wreck; at 0 a push like a piece [HYPOTHESIS] |
| 3 tyre hit | `u8` wheel: twice the number of its node, 1 more on the right |
| 4 wrecked | nothing |
| 5 burns | `u4` number of the charge, counted from the end of the file |
| 6 gone | nothing [CONFIRMED: static] |
| 7, 10 | magazines, fuel |
| 8 lost on deadly ground | nothing; only from clients |
| 9 somebody is run over, or a crash | `u16` victim, 65535 everybody inside; `u16` damage, 65535 whatever is left; the push (0 for who is run over) and its place on the map, six `f32` [CONFIRMED: static, experiment, real client]; only from clients |
| 11 another car runs into it | its place on the map (`x`, `u1` has height, height, `z` in the map's scale), `u10` the car that hits [CONFIRMED: static, experiment]; the same from a client and to all |

`4d106a820800194d1011206302` is the truck wrecked without wheels 0 and 2. Rules: `session-transport-31568.md`, "Damage to cars".

## What is not understood


* What a client shows between a new round and its first clock (within 5 s here) when the rank falls.
* The [UNKNOWN] rows above. None of them is in a recording.
* The second `u32` of the settings, the first two `u32` of the weather (`map-objects.md`), and the ability numbers 50, 80 and 0.
