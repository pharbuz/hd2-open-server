# Cooperative games (specification, no code yet)

Only Sabre Squadron has cooperative maps: nine missions of style `cooperative` in the `mpmaplist.txt` of `SabreSquadron.dta`. The players are the Allies, the enemies are soldiers
of the map whom the server leads. The tasks are B38 to B43 in `PLAN.md`; this file says what is known and what each of them still has to find out.

Evidence, if nothing else is said: [CONFIRMED: experiment], `HD2DS_SabreSquadron.exe` in LAN mode, Libya1, two scripted players, 2026-12-25 (five recordings, local only).
`cooplives` was 30 in the first two (what the server sent without the option) and 1 in the others; `coopdifficulty` was 1 in the third and 3 in the others.
**A real client has not been seen in this style.**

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

Today's server refuses all nine: `playable` does not know the state of kind 3. Burgundy1 and Burgundy2 fail earlier, their `D_ZONE00` has no `HP` number (`load_objects`).

## Messages

**A soldier of the map is told about like a player.** Its number is that of any thing (32 and its place in the list of `scene2.bin`, then `actors.bin`: `map-objects.md`; the soldiers of Libya1 begin at 95), and after it come the same parts as for a player: hit, voice, item moved
or dropped, animation, action. In the state records it has the same fields as a player: way, velocity, direction, actions with aim and muzzle, what it holds, stance.
All states of the five recordings, and all but one of the messages about soldiers, were read that way to the last bit; that one, when the round began
again, has the part "new equipment" of a soldier, whose fields differ from a player's [UNKNOWN].
Not read either: calls 250 and 251 of the scripts [UNKNOWN].

* **Roster.** Kind 3 has an entry among the things. It names items and has the 256 empty bits of a player's equipment; no position of a soldier was found in it. The exact fields are [UNKNOWN].
* **Before the round.** The first states name every soldier; then each gets part 22 (`hidden`) with 1, in groups 0.1 s apart. From then on the states leave it out.
* **Waking.** Part 22 with 0, and the soldier is in the states again. It is what `HUMAN_Suspend` in the scripts does: `af1_05`, whose script waits for `_PlayerInRange(100)`, woke when the first
  player started. While players stood in the first zone 4 to 6 of 81 soldiers were awake, in the fights up to 23.
  Four shots at the place of one that was still hidden did nothing [HYPOTHESIS: it cannot be hit; the aim was not checked].
* **Shots at soldiers.** Hit with health and place as for a player, the voice of a death; the one who shot gets 1 point and 1 kill. Soldiers hurt and kill players in the same way, `by` is their number.
* **Alarm.** A soldier takes the gun from the shoulder into the hands (part "move item") and shoots; often voice 121 comes with it. One (`add_17`) manned a mounted gun: action 3 with the number of the gun.
* **Clock (8).** Between the map's time and the two team scores stand 15 signed bits: the lives that were used. 0 until a life is used; -1 after the round began again, before anybody started [reason UNKNOWN].
* **Amount.** About 20 datagrams a second to each player; 1.3 to 1.8 KB/s before a fight, 1.6 to 3.8 KB/s in one. In the second in which the round began again 16.8 KB, because every soldier is told about.

## Rules

* **Lives.** `cooplives` is one supply for the whole side. The first start of a round takes none, each later one takes one, also when the player still lives. With `cooplives 1` the second
  player who asked got no answer, and neither did the first one the next time (one recording). The game's own configuration files have -1; what it means was not tried [HYPOTHESIS: no limit] (B38).
* **End** (one recording). When no player lives and no life is left, 0.6 s after the last death: every open objective gets status 2, then the clock, then "round over" with the Axis as winner; 5.3 s later the round
  begins again as in other styles. The end by objectives, by `roundlimit`, and the points for objectives were not recorded [UNKNOWN].
* **`coopdifficulty`** (1 to 4, default 3) reaches the scripts of Libya1 and Burgundy3 as `_SPGetGameDifficulty`. What else it changes is [UNKNOWN].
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

## Files for the soldiers

* `actors.bin`, kind 3: 68 bytes. After one byte 16 numbers and flags; from the fifth on they look like abilities (80, 95, 50, 80, 50, 30, 20, 50, ...) [HYPOTHESIS, order UNKNOWN].
* `check2.bin`: the graph of the ways, 3427 points and 15263 links on Libya1. Mark `0x7ED00109`, length, number of points, links and names, then the points with their position, the
  links, and the names of points (`car10`) [CONFIRMED: game files for mark, counts, position and names; the rest UNKNOWN]. 73 maps have such a file, not only these nine.

## What is not known, and stops which task

| Question | Task | How to find it |
|---|---|---|
| Fields of the roster entry and of a soldier's "new equipment"; end by objectives and by `roundlimit`, points for objectives; `cooplives -1`; -1 in the clock after a restart; whether a hidden soldier can be hit | B38 | recordings; static |
| Calls 250 and 251 of the scripts; it is enough to know their bytes for B38, their meaning for B39 | B38, B39 | static; the scripts that ran at that moment |
| Time of each function, what goes on at once | B39 | recordings of scripts without soldiers in a fight, as for B34 |
| Fields of `check2.bin`, choice of the way, speeds | B40 | static; recorded tracks of soldiers without players near |
| Sight, hearing, alarm types, aim, rate of fire, effect of the difficulty | B41 | static first, then recordings with players at set distances |

If the last row cannot be found, the soldiers must not get a made-up mind (`AGENTS.md`, "Never invent"): then B41 stops, B42 and B43 with it, and the human decides.
