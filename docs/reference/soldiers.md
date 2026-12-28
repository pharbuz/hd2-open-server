# How the soldiers of a cooperative mission notice and shoot (B41; so far this server has sight, the hearing of shots and the alarm that they raise, `session/senses.py`, and who fights shoots from his place, `session/minds.py`)

Found on 2026-12-26 in `HD2DS.exe` by reading the program; `HD2DS_SabreSquadron.exe`, which runs the cooperative missions, has the
functions of sight, noises, hearing, aim, fire and difficulty at the same addresses, the same but for addresses in them, and all 255 numbers that they load are the same. Sight and hearing were recorded ("Sight on the original", "Hearing on the original"). **[CONFIRMED: static]** says that the program holds a rule, not that a mission shows it. Before code depends on
one, a check from the end of this page has to be made on the original.

## What a soldier brings along

Kind 3 of `actors.bin`, 68 bytes ("Files for the soldiers" in `cooperative.md`): after the byte 15, the party and a 1 come twelve `u32`, copied in this order into the soldier (0x5AB190, `+0x11C` to `+0xEC`)
[CONFIRMED: static; game files]. The names are those of `HumanStore.def` (`session-transport-31568.md`).

| Number | What | Among the 702 enemies of the nine missions |
|---|---|---|
| 0 | health | 200 to 800, mostly 400 |
| 1, 2 | strength, stamina | 18 to 80; 50 to 80 |
| 3 | reactions | 60 to 100, mostly 80; one of Libya3 has 10 |
| 4 | shooting | 7 to 100, mostly 40 to 60 |
| 5 to 8 | morale, stealth, first aid, locks | |
| 9 | **sight**, in metres | 10 to 184, mostly 50, 75 or 120 |
| 10 | set of voices | 5 to 12 |
| 11 | **hearing**, in metres | 5 to 190, mostly 100 or 80 |

Scripts replace numbers 9 and 11 with `SETSIGHTRANGE` (call 0xD3) and `SETHEARRANGE` (0xD4) [CONFIRMED: static].

## Sight [CONFIRMED: static, 0x571850, 0x5B3150, 0x4896C0]

Somebody is **noticeable** when he is near enough and in front, both reckoned on the ground plan but the distance, which is that in space:

* **Distance** from head to head at most the smaller of two: the sight of the soldier, and how far the other one can be seen:
  * lying 50 m, crouching 70 m, standing or in a vehicle 100 m; in motion times 1.05, 1.2, 1.3, 1.6 or 1.8, by the kind of motion (bits 0x1000, 0x8000, 0x2000, 0x4000, none of them) and then at least 2, 4, 5, 10 or 15 m;
    a player who moves lying gets 1.6 (measured below), when the others come is [UNKNOWN];
  * at least 300 m lying, 380 m crouching and 450 m standing within 8 s after his last shot (7 s for people of a list that is [UNKNOWN]). **Not for players on a dedicated server** (measured below);
  * times the **light** on him (`+0xDA4` of his model), 0 to 1, so it can only shorten the sight. **Not on a dedicated server** (measured below). In the program it is computed from the lights of the scene at his place when he is set up (0x7F9310, 0x6DFD30): of each light
    2 * power * (0.3 red + 0.6 green + 0.1 blue); kinds 1 and 2 fall off with the distance and are blocked by what stands between, kind 3 has only a direction and is blocked by something within 100 m, kind 4 always counts, the others do not;
  * lying also times a number of the ground under him, crouching times the mean of that number and 1: the function hands back 1 (0x4A1D10). The dead: 50 m times the light.
  * The program also takes the range of the camera of the scene into account (0x4831B0). That of the game's own camera is chunk 0x3011 of `scene2.bin` (60 m on Brest, 120 m on Burgundy3), but it does not count on a dedicated
    server (measured below); a new camera has 1000 m (`LS3DF.dll`), more than anybody can see.
* **Direction:** inside a triangle with the soldier's head at the tip, 50 degrees to both sides of where the head looks, as deep as the distance above. While the head is turned away from the direction at `+0x10` of the
  mind (that of the body [HYPOTHESIS], what writes it was not looked for), the triangle opens by that angle on the side **away** from this direction, but no side gets past 1.4 rad (80 degrees): body at 0, head at +30, seen from -20 to +110.
  Height does not count.
* A mind of kind 3 (`+0x48`; comrades and prisoners, parties 4 and 5, after `EndScript`, 0x598E30) has 60 degrees, 1.3 times the distance, and no sight of its own.
* **Who looks at whom** (0x5ACED0): the parties 1 and 4 are enemies of 2 and 5; nobody is an enemy of 3.
* **Free line:** then a ray goes from the head to one point of the other one's body after the other, one at a time, in turn. The five points are the bones `d` (breast), `z` (head), `i` and `m` (arms), `q` (a leg) of the soldier's model (0x48A580). Each point is remembered as seen or not.
  The ray passes faces and boxes of `tree.klz` with the flag 0x10 (0x4896C0, 0x7422B0): barbed wire, borders for enemies, some canvas. Which moving things it leaves out (mask 0x2CC108) was read only for the kinds 0x4000 and 0x800, a ladder and a supply box [HYPOTHESIS]: the first does not count, the second does. Somebody is **seen** from the first free point on, and **lost** when no
  point is free any more or he is not noticeable. A soldier without senses (bit 0x40000000, `HUMAN_SETEVENTS` below; hiding him sets it too) neither sees nor hears (0x5B27C0); bit 0x800 blinds as well.
  **A car in between hides him**, unless he sits in it (0x4896C0). The looker's own car has no such exception on the original; here it does not hide, but for the Panzer's cannon ("At the gun of a car"), because the gunner of the Tiger sees. What of a car hides is a [HYPOTHESIS]: here all of its model, also panes and parts that are shot out, and a wreck like the whole car.

**How often** (0x48ACA0): all pairs of one who sees and one who is seen come up in turn, each time in both directions, beginning 4 s after the start of the map. The program aims at as many pairs a second as there are pairs; for the time measured see below.

Being seen raises the event 0x30000001 in the mind of the soldier, being lost 0x10000002 (0x576680, 0x576770), and only the first one can wake `OnAlarm` of his script (bit 0x20, 0x599AF0).

### Sight on the original [CONFIRMED: experiment]

Recorded on 2026-12-26 with the original Sabre Squadron server: Burgundy3 (soldier `bur03_26`) and Brest (`z4_venkur`), all other soldiers suspended by scripts of our own. The soldier stood still with alarm type 32 only and crouched for a moment in `OnAlarm`, which
shows in his state. A scripted player was put before him for 2.2 to 6 s, then behind him.

| What | Seen at | Not seen at | Rule |
|---|---|---|---|
| standing still, sight 200 | 44.6 to 97.7 m | 103.2 m | 100 m |
| crouching | 66.3 m | 71.2, 76.4 m | 70 m |
| lying | 44.6 m | 50.2, 55.8, 60.1 m | 50 m |
| lying, 0.5 m/s | 55.8 to 78.7 m | 82.3, 89.0, 93.0 m | 50 * 1.6 = 80 m |
| lying, 1 m/s; 2 m/s | 55.8 to 76.4 m; no nearer place tried | 83.3 m; 82.3, 89.0, 93.0 m | the same |
| crouching, 0.5 or 1 m/s | 76.4 to 101.1 m | 83.3 m; 113.5 m, once | 70 * 1.6 = 112 m fits |
| standing, 1 to 5.5 m/s | 103.2 m | not tried further | more than 100 m |
| his own sight from `actors.bin`, 60 | 55.8 m | 60.1 m | 60 m |
| `HUMAN_SETSIGHTRANGE(30)` | 29 m | 31 m | 30 m |
| angle, at 14 m | -60 to +43 degrees | -64, +45 degrees | see below |
| a closed door between them (Burgundy2, `ge_bednar_out`, 4.8 and 9.6 m) | open, 2 of 2 and 1 of 1; 1.0 s after it had begun to open | closed, 2 of 2 and 2 of 2 | closed doors hide |
| Brest, where chunk 0x3011 says 60 | 61 to 82 m, on a narrow free line | often from 77 m on, always from 85 m | the chunk does not count; the limit there is [UNKNOWN] |

* **What is thin:** 1.6 is measured for lying at 0.5 m/s only (1.57 to 1.65); the runs crouching, standing and lying at other speeds fit it, but their upper places were tried once or may be hidden. He did not see a crouching player at 60.1 m, nor one in motion
  at 83.3 m, though he saw one further away on other lines: something hid him there [HYPOTHESIS].
* **Light:** Brest is the darkest mission. By its lights (chunks 0x4040 of `scene2.bin`) the open ground where the player appeared, and the places at 57 and 72 to 82 m, have 0.35: one of kind 4 and no lamp in range. With the rule of the program he would be seen up to 35 m, or 56 m
  in motion. He was seen standing at 57, 72, 74.5, 76, 77, 79 and 82 m, and walking at 57, 61 and 72 m. So the light is left out on a dedicated server; why was not looked for.
* **Late cases:** the player at -63 degrees and the one in crouching motion at 103.2 m were gone for 0.17 s and 0.12 s when he crouched, 2.4 and 2.7 s after they came. They count neither as seen nor as not seen.
* **Angle:** 103 to 109 degrees in all, not even on both sides. That is what the rule of the triangle gives when the head is turned by about 6 degrees to the left: 50 - 6 on the right, 50 + 2 * 6 on the left. The turn itself was not measured
  [HYPOTHESIS]; it may come from the way he holds his weapon.
* **Shots:** a player who shot six times at 101 and 103.2 m, and crouching at 71.2 m, was not seen, while a second player got the shots; at all three places players were seen in other runs. One weapon was tried. In the program the time of the last shot goes back to 0
  (0x5B3FD0) only from the function that fires a weapon on the machine itself (0x4AC320); that a player's shot does not pass through it is concluded from the runs.
* **Time:** from the first state at the new place to the crouching it took mostly 0.3 to 1.5 s on Burgundy3 (but see the late cases) and up to 2.1 s on Brest. On Burgundy3 the moments repeat every 1.9 s, with two looks in it. How the program comes to 1.9 s and not 1 s is
  [HYPOTHESIS]: some rows of the list cost twice.
* **When a player is lost** is [UNKNOWN]: after he had stopped at 103.2 m the soldier was alarmed again up to 3.2 s later. The message that stopped him gave no speed, so the server may have kept the old one.
* **Still seen:** `HUMAN_SetAlarm(False)` while the player stood there raised the next alarm within 0.4 s, as the program says.

### This server beside the original (2026-12-26)

The same scripts and the same scripted player, Burgundy3, `bur03_26`, sight 200, ten times each:

| Distance | Original | This server | Median time to the alarm |
|---|---|---|---|
| 44.6 m | seen 10 of 10 | 10 of 10 | 0.81 and 0.49 s |
| 97.7 m | 10 of 10 | 10 of 10 | 0.78 and 0.69 s |
| 103.2 m | 0 of 10 | 0 of 10 | |

The door of Burgundy2 gives the same on both, as long as it is open. Left out here: the leaf of an open door hides nobody; cars and other people hide nobody; the dead are not looked at; a mounted gun hides the player who sits at it; somebody in a car counts as in motion only by his own state, not by the car's (what the original does is [UNKNOWN]); the byte +5 of a script, with which the program lets no alarm begin (0x43E6C1, [UNKNOWN] what sets it), is not known here; each pair has its turn every 0.95 s, however many there are.

## Hearing [CONFIRMED: static, 0x45A8A0, 0x5B2A20]

A noise has a near and a far distance, those of the first sound of its group in `Tables\IngameSounds.def` if the caller gives none ("The table of sounds"). Its strength is 1 up to the near one and falls evenly to 0
at the far one; some noises (bit 0x20) are weakened further by walls between sectors [UNKNOWN how]. A soldier hears it when it is not further than the far distance and not further than his own hearing. In the
0.25 s after a shot of his own he misses one that is weaker than a random number between 0 and 0.7. Noises of his own side are left out, except shots (below).

| Kind | Event | Bit for `OnAlarm` |
|---|---|---|
| 0 | 0x3000000B | 4 |
| 1, 3 | 0x3000000D | 8 for kind 1 |
| 2 | 0x3000000C | 2 |
| 6 | 0x3000000E | 16 |
| 8, 9 | 0x3000000F, if it comes from an enemy | |

The kinds are the categories of the table of sounds, in its order: 0 steps, 1 handling of things, 2 shots, 3 handling of weapons, 4 a bullet that strikes, 5 falls, 6 explosions, 7 versions, 8 vehicles, 9 speech [CONFIRMED: game files]. The place of the listener is 0.25 m above his feet. Only noises whose source is a person get this far (0x45A8A0). Kinds 5, 7, 10 and 11 are never heard, and somebody in a vehicle of kind 4 does not hear kind 0.
Three noises call something of their own:

| Noise | Event | Bit for `OnAlarm` |
|---|---|---|
| 2 or 13 of the own side: **a comrade shoots** [CONFIRMED: experiment, below] | 0x20000013 with the one whom he fights and where that one is, or with nobody and the place 0, 0, 0 (0x5769E0); it lasts 10 s | 0x100 |
| 4 with a strength over 0.95, **not** of the own side: a shot that goes past [HYPOTHESIS] | 0x40000011 (0x576BB0) | 1 |
| 9 whose source is dead | 0x20000012 (0x576920), then it is heard the normal way too | 0x80 |

Being hit is 0x40000015, 0x40000010 a shot that goes past (0x54AB50) [CONFIRMED: static; experiment, next section]. A wound by somebody (0x599F90) begins `OnAlarm` with 0x40, and 0x599A50 with 0x200, somebody dead whom he sees (next section).

### The table of sounds [CONFIRMED: game files]

`Tables\IngameSounds.def`, the same in both games, read by `gamefiles/sounds.py`: chunks of `u16` number and `u32` size, header included. 1000 the file, in it 1100 a category (1110 its name), in it 1200 a group (1210 its name),
in it 1300 a sound (1400 the file it plays, 1420 `f32` near, 1430 `f32` far, in metres). The number at 0x98 of a weapon in `items.sav` is the group of its shot in category 2: checked by the names of 44 weapons. The far distance is 100 m for most weapons, 200 m for rifles
such as the K98, Lee Enfield and Arisaka and for cannons, 150 m for the MG 42 and ZB 26, 50 m for the MG 15 and MG 81, 15 m for the silenced Sten, the P08 with a silencer and the De Lisle. Which weapon a mounted gun or a gun of a car is, is in its model: `itemid<n>` in the properties of the node `BARREL<seat>_<n>`.

### Hearing on the original [CONFIRMED: experiment]

Recorded on 2026-12-26 and 2026-12-27 with the original Sabre Squadron server on Burgundy3: soldier `bur03_26` with a script of our own, all others asleep, a scripted player with a Thompson (far distance 100 m). The time that he crouched in `OnAlarm` was made to tell `_GetAlarmType`.

| What | Heard |
|---|---|
| shots from behind at 60, 95 and 105 m, ten each, his hearing 250 m | 10, 10 and 0 of 10, median 0.38 and 0.36 s after the shot; **here the same 30 answers**, 0.31 and 0.32 s |
| shots at 45, 48, 52 and 55 m, his hearing 50 m, seven in all | all up to 48 m, none from 52 m on |
| type of the alarm of a shot | 2 |
| runs, walks, crouched and lying motion at 6 to 24 m in front of him, alarm by sight off | never |
| grenades that went off at 12, 24 and 45 m (each killed its thrower), all alarms but 16 off; ten more at 7 to 110 m; their throws | never |
| the first shot of each recording from 20 m, his hearing 250 m, sight and shots off | one alarm of type 256 after 0.8 to 0.9 s, never for the later ones: a comrade who shot [HYPOTHESIS] |

Whether the steps of a real client are heard is [UNKNOWN]: the scripted player sends no animation, and the program makes the noise of a step from the animation (0x7BEA10).
Once in most recordings an alarm of type 512 followed after the two soldiers 76 and 77 near him had been killed by the explosion of the map: he saw them dead (below).

### What happens to him or beside him

Same soldier, same way of recording (2026-12-27), each type of alarm on its own. Bullets came from 20 m in front of him; he stood.

| What | Alarm |
|---|---|
| he is wounded (two of two; the third hit killed him) | 0x40, at once. In the program (0x599F90): a shot, an explosion or a knife (kinds 1 to 3) **of somebody**, of whatever side, and the place of the alarm is where that one is |
| a bullet passes: 0.35 and 0.5 m beside him at 1.2 to 1.6 m height, 0.38 m at 0.9 m, 0.45 m at 0.4 m, over him at 1.85 to 2.0 m | 1, every time |
| 0.6 m and more beside him, 2.15 m and more over him, 0.5 m beside him at 1.75 m, 0.4 m at 1.95 m | none |
| a player died 43 m from him, in his sight, by an explosion of the map | 512, after 0.3 s |
| `bur03_22` and `bur03_23` died in the same way | 512, 1.5 to 1.9 s after |

The same scripted player got the same twelve answers to shots past the soldier here, and the same health (209, 28, 0), parts and alarms for the three hits.

* **A shot past him:** the bullet meets the space around the soldier but no part of his body (0x4655A0, 0x467A20, 0x5B30A0) [CONFIRMED: static]. That only an enemy's bullet counts is [HYPOTHESIS]: 0x467A20 asks for that, 0x4655A0 does not, and which bullets go through which one is [UNKNOWN]. The space is about an upright cylinder of 0.5 m with a round top at 2.05 m [CONFIRMED: experiment, fits 29 of 31 shots; 0.55 m at 1.6 m
  still alarmed, 0.45 m at 0.9 m did not]. That of a soldier who crouches or lies is [UNKNOWN], here such a one does not notice it.
* **The dead** (0x5B27C0, 0x5B1B00) [CONFIRMED: static]: the looks at others fall on the dead too, of any side, up to 50 m away. Each one is found once by each soldier, also when the alarm is off or he is alarmed already. The free line goes to the body in the stance in which he died [CONFIRMED: experiment]: lying, nobody would have been visible in these three cases.
  Whether a player's next death counts anew is [UNKNOWN]; here it does.

**Here** these three and shots are noticed, of players' weapons, mounted guns and guns of cars. Shots of comrades too (next section). Left out until they are recorded: the weakening by walls, and the misses right after a shot of his own.
Without `--game-dir` nobody hears anything.

### What alarms nobody [CONFIRMED: experiment, 2026-12-27]

Original Sabre Squadron server, Burgundy3, soldier `bur03_33` with a script of our own, all others asleep but the victims, alarm by sight and shots off. A shot at the end with that alarm on alarmed him at once.

| What | How often | Alarm |
|---|---|---|
| a player opens or closes a door, 1.7 and 4.6 m from him; the player far away or 2 m beside him | 8, three doors | none |
| a comrade is killed out of his sight, 4.9 to 12.4 m away | 4 | none |
| a comrade is wounded and cries out (`line=injury`), 4.9 and 5.4 m away | 4 | none |

So nobody hears a door or a call for help here either.

### A comrade shoots [CONFIRMED: static, 0x5B2A20, 0x5769E0; experiment, 2026-12-27]

Three recordings on Sicily1, whose soldiers all hear 90 m but one (95). `it_24` saw the players, said line 121, and shot 0.1 s later (his Kar 98 is heard 200 m). 0.2 s after the shot eleven soldiers 23 to 88 m away stopped what they did, raised their weapons and
turned to the players, though most could not see them; none did from 91 m on (nine were awake there). In the other two recordings it was the same: after the first shot, not after line 121, up to 82 m, and nobody from 97 m on. So a whole camp is alarmed by its first shot.
The same case here (players 3 m further west, so that `it_24` sees them at once): the same eight stop their animations in one message, and one more who had stopped earlier there; `it_23` sits at the Flak 1.3 s later, there 2.1 s.

Line 121 is said by who sees somebody in a fight, at most every 10 s, if a player is near enough to hear it (0x53EDF0, 0x58F960) [CONFIRMED: static]; how near was not read, and this server does not say it. What soldiers on the side of the players learn from a player's shot is [UNKNOWN]. Who fights already learns nothing new: his mind (0x53EDF0) does not keep the event 0x20000013 [CONFIRMED: static].
Who shoots without a target alarms nobody here; the original sends the event all the same, without anybody in it, and what the others make of that is [UNKNOWN]. A burst that goes on at a dead player still alarms.

## Aim [CONFIRMED: static, 0x573EF0, 0x5740F0]

Every shot of a soldier is turned to the side, never up or down, by a random distance of at most **s metres at 100 m**. `r` is a new random number from 0 to 1 each time:

`s = 2 * (1 - shooting / 100) + a + b + c + d`

* a: 0.7 + 0.3 r, 0.3 + 0.6 r or 0.4 r, for state 0, 1 or another of 0x5B35C0 (the posture; that these are standing, crouching, lying is a [HYPOTHESIS] that changes a shot by a few centimetres at 20 m);
* b: 0.2 + 0.3 r, 0.3 + 0.2 r, 0.4 + 0.1 r or 0.5 + 0.3 r for state 0, 1, 2 or 5 of 0x5B3530, otherwise 0.5 r (the kind of motion or of a wound, [UNKNOWN]);
* c: 0.4 + 0.6 r within 2.5 s after his last shot, otherwise 0;
* d: 0.3 + 0.2 r for a weapon of class 1 or 4, 1 + 0.4 r for class 2, otherwise 0. Probably the number at 0x13C of the weapon: submachine guns, machine guns, and 2 for pistols [HYPOTHESIS].

The two horizontal axes of the map get a random number each, so the spread depends on the direction of the shot too. With a weapon that throws (class 2 of its bullet) he aims for the arc, at a place that is up to `10 - shooting / 10` metres off in each direction.

## Rate of fire [CONFIRMED: static, 0x573640, 0x574B50, 0x553C70, 0x552EC0, 0x578AF0, 0x574CE0; experiment]

* A soldier shoots in bursts. How long a burst and the pause after it are depends on the class of the weapon and the distance: linear in the **square** of the metres between the two limits, and up to 10 % more or less.

| Class (`u32` 0x140 of the weapon in `items.sav`, pistols 0x130) | Burst, near to far | between | Pause, near to far | between |
|---|---|---|---|---|
| 2 pistols | 110 to 50 ms | 5 and 25 m | 480 to 1000 ms | 5 and 20 m |
| 3 submachine guns, the shotgun | 380 to 95 | 5 and 50 | 580 to 1480 | 5 and 50 |
| 4 rifles | 280 to 93 | 5 and 50 | 480 to 1780 | 10 and 100 |
| 5 machine guns, 12 MP 44 and BAR | 480 to 380 | 10 and 100 | 1400 to 2520 | 10 and 100 |

* The first burst at a target has no such limits: 100 to 400 ms.
* After a burst he also has to breathe: nothing nearer than 6 + 4 r metres, 300 + 500 r ms nearer than 15 + 5 r, 700 + 1100 r ms while he walks, otherwise 20 to 60 ms for each metre. The recorded pauses are about 0.15 s longer than this breath (101 pauses of the MP 40: mean 1.00 s at 20 m, 2.05 s at 45 m) [CONFIRMED: experiment], for a reason that was not found. The longer one of both waits counts, and the weapon's own time between two shots (0x9C, 1.4 s for the Kar 98).
* If the point of the target that was looked at last was free, he shoots. If it was not, `HUMAN_SETAIMODE_Zombie` (bit 0x400, set at 0x444523) does not shoot, `_Defensive` (0x200) only with three free points, the others with one.
* Nobody of his own side may be in the line of fire within 200 m (0x553FA0). How fast he turns is [UNKNOWN]; this server turns him at once.
* 400 ms pause after the target is dead or without a weapon in the hands; an empty magazine is loaded after the burst (0xB4 ms and 0.1 s: 5.3 to 5.4 s between two shots of the Kar 98 in the recording).

### When he holds his fire [CONFIRMED: static, 0x53E380, 0x53E3B0, 0x53E4F0, 0x53E720, 0x58B220; experiment]

* `_Aggressive` shoots at whom he sees. `_Defensive`, also without any mode, begins only when the nearest enemy he sees is nearer than the greater of 50 m and half his sight; `_Zombie`: 25 m and a third of it.
* Or when an enemy whom he sees looks at him, at most 10 degrees aside.
* Once begun it lasts 7 + 5 r s (`_Defensive`) or 5 + 4 r s (`_Zombie`), and begins again when less than 1 s is left.
* Recorded with `_Zombie` and a sight of 150 m: he shoots at 45 m; at 56, 71 and 93 m he only lies down.

### The first shot [CONFIRMED: experiment, 20 fights]

A soldier with only a pistol in the holsters (76 enemies in the nine missions) takes that one the same way: the guard `budka2` of Brest, a player 10 m before him (2026-12-27, one fight): holsters to hands, 0.1 s later crouched and raised, the first of four shots 1.0 s after that, 0.2 s between them [CONFIRMED: experiment]. Two enemies of Libya2, `af2_54` and `af2_59`, have a Panzerschreck (item 264) and do not fight here yet; what they do on the original is [UNKNOWN].

After `OnAlarm` with `EndScript` the next message puts the weapon from the shoulder into the hands (0.2 to 0.3 s), 0.1 s later he lies down and raises it (action 1). The first shot (action 2) comes 1.0 s after that if the weapon was just taken, 0.4 s if he lies with it in the hands already, 0.2 s if he crouches. Loading is action 5 with the object of the magazine (65535 when he has none any more: he goes on without) and the number of shots. Half a second after the enemy is dead he lowers the weapon (action 0); here also when he only loses sight of him [HYPOTHESIS]. The first burst had 1 to 4 shots (8, 14, 7 and 7 of 36).

**Stance** (0x54C050): he lies down for a target at least 20 m away and at most 10 degrees higher or lower, with class 3, 4, 5 or 12 and a free line; otherwise he crouches if the line is free then, or stands. After 6 s (3 s if the enemy is nearer than 10 m) he chooses again.

**Target**: he aims from his eyes at a bone chosen at random among those that belong to the free points of the target (0x5B0800; which bones the numbers mean is [HYPOTHESIS]). The scatter of the weapon itself (0xC4 of `items.sav`, 2.5 degrees for the MP 40) is not added here: with it he would hit far less often than recorded [HYPOTHESIS].

## Who leads a soldier: his script or the game [CONFIRMED: static]

A soldier with a script has a mind that only carries out the calls of the script (kind 5, table 0x850470). An alarm changes nothing in his behaviour by itself: it starts `OnAlarm` once (bit 0x80000000 of `+0x50` blocks the next one)
and the script goes on from there. He looks for a target and shoots on his own only when the script told him to fight.

* **`EndScript` (0xF9, 0x4386E8) hands him over** to a mind that fights by itself (0x598E30: kind 4 for an enemy, kind 8 if a flag of his memory is set [UNKNOWN which], kind 6 for people who take no part, kind 3 for comrades and prisoners, parties 4 and 5; what kind 3 does was not read). 424 of the 431
  `OnAlarm` handlers of the missions end so, which makes this the normal way into a fight.
* When this mind has no goal left (0x53E6F0), the mind of the script comes back (0x5BFC60) and **`OnAlarmDone`** starts (0x43E710): 427 of 428 of them call `HUMAN_SetAlarm`, most send him back to his place.
  `HUMAN_SetAlarm(False)` (0x443BE3, 0x597A20) lets the next alarm in; if he sees somebody at that moment, he is alarmed by one of them at once.
* **`HUMAN_SETEVENTS(False)`** (0xF8, 0x4444D3, 0x598D30) [CONFIRMED: static] sets the bit 0x40000000 of `+0x50`: he neither sees nor hears, no bullet that passes alarms him (0x5B27C0, 0x5B2A20, 0x5B30A0).
  A wound still does, 0x599F90 does not ask for it. `True` (0x598D60) and `EndScript` (0x598E30) take the bit away. `HUMAN_Suspend` (0x5993A0) sets it when it hides him and takes it away when it wakes him. Both branches act only on a mind of kind 5, one that a script leads (0x5BF840, 0x5BF870); here they always do.
  On Burgundy2 it is for a ride: without it a shot on the way began the `OnAlarm` of the passengers, which takes the signal to get out from them (INTEROP B80).
* **Hidden, but with senses:** 193 scripts of Brest and Burgundy1 to 3 say `HUMAN_Suspend(1); HUMAN_SETEVENTS(1);`. Such a one is not on the map, but what he sees or hears begins his `OnAlarm`, which wakes him in the end. Many on Brest and Burgundy2 heed only noises (types 2, 16, 256) and wait for a condition of their script.
  [CONFIRMED: experiment] on Burgundy3, 2026-12-28, scripts of our own:

  | Soldier | A player 3 m away | A shot into the air 10 to 54 m away | A bullet 0.3 to 0.35 m beside him |
  |---|---|---|---|
  | hidden, senses on | woke (`bur03_26`) | woke (`bur03_22`) | stayed hidden (`bur03_34`) |
  | hidden | not tried | stayed hidden (`bur03_23`) | stayed hidden (`bur03_35`, no control) |
  | on the map | alarmed (`bur03_26`) | alarmed (`bur03_24`) | alarmed (`bur03_34`) |
  | on the map, senses off | not tried | nothing (`bur03_25`) | nothing (`bur03_35`, no control) |

* `HUMAN_SETAIMODE_Aggressive`, `_Defensive`, `_Zombie` (0xCD, 0xCE, 0xCF; 0x4444FD, 0x444510, 0x444523) set bit 0x100, 0x200 or 0x400, one of them at a time.

## The goals of a soldier who fights [CONFIRMED: static, 0x53EC00, 0x53F0C0, 0x53F200]

**While he has no goal** (0x53F0C0), the first of these that fits:

1. at a mounted weapon or in a vehicle of kind 4, 0x14, 0x15 or 0x22 that he works: goal 6, see "At a mounted machine gun"; the part for vehicles is not built yet;
2. somebody of the enemy is seen: **attack** (goal 3) in `_Aggressive`, otherwise **defence** (goal 1);
3. nobody is seen: **search** (goal 2).

Nothing is chosen any more once bit 4 of `+0x144` is set; that is how the fight ends (below, "Search").

**Once he has a goal** he keeps it, at every step only this can end it from outside (0x53F200): the rule about mounted weapons, and **giving up** (goal 5) with less than 20 of his reactions left or without any weapon to take in the hand. Who began the
fight with 90 or more and still has a weapon never gives up. Goal 5 ends with more than 40 and a weapon in the hand, goal 6 when he leaves the weapon. All else a goal does itself: attack and defence look for a new target when they are through with
one, and search 0.2 s after they find none; search becomes attack or defence when somebody is seen. So who runs to his place finishes the way though nobody is seen any more.

**The reactions change during the fight** (`+0xF8`, 0x5B4060), between 0 and the number from the file:

| What happens | Change |
|---|---|
| he is hit | -15 |
| a shot goes past him | -2 |
| events 0x20000004 [UNKNOWN] and 0x20000012 (a dead one) | -5 |
| event 0x10000003: he killed an enemy; only in a game played alone (0x5AD050), so never on a server | +10 |
| every 5 s | +2, less the number of enemies he sees |
| the fight ends | full again |

So a soldier with 80 is below 20 after five hits. What he began the fight with is kept as well: bit 1 of `+0x144` for 90 or more, bit 2 for 75 to 89 (0x53E0E0).

An aggressive soldier with less than 50 % of his health becomes defensive with the next goal, and state 3 of 0x5B3530 [UNKNOWN] makes anybody a `_Zombie` (0x53F030).

**Which target** (0x572A30), if more than one is seen: the most points win; the dead and those who have given up do not count.

| What | Points |
|---|---|
| distance in metres, up to 100 | 100 minus it |
| a player who looks at the soldier (cosine over 0.9) / another player | 50 / 30 |
| somebody else who fights this soldier | 50 |
| points of his body that are free: bits 1, 0x10, 2, 4, 8 | 30, 10, 10, 5, 5 |
| shot within the last 0.4 s | 20 |
| standing / crouching / lying | 10 / 5 / 0 |
| cosine to the soldier's own direction over 0.95 | 5 |
| every comrade of the list `+0x278` (those he sees [HYPOTHESIS]) who fights him already | -20 |

**How near** depends on the class of the weapon in the hand (metres):

| Class | 0 | 2 | 3 | 4 | 5 | 6 | 7 | 9 | 0xC | none |
|---|---|---|---|---|---|---|---|---|---|---|
| Defence, too near below (0x54B410) | 0 | 0 | 0 | 0 | 0 | 4 | 3 | 12 | 5 | 20 |
| Defence, too far above (0x54B4B0) | 2 | 30 | 70 | 250 | 300 | 50 | 25 | 45 | 300 | 0 |
| Attack, too near below (0x54B280) | 0 | 5 | 6 | 10 | 15 | 8 | 5 | 12 | 10 | 20 |
| Attack, too far above (0x54B280) | 2 | 20 | 30 | 60 | 70 | 35 | 15 | 45 | 70 | 60 |

By these numbers class 2 is a pistol, 3 a submachine gun, 4 a rifle, 6 a weapon against vehicles [HYPOTHESIS]. In range he shoots while he walks with class 0, 2, 3, 7 and 9; with the others he lets the weapon down and goes first (0x54B600). In defence he walks and shoots with every class when the enemy is too near.

**Defence** (0x53F840), over and over:

* no target: 0.2 s later he searches;
* a free mounted weapon within the same distance: he goes there (0x546B00; a point of the kind 0x0B in the network, 0x54AED0; [CONFIRMED: static; game files]: such a point lies at each of the 32 mounted weapons of the nine missions);
* otherwise he picks **at random one of his places** (points of the map's network, his list at `+0x16C`; 0x54AE60: those within 20 to 30 m, `_Zombie` 7 to 12 m, drawn once, of the point `+0x190`, the nearest one to him if nothing else set it) that is at least 6 m from the target and goes there: walking and shooting when the nearest enemy is too
  near or in range, running when he is too far (0x5525B0, 0x54D920);
* there, or if there is no such place, he takes a posture and **shoots for 6 s**, 3 s when the nearest enemy is nearer than 10 m; then from the beginning. When the target gets out of sight or dies, at once.

**Attack** (0x542210), over and over:

* he looks for a covered point of the network, by other rules when too near, in range or too far (0x54C250, 0x54CF40, 0x54CF10; how they judge was not read), goes there, and shoots for 3 s;
* he stays and shoots for 3 s if there is no such point and he is in range or too near, and sometimes without looking for one: then without the 3 s, as long as 0x54D790 holds (the first 2 s of seeing somebody, or up to 7 s on a good point);
* too far and no point: he goes straight for the target. **Beyond the far limit** he only looks again every 2 s. **Within it** he looks again every second for a covered point ahead, and after 4 to 7 s on the way (drawn anew each time) stops to
  shoot for 1 s. Nearer than the "too near" of the defence plus 10 m he stops and shoots for 3 s.

**Posture** (0x54C050) while shooting: lying if the point of the map's network has a free line for it, the target is at least 20 m away and at most 10 degrees higher or lower, and the weapon is of class 3, 4, 5 or 0xC; otherwise crouching, if the point
is free for that; otherwise standing.

**Against somebody in a vehicle of kind 4 or 0x15** (0x554980) he shoots only with class 6: he takes such a weapon out, goes into its range and shoots for 4 s. Without one he prefers a target on foot, else he hides, or runs away from it. Not here yet: a soldier of this server shoots at people in tanks with any weapon.

**Search** (0x5402C0, 0x540C40), from the events that he remembers (below):

* no event: he stays for 5 s, goes back and ends;
* a noise or somebody lost: he crouches, turns to the place, and **waits 0.5 to 2.5 s**, `_Aggressive` 0.2 to 0.8 s; the limit is drawn anew at every step, so mostly near the lower one. Then he goes there; near the place he crouches. At a hit or a shot past him he first looks for cover, if the place is 20 m
  or more away and the scene allows it;
* a new event of the same person on the way: he turns back at once if it is behind him, or goes on to it if it is more than 10 m further;
* there he looks round for 1.5 to 3.5 s, then takes the next event. `_Aggressive` goes on for the person himself while he lives, 60 % and 80 % each time, wherever he is;
* nothing left: he stays **15 to 25 s**, goes back to the place where the fight took him over (`+0x180`), waits 2 to 5 s and his fight is over (`OnAlarmDone`).

**Giving up** (0x5431F0) [CONFIRMED: static; experiment, 2026-12-27, a copy of Burgundy3 in which the one soldier had other reactions]. As long as he sees nobody he stands and waits. Otherwise the first of these that fits:

* **a last stand**: who has a weapon and began with 75 to 89, as most enemies do on difficulty 3. He stands up, runs for the enemy if that one is more than 10 m away, shoots on the way, and stops nearer than 10 m. He chooses anew every 6 s and when he
  does not see that one any more. Recorded with 76 at 40 m: 80 shots past him, 0.12 s apart, and he got up after 3.7 s, by the numbers above the 29th or 30th; he ran 31 m and stopped 9.1 m away;
* **he surrenders**: `_Zombie`, or an enemy nearer than 15 m. The weapon flies ahead, he stands up, and 0.3 s later he raises his hands (part 23 of the message about a soldier, 1 bit). Recorded six times. He stays so. Once he was shot past again: he took his pistol,
  the bit went back to 0, and he ran for the player;
* **he runs away** (3.87 m/s, upright, weapon down) to the point with the cheapest way that is at least 40 m away from the enemy, but not to the one at which he is [CONFIRMED: experiment, all four recorded flights, from 20, 30, 40 and 60 m]. There he waits, and runs on
  if an enemy comes nearer than 20 m. That he surrenders when there is no such point is read from the program only.

On difficulty 1 and 2 the reactions of the file are multiplied by 0.9 and 0.95, so nearly everybody falls below 75 and surrenders or runs away instead of the last stand [HYPOTHESIS: that the limits are asked after that].

Who never had a firearm is asked about vehicles first (0x53F3B2 before 0x53F3CF); only `tiger_gunner` and `tiger_mg` on Libya3 are such. Until they get into their tank here, they stand still while they see somebody (local policy). `af2_54` and `af2_59` on Libya2 (Panzerschreck) neither shoot
nor give up here while they see somebody [UNKNOWN on the original]. [UNKNOWN] too: what a shot does between the fall of the weapon and the raised hands (here nothing), and whether a player who joins later is told of raised hands (here he is not).

**What counts as a shot past him** by stance, a space with a round top [CONFIRMED: experiment, shots from the front]: standing 0.5 m aside and 2.05 m high; lying between 0.63 and 0.65 m aside and between 0.82 and 0.86 m high; crouching between 0.30 and 0.35 m aside and less than 1.18 m high.
How far it reaches along somebody who lies is [UNKNOWN]. The first shot past him also makes him say line 122; how often he says it again is [UNKNOWN], this server does not send it.

### A fight on the original and here [CONFIRMED: experiment, 2026-12-27]

One soldier with a Kar 98 on Burgundy3 (`bur03_26`), a player put 45 m before him and taken away or killed later. One run for each of the three modes on the original, so the times are examples and no medians:

| | `_Aggressive` | `_Defensive` | `_Zombie` |
|---|---|---|---|
| First | lies and shoots for 2 s | lies and shoots, 27 s without a step | lies and shoots, 10 s |
| Then | stands up, sprints straight for the player, stops 13 m from him, crouches and shoots | | |
| Player gone | goes on slowly, crouched, for some metres | runs crouched to a point 26 m away | runs crouched to a point 9 to 11 m away |
| There | weapon up, 16 s | weapon up, 22 s | weapon up, 18 to 19 s |
| End | walks home upright; `OnAlarmDone` about 3 s after he is there | the same | the same |

* **A fourth way to go**, after silent, walking, on guard and running: the **sprint**, 5.67 m a second standing. Only soldiers who attack were seen to use it.
* **Where he searches**: `_Zombie` at points with some cover (`cooperative.md`, "Ways"), 7 to 12 m to walk from his place; both recorded points are such ones. `_Defensive` at any point 20 to 30 m away; the recorded one has no cover. He takes the one nearest to the place of the event [CONFIRMED: static, 0x5529B0; fits the three].
  Few points of Burgundy1 have cover (16 of 7042): there most soldiers of this kind have no place to search, wait 15 to 25 s and are through. What the original does there was not recorded.
* **Cover is never sought in an attack** [CONFIRMED: static, 0x50D380]: the two marks that a point has to have for it exclude each other, so he always goes straight for the target.

**This server** (`session/tactics.py`) follows these rules. In the same `_Aggressive` run he shoots 1.9 s, sprints, stops 13.1 m from the player and goes home afterwards. Differences that are known: he goes about 5 m on after the kill, where the original went 2.
Giving up is in `session/nerves.py`; the same three cases were played here with a scripted player: hands up 0.3 s after the weapon fell, the last stand after 3.5 s and up to 9.7 m from the player, the flight by the same rule.
Left out: turning back for news on the way, a longer stay at a point with good cover, running instead of sprinting indoors [HYPOTHESIS], vehicles (the Tiger crew of Libya3 therefore searches on foot when it loses sight of the player); and in the choice of the target the points for who fights him, for comrades and for shots just fired.

## At a mounted machine gun [CONFIRMED: static, 0x544E50, 0x5477E0, 0x545950, 0x546B00; experiment, 2026-12-27]

Recorded on Burgundy3 at `w_mg42stand_` (object 104) with changed copies of one script and of `actors.bin`; `session/gunners.py`.

**How he gets there.** `HUMAN_BoardVehicle(gun, true, seat)` puts him there at once from anywhere, `false` takes him away. By himself he goes there only while he defends himself: the nearest free gun with a point of the
kind 0x0B among his own places. If the gun is nearer than 6 m, the nearest enemy must be at least 12 m away and the gun must reach all within 30 m; from 6 to 10 m, the nearest enemy must be at least 30 m away and the gun must reach one of them. He runs there [HYPOTHESIS: the gait].
The clients get action 3 with the gun and the seat, and a state of the gun with event 2 and what is in it (75). Leaving is action 5 with target 0.
**A walk that his script orders while he sits there** does nothing: he stays, and the script never gets past the call (two recordings of 24 s, with a second `HUMAN_BoardVehicle` and with one that takes him away behind it: neither was seen).

**What he does there**

| When | What |
|---|---|
| he sees somebody whom the gun reaches | he fires for 0.5 to 3.5 s, then waits 70 to 200 ms for every two metres to the nearest enemy, half a second if he sees nobody |
| the first shot | 0.4 to 0.7 s after he sees somebody |
| the target dies | he goes on until the end of the burst |
| an enemy is nearer than 8 m, or nearer than 20 m and out of reach of the gun | he leaves and fights with his own weapon |
| nobody is there for 15 to 25 s | the fight is over; if he sat there when it began he stays, else he leaves |
| he has to give up | he does not, this goal never asks |

*Reach*: the feet of who stands, or half a metre above them, lie inside the limits in the names of the model's nodes (`up15 down5 left30 right30 hs180`). From 18 m, 7.6 degrees below him, he left at once.
*Free points*: as with his own weapon. If the point of the target that was looked at last was free he fires; otherwise `_Aggressive` with one free point, `_Defensive` with three, `_Zombie` not. A recorded `_Zombie` fired 1.7 s after the player came [CONFIRMED: experiment].
*Muzzle*: the bullets begin at the node `SHDUM<nn>` below the barrel, not where the barrel turns; so fewer of them end in the sandbags.
*Aim*: at the head, plus (0.06 + 0.04 * (1 - shooting / 100)) * distance times -1 to 1 sideways and -1 to 0.2 upwards. Recorded with a shooting of 1: 84 to 96 degrees, spread 3.5; here 84 to 96 and 3.5.
*Loading*: every gun begins full (75 shots of an MG 42); the magazines of the map are spare. After the last shot the state says that he loads, then nothing for 6.9 s (4.5 s of loading and the wait), and he fires on.
*Nothing left* (`kulas3` of Libya3, for which the map has no magazines): he fired exactly 75 shots, no state said anything about it, he sat there for 44 s and got up (one recording; why then is [UNKNOWN]). Here he does the same. That he does not choose such a gun again is local policy.

**The same case here** (scripted player, 36 m, then 18 m): bursts of 2.6 to 3.3 s with 18 to 23 shots, waits of 2.4 to 3.2 s, action 5 0.1 s after the player came to 18 m.

**[UNKNOWN]: how often he hits.** At 36 m it fits: 3 hits in 107 shots there, 7 in 573 here. At 71 m the original hit a lone player with 6 of 106 shots, and this server with none of 412, although the soldier
looks about as widely to all sides. The barrel itself turns with 15 times the wanted turn a second, at most as fast as the model's name says, 45 degrees where it names nothing (0x4AB510, 0x4AA840) [CONFIRMED: static]; who gives it the wanted turn for a soldier was not found, and by a rough estimate this alone does not explain the difference. Until then a gunner is less dangerous here at a distance.
He does not ask whether a comrade is in the way [CONFIRMED: static, 0x5461F0]. What he does when somebody blows up his gun is [UNKNOWN]; here he leaves it, and nobody chooses one.
Left out: that he leads a target that moves, that a wounded target and one whom he only remembers can come first, that he looks around while he waits.

## At a cannon [CONFIRMED: static, 0x545950, 0x547AB0; experiment, 2026-12-27]

Only the cannons of Sicily1 (`flak1`-`flak3`, `pak1`-`pak3`) have soldiers near them, the two Paks of Sicily2 have none. All these soldiers are `_Zombie`, and no script puts anybody there: they go by themselves, by the rules above. Three recordings there with three scripted players 2 m apart; `session/gunners.py`.

* **Flak** (item 46). `it_23` sat down 4 s after the players had come 27 m before `flak3`, fired 0.3 s later, and the first shell killed two of them. Shots 0.3 to 0.4 s apart (0.3 in the table), 2.6 s between two bursts, 10 shots in all. Shells explode as those of players do.
* *Aim*: as with a machine gun, but the scatter is (0.04 + 0.04 * (1 - shooting / 100)) * distance times -1 to 1 sideways and **-0.3 to 0.7 upwards**: most shells fly over the head of somebody who is alone on open ground.
* **Pak** (item 259; the same is taken for item 41 of the base game [HYPOTHESIS]). `it_12` at `pak3` and `it_10` at `pak2` sat down within seconds (at `pak2` a clear line to the players, 27 m) and turned the gun, but **neither fired a shot in 25 to 40 s**. Whether they fire at a car or a tank is [UNKNOWN]. This server lets them aim and not fire.
* The program turns the barrel towards the aim and fires when it is within 1.15 degrees; how fast it turns for a soldier is [UNKNOWN] as above, here it is there at once.
* The empty Flak is loaded in 3.5 s, a number of the table; not recorded.

## At the gun of a car [CONFIRMED: static, 0x544E50, 0x545660, 0x571850, 0x4896C0; experiment, 2026-12-27]

Crews of the Panzer of Sicily1 and the Tiger of Sicily2, put there by scripts, with one scripted player at 20 to 80 m; ten recordings. `session/gunners.py`.

* The rules are those at a gun that stands on the map, but nobody leaves a car because an enemy is near (0x545660 asks for the kind 0x15, which cars do not have).
* When somebody sits down the state of the car says how full the gun is: seat 1 (machine gun) 250, seat 2 (cannon) 1. Here too.
* *Machine gun*: 0.1 s after he takes his pistol into the hands (this server leaves the pistol where it is) bursts of 6 to 28 shots, one every 0.11 s, 2.2 to 7 s between them. It fires when the barrel is within the cosine 0.985 of the aim.
* *Cannon*: within the cosine 0.9998. The turret follows the look of the gunner with the speeds of the file, as for players. He takes only whom he sees as a target, not whom he remembers (0x5477E0).
* **Who sits at the Panzer's cannon sees nobody**: alone in the tank he did not notice a player who went from 70 to 20 m straight before him, 6 s at each of nine places. The line of sight goes from the head and every car but that of the other one stops it (0x4896C0), also his own. The gunner of
  the Tiger saw and shot the player at once at 80 and at 60 m, and so does the Panzer's machine gunner. In one of four recordings with both men of the Panzer the cannon did fire, at 30 m, 3.4 s after the machine gun [UNKNOWN] why. Here it never does without a script. The other tanks and cars were not recorded.

### `HUMAN_Attack(who or what, milliseconds)` [CONFIRMED: static, 0x4446C6, 0x5987F0, 0x598880, 0x597770, 0x598040; experiment, 2026-12-27, two recordings on Sicily2 and the same scripts here]

`session/attacks.py`. The script waits for as long as it says, 0.1 s more, whether or not he can fire. Without a weapon in the hands (0x5AF430) it goes on at once.

* *On foot*: he turns, raises the weapon 0.1 s after the order, and fires 0.1 s later, straight and without scatter: at the middle of a thing, at a random bone of a person. A rifle with a pause of 1.4 s fired every 1.52 s. After the last round he loads, at once or up to 2.5 s later [UNKNOWN] which; here at once; the next shot
  3.95 s after that (3.8 s in the table).
* *At a gun*: he turns it; the machine gun with the usual scatter, the cannon without, by the same cosines as above. The Panzer's cannon fired every 5.69 s, and says after each shot that it is empty. What the gun does not reach it does not fire at. Between two orders 5 s apart one loading was missed on the original (11.4 s) [UNKNOWN] why; here a new order never makes a weapon faster.
* An event of the script that takes it away from the call ends the attack here; who begins to fight by himself fires as he likes, and his script goes on when the time is over [UNKNOWN] both on the original.
* Friends in the line were not hurt in seven shots at a comrade 40 m away [UNKNOWN] whether they can be.

## How an alarm is passed on [CONFIRMED: static, 0x5BDD30, 0x5BE280]

**Every soldier has a memory of events of his own** [CONFIRMED: static]: the constructor of a soldier makes it (0x5A70C0, `+0xB4`), and a mind only takes it over (0x5896E3, `+0x40`). An earlier reading of `+0x40` as the memory of a group was wrong. An event has a kind, the one who told it, the one it is about, a place and a life: 30 s for somebody lost, 20 s for noises (0x3000000B, C, D, F), 10 s for hits, shots past him and what he brings along when
the fight begins (0x53EDF0, 0x53E0E0), 50 s for 0x10000016 (0x576CD0, when it comes is [UNKNOWN]). A new event replaces the old one of the same teller, or without a teller the one about the same person; the longer life stays, and the higher kind only at the beginning of a fight.
A soldier takes the event with the largest `(life in s / distance in m) * first digit of the kind`: somebody lost weighs 30, a noise 60, a hit 40. Who has a script reacts to his alarm bits, who fights already looks into the memory.

So a comrade learns of an alarm in two ways: he sees or hears the player himself, or he hears a comrade shoot (bit 0x100).

## Voices [CONFIRMED: static, 0x5AEC3B, 0x58F960, 0x5BFFD0 of `HD2DS_SabreSquadron.exe`; game files; recordings]

Message part 19 lets a soldier speak: `u8` line, `u1` heard everywhere. `Tables\speech.set` has 16 sets of voices (0 empty, 1 to 4 English, 5 to 12 enemies, 13 to 15 others), each with the recordings of its lines.
Two digits of the number of a recording are metres: 15 for the cries of the sets 1 to 4, 30 for those of the enemies and for line 121.

* **After a wound:** line 117, after a deadly one 115. None when the deadly hit was in the neck (30 of 30 recorded), or when the damage is of kind 10. Line 116 (long death) belongs to kind 11, the stab from behind, which is dead code in both programs (`session-transport-31568.md`): it is never said.
* A soldier with bit 0x40000 at `+0x50` says nothing (0x58F9A7); what it means is [UNKNOWN].
* **The same soldier** says nothing for 1000 ms after any line (52 of 52 recorded; 162 of 162 who were free to speak were heard).
* **The same line of the same set** is silent for 200 ms after a cry, for 10 s after line 121, whoever has that set. A line that is silent for this reason does not start the 1000 ms.
* **A soldier of the map** is told only if a living player is within twice the metres, so 60 m for an enemy; the pauses count also when nobody hears him. A player is told to everybody.
* **Whose voice:** a soldier of the map has number 10 of the table above. A player gets the number that the program is given for him if that is 1 to 4, else any of the four, at each spawn (0x5AAC60). Random by the code (`rand & 3`).
  The recordings show only that players with the same soldier (all had number 1) had different voices, at least three (three deaths in one moment, all heard). In one group on Alps3 only two of ten were heard, about 0.6 % for four equal voices; whether the program got a number there is [UNKNOWN].
  This server always takes a random one.
  The table of soldiers has a number 1 to 4 for some of them too (0x26DE, 3 for this one), but the recordings do not agree with it.
* **Line 121:** an enemy who fights sees somebody (event 0x30000001, 0x53EDF0). This server says it when the first point of somebody comes into his sight, or when he begins to fight because of what he saw. Not compared with the original in the same fight.
* **Line 122:** a shot just misses an enemy who fights (events 0x40000010 and 0x40000011), at most every 5 s; in seven recordings.
* Whose hands are up says neither: slot 0x100 of the mind (0x553F60) asks for goal 5 in the state 0x2000003, which begins 300 ms after the weapon falls [CONFIRMED: static], as the raised hands do in three recordings [CONFIRMED: experiment].
* **Line 118** is that of an enemy who has killed one of his enemies (event 0x10000003, 0x5AD050, at most every 8 s). The function ends at once unless the game is played alone, so a server never says it, and none of 384 recordings (of either server) has it, though soldiers of the map kill players in 43 of them.

## The difficulty [CONFIRMED: static, 0x5B6FC0, 0x5AE520, 0x5740F0]

| `coopdifficulty` | 1 | 2 | 3 | 4 |
|---|---|---|---|---|
| Health of the enemies | 0.7 | 0.85 | 1 | 1 |
| Their reactions | 0.9 | 0.95 | 1 | 100 |
| Their shooting, morale, stealth, first aid, locks | 0.7 | 0.85 | 1 | 100 |
| Their stamina | 1 | 1 | 1 | 100 |
| Their scatter `s` | 2 | 1.5 | 1 | 1 |
| What a hit of kind 1 (shots) takes from players and comrades | 0.2 | 0.4 | 1 | 1.2 |
| What it takes from everybody else, if a player shot | 1.2 | 1 | 1 | 1 |

Who shoots at his own side and is no player does no harm.

100 is the number itself, the others are factors. That of the health is confirmed by recordings (`cooperative.md`, "The roster"). A smaller factor for the aim of a player himself is in single player only.

## What is still [UNKNOWN]

* The part of goal 6 for vehicles, whether a Pak is fired at vehicles, how often a gunner hits far away, what kind 3 does, the event 0x20000004, what else sets the point `+0x190` besides the start, what makes a point a good one (0x54B1F0, 0x54CF80, 0x551FE0).
* When a player who stops is lost.
* When somebody who moves gets another factor than 1.6, and where the head of a soldier points while he stands.
* Whether a hidden soldier can be hit, and what killing a comrade costs: not looked for in this search.

## How to check it on the original

One soldier on a copy of a mission, with a script of our own (`HUMAN_SETMODE_StandFast`, `SETSIGHTRANGE`, `OnAlarm` that writes a message) and a scripted player:

| Rule | Run | What must come out |
|---|---|---|
| Turned head | the same with the head of the soldier 30 degrees off his body | more is seen on the side the head is turned to |
| Bursts and pauses | the messages of 200 shots of one soldier, by time | bursts of at most 0.4 s, 0.3 to 0.7 s between them (more for the messages' own steps) |
| Scatter and difficulty | the direction of 200 shots at a player at 100 m, `coopdifficulty` 1 and 3 | sideways only (compare only shots in one direction), at most twice as far with 1 as with 3; the health lost per hit 0.2 to 1 |
