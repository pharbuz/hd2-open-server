# Cooperative games (specification; what the server does not do yet is told in it)

Only Sabre Squadron has cooperative maps: nine missions of style `cooperative` in the `mpmaplist.txt` of `SabreSquadron.dta`. The players are the Allies, the enemies are soldiers
of the map whom the server leads. The tasks are B38 to B43 in `PLAN.md`; this file says what is known and what each of them still has to find out.

Evidence, if nothing else is said: [CONFIRMED: experiment], `HD2DS_SabreSquadron.exe` in LAN mode, Libya1, two scripted players, 2026-12-25 (five recordings, local only).
`cooplives` was 30 in the first two (what the server sent without the option) and 1 in the others; `coopdifficulty` was 1 in the third and 3 in the others.
A real Sabre Squadron client played on this server (Libya1, 2026-12-26, Windows, 5 min 40 s on the map): it shot a soldier for 1 kill, used up 5 lives, lost the round and began the next one.
A real client on the original has not been seen in this style.

## The missions [CONFIRMED: game files]

Every objective belongs to the Allies and is worth 3; there is no `<BALANCED>`. "Things" are the entries of `scene2.bin` and `actors.bin` together, "soldiers" those of kind 3.

| Map, directory | Objectives | Things | Soldiers | Scripts | Lines in them |
|---|---|---|---|---|---|
| Brest, `Co_Brest` | 4 | 268 | 112 | 199 | 23938 |
| Libya1, `Co_Libye1` | 6 | 157 | 81 | 140 | 6649 |
| Libya2, `Co_Libye2` | 2 | 149 | 94 | 135 | 7968 |
| Libya3, `Co_Libye3` | 8 | 166 | 116 | 149 | 12461 |
| Sicily1, `Co_Sicily1` | 7 | 140 | 85 | 107 | 7239 |
| Sicily2, `Co_Sicily2` | 5 | 118 | 71 | 104 | 7227 |
| Burgundy1, `Co_Burgundy1` | 4 | 127 | 62 | 100 | 5467 |
| Burgundy2, `Co_Burgundy2` | 5 | 146 | 68 | 122 | 11043 |
| Burgundy3, `Co_Burgundy3` | 7 | 73 | 46 | 67 | 3390 |

This server loads all nine, and all nine have been won on it by scripted players from the first objective to "round over" (`tests/session/test_missions.py`, Brest in `test_map_scripts.py`; 2026-12-27). These players cannot be
hurt, and the tests put soldiers and cars where a script waits for them: this shows that the scripts can be finished, not that the fights are like the original's. What this server plays is told under "Rules" and "How they run".
Their sizes are those of the original, read from the running server (`0x9D63B0` in `HD2DS_SabreSquadron.exe`: low x, y, z, a zero, high x, y, z), on all nine, 2026-12-26. Two are not what the
files give and stand in `map_objects.py` as measured: Burgundy1 reaches down to -158.30293, Burgundy2 up to 34.52779; what reaches so far is [UNKNOWN].
One plate of the motorcycle `la_bmwr75` (Burgundy1, Burgundy2) has no settings. The program takes -1 for its health and its material [CONFIRMED: static `0x4D14C0`], so its threshold comes from
outside the table; what a hit there does is [UNKNOWN], and this server leaves the plate out.

## Messages

**A soldier of the map is told about like a player.** Its number is that of any thing (32 and its place in the list of `scene2.bin`, then `actors.bin`: `map-objects.md`; the soldiers of Libya1 begin at 95), and after it come the same parts as for a player: hit, voice, item moved
or dropped, animation, action. In the state records it has the same fields as a player: way, velocity, direction, actions with aim and muzzle, what it holds, stance.
All states of the five recordings and all messages about soldiers were read that way to the last bit. The calls of the scripts between them are told under "Calls that the clients get".

* **Roster.** See below.
* **Before the round.** The first states name every soldier; then each gets part 22 (`hidden`) with 1, in groups 0.1 s apart. From then on the states leave it out.
* **Waking.** Part 22 with 0, and the soldier is in the states again. It is what `HUMAN_Suspend` in the scripts does: `af1_05`, whose script waits for `_PlayerInRange(100)`, woke when the first
  player started. While players stood in the first zone 4 to 6 of 81 soldiers were awake, in the fights up to 23.
  Four shots at the place of one that was still hidden did nothing [HYPOTHESIS: it cannot be hit; the aim was not checked].
* **Shots at soldiers.** Hit with health and place as for a player, the voice of a death; the one who shot gets 1 point and 1 kill. Soldiers hurt and kill players in the same way, `by` is their number.
* **Alarm.** A soldier takes the gun from the shoulder into the hands (part "move item") and shoots; often voice 121 comes with it. One (`add_17`) manned a mounted gun: action 3 with the number of the gun.
* **New equipment** (part 20). When the map begins again, one message tells of all soldiers: number (10 bits, then once more in 16), then the five fixed places, holsters and backpack as in the
  roster, without name, health and zone. On Libya1 this server writes the same 4578 bytes as recorded.
* **Clock (8).** Between the map's time and the two team scores stand 16 signed bits: the lives that were used ("Rules"). With `teamlives 0` there are 7 bits for each of the first six slots
  instead, and what does not fit in them is 126 [CONFIRMED: static, 0x789B60].
* **Amount.** About 20 datagrams a second to each player; 1.3 to 1.8 KB/s before a fight, 1.6 to 3.8 KB/s in one. In the second in which the round began again 16.8 KB, because every soldier is told about.

## The roster [CONFIRMED: experiment, all nine missions, 2026-12-26]

Every soldier has an entry in the order of the things:

| Field | Bits | What |
|---|---|---|
| in a car or at a gun | 1 | then 10 its number, 5 the seat, as for a player |
| the soldier | | the fields of a player's own soldier (`loadout.py`): an empty name, side, number 8 (0xFF: none), zone 0x3FF, two flags 0, the health now 10, five fixed places, holsters, backpack, 256 zeros |
| where the body lies | | only with health 0: a position |
| hidden | 1 | as part 22 told last |
| face | 1 | then its texture as a text, `e_f045` |
| animation | 1 | then a text and 16 signed bits: `HUMAN_SetAnim("%%nudazed1", 500, 500, 1)` is `%nudazed1` and 500. A soldier whom no script has woken has the bit, an empty text and 0 |
| [UNKNOWN] | 3 | 0, or 1 for some who were awake |

Where it comes from:

* **Party** (`u32` at byte 1 of the actor's 68 bytes): 2 enemies, 3 people who take no part (`npc1`, `doctor_1`), 4 comrades (`charon_1`), 5 prisoners (`bur03_sas01`). The side in the roster is the Axis for
  2, 3 and 5, the Allies for 4.
* **Health** (`u32` at 9). `coopdifficulty` 1 takes `* 0.7`, 2 `* 0.85` (a 32-bit factor, cut to whole numbers: 350 becomes 244), 3 and 4 leave it. The two
  of Libya1 with a number (below) keep all of it. The healths of all 81 are as recorded with 1, 2 and 3.
* **Number** (`u32` at 57): which one it is among the soldiers whom players can choose, -1 for none. Parties 4 and 5 have the health and the face of that record of `tables\HumanStore.def`
  (picture `x_f_012.bmp`, texture `e_f012.bmp`) and not the health of the actor; party 3 has a number and its own health.
* **Items** are those of `items.dat` with its name as owner. The object numbers count from 0 in the order of the file, and the first player gets the next one, also on Czech2 with
  objectives, where 12 of them belong to a gun that the map does not have. The second byte of a record is the place on the owner: 0 head, 1 holsters, 2 shoulder, 3 hands, 4 uniform, 5 back, 6 backpack.
* **Faces and animations** come from scripts (`AF1_face_assigner.scr` gives 14 in turn). In the first roster soldiers have a face on Brest, Burgundy2, Burgundy3 and Libya3 (on the last two only those of `HumanStore.def`), on Libya1 only for who joins later.

Kind 23, `d_navplace` on Brest, has 2 bits: 1 when the radio is there ("What players can do").

This server writes the same roster for all 735 soldiers, and for Burgundy3 the same as recorded up to the states of the objectives. What else differs: the places of cars that have settled, boxes that are filled
again.

## Rules

* **Lives** [CONFIRMED: static, 0x6DEAB0, 0x78AC00, 0x6DD180; experiment]. `cooplives` is one supply for all players; -1 means no limit. The first start after joining takes none, each later one takes
  one, also when the player still lives. Who asks when none is left gets no answer. When the map begins again the count starts at minus the number of players who had a soldier, so that the
  first life of each is free again: -2 was recorded with two. `teamlives 0` gives every player a supply of that size.
  Only -1 means no limit: with -2 or less nobody comes again. The administrator can set that here too.
* **End** [CONFIRMED: static, 0x6DA820; the loss also by experiment]. Looked at once a second, not in the warm-up:
  * no objective is open any more, whether done or failed: the Allies win. Objectives with status 4 do not count; if all have it, nobody wins this way. Every round begins with 4 for all of them, until a script says otherwise [CONFIRMED: experiment, the rosters of Burgundy1, Libya3 and others];
  * no player lives and no life is left: the Axis win, and every open objective gets status 2;
  * **`roundlimit` and `pointlimit` are not looked at in this style.**
  Then come the clock and "round over", and 5.3 s later the map begins again (one recording). Rounds won are not counted and stay 0. Points and kills of the players go on.
* **Objectives** give no points; only the style with objectives does that [CONFIRMED: static, 0x6DC720].
* At most 6 players [CONFIRMED: static, 0x7A23E0; experiment]. Without options the original sent `maxclients 6`, `pointlimit 0`, `friendlyfire 1`, `cooplives 30`.
* The zone is chosen as in an occupation: the wanted one, or the only one of the side; otherwise "no start". Nobody comes too late, and there is no VIP [CONFIRMED: static, 0x6DF640].
* **`coopdifficulty`** (1 to 4, default 3) reaches the scripts of Libya1 and Burgundy3 as `_SPGetGameDifficulty` and changes the health of the soldiers ("The roster"). It also changes the soldiers' abilities and aim and what a hit takes (`soldiers.md`).
* **Start zones** are opened by scripts, `MP_EnableSpawnZone(zone, 1)`, on all nine maps.

## Scripts [CONFIRMED: game files]

The language is that of `mpscripts.dta` (`docs/reference/objectives.md`), but whole programs: variables, `goto`, `Label`, `Block`, `if`/`else`, `Whenever` with ranges and signals, `OnAlarm`,
`OnAlarmDone`, `OnDeath`, `OnSignal`. Calls in the text of all missions, comments left out:

| What | Brest | Libya1 | Libya2 | Libya3 | Sicily1 | Sicily2 | Burgundy1 | Burgundy2 | Burgundy3 |
|---|---|---|---|---|---|---|---|---|---|
| walking (`HUMAN_Move`, `_AttackMove`, ...) | 251 | 143 | 129 | 175 | 184 | 196 | 109 | 167 | 94 |
| alarm (`OnAlarm`, `SetAlarmType`, ...) | 2395 | 312 | 268 | 870 | 521 | 441 | 292 | 993 | 169 |
| vehicles (`HUMAN_Drive`, `_BoardVehicle`, `Car_SetFuel`) | 2 | 2 | 61 | 71 | 30 | 31 | 32 | 36 | 0 |
| speech and subtitles | 48 | 17 | 37 | 24 | 43 | 93 | 54 | 72 | 59 |
| all or one of the side near something | 1 | 0 | 3 | 1 | 0 | 0 | 2 | 2 | 1 |

Dogs are only on Burgundy1. The scripts of a mission call 50 (Libya1, Libya3) to 72 (Brest) different functions, all nine together 102 (without comments, and without the handlers `On...` and `SetWhenever`); they set how a soldier thinks (`SETAIMODE_*`, `SETMODE_*`, `SETSIGHTRANGE`, `SETHEARRANGE`, `SetSniper`),
but **how it sees, hears, aims and picks its way is in the program, not in the files.**

### How they run [CONFIRMED: static; experiment, 2026-12-26]

`gamefiles/script_language.py` reads all 1123 scripts of the nine missions and those of the other maps, `session/script_machine.py` runs them. The addresses are those of `HD2DS.exe`.

* One pass every 0.1 s, in the order of the file. A script stands at one place and goes on until something takes time (0x435630, 0x435E50).
* `Whenever`: looked at from the last to the first when 500 ms have been summed up: in passes 7, 12, 17... The first that holds begins, is switched off and ends this look; the others wait for the next one, half a second later. `SetWheneverTime` gives
  one another period; that it is 500 without that is a [HYPOTHESIS] that fits all recordings.
* `SendSignal` (0x435410) is lost when the receiver refuses signals or this number, and when `OnDeath` or `OnAlarm` is about to begin. `OnSignal(n)` begins at once; otherwise the signal is kept (n below 32)
  until `_SignalReceived(n)` asks, which uses it up (0x43F320). `DisableSignals` also forgets those that are kept.
* `OnDeath` begins again in a script that has ended (0x43E540); when a script is over for good, and how long everything takes: `objectives.md`, "When scripts run".
* `_PlayerInRange(metres)` is the distance from the thing of the script to a living player. That thing is often a frame without a model in `scene2.bin`: `af1_18` wakes by the signal of `af1_18_a1`, 30 m around it.
* On the original the scripts of the soldiers begin 2 s after the others, at the start and when the map begins again. This server lets all begin at once.

**Who is hidden follows from the scripts alone.** At the start the same soldiers in the same pass as recorded on all nine missions (Brest 107, Burgundy1 62, Burgundy2 50, Burgundy3 45, Libya1 81, Libya2 91,
Libya3 65 until the recording ends, Sicily1 85, Sicily2 69); waking on Libya1 as in five recordings with three difficulties, within one pass, as long as no soldier has noticed anything.
359 of 359 soldiers of Libya3, Brest, Burgundy3 and Sicily1 stand where the map file says, at most 0.09 m beside it, and look the same way.

**Alarm:** a soldier who sees somebody of the other side or hears him shoot begins `OnAlarm` (`session/senses.py`, `soldiers.md`), unless `OnDeath` is about to begin (0x43E690); `_GetAlarmType` is the type of his last alarm.

`bur03_27` of Burgundy3 did not get up again on the original once a script of our own had let him lie down, nor crouch; `bur03_26` with the same script did, in three recordings (2026-12-26). Why is [UNKNOWN]; here both get up.

A scripted player who stood 265 or 275 m from the zone where he had begun when the round started (10.4 s) died in that moment on the original, cause 12, by himself, twice on Burgundy3 (2026-12-27); at 233 m, and there later in the round, he lived. The cause is [UNKNOWN]; no script of the mission does it. Here he lives. A real player cannot
get that far before the round.

**What this server leaves out:** after `EndScript` in `OnAlarm` a soldier fights, searches and comes back (`soldiers.md`) or gives up, and uses mounted machine guns and cannons. Soldiers drive, and fire the guns of cars. A question that it cannot answer makes the whole condition not hold:
`_SPGetGameType` (in no condition). Also without effect:
`CheckpointJoin` and `CheckpointSeparate` (they change the ways), `SetActorState` of a box, and everything that only a single player sees. Whether a hidden soldier can be hit is
[UNKNOWN]; here it cannot. Knives, grenades and the explosion of a destroyed car hurt soldiers of the map here as they hurt players; that has not been recorded on the original [UNKNOWN].

### What the scripts ask and do [CONFIRMED: static, 0x43F320 the questions, 0x435E50 the calls]

`session/map_scripts.py` answers and does it; `gamefiles/stands.py` knows where everything is: what `scene2.bin`, `actors.bin`, `sounds.bin` and `scene.4ds` have, and nodes inside placed models (`la_Bu1_Expl_00.F_Expl_sect00`).

| Question | Answer |
|---|---|
| `_PlayerInRange(m)` | how many living players are nearer than m to the thing of the script |
| `_EnemyInRange(thing, m)` | 1 if a living soldier of party 2 is nearer than m to the thing |
| `_FrameInRange(thing)` | the whole metres to it; 1000 if it is somebody dead |
| `_PlayerInBox(box)` | 1 if a living player is inside the box, which is as wide as the turned box reaches along the axes of the map |
| `_MP_AllTeamMembersAreInRange(side, m)` | 1 if one of the side lives and none who lives is farther than m; 0 at once while somebody dead can still come again |
| `_MP_IsTeamMemberInRange(side, m)` | 1 if one is nearer than m; the same exception |
| `_MP_IsItemInTeamInventory(side, item, who)` | 1 if somebody living has it, the highest slot first; `who` is that player from then on |
| `_ACTOR_GetState(thing)` | soldier 1 living, also when hidden, 0 dead; car 1, wreck 0; door 0 closed, 1 open, 2 while it opens, 3 while it closes, 4 locked; charge 0 free, 1 laid, 2 exploded, 3 hidden; gun 1, destroyed 2; thing with an animation 1, destroyed 0; photograph 0 or 1; place for the radio 0 or 1; switch its position; anything else 0 |

* `SetObjectiveStatus(n, status)` is told to everybody each time. `MP_EnableSpawnZone(zone, side)` gives a start zone away.
* `SetActorState`: a door opens (not 0) or closes; a locked one only rattles. A charge and a gun get the state, a thing with an animation is destroyed by any value but 666 [UNKNOWN what that does], a switch turns without a word to the clients.
* `Door_Lock(door, on)` locks only a closed door, its other wing with it. New parts of the door's message: 3 unlocked, 4 locked.
* `HUMAN_Kill(thing)`, `HUMAN_KillAllInBox(box)`: who is there dies; whether the box also reaches somebody hidden is [UNKNOWN], here not. The first also destroys a thing with an animation. `MakeExplosion(place, power, radius)`, both in thousandths, hurts but is not told to the clients.
* `Car_SetFuel(car, n)`: n tenths of a litre, at most a full tank. All scripts of the missions say 0.
* `FRM_MorphSpeechDelayed` lets its script wait for the line, whose milliseconds are in `tables\ingamesounds.def`, chunk 1050 (0x45D0C0); 2 s if it has none or less than 100.
* `OnUse` begins when a door, each of its wings, or a switch is used, by a player or by a script (0x43E590), unless `OnDeath` or `OnAlarm` is about to begin. With a door that is the moment of its message, 0.75 s after the player's
  action (0x624CC0), also when it is locked. The script then sees 2 or 3 for as long as the door moves: its angle (`f32` at 8, radians) divided by its speed (`f32` at 12), mostly 0.7 to 1.8 s (0x625AB0). Recorded on
  Burma1: the radio comes 0.42 to 0.57 s after the message of the door and goes with the next one, each of 15 times; on Czech4 the light after `Delay(1050)`, 1.27 s. Many doors close by themselves after 15 s (`map-objects.md`).

### Calls that the clients get

Message 4, then the number of the call in 9 bits (`session/script_calls.py`):

| Number | Call | Fields |
|---|---|---|
| 95 | `FRM_SetOn` | name with the capitals of the file, `u1` [CONFIRMED: experiment] |
| 108 | `FRM_MorphSpeech` and also `FRM_MorphSpeechDelayed` | name, `u32` line, two `u8` [CONFIRMED: experiment, Sicily2 and Burgundy3; the original sent 108 for every line of the second call and never its number 115] |
| 126 | `FRM_SetLightMap` | name, `u8` [CONFIRMED: static] |
| 131 | `FRM_SetGroupLightMap` | name of the group, `u8` [CONFIRMED: experiment, Czech4] |
| 127 | `FRM_CreateParticle` | `u8` which one, name [CONFIRMED: static] |
| 184 to 195 | the weather | `objectives.md` |
| 188 | `THUNDERSTORM_MP` | `u16` milliseconds [CONFIRMED: experiment] |
| 250 | `SUBTITLES_SetOn` | `u1` [CONFIRMED: experiment] |
| 251 | `SUBTITLES_SetText` | `u32` number of a text [CONFIRMED: experiment] |

`FRM_RotateY`, `PlaySound` and `printf` are not told to the clients. The original sent one 131 for a group on Czech4 (`whbuild815`, 0) 1.6 s after its start, before anybody did anything: this door is open when the map begins, and the program opens it once more then, which begins its `OnUse` (`map-objects.md`). This server does not.

**Sounds and who joins later** [CONFIRMED: experiment, Africa2, Burma1]. The roster names every sound (kind 4 in `sounds.bin`) that a script has set so far with `FRM_SetOn`, on or off, the last new one first,
and says of all that they are off: also of a radio that plays. Other things are not in it (the lights of Normandy; the tanks that wait hidden: on Sicily1 who joined after `Tank1` was switched off heard only of `Tank2`, on Sicily2 nobody was told of any), so who joins later sees them. A sound that the roster or the beginning of the map has told to be off is not told again here.

### What players can do

* **Putting the radio down**, only on Brest: action 34 with the entity of the place. Who has the item of its field 100 loses it, and everybody is told at once: the entity of the place, `u10` slot, `s16`
  object, then the action [CONFIRMED: static, 0x638010; experiment]. Without the item, or when it is there already, nothing is sent.
* **A switch** (kind 13) is used with action 3: the next position, after the last one the first again (0x63D9D0). The positions are the nodes `1`, `2`... of its model. Everybody gets the action. On Sicily2 it is the detonator.
* **A charge without a fuse** (all on Brest) stays laid [CONFIRMED: experiment].

### A mission from the beginning to the end [CONFIRMED: experiment, 2026-12-26]

Brest, three scripted players who stayed at the start, on the original and with the same plan on this server: the radio (objective 2), six charges (3 and 1), then objective 4, which all near `objectyves` fulfil.
Both sent the same messages in the same order, with at most 0.8 s between them: "subtitles on", the objective, 0.1 s later the text; after the last one "round over" for the Allies within a second and 5.3 s later the
beginning of the map with its objectives open again. What differs: chance (which sound, which lightning), and the 2 s by which the scripts of soldiers are late there.

## Files for the soldiers

* `actors.bin`, kind 3: 68 bytes. Byte 0 is 15, then `u32`: party, 1, health, eleven numbers: abilities, sight, voices and hearing (`soldiers.md`), and the number ("The roster"); then 7 bytes [UNKNOWN].
* `check2.bin`: the ways, below.

### Ways [CONFIRMED: game files, all 73 maps that have `check2.bin`]

Little-endian. Header of seven `u32`: mark `0x7ED00109`, length, number of points, of links, of names, and of the names of frames and of actors. Libya1 has 3427 points and 15263 links. Then:

* **Points**, 32 bytes each: position (3 `f32`), 7 bytes [UNKNOWN], `u8` radius in 1/16 m (0x5692C0), `u16` flags whose low six bits count the links, a byte [UNKNOWN], three bytes of cover, 6 bytes [UNKNOWN]. The bytes of cover (0x17 to 0x19) have a bit for each of eight directions (0x5125A0): something hides somebody there who lies, who crouches, who stands [CONFIRMED: static, 0x474F90; 97 to 99 % of the marked directions of 250 points are blocked within 20 m; who stands is only hidden where the other two are too]. The links follow at once: `u16` point, `u16` cost, about 224 for a metre. How far one can walk is the sum of the costs by 256 (0x50CD30).
* **Names**, 18 bytes each: `u16` point and 16 characters. They are what `HUMAN_Move` names; the program compares 16 characters without regard to capitals (0x507F60). All of the more than 1300 such calls of the nine missions name a point of their map.
* Then the names of frames and of actors with their points: `u16` point and the name up to a zero. They are doors, ladders and mounted guns; a door has two points of the kind 1 (byte 0x16), one on each side,
  which are linked (gates and cabinets of Africa5 and Arctic more). Read for the doors.
* **Roads:** behind the length of all this the same begins once more, for vehicles. All points that `HUMAN_Drive` names are there. Libya2 has 500, Libya1 8, Brest none.

**Which way** (0x50E950) [CONFIRMED: static; experiment on Burgundy2]: the search always goes on from the point with the lowest cost so far plus a guess, 256 times the sum of the distances along the three axes. Links are
looked at from the last to the first, of two equal points the later one comes first, and the search ends when it *sees* the last point. So it is not always the cheapest way.

**Doors on the way** [CONFIRMED: experiment, Burgundy3 on the original, a soldier sent by our own script through four doors, three recordings, 2026-12-28; `session/troops.py`]. Before a closed door a soldier stops, 0.6 m from its middle (0.57 to 0.64). 0.55 s
later everybody hears that the door is open, and nothing of his hand. He goes on when it has opened, 1.0 to 1.2 s after that. A door that stands open does not stop him. A door that was locked by `Door_Lock` opens in the same way; who joins
then hears that it is open and locked. The first three closed by themselves after 15 s, as after a player; the recordings end before the fourth would. From a leaf that opens to his side he steps back: 0.5 s after the message, 0.55 m at 1.16 m/s, along
the line through the door and past the point of the way there; he returns at 1.0 s. Four passages at two doors; at the two others, whose leaves open away from him, he stood still in all six. At the first door he was 0.6 m farther back than elsewhere already before the message, once
[UNKNOWN] why. A double door, a slower one and a door that somebody else opens were not recorded: here he steps back from the leaf that his way names, as long as it moves, and only when he opened it himself. Here he was 1.1 to 1.3 s ahead after four doors. That soldiers who fight or search do the same is a [HYPOTHESIS]: they go the same ways. Until 2026-12-28 soldiers here walked through closed doors.

### Animations and faces [CONFIRMED: static, 0x59B190; experiment]

* `HUMAN_SetAnim(name, a, b, goes on)`: part 18 to everybody at every call, also with an empty name, which ends the one before. `%%` in a script is one `%`. Only one that goes on is kept, with `b`, and stands in the
  roster for who joins later. Of the numbers only their place is known: they look like milliseconds of blending [HYPOTHESIS].
* `FRM_SwitchFaceTexture(frame, texture)`: no client is told; the roster has the texture. One script gives them in turn on Libya1, Sicily1, Sicily2 and Burgundy1; on Brest, Libya2 and Burgundy2 every soldier's own script names its face; Libya3 and Burgundy3 have no such call.
* Compared with the recordings: the faces of Brest, Burgundy2 and Libya3 are the same, on Sicily2 but for the random beginning; on Burgundy2 the animations of ten soldiers in one minute come in the same order; the time between two of them is up to 3 s off.
* All 111 animations in the recordings of eight maps are of soldiers who could be seen. This server sends those of hidden ones too [UNKNOWN on the original].
* That the dead play nothing is local policy [UNKNOWN on the original].

### Walking [CONFIRMED: static for the calls; experiment, nine missions on the original and Libya1 with scripts of our own, 2026-12-26]

* `HUMAN_Move` (31) goes to a named point; `HUMAN_AttackMove` (32) is the same as long as nobody fights. `HUMAN_MoveToFrame` (51) and `MoveFromFrame` (53) take the point nearest to a place, at most 5 m from it: some metres before a thing, or away
  from it. `HUMAN_MoveRandomRadius` (54) takes one of the points within that way. The script goes on when the soldier is there, and at once if it is there already or no such point exists (0x443B50, 0x597AB0).
  An event does not end the walk: only another order or `HUMAN_Stop` does; here an order without such a point does not end it either [HYPOTHESIS, from 0x443B50: the soldier is not told anything]. Somebody hidden stands still and goes on when it is shown [HYPOTHESIS].
* `HUMAN_TurnAt` (62) and `TurnAtNearestPlayer` (67) turn without holding up the script.
* The way begins at the nearest point; the soldier goes straight to the one after it. It stops 0.05 m before the last (0x564AC0).
* **Corners** are cut [CONFIRMED: experiment, 89 walks]: as soon as the straight line to the point after the next passes the next one within its radius, that is where the soldier goes. The rule was found by comparing; the program's own code for it was not read.
* **Comrades** [CONFIRMED: experiment, Burgundy3 on the original, scripts of our own for eight soldiers, two recordings, 2026-12-28; the program's own code (0x563C60 and what it calls) was not read]. Nobody walks through another one. Who stands in the way
  is passed about half a metre beside, and the turn aside begins 1.6 m before him. Two who met on one line both turned aside, and one of them stood for half a second first; they passed 0.65 to 0.9 m from each other. Whoever comes to a point where somebody stands stops 0.55, 0.68, 0.79 and 0.85 m from him, twice before him and twice behind;
  a point on the way that is taken is left out. Which point a soldier who fights chooses does not depend on that (0x5529B0, 0x54DB30), so two can choose the same; of two on their way to one place the nearer one counts here as if he stood there already (local policy). Here the same (`Walk.make_way`), always before him, and only where no wall is in the way of the step aside. Of two who go side by side to the same point one stands for half a second [HYPOTHESIS].
  A row of men who stand closer than about 0.8 m is walked through. Not at doors, where all stop at the same place [UNKNOWN], and not for players [UNKNOWN]. In a run of 150 s on each of the nine missions some pairs still come nearer than 0.35 m, for less than 3 s, one pair on Libya2 for 9 s; before they stood in each other for as long as nothing happened.
* **The five bits above the stance in a state are how somebody goes**, not what it holds: 0 silent, 1 walking, 2 on guard, 3 running. A soldier who has not walked yet has 3; without a `SETMODE` it walks with 1.
  `HUMAN_WeaponOnArm` changed neither this nor the speed.
* **Speed** in metres a second:

  | | silent | walk | guard | run |
  |---|---|---|---|---|
  | standing | 0.867 | 1.8 | 0.63 | 3.87 |
  | crouching | 0.442 | 0.896 | 0.896 | 2.757 |
  | lying | 0.274 | 0.656 | 0.656 | 1.1 |

* **Turning** before a walk: a standing guard needs 1.15 s for half a turn, 0.6 to 0.7 s for 130 to 140 degrees, 0.45 s for a quarter, 0.2 s for 60 to 70 degrees; the others 0.4 to 0.5 s standing, 0.7 to 1.0 s crouching and 0.5 s lying for half a turn.
* **States.** About every 0.05 s a step and the velocity (8 bits on each axis, 7.31 to 7.40 m/s at the end of the scale, never a height), about once a second the whole place with the direction. A bend changes the velocity only: a new direction is told, with the whole place, when the way is more than 45 degrees off the direction told last (16 told ones are 46 to 85 degrees, of 6300 other states none is over 46 [CONFIRMED: experiment, eight maps and Libya1]). Until then even the whole place repeats the old direction, also the one at the end of a walk (ten stops on Burgundy2). The turn before the next walk is counted here from that direction; not compared.

This server does the same. On Libya1 the four guards on the walls were at most 0.6 m beside the recorded track, and half a second off after a minute. Of 89 recorded walks on four maps 82 stay within 0.3 m of
the recorded places the whole time (59 without the radii); six are up to 0.9 m off. One, in the first second of the recording of Burgundy2, is 3.5 m off [UNKNOWN why]. Heights are at most 0.14 m beside the recorded ones on Brest, Libya1 and Libya3, and 0.74 m in that one walk of Burgundy2. **Left out:** the height of a point that is cut off (the soldier goes evenly to that of the next one; between points drawn at random that is up to 4.1 m beside the stretch he is on, on Libya3),
the way that soldiers make for players, five places on Libya3 and one on Libya1 where they stop already 0.25 to 0.5 m before the point [UNKNOWN], turns of less than 55 degrees [UNKNOWN], `HUMAN_LookAt`, `HUMAN_LookAround`, and heights other than those of the points: the original follows the ground between them.

### Driving [CONFIRMED: static for the rules; experiment, 2026-12-27: 18 drives on six maps on the original, where scripts of our own let the drivers start at once]

`session/drivers.py` and `session/driving.py`.

* `HUMAN_BoardVehicle(car, 1, seat)` puts a soldier into a car as at a gun, from wherever he is: part 3 with action 3 to everybody, then the fuel. From then on his own states say nothing more: on the original they keep the place where he stood, and the yaw of the car's front at that moment. Here he looks along as the car turns [HYPOTHESIS].
* `HUMAN_BoardVehicle(car, 0, seat)` takes him out: action 5, and his next state with a place, 0.06 to 0.72 s later, has him beside the car [CONFIRMED: experiment, 2026-12-28, Burgundy2, Libya2 and Libya3: 27 parked cars of ten models, every seat once or twice]:
  * He stands on the ground (0.03 to 0.06 m above what the map says), as far to the front as his seat and on its side of the car; from a seat in the middle to the right.
  * Metres from the middle of the car: Kübelwagen of Libya2 1.41, BMW 1.57 on the driver's side and 1.43 on that of the sidecar, jeep 1.64, Citroën 1.70, `thor2` 1.75, half-track 1.89, Opel truck 2.26, Panzer III 2.70, Tiger 3.29.
  * The properties of a seat's node begin with `SEAT` and digits, each a mark that the program keeps as one bit (0x615180). The four seats in the load area of the Opel have the mark 9, and who leaves them stands at a corner of the tail: 1.75 beside the middle and 3.71 behind it.
  * Not in the car's definition as a number of its own, and the code that finds the distance was not found [UNKNOWN]. The width does not decide it alone: that Kübelwagen, `thor2` and the half-track are as wide as each other (0.93 to 0.96 m to a side). Here it is fitted: 1.564 times half the width of the boxes `BODYCOLB`, and 0.414 m, which is at most 0.12 m off, but 0.5 m for that Kübelwagen; for a model that was not recorded nobody knows.
  * On the map the places differ more for three cars of Libya3: `hammer1` 0.2 to 0.6 m, `hammer2` 0.1 to 0.8 m, `la_opelfaf_1` 0.2 to 0.3 m; for the others, that Kübelwagen aside, up to 0.16 m. Probably these three stood otherwise on the original than here (the places fit half-tracks turned by 7 to 8 degrees) [HYPOTHESIS]. What the original does when something stands there is [UNKNOWN]; here he stands there all the same.
* `HUMAN_Drive(point, speed)` (0x443B50, 0x57ABF0) does something only for a driver. The speed is in km/h, times 0.28 m/s, below 0 backwards. The script goes on when he is there. A name that is no point of the roads stops the car with all brakes, and the script goes on at once.
* `HUMAN_DriveNearPlayer(speed)` (0x444B6E): the point of the roads nearest to the nearest living player, at most 20 m from him; then one of the points at most 20 m of road from it, by chance. Libya2 calls it with 15.
* **Way** (0x55C0B0): from the point nearest to the car, at most 10 m away, over the roads. At a bend the point moves to the inner side, at most by its radius. Between two points runs a cubic; its direction at each is half the way from the point before to the point behind.
* **Aim** (0x57BCC0): he looks for the nearest of the next three pieces and aims at 1.3 times the share of it that he has done. A piece of which he does not come nearer to the end for 5 s is left out. Who stands (below 0.05 m/s) for 3 s goes backwards for 3 s. He is there within 2 m of the end, or when he is past it.
* **Wheel and pedals** (0x57D090): within 3 m of the curve he looks more and more along it. The wheel is the angle by 90 degrees. He wants `speed * (0.3 + 0.7 * (1 - |wheel|))`, on the last piece within 4 m of the end times the square of the distance by 16. Throttle `(wanted - v) / wanted`, brake `(v - wanted) / v`; below 0.05 he leaves them.
* **How the car answers** the original works out with springs, tyres and gears. Here it is one set of numbers for cars and one for tanks. How tight it turns is measured (1 / 0.29 m and 1 / 0.35 m at the full lock), the rest is fitted. Over drives of 90 to 480 m the place at each time is then on the average 2 to 7 m off for tanks, 3 to 13 m for the
  cars of Libya, and up to 30 m, which is 3 s, on the roads of Burgundy, where they are faster than here. The track itself is within decimetres on straight roads. The ground under the car comes from the map's files.
* **States** of such a car come every 0.1 s, about once a second with the whole place (`message-fields.md`). Here always with the whole place, and a car that stands without an order only once a second, like all others.
* On this server the truck of Burgundy1 passed the sharp bend at (-56, 19) 29 s after it had begun to move, on the original after 26 s, with the same points and speeds. Turn, steering and velocity in the messages agree at the same places.
* **Parked cars settle when the map begins** [CONFIRMED: experiment, 27 cars of seven maps]: the files have most of them level, also on slopes, but the states of the original lean as the ground does (within 0.03 of our own reckoning from the ground at four points) and their middles are 0.08 to 0.27 m above the
  ground, mostly 0.13 [UNKNOWN] what makes the difference; here always 0.13 (`Drivers.lay`). It matters: the second Panzer of Sicily2 leans back by 10 degrees and cannot get its cannon low enough for the targets of its script, on the original as here.

* **People, walls and barriers in the way**: `session-transport-31568.md`, "Collisions".

**[UNKNOWN] and left out:** what a passenger does who sees an enemy (here he stays), wheels that are shot off (here he drives on as before). Not seen with a real client.

## What is not known

* The 3 bits at the end of the roster entry; whether a hidden soldier can be hit; what killing a comrade costs: recordings or static.
* Of the mind of the soldiers: `soldiers.md`, "What is still [UNKNOWN]". What cannot be found is left out (`AGENTS.md`, "Never invent").
