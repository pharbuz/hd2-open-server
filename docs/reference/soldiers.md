# How the soldiers of a cooperative mission notice and shoot (B41, specification; nothing of it is implemented)

Found on 2026-12-26 in `HD2DS.exe` by reading the program; `HD2DS_SabreSquadron.exe`, which runs the cooperative missions, has the
functions of sight, noises, hearing, aim, fire and difficulty at the same addresses, the same but for addresses in them, and all 255 numbers that they load are the same. No rule here was compared with a recording yet: **[CONFIRMED: static]** says that the program holds it, not that a mission shows it. Before code depends on a rule, one of the
checks below has to be made on the original.

## What a soldier brings along

Kind 3 of `actors.bin`, 68 bytes ("Files for the soldiers" in `cooperative.md`): after the byte 15, the party and a 1 come twelve `u32`, copied in this order into the soldier (0x5AB190, `+0x11C` to `+0xEC`)
[CONFIRMED: static; game files]. The names are those of `HumanStore.def` (`session-transport-31568.md`).

| Number | What | Among 421 enemies of six missions (Libya1 to Libya3 not counted) |
|---|---|---|
| 0 | health | 200 to 800, mostly 400 |
| 1, 2 | strength, stamina | 18 to 80; 50 to 80 |
| 3 | reactions | 60 to 100, mostly 80 |
| 4 | shooting | 7 to 82, mostly 40 to 60 |
| 5 to 8 | morale, stealth, first aid, locks | |
| 9 | **sight**, in metres | 10 to 160, mostly 50 or 75 |
| 10 | set of voices | 5 to 12 |
| 11 | **hearing**, in metres | 5 to 150, mostly 80 to 100 |

Scripts replace numbers 9 and 11 with `SETSIGHTRANGE` (call 0xD3) and `SETHEARRANGE` (0xD4) [CONFIRMED: static].

## Sight [CONFIRMED: static, 0x571850, 0x5B3150, 0x4896C0]

Somebody is **noticeable** when he is near enough and in front, both reckoned on the ground plan but the distance, which is that in space:

* **Distance** from head to head at most the smallest of three: the sight of the soldier, the end of sight of the map (a virtual call, which file gives it is [UNKNOWN]), and how far the other one can be seen:
  * lying 50 m, crouching 70 m, standing or in a vehicle 100 m; in motion times 1.05, 1.2, 1.3, 1.6 or 1.8, by the kind of motion (bits 0x1000, 0x8000, 0x2000, 0x4000, none of them; which is which is [UNKNOWN]) and then at least 2, 4, 5, 10 or 15 m;
  * at least 300 m lying, 380 m crouching and 450 m standing within 8 s after his last shot (7 s for people of a list that is [UNKNOWN]);
  * times a number of his model (`+0xDA4`, [UNKNOWN]); lying also times a number of the ground under him, crouching times the mean of that number and 1. The dead: 50 m times the number of the model.
* **Direction:** inside a triangle with the soldier's head at the tip, 50 degrees to both sides of where the head looks, as deep as the distance above. While the head is turned away from the direction at `+0x10` of the
  mind (that of the body [HYPOTHESIS], what writes it was not looked for), the triangle opens by that angle on the side **away** from this direction, but no side gets past 1.4 rad (80 degrees): body at 0, head at +30, seen from -20 to +110.
  Height does not count.
* A mind of kind 3 (`+0x48`; a player himself in single player [HYPOTHESIS]) has 60 degrees, 1.3 times the distance, and no sight of its own.
* **Free line:** then a ray goes from the head to one point of the other one's body after the other, one at a time, in turn. Each point is remembered as seen or not. Somebody is **seen** from the first free point on, and **lost** when no
  point is free any more or he is not noticeable. How often a pair is looked at is [UNKNOWN]. A soldier whom a script has hidden or suspended (bit 0x40000000) neither sees nor hears (0x5B27C0); bit 0x800 blinds as well.

Being seen raises the event 0x30000001 in the mind of the soldier, being lost 0x10000002 (0x576680, 0x576770), and only the first one can wake `OnAlarm` of his script (bit 0x20, 0x599AF0).

## Hearing [CONFIRMED: static, 0x45A8A0, 0x5B2A20]

A noise has a near and a far distance, those of the first sound of its group in `Tables\IngameSounds.def` if the caller gives none (the format of the table was not read yet). Its strength is 1 up to the near one and falls evenly to 0
at the far one; some noises (bit 0x20) are weakened further by walls between sectors [UNKNOWN how]. A soldier hears it when it is not further than the far distance and not further than his own hearing. In the
0.25 s after a shot of his own he misses one that is weaker than a random number between 0 and 0.7. Noises of his own side are left out, except the calls below.

| Kind | Event | Bit for `OnAlarm` |
|---|---|---|
| 0 | 0x3000000B | 4 |
| 1, 3 | 0x3000000D | 8 for kind 1 |
| 2 | 0x3000000C | 2 |
| 6 | 0x3000000E | 16 |
| 8, 9 | 0x3000000F, if it comes from an enemy | |

By their sources kind 0 are steps, 1 shots [HYPOTHESIS]; the others are [UNKNOWN]. Kinds 5, 7, 10 and 11 are never heard, and somebody in a vehicle of kind 4 does not hear kind 0.
Three noises call something of their own:

| Noise | Event | Bit for `OnAlarm` |
|---|---|---|
| 2 or 13 of the own side, a call for help [HYPOTHESIS] | 0x20000013 with the one whom the caller fights, or with nobody and the place 0, 0, 0 (0x5769E0) | 0x100 |
| 4 with a strength over 0.95, **not** of the own side: a shot that goes past [HYPOTHESIS] | 0x40000011 (0x576BB0) | 1 |
| 9 whose source is dead | 0x20000012 (0x576920), then it is heard the normal way too | 0x80 |

Being hit is 0x40000015, 0x40000010 a shot that goes past [HYPOTHESIS].

## Aim [CONFIRMED: static, 0x573EF0, 0x5740F0]

Every shot of a soldier is turned to the side, never up or down, by a random distance of at most **s metres at 100 m**. `r` is a new random number from 0 to 1 each time:

`s = 2 * (1 - shooting / 100) + a + b + c + d`

* a: 0.7 + 0.3 r, 0.3 + 0.6 r or 0.4 r, for state 0, 1 or another of 0x5B35C0 (the posture [HYPOTHESIS]);
* b: 0.2 + 0.3 r, 0.3 + 0.2 r, 0.4 + 0.1 r or 0.5 + 0.3 r for state 0, 1, 2 or 5 of 0x5B3530, otherwise 0.5 r (the kind of motion or of a wound, [UNKNOWN]);
* c: 0.4 + 0.6 r within 2.5 s after his last shot, otherwise 0;
* d: 0.3 + 0.2 r for a weapon of class 1 or 4, 1 + 0.4 r for class 2, otherwise 0 (which weapons these are is [UNKNOWN]).

The two horizontal axes of the map get a random number each, so the spread depends on the direction of the shot too. The scatter of the weapon itself comes on top, as for players. With a weapon that throws (class 2 of its bullet) he aims for the arc, at a place that is up to `10 - shooting / 10` metres off in each direction.

## Rate of fire [CONFIRMED: static, 0x573640, 0x574B50, 0x578AF0, 0x574CE0]

* A soldier shoots in **bursts of 100 to 400 ms** with **pauses of 300 to 700 ms**, both drawn anew each time; the order to shoot can carry limits of its own for both. During a burst the trigger is held, so the weapon decides how many
  shots it gives.
* If the point of the target that was looked at last was free, he shoots. If it was not, `HUMAN_SETAIMODE_Zombie` (bit 0x400, set at 0x444523) does not shoot, `_Defensive` (0x200) only with three free points, the others with one.
* 400 ms pause after the target is dead or without a weapon in the hands; reloading when the magazine is empty: until the burst is over he holds on with a chance of 0.8 at every step.
* Before the first shot the weapon has to point at the target; how near is [UNKNOWN] (0x553FA0), and so is how fast he turns.

## Who leads a soldier: his script or the game [CONFIRMED: static]

A soldier with a script has a mind that only carries out the calls of the script (kind 5, table 0x850470). An alarm changes nothing in his behaviour by itself: it starts `OnAlarm` once (bit 0x80000000 of `+0x50` blocks the next one)
and the script goes on from there. He looks for a target and shoots on his own only when the script told him to fight.

* **`EndScript` (0xF9, 0x4386E8) hands him over** to a mind that fights by itself (0x598E30: kind 4 for an enemy, kind 8 if a flag of his group is set [UNKNOWN which], kind 6 for people who take no part). 424 of the 431
  `OnAlarm` handlers of the missions end so, which makes this the normal way into a fight.
* When this mind has no goal left (0x53E6F0), the mind of the script comes back (0x5BFC60) and **`OnAlarmDone`** starts (0x43E710): 427 of 428 of them call `HUMAN_SetAlarm`, most send him back to his place.
  `HUMAN_SetAlarm(False)` (0x443BE3, 0x597A20) lets the next alarm in; if he sees somebody at that moment, he is alarmed by one of them at once.
* `HUMAN_SETAIMODE_Aggressive`, `_Defensive`, `_Zombie` (0xCD, 0xCE, 0xCF; 0x4444FD, 0x444510, 0x444523) set bit 0x100, 0x200 or 0x400, one of them at a time.

## The goals of a soldier who fights [CONFIRMED: static, 0x53EC00, 0x53F0C0, 0x53F200]

At every step the first rule that fits chooses the goal:

1. at a mounted weapon or in a vehicle of kind 4, 0x14, 0x15 or 0x22 that he works: goal 6, not read yet;
2. reactions below 20, or no weapon to take in the hand: he gives up or runs (goal 5);
3. somebody of the enemy is seen: **attack** (goal 3) in `_Aggressive`, otherwise **defence** (goal 1);
4. nobody is seen: **search** (goal 2).

An aggressive soldier with less than 50 % of his health becomes defensive, and state 3 of 0x5B3530 [UNKNOWN] makes anybody a `_Zombie` (0x53F030).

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
| every comrade who fights him already | -20 |

**How near** depends on the class of the weapon in the hand (metres):

| Class | 0 | 2 | 3 | 4 | 5 | 6 | 7 | 9 | 0xC | none |
|---|---|---|---|---|---|---|---|---|---|---|
| Defence, too near below (0x54B410) | 0 | 0 | 0 | 0 | 0 | 4 | 3 | 12 | 5 | 20 |
| Defence, too far above (0x54B4B0) | 2 | 30 | 70 | 250 | 300 | 50 | 25 | 45 | 300 | 0 |
| Attack, comes closer above (0x54B280) | 2 | 20 | 30 | 60 | 70 | 35 | 15 | 45 | 70 | 60 |

By these numbers class 2 is a pistol, 3 a submachine gun, 4 a rifle, 6 a weapon against vehicles [HYPOTHESIS]. He shoots while he walks with class 0, 2, 3, 7 and 9; with the others he lets the weapon down and goes first (0x54B600).

**Defence** (0x53F840), over and over:

* no target: 0.2 s later he searches;
* a free mounted weapon within the same distance: he goes there (0x546B00; a point of the kind 0x0B in the network, 0x54AED0; that it is a mounted weapon is [HYPOTHESIS]);
* otherwise he picks **at random one of his places** (points of the map's network, his list at `+0x16C`; 0x54AE60: those within 20 to 30 m, `_Zombie` 7 to 12 m, drawn once, of the point `+0x190`, the nearest one to him if nothing else set it) that is at least 6 m from the target and goes there: walking and shooting when the nearest enemy is too
  near or in range, running when he is too far (0x5525B0, 0x54D920);
* there, or if there is no such place, he takes a posture and **shoots for 6 s**, 3 s when the nearest enemy is nearer than 10 m; then from the beginning. When the target gets out of sight or dies, at once.

**Attack** (0x542210): in range he shoots from where he is for 3 s and starts again; further away he goes for a covered point or straight for the target, looks again every second, and after 4 to 7 s on the way stops for 1 to 4 s to shoot.

**Posture** (0x54C050) while shooting: lying if the point of the map's network has a free line for it, the target is at least 20 m away and at most 10 degrees higher or lower, and the weapon is of class 3, 4, 5 or 0xC; otherwise crouching, if the point
is free for that; otherwise standing.

**Against somebody in a vehicle of kind 4 or 0x15** (0x554980) he shoots only with class 6: he takes such a weapon out, goes into its range and shoots for 4 s. Without one he prefers a target on foot, else he hides, or runs away from it.

**Search** (0x5402C0, 0x540C40), from the events of his group (below):

* no event: he stays for 5 s, goes back and ends;
* a noise or somebody lost: he crouches, turns to the place, and **waits 0.5 to 2.5 s**, `_Aggressive` 0.2 to 0.8 s. Then he goes there; near the place he crouches. At a hit or a shot past him he first looks for cover, if the place is 20 m
  or more away and the scene allows it;
* a new event of the same person on the way: he turns back at once if it is behind him, or goes on to it if it is more than 10 m further;
* there he looks round for 1.5 to 3.5 s, then takes the next event of the group. `_Aggressive` goes on for the person himself while he lives, 60 % and 80 % each time, wherever he is;
* nothing left: he stays **15 to 25 s**, goes back to the place where the fight took him over (`+0x180`), waits 2 to 5 s and his fight is over (`OnAlarmDone`).

**Giving up** (0x5431F0), for reactions below 20: with a weapon and bit 2 of `+0x144` he runs at the enemy and shoots; `_Zombie`, or an enemy nearer than 15 m: he drops his things, stands up, raises his hands and stays so for 30 s [HYPOTHESIS for the hands: message 0x34];
otherwise he runs away and gives up when he finds no way. Of the 421 enemies of six missions none has reactions below 60, so this is for the first game's own missions or for soldiers without a weapon.

## How an alarm is passed on [CONFIRMED: static, 0x5BDD30, 0x5BE280]

Soldiers of one group (`+0x40` of the mind) share **one memory of events**. An event has a kind, the one who told it, the one it is about, a place and a life of 10 s. A new event replaces the old one about the same person and keeps the higher kind.
A soldier takes the event with the largest `(life in s / distance in m) * first digit of the kind`, so being shot at (4) counts for twice as much as a comrade's call (2). No message is needed: who has a script reacts to his own alarm bits, who fights already
looks into the memory.

So a comrade learns of an alarm in three ways: he sees or hears the player himself, he hears a call (noises 2 and 13, bit 0x100), or, once he fights too, through the memory.

## The difficulty [CONFIRMED: static, 0x5B6FC0, 0x5AE520, 0x5740F0]

| `coopdifficulty` | 1 | 2 | 3 | 4 |
|---|---|---|---|---|
| Health of the enemies | 0.7 | 0.85 | 1 | 1 |
| Their reactions | 0.9 | 0.95 | 1 | 100 |
| Their shooting, morale, stealth, first aid, locks | 0.7 | 0.85 | 1 | 100 |
| Their stamina | 1 | 1 | 1 | 100 |
| Their scatter `s` | 2 | 1.5 | 1 | 1 |
| What a hit of kind 1 (shots [HYPOTHESIS]) takes from players and comrades | 0.2 | 0.4 | 1 | 1.2 |
| What it takes from everybody else, if a player shot | 1.2 | 1 | 1 | 1 |

100 is the number itself, the others are factors. That of the health is confirmed by recordings (`cooperative.md`, "The roster"). A smaller factor for the aim of a player himself is in single player only.

## What is still [UNKNOWN]

* Goal 6 (mounted weapons), what sets bits 1, 2 and 4 of `+0x144` and the point `+0x190` besides the start, how a place is judged covered (0x54B1F0, 0x54CF80, 0x551FE0), which class a weapon has.
* How long he hesitates before the first shot: no rule for a wait was found, only turning, taking the weapon up and the place he goes to.
* How often a pair is looked at (0x571850 hands back 500 for a blind soldier and 99 otherwise, maybe the milliseconds until the next look), the end of sight of a map, the numbers of the ground and of the model, the kinds of motion.
* Whether a hidden soldier can be hit, and what killing a comrade costs: not looked for in this search.

## How to check it on the original

One soldier on a copy of a mission, with a script of our own (`HUMAN_SETMODE_StandFast`, `SETSIGHTRANGE`, `OnAlarm` that writes a message) and a scripted player:

| Rule | Run | What must come out |
|---|---|---|
| Distance | the player stands, crouches and lies at 45, 55, 65, 75, 95 and 105 m in front, sight set to 200 | alarm up to 50, 70 and 100 m, unless the map or the ground says less |
| Sight of the soldier | the same with sight 30, the player at 25 and 35 m | alarm at 25 only |
| Direction | at 20 m, 40, 45, 55 and 60 degrees beside the line of sight | alarm below 50 |
| Turned head | the same with the head of the soldier 30 degrees off his body | more is seen on the side the head is turned to |
| Shots | a player at 150 m shoots, and one who does not | alarm for the first one |
| Hearing | the player behind the soldier shoots; hearing set to 20, distance 15 and 25 m | alarm at 15 only |
| Bursts and pauses | the messages of 200 shots of one soldier, by time | bursts of at most 0.4 s, 0.3 to 0.7 s between them (more for the messages' own steps) |
| Scatter and difficulty | the direction of 200 shots at a player at 100 m, `coopdifficulty` 1 and 3 | sideways only (compare only shots in one direction), at most twice as far with 1 as with 3; the health lost per hit 0.2 to 1 |
