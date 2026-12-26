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

This server loads all nine; what of them it plays is told under "Rules" and "How they run".
Their sizes are those of the original, read from the running server (`0x9D63B0` in `HD2DS_SabreSquadron.exe`: low x, y, z, a zero, high x, y, z), on all nine, 2026-12-26. Two are not what the
files give and stand in `map_objects.py` as measured: Burgundy1 reaches down to -158.30293, Burgundy2 up to 34.52779; what reaches so far is [UNKNOWN].
One plate of the motorcycle `la_bmwr75` (Burgundy1, Burgundy2) has no settings. The program takes -1 for its health and its material [CONFIRMED: static `0x4D14C0`], so its threshold comes from
outside the table; what a hit there does is [UNKNOWN], and this server leaves the plate out.

## Messages

**A soldier of the map is told about like a player.** Its number is that of any thing (32 and its place in the list of `scene2.bin`, then `actors.bin`: `map-objects.md`; the soldiers of Libya1 begin at 95), and after it come the same parts as for a player: hit, voice, item moved
or dropped, animation, action. In the state records it has the same fields as a player: way, velocity, direction, actions with aim and muzzle, what it holds, stance.
All states of the five recordings and all messages about soldiers were read that way to the last bit. Not read are calls 250 and 251 of the scripts [UNKNOWN].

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

Kind 23, `d_navplace` on Brest, has 2 bits, 0 there [UNKNOWN what it is].

This server writes the same roster for all 735 soldiers but for those faces and animations, and for Burgundy3 the same as recorded up to the states of the objectives. What else differs: the places of cars that have settled, boxes that are filled
again, two charges of Burgundy1 that a script hides, the sounds and the states of objectives that scripts set (B39).

## Rules

* **Lives** [CONFIRMED: static, 0x6DEAB0, 0x78AC00, 0x6DD180; experiment]. `cooplives` is one supply for all players; -1 means no limit. The first start after joining takes none, each later one takes
  one, also when the player still lives. Who asks when none is left gets no answer. When the map begins again the count starts at minus the number of players who had a soldier, so that the
  first life of each is free again: -2 was recorded with two. `teamlives 0` gives every player a supply of that size.
  Only -1 means no limit: with -2 or less nobody comes again. The administrator can set that here too.
* **End** [CONFIRMED: static, 0x6DA820; the loss also by experiment]. Looked at once a second, not in the warm-up:
  * no objective is open any more, whether done or failed: the Allies win. Objectives with status 4 do not count; if all have it, nobody wins this way;
  * no player lives and no life is left: the Axis win, and every open objective gets status 2;
  * **`roundlimit` and `pointlimit` are not looked at in this style.**
  Then come the clock and "round over", and 5.3 s later the map begins again (one recording). Rounds won are not counted and stay 0. Points and kills of the players go on.
* **Objectives** give no points; only the style with objectives does that [CONFIRMED: static, 0x6DC720].
* At most 6 players [CONFIRMED: static, 0x7A23E0; experiment]. Without options the original sent `maxclients 6`, `pointlimit 0`, `friendlyfire 1`, `cooplives 30`.
* The zone is chosen as in an occupation: the wanted one, or the only one of the side; otherwise "no start". Nobody comes too late, and there is no VIP [CONFIRMED: static, 0x6DF640].
* **`coopdifficulty`** (1 to 4, default 3) reaches the scripts of Libya1 and Burgundy3 as `_SPGetGameDifficulty` and changes the health of the soldiers ("The roster"). What else it changes is [UNKNOWN].
* **Start zones** are opened by scripts, `MP_EnableSpawnZone(zone, 1)`, on all nine maps.

## Scripts [CONFIRMED: game files]

The language is that of `mpscripts.dta` (`docs/reference/objectives.md`), but whole programs: variables, `goto`, `Label`, `Block`, `if`/`else`, `Whenever` with ranges and signals, `OnAlarm`,
`OnAlarmDone`, `OnDeath`, `OnSignal`. The reader of today (`gamefiles/scripts.py`) knows a few fixed kinds of blocks; that is not enough here. Calls in the text of all missions, comments left out:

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

`gamefiles/script_language.py` reads all 1123 scripts of the nine missions, `session/script_machine.py` runs them. The addresses are those of `HD2DS.exe`.

* One pass every 0.1 s, in the order of the file. A script stands at one place and goes on until something takes time (0x435630, 0x435E50).
* `Whenever`: looked at from the last to the first, so the first in the text wins, when 500 ms have been summed up: in passes 7, 12, 17... It is switched off when it has come. `SetWheneverTime` gives
  one another period; that it is 500 without that is a [HYPOTHESIS] that fits all recordings.
* `SendSignal` (0x435410) is lost when the receiver refuses signals or this number, and when `OnDeath` or `OnAlarm` is about to begin. `OnSignal(n)` begins at once; otherwise the signal is kept (n below 32)
  until `_SignalReceived(n)` asks, which uses it up (0x43F320). `DisableSignals` also forgets those that are kept.
* `OnDeath` begins again in a script that has ended (0x43E540).
* `_PlayerInRange(metres)` is the distance from the thing of the script to a living player. That thing is often a frame without a model in `scene2.bin`: `af1_18` wakes by the signal of `af1_18_a1`, 30 m around it.
* On the original the scripts of the soldiers begin 2 s after the others, at the start and when the map begins again. This server lets all begin at once.

**Who is hidden follows from the scripts alone.** At the start the same soldiers in the same pass as recorded on all nine missions (Brest 107, Burgundy1 62, Burgundy2 50, Burgundy3 45, Libya1 81, Libya2 91,
Libya3 65 until the recording ends, Sicily1 85, Sicily2 69); waking on Libya1 as in five recordings with three difficulties, within one pass, as long as no soldier has noticed anything.
359 of 359 soldiers of Libya3, Brest, Burgundy3 and Sicily1 stand where the map file says, at most 0.09 m beside it, and look the same way.

**What this server leaves out** until B39 to B41: a script stops for good at a call that lets a soldier walk, turn, drive or attack. A question that it cannot answer makes the whole condition not hold.
So nobody is alarmed, and who wakes only by another's alarm (`af1_27` to `af1_29`) stays hidden. Objectives are not set by scripts yet, so a mission cannot be won. Whether a hidden soldier can be hit is
[UNKNOWN]; here it cannot. Knives, grenades and the explosion of a destroyed car hurt soldiers of the map here as they hurt players; that has not been recorded on the original [UNKNOWN].

## Files for the soldiers

* `actors.bin`, kind 3: 68 bytes. Byte 0 is 15, then `u32`: party, 1, health, eleven numbers that look like an age and abilities (29, 80, 95, 50, 80, 50, 30, 20, 50, ...) [HYPOTHESIS, order UNKNOWN], and the number ("The roster"); then 7 bytes [UNKNOWN].
* `check2.bin`: the graph of the ways, 3427 points and 15263 links on Libya1. Mark `0x7ED00109`, length, number of points, links and names, then the points with their position, the
  links, and the names of points (`car10`) [CONFIRMED: game files for mark, counts, position and names; the rest UNKNOWN]. 73 maps have such a file, not only these nine.

## What is not known, and stops which task

| Question | Task | How to find it |
|---|---|---|
| The 3 bits at the end of the roster entry; whether a hidden soldier can be hit; what killing a comrade costs; the end by objectives in a recording | B39, B41 | recordings; static |
| Calls 250 and 251 of the scripts; it is enough to know their bytes for B38, their meaning for B39 | B38, B39 | static; the scripts that ran at that moment |
| Time of each function, what goes on at once | B39 | recordings of scripts without soldiers in a fight, as for B34 |
| Fields of `check2.bin`, choice of the way, speeds | B40 | static; recorded tracks of soldiers without players near |
| Sight, hearing, alarm types, aim, rate of fire, effect of the difficulty | B41 | static first, then recordings with players at set distances |

If the last row cannot be found, the soldiers must not get a made-up mind (`AGENTS.md`, "Never invent"): then B41 stops, B42 and B43 with it, and the human decides.
