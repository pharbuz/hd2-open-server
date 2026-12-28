# Objectives: charges, scripts and rounds (2026-12-24)

`mpmaplist.txt` calls the style `hd2multiplayer`, the program `objectives`; its number in the settings is 2. One side has something to do on
the map, the other has to prevent it. Code: `session/objectives.py` (objectives, points, rounds), `session/charges.py` (charges), `session/script_machine.py` and
`session/map_scripts.py` (running the scripts, on all maps), `gamefiles/script_language.py` (reading them), `session/occupation.py` (sides, starts).

**Evidence.** The program of the original server (addresses of `HD2DS.exe`), the files of all ten maps, and fourteen recordings of the original server in LAN mode with
up to six scripted clients (Czech1, Arctic1, Burma2, Africa1). Everything here is [CONFIRMED: static] and, where a number or an order is given, [CONFIRMED: experiment], unless it says something else.
Three of the recorded games were played again with the same scripted clients against this server: the same messages in the same order, the same points
and winners, times within 0.3 s but for what is said about delays below.

## Which maps this server plays

| Map | Objectives | Played |
|---|---|---|
| Czech1 | rails, locomotive: charges | yes |
| Arctic1 | five charges to be taken away | yes |
| Africa3, Africa4 | a zone, a radio: charge | yes; not recorded, rules of the other maps |
| Burma1 | a zone; documents (item 254) are taken and carried to a place | yes |
| Burma2 | two zones; documents (item 239) are brought to a radio set | yes |
| Czech2 | a VIP, a zone | yes |
| Africa1, Arctic3 | a VIP; things destroyed by charges, some of them all together | yes |
| Czech3 | a VIP; something is photographed | yes |
| Alps3 (Sabre Squadron) | a charge; a tank that has to come through | yes |
| Ardennes1 (Sabre Squadron) | three guns: charges | yes |

A map with an objective that this server cannot tell is left out by `rotation.py`, which says so in the log. No map of the game's list is now.

## The map list and record 0

`<OBJECTIVE type side allied_text axis_text value vip_uniform_id>`; `side` is the side that has to do it, Allied when it is missing. In record 0 after the
presets: `u8` how many, then for each `u16` text of the Allies, `u16` text of the Axis, `u16` value, `u8` VIP (255 none, 1 one), `u2` side, `u16` uniform of the
VIP (65535 none). What follows is no longer at whole bytes. The records of Czech1, Arctic1, Burma2 and Czech2 are the same as recorded, bit for bit.

Settings without other commands: `pointlimit` 0, `roundlimit` 5, `respawntime` 0, `allowrespawn` 0, `friendlyfire` 1, `autoteambalance` 1; the others as in deathmatch. The program does not look at
`pointlimit` in this style.
Four bytes before the mode of the map: who can call planes and the percent of players per side (`<AIRCRAFTATACK>`, `<BALANCED>`), **each time the Axis first**: 1, 0 on
Burma2 (`allied="0" axis="1"`), 40, 60 on Africa1 (`allied="60" axis="40"`); 255 when the element is missing.

## Scripts

`MISSIONS\<MAP>_OBJ\mpscripts.dta` pairs the name of a thing with a file in `SCRIPTS\<MAP>_OBJ\`; files that no thing has do not run. This server reads and runs them as whole programs, on every map
of every style (`cooperative.md`, "How they run", "What the scripts ask and do", "Calls that the clients get"). `rotation.py` counts an objective as known if a script says `SetObjectiveStatus(number, 1)` or a zone names it. Missions are not asked: the first objective of Burgundy3 is only hidden, status 4.

**Signals** [CONFIRMED: experiment, Africa1 and Arctic3, 2026-12-25]. `SendSignal(thing, number)` runs the block `OnSignal(number)` in the script of the other thing, which often is nothing
but a name. Its lines `if (value) { goto END; }` end it; the value is one that a script saved (`SaveGameValue`, on Africa1 1 for every tank from the start, 0 when it is gone) or the state of a
thing (`_ACTOR_GetState`, on Arctic3; 0 is destroyed). So objective 1 of Africa1 is reached with the fifth tank and objective 3 of Arctic3 with the fourth, 0.8 and 1.1 s after it. `SetActorState(thing, 0)` destroys a thing: the transformer of Arctic3, when its charge has exploded.
Its health in the map's files (field 1, like that of the fuel tanks) also makes it something that explosions can destroy here; on the original that was not tried [HYPOTHESIS].

Two scripted games, one on each map with every charge laid, gave the same objectives, points and winners on both servers. The original announced some things up to 0.8 s after the explosion that
destroyed them, this server in the same moment; and on Arctic3 the charge at the tanks left the third one standing on the original, here too: its material keeps 300 of the 1228. One grenade destroyed it then.

**Grenades at a tank** (B31): in a third game on Arctic3 the first grenade at a tank (`m_nadrz_2`) did not destroy it and the second did, on both servers now. Why, and what
else stops at a tank: `session-transport-31568.md`, "Things that explode". The second grenade wounded its thrower on the original, not here; that the larger box around somebody who throws is the reason is a [HYPOTHESIS].

**When scripts run** [CONFIRMED: static, 0x435630 (one script), 0x43E910 (`block`), 0x435410 (signal), 0x44BE90 (all of them); experiment, 2026-12-25].
The original goes through all scripts every 0.1 s. A script stands at one place and does one thing in each pass:

| In the script | Passes |
|---|---|
| a call, an assignment, `goto` | 1 |
| `{` and `}`, those of the event and of an `if` too | 1 each |
| `if` | 1; if it does not hold, its braces are left out |
| `block { … }` | 1 for everything in it |
| `Delay(ms)` | the time, at least 1; the pass in which it is over does the next thing. 200 between two calls: 0.21 to 0.31 s in ten recordings of Alps3 |
| the condition of a `Whenever` | looked at every 0.5 s; if it holds, the block begins in the same pass. Once: only `SetWhenever` lets it come again |
| `OnDeath`, `OnSignal` | begin in the next pass, and end what the script was doing |
| the last `}` of an event | nothing ends there: what stands behind it in the text is done next, until something leads away or the text ends. Recorded on Burgundy3 on 2026-12-26 with an `OnSignal` and a `Whenever` that only a `goto` had passed by before: crouching in the event, then `Delay(3000)` and lying from the lines behind it. For the other events [CONFIRMED: static, one way of reading for all]. None of the 85 soldiers of Sicily1 could be alarmed here without this, 64 with it |
| the thing dies and there is no `OnDeath`; `return` with nowhere to go back; `EndScript` | the script is over: only the `block` that is under way is done, and what it waits for does not count any more (0x43E540, 0x435DD0). `OnDeath` and `OnAlarmDone` wake it again (0x43E540, 0x43E710), a signal, `OnUse` or `OnAlarm` does not. Recorded on Arctic3: the transformer dies by its own script, which hides the charge and tells the objective in the same `block`; the lights that would follow never come |

Recorded: five sounds of Africa2 one after the other at 34.64, 34.74, 34.84, 34.94, 35.04, the first 5.1 s after a `Delay(5000)`. Ardennes1: explosion 32.84, `Delay(200)`, explosion 33.14, gun
33.24, objective 33.35. Alps3: from the first objective that fails to the second 0.4 s (`}`, `if`, `{`, call), to the third 0.2 s. Africa1: the fifth tank to the objective 0.8 s; Arctic3: the
fourth 1.1 s. The last two come out only if the scripts take their turn in the order of the map's file
[CONFIRMED: experiment, two maps]; the program goes through its own list from the end, how that is filled was not read.

This server does the same (`session/script_machine.py`). The same plans on Ardennes1, Alps3 (three), Africa1, Arctic3 and Czech1 gave the same order of events within a script
and the same objectives and winners. Those were played with the reader that came before; when it was replaced (2026-12-26), both got the same events on all 24 maps with scripts and sent the same messages, but for
Arctic3 (the lights above) and Burgundy3 (`map-objects.md`, "Scripts"), where the new one is like the recordings. Not the same:
the explosion of a destroyed thing keeps its own time (0.3 s, barrels 0.2 s), so the charge can be hidden and the objective be
reached just before it; tanks of Africa1 that the original loses one after the other are lost at once here. `EndScript` ends a script of a soldier or of a thing wholly: no
`OnSignal` begins any more and no `Whenever` is looked at [CONFIRMED: static, 0x4386E8, 0x435630, the same in both programs; experiment on Burgundy3 of Sabre Squadron, 2026-12-28, four recordings with scripts of our own on soldiers, two points and the radio]. Only its death wakes it, or the end of an alarm (0x43E540, 0x43E710): then `OnDeath` is gone
through and what stands behind it, up to the next `EndScript`; a `Whenever` that holds by then can come first, as recorded once. So the detonator of Sicily2 does nothing to charges that were taken away. The guard `bur03_32` therefore kills no prisoners after his death.

**A goal of Burgundy3 that can be lost** [CONFIRMED: experiment, 2026-12-28, two recordings]: whoever comes within 7 m of `bur3_obj3` while a guard of the bunker lives uses up the `Whenever` of the third objective, because `SetWhenever` stands inside its `if`.
Coming back with both guards dead reaches nothing; without the early visit the objective came 1.3 s after the player. The same here.
The message about broken scenery (type 7, group 166) after the rails of Czech1 is the same too (`map-objects.md`, "Scenery that breaks").

## Scripts of Sabre Squadron

Alps3 and Ardennes1 use more of the script language [CONFIRMED: experiment, 2026-12-25, `HD2DS_SabreSquadron.exe` in LAN mode, up to eleven scripted clients; how the same
plans went on this server is below the table]:

| In the script | What follows |
|---|---|
| `SetActorState(explosion, 1)` | the explosion goes off, once in a round |
| `SetActorState(thing, 0 or 1)` | the thing (kind 25) is destroyed |
| `SetActorState(gun, 2)` | the gun is destroyed: `u5` 13, `u10` gun, `u2` 1, `u2` state 2; in the roster its first `u2` is 2 instead of 1 |
| `Delay(ms)` | the rest of the block comes later ("When scripts run") |
| `if (_LoadGameValue(n) == 0) { … }` | only while the saved value is 0 |
| `Whenever … (_FrameInRange(car) < metres)` | when the car comes nearer to the script's own thing; nothing at 13 m for 10, at 17 m for 15 |
| `!_ACTOR_GetState(car)` | when the car is a wreck |
| `MP_EnableSpawnZone("zone2", 0)` | the zone belongs to the Axis from then on, told like a zone that is taken |
| `goto` outside of a condition | nothing more of this block; what the script waits for still counts: the tank of Alps3 that is lost after it came to the end makes objective 3 fail (recorded, `r8`) |

**Compared** (seven plans on both servers; five of them again on 2026-12-25 after the corrections of the review, not those with both charges and
with the tank that comes through). Alps3: both charges, the tank that comes through, the tank that is lost with a driver
who has just begun (lives) or not (dies), three players near the explosions: the same deaths, objectives, points and winners. Ardennes1: the defender's charge kills
the last attacker and hits the second gun; the round is over before the script gets to objective 2, which fails (since 2026-12-25 here too). Up to 1.2 s pass until the objective and up to
1 s until the round is over, so this can end otherwise on another day, on both servers: here with a real client once done (0.61 s from the explosion to the end of the round) and once failed (0.25 s); in the other two of four rounds the last attacker did not die that way. Not the same:

* Ten players in a ring of 6 m around the explosion of Alps3: there all died, here nine; the one behind the gun, away from the obstacles, lived [UNKNOWN why; this server looks at three heights of the body, the original at six points].

**Alps3.** A charge at the anti-tank obstacles is objective 1 (0.3 s after it exploded); the tank has to come within 10 m of `dummy_zasrtank` (2) and within 15 m of `dummy_objective` (3). When the
tank is lost, what is not done yet fails, one after the other within 0.7 s to 1.5 s. The second charge has no power of its own: two explosions of the map follow, then the PaK 40 is destroyed.
**Ardennes1.** Three guns, each with a charge; either side can lay them. The original still sent an objective after the round was over, this server does not.

A new round puts guns, explosions and things back. [UNKNOWN]: what happens to somebody who sits at a gun that is destroyed, and whether one can sit down at it; this server does nothing about either.

## Charges

A place for a charge is a thing of kind 22. Its fields: 100 `u32` text, 101 `u32` item (68, on Arctic1 also 67), 102 `u32` fuse in milliseconds, 103 four `s32` (two effects, power, radius
in metres), 104 `u8` laid from the start (only Arctic1), 105 hidden model. State, `u2` in the roster: 0 free, 1 laid, 2 exploded, 3 hidden by a script.

* **Laying.** The client sends action 4 with the entity (`message-fields.md`, "Entity messages"); everybody gets it back. 3.0 s later, if the place is free and the player lives and has the
  item, the charge is laid and the player has one object less, the last one of its kind (0x6367F0). Otherwise nothing follows. The fuse is 15 or 20 s.
* **Defusing.** Action 38; 4.0 s later the charge is taken away (0x636BA0). HD2.exe sends the parameter 22 [UNKNOWN what it says]; 0 and 7 did the same, and everybody gets the action as it was sent [CONFIRMED: experiment, Arctic1, 2026-12-27]. Both sides can do it. On Arctic1 this reaches the objective, whoever does it.
* **Explosion.** `u2` 0, then an explosion like any other (`session-transport-31568.md`, "Explosions"). What it destroys has a health in its fields. On Czech1, Africa3 and Africa4 each
  charge reaches exactly the thing that belongs to it. Fuse 0, on Arctic1: it never goes off. A charge that a script lays burns like that of a player (0x6363A0), but one of a script, or of a player who has left, explodes without hurting
  anything [CONFIRMED: static, 0x6369E0].

The entity message has `u2`: 0 explodes, 1 taken away, 2 laid with `u10` slot and `s16` object, 3 with `u2` state.

[UNKNOWN]: whether the original asks how far away the player is; this server does not. A player who dies or begins other work during these seconds lays and defuses nothing here; that
was not recorded.

## Photographs and documents

[CONFIRMED: static, 0x58CBF0, 0x58B950, 0x633BD0; experiment, scripted players on the original server 2026-12-25: `p1` to `p5`, local only.] A client uses such a thing with action 3
(`message-fields.md`), the one that gets into a car. The original does not ask how far away the player is; neither does this server.

* **Photograph** (kind 15; Czech3, `m_a1_plakat_01`). The player needs a camera (item 229); without one the server says nothing at all. Otherwise everybody gets the action back, and 2.0 s later the
  state is 1 for the rest of the round, if the player still lives. Either side can do it. The camera stays. The script follows after another 0.2 to 0.6 s, when it looks.
* **A place for something** (kind 7; Burma2, `m_prist_a03b_01`). Fields: 100 `u32` a sound and `s32` the item (239, the client calls it documents too, and the place is a radio set; -1 none), 101 `u32` the side, 2 both. With the item and of the right
  side: one record with `u5` 13, `u10` the place, `u2` state 2, then the action, also when it is there already. Otherwise only the action. The player keeps the item. The state before is 1.
* **Documents** (Burma1, item 254 at the start zone of the Axis). `_MP_IsItemInTeamInventory(side, item, who)`: somebody of the side has the item, 1 are the Allies. The Axis can carry it off without
  any effect. Looked at every 0.5 s. `_FrameInRange(who) < 30`: nearer than 30 m to the thing of the script, `dummy_obj_organizer`; at 31 m nothing
  happened, at 29 m the objective was reached 0.4 s later. Who begins a life with documents near it reaches both, one after the other (there 1.0 s apart). [UNKNOWN]: whether the original looks
  only at the first carrier if a side has several; here any of them counts.
* The roster tells the state of neither, only the objectives.

**What a dead player drops.** After the weapon in the hands all items of kind 10 of the item table, the last one of the equipment first: seen with 67, 68 (charges), 239 and 254; not a camera, a knife or
grenades. Each flies like the weapon. On the ground these never vanish (still listed about 45 s later, while two weapons vanished after 35 s). Recorded only in this style; the same is assumed in the others. Who leaves the game takes them along, so then nobody can reach the objective in this
round. [UNKNOWN]: whether somebody who dies in a car drops them; here nothing falls out of a car.

## The VIP

An objective of the type `VIP` is the life of a player of the side that prevents. Recorded on Czech2 (2026-12-24, six games of scripted players); the program: 0x6DEAB0, 0x6DF640 (a life),
0x6DA380 (the draw), 0x6DFAF0 (leaving), 0x52FBC0 (death).

* **Who.** The first defender who comes after a round has started, if nobody is drawn. In the spawn record the second flag is set and the uniform is the one of the map list
  (146 on Czech2); everything else is as chosen. In the roster the flag and the uniform are the same. During the warm-up nobody becomes it.
* **The draw.** When the warm-up ends, one of the defenders is drawn who has had a soldier on this map, alive or not: a number from 0 to their count, where 0 and 1 both mean the first by
  slot. Only this player then becomes the VIP, with the next life in the round. The clients are not told. Without any candidate the one drawn before stays.
* **None at all.** Who has been drawn but came during the warm-up already has a soldier and does not become it; nobody else does either. So such a round has no VIP and the
  objective is only decided at its end. Recorded three times; this server does the same.
* **Death.** Whoever caused it, an enemy, a friend or a fall: message 10 with status 1, before the hit in the same record [this server: after it]. If the team of the VIP
  is the attacking one by then, status 2 [static only].
* **Leaving.** Nothing happens to the objective, and this round gets no other VIP. A drawn player who leaves or comes back as an attacker frees the place [static only].
* **Looking on.** The program does not keep apart who only looks on and who is the VIP: a defender who comes after 30 s can be both [static only]; the same here.
* **Compared.** One game (three rounds: a fall, twice a friend) was played on both servers with the same script: the same deaths, objectives,
  winners and points; the VIPs of the first two rounds were the same, that of the third was drawn differently.
  The other five were not compared as a whole: in three of them the original killed players (kind 12, own slot, one point) about 0.5 s after a new life, because the script
  still gave the place of the life before [HYPOTHESIS: without that, in the sixth game, nobody died so]. This server has no such deaths, and what kind 12 is, is [UNKNOWN].

## Zones with an objective

The zone names its objective (`s32`, see `occupation.md`); the other zones are only starts. The rules differ from an occupation (0x60CB20): after the **full** time the enemy of the
owner has the zone (recorded: 15.1 s), with nothing in between, the objective is reached 0.04 s later, and the zone stays theirs for the round. The last byte
of the data, 1 on Burma1, Burma2 and Czech2: a living player of the owner there prevents or stops it. 0 on Africa3 and Africa4 (1 second): one enemy is enough
[static only]. There the program only asks whether anybody is in the zone, so once begun the taking goes on
with the owner alone in it. Players start where the zone says and look where the start position looks, not towards the enemy.

## Points

* An objective pays its value to its side and to every living player of it (0x6DC550). Message 10: `u5` number from 1, `u4` status 0 to be done, 1 done, 2 failed.
* A killed enemy gives 1 point to the player and 1 to the side. A killed friend costs the player 10 and the side nothing but in the score of its fights.
* Points and scores go on in the next round; a new map begins with none.
* What is reached in the warm-up counts and pays too (Arctic1, a charge taken away before the first round: the player still has the points when it has begun).

## The end of a round (0x6DA820, looked at once a second)

It ends when no objective is open, after `roundlimit` minutes, or when a side has soldiers and none of them lives (0x78A2A0, 0x78A760). Who has not
asked for a life since the restart has no soldier: the second round went on for 24 s with one side in that state.

| End | Winner |
|---|---|
| all objectives done | the side of the first objective |
| the time is over | the other side |
| a side has nobody who lives | the other one of the two |

The last line comes before the one about the time, also for a side without players: a lone attacker wins when the time is over. If nobody lives at all, the Axis win [static only].

If the side of the first objective wins and one of the sides has nobody who lives, it gets 2 more points and all open objectives are done, each paying its value. If the other side wins, the
open ones fail and the winner gets their values, for the side and for its living players. Then come the clock, with one more round won, and the message that the round is over.
Recorded: kill, 2 more and two objectives of 3 make 9; for the Axis 1 + 3 + 3 = 7; at the time limit 3 for the one still open; both done 6.

The next round is announced 9.3 s later and begins 10.2 s after that, as in an occupation. Behind the teams every objective is announced as to be done, after a change of the map too. The place for a charge
goes back to its first state; no message says so.

A dead player who asks for a new life gets it at once: the setting `allowrespawn` 0 is for the client.

## Who joins (seen with a real client on the original, 2026-12-24)

* **Objectives in the roster.** Behind the state of all things, before the end mark: `u4` per objective, as in message 10. Without it the list of the client is blank or wrong.
* **The start place.** The first choice of equipment names no zone. The answer is "cannot start there" (message 15, first start), the client opens the map, and asks again with the zone that the
  player chose there; only a zone of the player's side counts (0x6DF640). In an occupation the server takes the only zone of the side instead.
* **Late.** More than 30 s after the round began, if somebody of the side lives, the first flag behind the zone is 1 in the message about the new player. The client says that the round is running and lets the player look
  on; the next round gives a soldier. Who only looks on does not count as living (0x78A760), but as one who had a soldier (0x78A2A0): if the others of the side die or leave, it
  is beaten [static only]. Without the flag the client stood still behind the scoreboard until the next round.
  [UNKNOWN]: what the original answers if somebody who looks on asks for a new life; the program has no check in that place (0x6DEAB0), and this server gives it. In the
  roster for others who looks on has full health and the flag.

After the rails of Czech1 have broken group 166 the roster also has `s16` -167, that is `-1 - 166`, before the number of groups with versions
(`map-objects.md`, "Scenery that breaks"), here as well.
