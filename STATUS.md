# STATUS.md — current state

Updated: 2026-12-28

## Operating model

Runtime-neutral, repository-as-memory workflow (ADR 0001). Coordinator = main session
(any runtime of `docs/workflows/runtimes.md`); roles in `.claude/agents/`; procedures in `.agents/skills/`
(mirrored to `.claude/skills/`). Process: `docs/workflows/lifecycle.md`. Start every session
with the `hd2-resume` skill. Gates: `uv run python tools/check.py`.

The previous Hermes model-routing setup (DeepSeek/GPT per role via the `advanced-delegation`
plugin) was Windows-host specific; on the macOS host that plugin is not installed and routing
is unchanged (`docs/workflows/hermes.md`).

## Task registry

| ID    | Owner             | Status | Notes |
|-------|-------------------|--------|-------|
| RE-1…RE-3, DEV-1…DEV-9, QA-1 | (historical) | DONE | See git log and `docs/knowledge/history.md` §3. |
| DSG-1 | coordinator | DONE | Wire-codec review + refactor of `hd2server` net layer (`docs/reviews/2026-12-21-wire-codec-review.md`). Byte-preserving; gates green. |
| WF-1  | coordinator       | DONE   | Historical session transcript analyzed; knowledge consolidated in `docs/knowledge/history.md`. |
| WF-2  | platform-engineer | DONE   | Hermes v1.0.7: `AGENTS.md` loaded (prompt-size shows the context section); `hermes skills trust` applied (backup `~/.hermes/config.yaml.bak-20261221T165657Z`); `hd2-*` skills listed as `project`. |
| WF-3  | platform-engineer | DONE   | `hd2dev` harness; macOS: `doctor` OK, CrossOver bottle auto-discovered, `cmd.exe /c ver` ran in the bottle via the same argv form (exit 0). Game not launched. |
| WF-4  | platform-engineer | DONE   | `tools/check.py` (Black, Ruff, mypy, pytest, workflow validation, `uv lock --check`); CI matrix (green on Windows, macOS and Linux since 2026-12-23). |
| WF-5  | coordinator       | DONE   | Repository cleanup; game installation moved to `game/` (818 files, manifest-verified); unpatched executables consolidated in `backups/original-exes/`; cross-platform `.gitignore`. |
| WF-6  | platform-engineer | DONE   | Live game validation policy (`docs/workflows/live-game-validation.md`). macOS/CrossOver: client launched via `hd2dev`, alive ≥ 20 s, engine init in `game/Log.txt` (1024x768 virtual desktop), stopped cleanly. Not visually confirmed. |
| WF-7  | coordinator       | DONE   | Rule "Never invent anything about the game" (user request, 2026-12-23): `AGENTS.md`, lifecycle stages 2 and 6, implementer and reviewer roles. |
| WF-8  | coordinator       | DONE   | Pull requests that agents open and merge (user request, 2026-12-23): lifecycle §9, ADR 0004, `tools/merge_pr.py`, skill `hd2-pull-request`; three tests that kept the CI red. The first pull request (pharbuz/hd2-open-server#1) was merged with the script on 2026-12-23. The first release into `main` followed the same day (pharbuz/hd2-open-server#3). The human took the denials of push and `rm -rf` out of `.claude/settings.json`. |
| B7    | coordinator | DONE | ISD1 reader; all blocks of the four archives' sampled files decode to their exact size. Compressed audio is reported as unsupported. |
| B9    | coordinator | DONE | JSON logs, SIGINT/SIGTERM shutdown, option validation, `--master none`; tested through a real subprocess. |
| B4–B6 | coordinator | B4 PARTIAL, B5 and B6 DONE | Of B4 an answer of the original with players in it was not recorded, because it declines scripted clients there; the cooperative style, once in B5, is B38 to B43. |
| B3    | coordinator | DONE | One entry more in the master's list while this server ran (`docs/protocol.md` §3); joining from it is B49. |

## Done (cumulative)

- This server registers like the original, B84 (2026-12-28). The human asked to start the original in internet mode and to trace what it says: the community master lists it in the same way and never answers it either. Two differences are gone: it says up to three times that it is new, until somebody queries it, not once; and it names all
  addresses of the computer, not two (`docs/protocol.md` §3). It also sends UPnP packets to the router, which this server does not. For this the original ran three times and this server twice against the community master, whose list was asked for five times; three more starts of the original spoke only to a listener on the same computer.
- Who gets out of a car stands beside it, B82 (2026-12-28). The live check of B81 showed a driver of Burgundy2 who stood in the hull: here he kept the place of the seat. On the original he stands on the ground beside his seat at once, or at a corner of the tail when he comes from the load area of a truck
  (three recordings, 27 cars). How far from the middle of the car is fitted to its width, not read: within 0.12 m, but 0.5 m too far for the Kübelwagen of Libya2; three cars of Libya3 are 0.2 to 0.8 m off, probably because they stand otherwise on the original (`cooperative.md`). A gunner who leaves a tank by himself stands beside it too. Seen by real clients on Burgundy2 for both drivers (INTEROP B82); the gunner was not tried.
- All nine missions are won by real clients, B79 (2026-12-28, INTEROP B80): Sicily2, Burgundy2 and Libya3 were the last. Every deed of an objective was a client's, but for the killing of the enemies whom the helper removed. A helper set start places and lives, protected the clients' health, and removed 21 of 58 enemies on Sicily2 and 45 of 67 on Burgundy2 after
  the agreed time, none on Libya3. The table of Sicily2 was not photographed: that win is known from the traffic and the next round.
- Soldiers have senses that their scripts switch, B81 (2026-12-28). On Burgundy2 ten men stayed in the cars: `HUMAN_SETEVENTS` was not known here, so shots on the way alarmed them and they missed the signal to get out. Now a script can take a soldier's sight and hearing away, and leave them to one who is hidden, as 193 scripts of Brest
  and Burgundy1 to 3 do: what he hears, and for some also what he sees, begins his `OnAlarm`, which brings him out when the script allows it, as on two new recordings of the original (`soldiers.md`). Seen by two real clients (INTEROP B81): on Burgundy2 all twelve men got out of the half-tracks after shots on the way, and on Brest a guard who was hidden came out at a client's shot.
- Libya1 and Libya2 won by two real clients, B79 (2026-12-28, INTEROP B79). Libya1 could not be won here before: the prisoners sit behind locks that a player picks on the original (recorded at two of the cells) and could not here. The map says of each door whether its lock can be picked, and the server reads that now (`map-objects.md`, action 14; ten doors of three missions recorded). The scripted player of the test now
  has to pick them too. Soldiers end a walk only beside somebody who stands. Open: ten men who came to fight in one cellar stood 0.2 to 0.4 m apart for minutes; one client crashed once while it left Libya2.
- Two soldiers could stand in the same place, B78 (2026-12-28, INTEROP B78: seen by real clients on Burgundy2). Soldiers now go round each other and stop beside whoever stands where they go, as on two new recordings of the original (`cooperative.md`, "Walking"). Not yet seen with a real client.
  The same live check: no crash on Libya1, Libya2, Libya3 and Burgundy2, and the detonator of Sicily2 does nothing without charges.
- Nobody could play Sicily2: every client crashed about a second after the first spoken line, B77 (2026-12-28, INTEROP B77). The line went out with the number 115; the original sends 108 in every recording. Corrected, two real clients then played 50 minutes. They also showed that the
  detonator blew the bridge up without its charges: `EndScript` ends a script wholly, also of things (`objectives.md`, three new recordings of the original). That replaces the rule of B74, which was for soldiers only. The detonator was seen again with a real client (INTEROP B78). Recorded was only the program of
  Sabre Squadron; the code of the base game's does the same.
- Burgundy3 won by two real clients, B76 (2026-12-28, INTEROP B76): the prisoners lived on after both guards were shot. A soldier stood in the swing of the door that he opened; the original's step back, and now ours do (`cooperative.md`, "Doors on the way"). Verified by recordings and
  a unit test with the same soldier and four doors; the step itself not yet seen with a real client.
- Sicily1 won by two real clients, Burgundy3 played to the end of the round twice, B74 (2026-12-28, INTEROP B74). What it showed, each compared with recordings of the original: a guard executed prisoners after his death, because signals still reached a soldier
  after `EndScript`; soldiers walked through closed doors, now they open them (`cooperative.md`, "Doors on the way"). That the third objective of Burgundy3 is lost by an early visit is so on the original too (`objectives.md`). Verified by recordings, unit tests and real clients (INTEROP B76).
- Closed doors stop grenades and shells, B73 (2026-12-28, "Doors in the way"): recorded on both original servers with a No. 69 and a bazooka at doors of four materials and without one; a unit test with three of the doors. Doors give no shelter from explosions, on both. Not matched: a rocket at one open armoured door goes off there on the original.
- What a late player hears of a backpack on the ground is recorded, B72 (2026-12-28): the backpack without what is in it, as here. A round thing of a map without a size is refused while loading.
- Bushes, street lamps and columns of a map stop shots and looks, B71 (2026-12-28, `gamefiles/game_map.py`, `docs/reference/map-geometry.md`): the spheres and cylinders of its collision file are read, on Sicily1, Sicily2, London, Libya1, Burma1, Czech1 and others. Rule from the program,
  numbers from the files; neither tried on the original nor seen with a real client.
- Arctic1, Africa3 and Africa4 with objectives played to the end by real clients, B69 (2026-12-28, INTEROP B69). HD2.exe sends the parameter 22 when somebody takes a charge away; only 0 was accepted, so that the Allies could not win Arctic1 nor anybody save a radio. The original takes any
  parameter and repeats it, as recorded with scripted players. Disarming a mine was seen to its end. A work of some seconds now ends with the life of its player also when the next one begins at the same start (`session/works.py`).
- Two missions won by real clients, Burgundy1 and Brest, B68 (2026-12-27, INTEROP B68). A helper set start places and loss of health; the players did every deed. What stood in their way on Brest, recorded on the original with scripted players first, but for the walls, which come from the map's file:
  no locked gate opened, because a picked lock did nothing (corrected again in B79) (`session/doors.py`); once a box that never refills was empty nobody could join (`session/supplies.py`); nobody could cut the fence around the place of the radio, nor disarm
  a player's mine (`session/works.py`); walls that stand along the axes of a map were not read (`gamefiles/game_map.py`, 61 on Brest). All seen with real clients but those walls; the disarming of a mine to its end came with B69.
- Backpacks, B65 (2026-12-27, `session/loadout.py`, `session/things.py`, `docs/reference/session-transport-31568.md`, "Equipment"): a real client with rockets in the backpack never started, because the server refused every such choice.
  Numbers, what does not fit, moves, dropping and taking are as recorded on the original with scripted players: all 15 answers to the last bit, unit tests with three of them. Seen with two real clients (INTEROP B65, second record).
- Two real clients on Africa5 and Burgundy1, B65 (2026-12-27, INTEROP B65): cars that collide, closed and open doors, the same objective for both, cars that hide a player from soldiers. The truck that stayed at the open barrier did
  what its scripts say: the guard saw a player whom the helper had put 91 m away in the open, and his alarm ends the script that sends it on. With nobody in his sight it drove all its road (INTEROP B65, second record).
- A car that hits another one pushes it, B64 (2026-12-27, `session/wrecks.py`, `docs/reference/session-transport-31568.md`, "Collisions"): the report of one driver's client goes on to all, at most once a second for each car, as recorded on the original. Two real clients saw it (INTEROP B65).
- Closed doors take from a bullet what their material costs, B63 (2026-12-27, `session/doors.py`, `docs/reference/session-transport-31568.md`, "Doors in the way"): recorded on both original servers with scripted players, unit tests with the same doors. Not matched: many open doors go on
  stopping bullets on the original, here none. A real client's shots lost 90, 300 and nothing (INTEROP B65).
- Doors and calls for help alarm no soldier, B41 closed (2026-12-27, `docs/reference/soldiers.md`, "What alarms nobody"): recorded on the original, which is silent as this server was; no code changed.
- Two missions with two real clients, B62 (2026-12-27, INTEROP B62, parts 1 and 2). Two faults came out and are corrected: cars hide who stands behind them from soldiers (`session/senses.py`, `session/wrecks.py`),
  and in a mission every objective is hidden until a script opens it (`session/cooperative.py`). Both by unit tests and recordings or code of the original, and seen again with two real clients (INTEROP B65).
- Cars run people over and hurt who sits in them when they hit something, B61 (2026-12-27, `session/wrecks.py`, `session/drivers.py`, `docs/reference/session-transport-31568.md`, "Collisions"): the report of the driver's client was ignored before. For cars that no player drives the server
  works it out, by four recordings of the original; barriers and borders of the map stop those at the same places. Seen with two real clients (INTEROP B62, part 1).
- Scenery breaks, B54 and B29, and all nine missions can be won, B42 (2026-12-27, `gamefiles/scenery.py`, `session/scenery.py`, `docs/reference/map-objects.md`, "Scenery that breaks"): shots and grenades break the same pieces as in recordings of the original on Libya1,
  Sicily1 and Czech1; a new round makes all whole. Libya1 could not be won before, because its radio did not break. The line of an explosion begins at the origin of a part, not in its middle. A charge laid by a script burns, and hurts nothing. Scripted
  players won every mission here (they cannot be hurt; the tests place soldiers and cars). Two real clients saw drawers shot out of a cabinet and the burnt radio (INTEROP B43), not glass, chairs or a late player.
- What weapons do comes from the item table of the played game, B52, and launchers work (2026-12-27, `session/arms.py`, `session/shells.py`, `docs/reference/session-transport-31568.md`, "Shells and launchers"): Sabre Squadron has its own numbers for four
  weapons; the cannon of the Panzer and the Pak hurt now, and so do Panzerfaust, bazooka and Panzerschreck, which did nothing here. Shells need time and fall. Two launchers fired by scripted players on the original and here kill at the same time (0.05 s apart). No real client yet.
- Shots faster than the weapon can fire or out of an empty one do not count, B53 (2026-12-27, `session/magazines.py`, `docs/reference/session-transport-31568.md`, "Shells and launchers"): four recordings of the original with scripted players; the times of the
  shots of a real client (2026-12-24) all count. In INTEROP B43 the rounds of two real clients fitted their hits, a small sample.
- Soldiers fire the guns of tanks and cars, `HUMAN_Attack`, parked cars settle on the ground, B42 part (d) (2026-12-27, `session/gunners.py`, `session/attacks.py`, `docs/reference/soldiers.md`, "At the gun of a car"): verified with recordings of the original and the same scripts on this
  server (scripted players). Not with a real client.
- Soldiers of the missions drive cars and tanks, B42 part (c) (2026-12-27, `session/drivers.py`, `session/driving.py`, `docs/reference/cooperative.md`, "Driving"): the way over the roads of the map, wheel, pedals and the end of an order as in the program; how a car answers
  is fitted to 18 recorded drives on six maps. The truck of Burgundy1 drove the same points on this server with a scripted player: 29 s to the sharp bend, 26 s on the original. Not here: collisions, and soldiers who fire from cars. Not seen with a real client.
- The first shot of a soldier alarms his comrades within hearing, B41 (2026-12-27, `docs/reference/soldiers.md`, "A comrade shoots"): three recordings on Sicily1; before that the others stayed at their work here. Not with a real client.
- Cannons and the barrier, B42 part (b) (2026-12-27, `session/gunners.py`, `docs/reference/soldiers.md`, "At a cannon"; `map-objects.md`, "Barrier"): defenders of Sicily1 go to the Flak and fire shells, whoever sits at a Pak only aims, as on the
  original (three recordings). A `_Zombie` fires a mounted gun too: that he does not was a wrong reading, and all gunners of Sicily1 were silent here. Bullets begin at the muzzle. Scripts move the barrier of Burgundy1; its message and that of the original are equal byte for byte. Verified by recordings and unit tests, not with a real client.
- Soldiers of the missions use mounted machine guns, B42 part (a) (2026-12-27, `session/gunners.py`, `docs/reference/soldiers.md`, "At a mounted machine gun"): by script or, when they defend themselves, by themselves; bursts, waits, loading and leaving as in
  six recordings of the original with scripted players; the same case played with one on this server. Not matched: at 71 m the original hits more often (6 of 106 shots, here none of 412). No real client was there yet.
- B3 (2026-12-27, allowed by the human): the list of the community master had one entry more while this server ran (one start and stop, the entry was not decrypted). For that the list was asked for a few times over TCP, which goes beyond the heartbeat that was allowed; not to be repeated without the human's yes.
  On 2026-12-28 the human asked the agent to do the joining from the internet list itself; for that this server ran with the default `--master` and a real client asked for the list. To find out why this server was missing there, the agent also asked for the list 11 times with a script. It took the request to cover that; the human had not named it. The limit stands for other tasks. Open: a real client that joins from the internet list (B49).
- Soldiers of the missions give up, B41 part (d5) (2026-12-27, `session/nerves.py`, `docs/reference/soldiers.md`, "Giving up"): hits, near misses and the dead wear out their reactions; then a last stand, raised hands or flight.
  Recorded on the original with a changed copy of one map (twenty short runs) and played with a scripted player on this server; the four recorded flights end at the same points. No real client was there yet.
- Soldiers of the missions attack, defend, search and come back, B41 parts (d3) and (d4) (2026-12-27, `session/tactics.py`, `docs/reference/soldiers.md`, "A fight on the original and here"): the target by points, a sprint of the
  aggressive ones, the search at a point near the last place, `OnAlarmDone` when all is over. One recorded fight for each of the three modes on the original, and the same three with a scripted player on this server. No real client was there yet.
  On the way a mistake of B40 was found: the reach of ways is the cost by 256, not by 224, so soldiers now find points up to an eighth farther away, as in the program.
- Wounds, near misses and the dead alarm soldiers of the missions, B41 part (d2) (2026-12-27, `session/senses.py`, `docs/reference/soldiers.md`, "What happens to him or beside him"): recorded on the original with a scripted player on
  Burgundy3. Not seen with a real client.
- Soldiers of the missions shoot, B41 part (d1) (2026-12-27, `session/minds.py`, `docs/reference/soldiers.md`): whom his script hands over with `EndScript` takes the weapon into the hands, lies down or crouches, holds his fire as his mode says, shoots in bursts by class of
  weapon and distance, loads, and lowers the weapon when nobody is left. Compared with about 45 fights of two soldiers (Kar 98, MP 40) on the original at 20 to 93 m with a scripted player, six of them with `coopdifficulty` 1. The share of hits comes from a simulation with the game's files beside those recordings.
  He stays in his place, does not search, and his script does not get him back (`OnAlarmDone`): d3 to d5.
  Pistols come out of the holsters (one recorded fight, Brest). The hearing run repeated live: the same 10 answers. A real Sabre Squadron client (Windows, 2026-12-27, cooperative Brest, a guard in a tower 50 to 80 m away,
  with a script of our own) saw hits, five deaths, "Wróg zabił ..." (once as a shot in the head) and the flashes on the tower; his posture, weapon and loading were hidden by the parapet. Not measured: a soldier turned by 90°.
- Soldiers of the missions hear shots, B41 part (b) (2026-12-27, `gamefiles/sounds.py`, `session/senses.py`, `docs/reference/soldiers.md`): how far each weapon is heard comes from the game's table of sounds, also for mounted guns and cars. Ten shots each at 60, 95 and 105 m
  on the original and here gave the same 30 answers, median times 0.4 s there, 0.3 s here. Steps of a scripted player and grenades alarmed nobody on the original, so they do not here. Not seen with a real client.
- Soldiers of the missions see the players and raise the alarm, B41 part (a) (2026-12-26, `session/senses.py`, `docs/reference/soldiers.md`): ten runs at each of three distances on the original and here gave the same 30 answers, median times 0.8 s there, 0.5 and 0.7 s here. A closed door hides a player, on both. All nine missions
  ran with players who jump about, 400 s of game time each. Not seen with a real client.
- Doors close by themselves after 15 s where the map's file says so, on every map and in every style (2026-12-26, `docs/reference/map-objects.md`): the same as five recordings of the original in LAN mode, with a scripted player. Not seen with a real client.
- A script goes on behind an event instead of ending there (2026-12-26, `docs/reference/objectives.md`): recorded on the original; nobody on Sicily1 could be alarmed before.
- B41, the search in the program (2026-12-26, `docs/reference/soldiers.md`): how soldiers see and hear, their aim, bursts and pauses, what the difficulty changes, and the numbers for it in `actors.bin`. The same in both programs. Sight was then recorded on the original (LAN) with a scripted player: 100, 70 and 50 m, 1.6 times that lying in motion (the other postures fit), the soldier's own sight, the angle and how often he looks; neither the range of the map in `scene2.bin` nor a player's shot nor the light on him counts there. The rest is static only. Part (c): `EndScript` in `OnAlarm` hands a soldier over to the game's own fight, which chooses target, place and posture, searches and gives him back with `OnAlarmDone`.
- Soldiers of the missions walk, first part of B40 (2026-12-26, `docs/reference/cooperative.md`, "Ways" and "Walking"): the ways come from `check2.bin`; the search for one is read from the program, speeds, turns and states are measured. Corners are cut by the radius that each point has in the file. Of 89 recorded walks 82 stay within 0.3 m, one is 3.5 m off. The four guards on the
  walls of Libya1 walk as recorded, at most 0.6 m beside the track. Checked with recordings of all nine missions and with scripts of our own on a copy of the original (LAN). A real Sabre Squadron client saw them walk on Burgundy2 and Libya1 (2026-12-26).
- Players take things from the dead, exchange them and leave some there, B51 (2026-12-26): the same messages as the original on Burgundy3 with two scripted players, but for what the original lets anybody take from the living (local policy). Not seen with a real client.
- Doors are locked and unlocked by who has the key, B50 (2026-12-26): the same messages as the original on Brest in two runs with a scripted player, with and without the key. Not seen with a real client.
- Health and abilities of the soldiers come from `HumanStore.def`, B48 (2026-12-26): right for the eight of Sabre Squadron too, which had 800 and 80 for everything. The same scripted choices on the original Sabre Squadron server and on this one.
- The radio of Africa5 with zones, the rest of B39 (2026-12-26): its script puts it at one of four places, message and roster as in two recordings of the original (`docs/reference/occupation.md`). Not seen with a real client.
- Animations and faces of those soldiers, the rest of B40 (2026-12-26): as recorded on Brest, Burgundy2, Libya3 and Sicily2. A real client showed `%kouka` and `%nuda` and different faces on Burgundy2.
- What that check found (2026-12-26): soldiers turned their bodies at every small bend, the original only over 45 degrees. Ardennes1 with the script engine of all maps was played four rounds with a real client: charge, objective, restart of the map. **Open:** on the first start map, a minute into the round, that client showed no list of objectives; the messages are of the same kinds as the original's, which was not looked at with a real client.
- One engine for the scripts of all maps, B39 part 2 (2026-12-26): the old reader of a few fixed kinds of blocks is gone (`session/mission.py`, `session/script_runs.py`). New for players: the radios in the
  houses of Burma1 play while their door is open, the light of doors on Czech4 changes, Africa2 has its sounds (Czech2 and Czech5 with zones have some too, not compared with a recording), who joins later gets the list of them as from the original. The same events on all 24 maps with
  scripts give the same messages as before but for two corrections (`docs/reference/objectives.md`, "When scripts run"). Checked with recordings of the original (`w1` to `w3`, `c1`, local only) and scripted players. A real client played Ardennes1 with it (2026-12-26). **Not seen** with one: Burma1, Czech4, Africa2.
- Cooperative games, B39 part 1 (2026-12-26, `docs/reference/cooperative.md`, "What the scripts ask and do"): scripts set objectives, open start zones, move and lock doors, let things explode, show subtitles
  and let people speak; players use switches and put the radio of Brest down. Three scripted players won Brest on the original and on this server with the same messages in the same order (local recordings
  `k7`). In every style switches now turn, and a charge without a fuse (Arctic1, laid again) stays instead of exploding at once. The scripts of all nine missions ran with 8 players and random events, 7.5 minutes of game time each, without an error of theirs. Real clients were later on Libya1, Burgundy1, Burgundy2 and Brest; the switches of Brest were not seen with one.
- B4 (2026-12-26): heartbeats have the same bytes as the original's, with `gamemode`, players and teams, and a sign of life every 20 s; the original ran with `-domain internet` as a copy whose master was 127.0.0.1. The human was not asked
  about this run beforehand: the general yes of 2026-12-24 is for starting the original server, and until then it was used with `-domain local` only.
- Rain on the mission Brest, B57 (2026-12-27): read from the scripts of the map, and the same as in the rosters of Burma1 and Brest on the original to the last bit. Two real clients saw it (INTEROP B62, part 2).
- A car whose driver gets out under way brakes, B58 (2026-12-27): 26 cases with four cars recorded on the original with scripted drivers; the ways here differ by at most 1 m, but for two cases (2.4 and 3.6 m). Two real clients saw a jeep roll on and stand (INTEROP B62, part 1).
- A player who still loads a map when the next one comes is taken along, B60 (2026-12-27, unit tests, two real clients; the original leaves that
  player waiting on the old map for good).
- Maps that this server cannot play are refused in every style, B59 (2026-12-27, unit tests and a start by hand).
- B49, the code (2026-12-26): the exchange on UDP base + 2 before a client of the internet list connects; CD keys are not checked. Not seen with a real client.
- Cooperative games, B38 parts 2 and 3 (2026-12-26, `docs/reference/cooperative.md`): `--style cooperative`. The scripts of a mission run (`gamefiles/script_language.py`, `session/script_machine.py`) and
  decide who is hidden and who wakes, as in 14 recordings of the original; soldiers of the map are in the states and can be shot, for a point and a kill; common lives, the end of the round and the
  new beginning follow the program, the clock and the equipment message byte for byte. A real Sabre Squadron client played on this server (Libya1, 2026-12-26, Windows, 5 min 40 s on the map): it shot a soldier for 1 kill, used up 5 lives, lost the round and began the next one.
  **Not yet:** the soldiers do not drive (B42).
- Cooperative games, B38 part 1 (2026-12-26, `docs/reference/cooperative.md`, "The roster"): the nine missions of Sabre Squadron load with their 735 soldiers, who are in the roster
  as on the original (recorded with scripted clients on all nine; Burgundy3 to the last bit but the objectives), and the decoder reads the roster, the clock and what is said about soldiers. The size of
  Burgundy1 and Burgundy2 was measured. Fixed on the way: on Czech2 with objectives the players' object numbers began at 0 instead of 12.
- WF: the role `continuation-judge` and stage 10 of the lifecycle (2026-12-24, ADR 0005): after each task a fresh agent says whether the work goes
  on and with what; going on is normal while something can be done without the human.
- B8 (2026-12-24, Windows): the Sabre Squadron client joined this server and played for 126 s on Africa1 (walk, one shot, chat); no change of the server was needed. **Not seen:** maps and
  equipment of Sabre Squadron, a second player, and the original Sabre Squadron server.
- B20 (2026-12-24): the biggest test file is split by topic (`PLAN.md`); only names and places changed.
- A full server says so, and other versions are refused, part of B17 (2026-12-24): reasons 3 and 7 of the original program (static). A real client (Windows,
  commit 058a010, the refusal forced by a wrapper): "Za dużo graczy." and "Niewłaściwa wersja", it left by itself and its menu worked. **Not seen:** a server
  that is really full, a client of another version, and the reason byte in a recording of the original.
- Slow and idle players are told to go, part of B17 (2026-12-24, pull request 10): `--max-inactivity` (300 s) and `--max-ping` (off). The notice
  is compared with a recorded one, activity with a recorded idle player. A real client (Windows, limit 60 s, commit c056503): active for 92 s without a
  notice; told 61 s after its last input, "Zostałeś odłączony z powodu braku aktywności", and left by itself 5.8 s later into the main menu; joined again;
  a line of chat started the time again. **Not seen:** a removal for a high ping, and what a second player sees.
- The ping in the score, part of B17 (2026-12-24, pull request 8): a probe to every client every 2 s, half of the answer's time in the score.
  Unit tests with recorded probes and clocks. A real client (Windows) answered 66 of 66 probes within about 1 ms and played on for 94 s; its
  scoreboard showed 0, as the clock said. **Not seen:** a ping above 0 on the scoreboard, for which the clients must be on another computer.
- The fuel in cars, B23 (2026-12-24, pull request 7): the drivers' reports of what is left count, everybody is told, a new round fills the
  tank. Seen with a real client (Windows): 49.8 of 50 litres after a minute, the same after getting in again, 50 in the next round. The same
  run: a truck driven out of the mission area at Africa5's east slope is wrecked, its driver dies and loses a point.
- What B21 left open, B22 (2026-12-24, pull request 6): who joins later finds the mines in the roster as on the
  original (bit by bit; it tells nothing about broken parts, so this server does not either), and wheels meet mines only every 0.1 s,
  as on the original. Recorded with scripted players and a debugger on the original server, unit tests. A real client on this server (2026-12-24): one
  shell of a Tiger wrecks the truck and kills its driver; a heavy mine under a wheel goes off at 4 and 10 m/s, 0.5 m beside it does not; windows
  of the truck look cracked after the first and third wreck, clear after the second. Found on the way and fixed: Tigers stood turned by 90
  degrees after a new round (the place of cars that never moved was not repeated; seen right by a real client after two new rounds), and a car on deadly ground was not destroyed.
- M0/M1 parsers; M2 DP8 complete for one client; M3 query responder + QR2 heartbeat;
  M4 game-session records 0–6, ticks, heartbeat, per-peer state (unit-tested).
- Real client (Windows, LAN, single client) reached the HUD and stayed connected ≥60–90 s
  (2026-12-18, desktop-operator report; captures/screenshots local only).
- M5 development workflow (2026-12-21): 134 tests pass on macOS 27 / Python 3.15.3; the three
  real-file tests now run against the repo-local game copy instead of being skipped.
- Wire-codec review + refactor (2026-12-21): verbatim capture bytes moved to
  `net/replay_records.py` with provenance + confidence labels; struct-based envelope/record
  codec and `DecodeError`; named DP8 enum constants; byte-exact golden tests unchanged (137 pass).
- Backlog pass (2026-12-22, macOS): B7 and B9 complete; B3–B6 advanced as far as local evidence
  allows. Verification level: unit, capture replay and real game files. No real client joined.
  Independent review: no blockers; its one major finding (unbounded peer table) and four minor
  ones are fixed with regression tests (186 pass).
- Doors (2026-12-22, macOS/CrossOver): recorded the original server with one client, then found that
  bytes after the last whole word are not masked on the wire. Fixed in `net/gamesession.py`; the
  stored records are re-derived. The human confirmed in the client that doors open (one player).
- Equipment and spawn (2026-12-22, macOS/CrossOver): the spawn record is built from the player's
  choice (`net/loadout.py`) and uses the position seen on the original server. The human confirmed
  shooting and the spawn place in the client; reloading and changing weapons were not reported.
- Loss handling and Windows gates (2026-12-22, Windows): all gates pass natively again; unacknowledged
  game-session records are repeated; DirectPlay clients that vanish are dropped. Unit-tested, and
  observed with a real client, see the record below. Self-reviewed; no independent review was run.
- Lost DirectPlay connect-info reply (2026-12-22): repeated when the client asks again. Unit-tested
  over loopback only; not tried with a real client.
- Live-game validation (2026-12-21, macOS/CrossOver): client reached the Polish main menu
  (profile `Test`), engine `LS3D V5.59.5` init in `game/Log.txt`, screenshots captured → level
  **game operational**. **Not** `real-client interop`: clicking `GRA WIELOOSOBOWA - LAN` did
  not open the server list, so `testgame` was never seen/joined. See *Known limitations*.

- Several players, B1 and B2 (2026-12-22, Windows): messages decoded from the original server with up
  to eighteen scripted clients (byte-exact tests), then played with two real clients on one
  computer. Two independent review rounds; the findings are fixed with tests, except the two gaps
  named in `docs/protocol.md` §2b and the limitations below.

```text
INTEROP B1 2026-12-22 windows/native (two copies of HD2.exe on one computer), --round-limit 20
session 2 commit=dbe91af: human at the clients; both hud-stable-90s (> 6 min), movement and shots
  visible; reported missing: damage, timer in the bar at the bottom (deathmatch has none), chat
sessions 3-4 commit=4097b64..6222e94: operated by the agent through tools/game_input.py;
  both hud-stable-90s (103 s, both still connected), chat both ways, the same remaining time on both
  scoreboards (15:53 falling to 14:28), leaving seen at once by the other player, rejoin, shooting
session 5, the commit that adds this record: LAN list 0 / 15, then 1 / 16; joined and spawned;
  chat line of 99 characters
warnings: none; captures: captures/own-server-two-real-clients*-2026-12-22.log (local)
```

- Damage, death, score and respawn, B12 (2026-12-22, Windows): measured on the original server with up to
  sixteen scripted clients (byte-exact tests), then played with two real clients on one computer. One independent review; its
  major finding (unlimited shots in unreliable states) and the minor ones are fixed or listed below.

```text
INTEROP B12 2026-12-22 windows/native (two copies of HD2.exe on one computer), the commit that adds
  this record, before the changes from its review (unit-tested only); operated by the agent
reached: hud; "Zraniłeś ... w korpus", "Zabiłeś ...", the victim's skull and observer message;
  scoreboard 1/1/0 and 0/0/1 on both, later 1/1/1 and 1/1/0; respawn 8.2 s after death at another
  place with full health and the soldier's own abilities; both players killed and came back;
  a client that left and joined again saw the other's score
seen: the shot that killed went through a wall (B13); the client that left and joined again listed one
  more player "Test" without rank and score, the other client did not [UNKNOWN]
warnings: none; capture: captures/own-server-kill-respawn-2026-12-22.log (local)
```

- End of the round by time and points, and the restart, B14 (2026-12-22, Windows): recorded from the
  original server with a real client and scripted ones, byte-exact tests, then played with two real clients.
  One independent review: five minor findings, fixed with tests or noted as unknown in the reference.

```text
INTEROP B14 2026-12-22 windows/native (two copies of HD2.exe on one computer), the commit that adds
  this record, before the changes from its review; --round-limit 1 --point-limit 1, operated by the agent
reached: hud; three restarts in a row without a new connection: two after 60 s, one 9 s into a round by a kill;
  each time scoreboard ("Pozostały czas 00:00:00"; 1/1/0 and 0/0/1 after the kill), black screen,
  "Rozgrzewka" counting down, both back in the game by themselves, the killed player included;
  then scores 0 and the time from the start on both scoreboards
warnings: none; capture: captures/own-server-rounds-2026-12-22.log (local)
```

- Walls stop bullets, B13 (2026-12-22, Windows): `--game-dir` reads the map from the operator's game copy. The
  loss per material was measured on the original server with scripted shots (`docs/reference/map-geometry.md`).
  The same work gave names to numbers: items and weapons, soldiers' abilities, the LAN list data (the list now
  shows the real map; checked against the original's bytes for three maps, not seen in a client).
  One independent review: seven minor findings, fixed with tests or noted as unknown in the reference.

```text
INTEROP B13 2026-12-22 windows/native (two copies of HD2.exe on one computer), the commit that adds
  this record, before the changes from its review; operated by the agent. Start positions replaced by two places
  6.8 m apart with a house wall (loss 350) between them, through a scratch wrapper
reached: lan-list ("Africa1", 0 / 2); hud on both sides of the wall that the map files show there
  Sten (300) through the wall: 4 aimed shots, no damage; the same shots with walls switched off: 300 per hit;
  BAR (480) through the wall: trunk 515 -> 385 (130, as calculated), neck: killed (130 x 5)
warnings: none; capture: captures/our-walls-two-clients-2026-12-22.log (local)
```

- All deathmatch maps, B5 and B6 (2026-12-22, Windows): start positions, scale, doors, guns, cars, wires, weather and
  the state of the map in the roster come from the operator's game copy (`docs/reference/map-objects.md`).
  Compared with recordings of the original server on all eight maps. No captured message is left in `src/`: the
  blocks of hexadecimal numbers are builders with named fields; the recordings are in the tests. A helmet stops a
  shot with chance 0.7 as in the game; the first start is random; used doors are open for later players.
  One independent review: one major finding (a cut-off map file
  stopped the server) and six minor ones, fixed with tests; a map that is refused still gets a wrong roster (see limitations).

```text
INTEROP B5 2026-12-22 windows/native (one copy of HD2.exe), the commit that adds this record, before the changes
  from its review; --game-dir, --map-list, --map Burma1, then a new server with --map Africa5; operated by the agent
reached: lan-list ("Burma1", 0 / 32); hud on Burma1 in the rain, walking; hud on Africa5 (starts in a watchtower), standing
not tried there: cars, doors, a second player
warnings: none; capture: scratch only, not kept
```

- What B15 left out of the damage to cars, B21 (2026-12-23, Windows): broken windows, parts and tyres are sent (`gamefiles/bodywork.py`),
  box, plates and seats turn with the gun (`gamefiles/turrets.py`), a wreck also hurts who sits in another car. Unit tests, 17 recorded shots
  replayed (same bytes as the original, except the sideways push of a shell), the box of the truck in six positions of its gun, and the
  real client, see the record. Independent review, two rounds: two major findings, fixed, then approved.

```text
INTEROP B21 2026-12-23 windows/native (two HD2.exe and one scripted player), Africa5, commit=c953fd7, server through a scratch
  script (own start points, injected shots); operated by the game-operator
reached: window, door and tyre of the truck (the tyre only sinks a little); two real players in one moving truck see each other; the gun
  turns on the other's screen; Tiger driven, turret turned, two tanks wrecked with its cannon (two shells each), the driver of one died;
  shell at the truck killed both players in it, both respawned; after a new round the truck is whole with cracked windows
not tried: the own cannon at a truck, comparison with the original server, a late joiner after a wreck
warnings: a player who joins later sees the shot-off door in place; wheels sent as off are still on the wreck; a client that leaves the
  driver's seat reports the fuel that is left (part 10), used since B23; "part of the map was not found" (Africa5, 172 triangles)
capture: scratch only, not kept
```

- Damage to cars and the heavy mine, the end of B15 (2026-12-23, Windows): `gamefiles/armour.py`, `session/wrecks.py`. Plates, fuel and
  seats come from the hidden models of the game copy, rules from the program and from scripted clients on the original server; the tests hold
  its bytes and replay its 22 recorded hits. One independent review: three major and five minor findings; fixed, except the place of
  a hit through a plate, which wraps about every 2 m (looks only, not compared with the original). Rules: `docs/reference/session-transport-31568.md`, "Damage to cars".

```text
INTEROP B15-damage 2026-12-23 windows/native (one copy of HD2.exe and one scripted client), Africa5, the commit that adds this record;
  start positions moved next to the truck, mines and grenades placed by a test script; operated by the agent
reached: untouched truck, explosion, burnt wreck; no way into the wreck; drove over a heavy mine: wrecked, "Aaxy zabil Test", respawn,
  walking and firing after that; joined late and saw the wreck; Bren at the door: plate 2200 -> 0 on the server
new round: the truck is whole again. In one of three rounds it stood turned by 90 degrees; since the server also repeats the place of
  destroyed cars it stood right in three of three (good evidence, no proof; the cause is not known)
seen, not explained: wheels that the server reports as gone still show on the wreck (near side; the message has the bytes of the original);
  windows look cracked after some new rounds
not tried: a real client's own shells at a car, a tank, dying of a burning car, two real players in one car
warnings: "part of the map was not found" (Africa5, 172 triangles); capture: scratch only, not kept
```

- Cars, mounted guns, dropped and taken things, the rest of B15, and `session/fight.py`, B19 (2026-12-23, Windows):
  `session/vehicles.py`, `session/things.py`, `gamefiles/items.py`. Seats, barrels and item numbers come from the game files, rules from
  scripted clients on the original server; the same scripts gave the same answers, machine gun losses and fall of a
  tank on both servers. Shells take half their power from people, measured with eight players. One independent review (B18, B19, B15): three major and four
  minor findings, fixed with tests. Rules: `docs/reference/session-transport-31568.md`, "Dropped things" and "Vehicles and mounted guns".

```text
INTEROP B15 2026-12-23 windows/native (one copy of HD2.exe), the commit that adds this record; start position moved next to
  the car or gun by a test script; operated by the agent. First run (own driving) before the fixes of the review
reached: Africa5: got into the truck by the game's own menu, drove 18 m and back, changed to its Flak 38, fired, got out;
  saw a scripted client drive the truck with the driver at the wheel, and the gun that another one dropped, which vanished later;
  dropped the own gun and took it up again. Africa1: got behind the MG 42, fired, killed a scripted client ("Zabiles Aaxy.")
not tried: two real players in one car, the Tiger, dying in a car, helmets, taking up somebody else's thing
warnings: none; every message was understood by `hd2dev decode`; capture: scratch only, not kept
```

- States of cars and mounted guns, B18 (2026-12-23, Windows): `gamefiles/cars.py` reads wheels, fuel and top speed from the game
  copy instead of two typed-in models; `hd2dev decode` reads the states, fuel and seats. Verified by unit tests, recordings
  and the original server with scripted clients.
- Knives, falls and items taken into the hands, part of B15 (2026-12-22, Windows; one independent review: two major and
  five minor findings, fixed with tests), after a search of the whole game
  folder for rules of the server: `docs/reference/session-transport-31568.md`. Records are byte-exact against recordings of the
  original; the same scripts gave the same falls, deaths and scores on both servers and 9 of 12 equal knife
  blows (the rest at the limit of the reach and at the legs). Keys of three more archives.

```text
INTEROP B15-knife 2026-12-22 windows/native (one HD2.exe and one scripted client), Africa1; operated by the agent
reached: knife taken from the bags into the hands; killed the scripted player with it ("Zabiłeś Bert strzałem w głowę");
  stabbed by it: health 515 to 15, the client showed 2%; its deadly fall was sent to the client, no longer seen standing
not tried there: a fall of the real player
capture: scratch only, not kept
```

- Next map with players connected, B16 (2026-12-23, Windows): `--round-count`; the messages were measured on the original server and
  are byte-exact for Burma1 and Africa5 (tests), restart on Burma1 included; cars are filled again after a round. One independent review
  (two rounds) of this and of the exploding things: one major finding (more players than start positions) and the minor ones are fixed with
  tests or written down. Not played with a real client: exploding tanks and barrels, a client that joins during a change.

```text
INTEROP B16 2026-12-23 windows/native (one HD2.exe), --round-limit 2 --round-count 1, Africa1, Burma1, Africa5; operated by the agent
reached: three map changes on one connection; equipment screen each time; spawned on Africa1, on Burma1 (with rain) and
  on Africa1 again; in a second session (--round-limit 1) spawned and walked on Africa5 after Africa1
warnings: none; captures: captures/live-map-change-2026-12-23.log, live-map-change-africa5-2026-12-23.log, original-map-change-{a,b,c,d}-2026-12-23.log (local)
```

- Exploding fuel tanks, plane and barrels, more of B15 (2026-12-23, Windows): `map_bombs.py`,
  `docs/reference/session-transport-31568.md`, "Things that explode". The same scripts against both servers: the tanks went in the same
  order (48, then 45 and 50), and the barrels in the cellar of Normandy killed the same one of two players. The line of
  sight now runs from the victim to the explosion, as in the program.
- Grenades, mines, the score of an own grenade and the gun on the shoulder, more of B15 (2026-12-22, Windows; one independent
  review: two major and seven minor findings, fixed with tests): `docs/reference/session-transport-31568.md`, "Explosions".
  Records and the roster entry are byte-exact against the original. The same ten throws gave the same deaths on both servers
  as far as the recording shows them; one player at the edge kept 255 health instead of 380.

```text
INTEROP B15-explosions 2026-12-22 windows/native (one HD2.exe and two scripted clients), Africa1, before the commit; operated by the agent
reached: a scripted player's gun went from the hands to the shoulder on the real client's screen; the real client walked on a
  scripted player's mine and died ("Bbxy zabił Test"), as did others near; its quick grenade killed a scripted player at the moment
  when the real client drew the explosion ("Zabiłeś Aaxy")
not tried there: a mine laid by the real client, grenades against walls, two real clients
warnings: none; capture: scratch only, not kept
```

```text
INTEROP loss-handling 2026-12-22 windows/native commit=f7051b3 (server run through a scratch
  wrapper that discarded the first copy of every reliable record 1 and later)
reached: hud, spawned 14:17:25 UTC, client stopped 14:18:46; doors 36, 33, 34 used; the human at
  the client reported that it worked
after killing the client: DirectPlay entry dropped after 28.6 s, player slot after 30 s (server log)
warnings: none reported; capture: none
```

- The protocol field by field (2026-12-23, Windows): every message has its fields and names in
  `docs/reference/message-fields.md`, and `python -m hd2dev decode` shows a recording with them. No bytes without a name are left in
  `src/`. In all text recordings of the original server (41,828 printed lines) only 5 reliable records are not read, all of them
  cut off or damaged by an experiment or of another map; 1,256 states of mounted guns and cars are not read either.
  Found on the way and fixed: record numbers have 23 bits, not 16, so the server stopped understanding a player after 65,536
  records (about an hour); ranks (points / 10) and the side of the uniform were always 0. Independent review: 2 rounds, approved.
  INTEROP 2026-12-23 windows/native, one HD2.exe and one scripted player, Africa1, operated by the agent: LAN list, join and
  names; the scripted player kept moving on the screen after record 65,536 and after the last 23-bit number; "Aaxy" was
  announced as Sergeant with 25 points and as Corporal with 12, also on the scoreboard. Numbers and points were set by a test
  script, not reached by playing. Capture: captures/live-numbers-and-ranks-2026-12-23.log (local only).

- Clean-up (2026-12-23, Windows): `net/gamesession.py` is split into the packets (`net/datagram.py`), the player (`net/peer.py`) and
  the host; long methods of both hosts are divided; code that nothing used is gone (parsers of `ServerLauncher.dat` and of the original's command
  line, a second GameSpy responder, constants), and the writer of test archives moved to `tests/`. Behaviour is the same: with the
  same recorded input, clock and random numbers, the server before and after sent identical datagrams for recordings with
  shots, knives, grenades, mines, falls, explosions and rounds. Not run with a real client.

- File layout (2026-12-23, Windows): `net/` and `config/` are replaced by `session/`, `directplay/`, `gamespy/` and `gamefiles/`;
  the map rotation has its own module; the tests are in folders of the same names. Older entries here and `docs/reviews/` use the
  old paths (`net/gamesession.py` is `session/host.py`, `net/session_config.py` `session/settings.py`, `net/gamespy.py`
  `gamespy/query.py`). Same check as for the clean-up: identical datagrams for recorded input. Not run with a real client.

- Process for several agents (2026-12-23, ADR 0003): roles `structure-reviewer` and `game-operator`, skill `hd2-operate-game`,
  `docs/workflows/runtimes.md`, lifecycle §8, and structure rules in `tools/validate_workflow.py`. Both roles were tried once, as
  general agents that got the role file. The structure review found contradictions in this very change (fixed), and B19 and B20.
  The operator corrected five places of its procedure and showed that the new file layout works with a real client:

```text
INTEROP net-split 2026-12-23 windows/native (one HD2.exe) commit=a43c940, Normandy, --game-dir; operated by the game-operator
reached: lan-list; hud-stable-90s (about 95 s); walking (seen on the client only); scoreboard; left the server
not tried: shooting, chat, a second player, round end, map change
warnings: server log at the start "part of the map was not found" (Normandy, 6 triangles)
capture: none; server log and screenshots captures/operator-2026-12-23-* (local)
```

- B5, occupation (2026-12-24): `--style occupation` with zones, points, rounds and waves like the original server, which was recorded with scripted clients on all 12
  maps and in four longer games (`docs/reference/occupation.md`). The operator played it with the real client:

```text
INTEROP B5 2026-12-24 windows/native (one HD2.exe), Burma1 occupation, commit=8a41f9f, --master none (second run --point-limit 3); operated by the game-operator
reached: lan-list (style "Okupacja"); both sides start in their zone; neutral zone taken in 7.5 s, +5, flags change; scoreboard of the sides; two rounds won by the Axis,
  zones back with their first owners; death, countdown of the wave, start map, start in the zone chosen there
not tried: two sides in one zone, taking a zone of the enemy, hurting a friend, a refused side, maps with a front line (all of these with scripted clients only)
warnings: change of side during the game was ignored (mended, seen at 18bf684: alive and dead, the next life is on the other side); after a restart the HUD shows the old points until the next clock;
  "part of the map was not found" (Burma1, 229 triangles)
capture: none; server log and screenshots (local)
```

- B22, the windows (2026-12-24): the original shows the same, nothing to change:

```text
INTEROP B22 2026-12-24 windows/native, HD2.exe on the original HD2DS.exe, Africa5 deathmatch, -domain local -pointlimit 1 -roundlimit 15 -roundcount 20; operated by
  the game-operator
reached: 3 wrecks of one truck, 4 round restarts; its windows clear / cracked / clear / cracked
not seen: the windows after a change of the map
capture: local only
```

- B24, first part: supplies out of the boxes (`docs/reference/occupation.md`). Recorded on the original with scripted clients, unit tests with its bytes, and:

```text
INTEROP B24 2026-12-24 windows/native, HD2.exe on this server at bfaf706, Burma1 occupation, --master none; operated by the game-operator
reached: grenade box, ammunition box (loaded and fired), full bags (nothing is said), an empty box and the next one on its parachute, taking from that one
failed: ammunition after shooting was refused; mended after this record
seen: who joins while a box is away sees it stand there full
not seen: the Allied side, other maps, the aeroplane and the upper part of the fall
capture: local only
```

```text
INTEROP B24-B 2026-12-24 windows/native, HD2.exe on this server at c562f6f, Burma1 occupation, --master none; operated by the game-operator
reached: ammunition after shooting and reloading, 4 of 4 requests with room answered, 1 with full bags not
capture: local only

INTEROP B24-A 2026-12-24 windows/native, HD2.exe on the original HD2DS.exe, Burma1 occupation, -domain local; operated by the game-operator
reached: joining while box 95 is away: it is shown standing there open and nothing falls, as on this server
capture: local only
```

- B24, second part: the barrier of Czech4 does not move for players, as on the original; both wings of a double door open; a locked door is said to stay shut
  (`docs/reference/map-objects.md`). Recorded on the original with scripted clients, unit tests with its bytes:

```text
INTEROP B24-doors 2026-12-24 windows/native, HD2.exe on this server at 8dec9dd, Czech4 occupation, --master none; operated by the game-operator
reached: double doors 36/37 and 62/63 open whole; locked door 51 stays shut (the client sends nothing); nothing is offered at the barrier
failed: closing a door (action 28 was ignored); mended after this record
capture: local only
```

- B25, structure of the session: `session/rounds.py` (rounds and their clock), `session/reports.py` (what clients say), side and place of a start in `session/occupation.py`. No change of behaviour: a scripted run of a deathmatch, a change of map and an occupation gave the same reliable bodies to every client before and after each step. That run had no drops, doors or rides; these rest on the unit tests.
- B24, last part: who destroys a car with a friend in it dies too (`docs/reference/occupation.md`); and B26: doors can be closed. Recorded on the original, unit tests with its bytes.

- B26, locks of doors: the maps in `mpmaplist.txt` give a real player no way to lock, unlock or pick them, so the server leaves that out (`docs/reference/map-objects.md`, "Locks"). Doors that close, seen by a real client:

```text
INTEROP B26 2026-12-24 windows/native, HD2.exe on this server at 9027bd0, Czech4 occupation, --master none, one scripted player besides; operated by the game-operator
reached: door 52 opened, closed, opened again; double door opened by wing 63, closed by wing 62; after leaving and joining again 52 open and 62/63 shut
note: a closing wing stood partly open until the player stepped back; the server had sent "closed" already, so the client holds it (not compared with the original)
not seen: another real player's view, doors after a new round
capture: local only
```

- B4: the GameSpy answer names the players (points, deaths, ping, side) and the teams (`docs/protocol.md`). Read in the original's program; unit tests; not recorded, and not seen in a real server browser.

- B5, objectives: `--style objectives` on Czech1, Arctic1, Africa3 and Africa4, later more (`docs/reference/objectives.md`). Three recorded games of the original give the same messages, points and winners here
  (scripted players; Czech1 twice, Arctic1); Africa3 and Africa4 rest on unit tests with their files. With a real client on Czech1:

```text
INTEROP B5-objectives 2026-12-24 windows/native, HD2.exe 1.12.0 on this server at 44ef598, --round-limit 10 --master none, one real client and scripted players; operated by the game-operator
reached: LAN list, map, both charges laid by the real player, explosions, objectives SUKCES, points, "ALIANCI WYGRYWAJA", next round with everything whole
failed: joining a running round (frozen), list of objectives blank; mended after this record
INTEROP B5-late-join 2026-12-24, same setup, at 243924e; the original server was seen with the same client before
reached: start map, soldier for the first player; after 30 s of a round only looks on, list right (SUKCES / NIE UKONCZONO); soldier and open objectives in the next round
failed: B27 (mended) and B28 in PLAN.md
not tried: defusing, the Axis, the time limit, a change of map in time, joining within 30 s, two real clients, other maps
capture: local only
```

- B27, players who left: the roster has an empty entry for each. Recorded on the original (six scripted players, two left), bytes in unit tests, and seen by a real client:

```text
INTEROP B27/B28 2026-12-24 windows/native, HD2.exe 1.12.0 on this server at 0a7fc7f, Czech1 objectives, --round-limit 10 --round-count 0 --master none, one real client and three scripted players; operated by the game-operator
reached: with one, two and three empty slots names, sides, points, numbers in the corner and the line about a kill are right, also in the next round; a join within 30 s of a round gives a soldier at once
not reproduced in 2 tries: B28, the hang after a restart during the equipment screen; nor in 2 tries with the code before B27 (f38c952), so B27 is not shown to be its cause
not tried: a change of the map during the equipment screen
capture: local only
```

- B5, the VIP (Czech2, `docs/reference/objectives.md`), and a fall during a round costs a point and counts as a death in every style, which was wrong here before. One scripted game gave the same deaths, objectives,
  winners and points on the original and here. With a real client:

```text
INTEROP B5-vip/B28 2026-12-24 windows/native, HD2.exe 1.12.0 on this server at 65795e7, Czech2 objectives, --round-limit 10 --round-count 0 --master none, one real client and up to three scripted players; operated by the game-operator
reached: the real player as the VIP (badge, uniform) and as an attacker (uniform of the VIP, red mark on the map); the VIP objective decided on both sides, the round goes on while other defenders live
reached: five restarts during the equipment screen without a hang (B28); this does not prove the cause, the old code did not hang in two tries either
not tried: the draw between several candidates; a fall of the VIP with a real client (scripted only)
capture: local only
```

- B5, Africa1 and Arctic3 of the objectives style (2026-12-25): signals between scripts, values that they save, things that a script destroys. Two scripted games on the original and here gave the same objectives,
  winners and points (`docs/reference/objectives.md`, "Signals"; grenades at a tank differed until B31). Not seen by a real client.
- Deaths while a round is over count until the map begins again, as recorded on the original in deathmatch and objectives (assumed for occupation); here they did not.
- A restart lists the wires that can be cut again, as recorded on Arctic3; here the list was empty.
- B5, the last three maps of the objectives style (2026-12-25): a photograph (Czech3), documents that are brought to a radio set (Burma2), documents that are carried (Burma1). Four scripted games on the original and here gave
  the same objectives (`docs/reference/objectives.md`, "Photographs and documents"). A dead player drops charges and documents, which never vanish.
  A real client saw all of it, and entered Africa1 and Arctic3 (entry below) without trying their charges and the VIP:

```text
INTEROP B5-documents 2026-12-25 windows/native, HD2.exe 1.12.0 on this server at f864797, objectives on Burma1, Burma2, Czech3, Arctic3, Africa1, --round-limit 15 --round-count 0 --master none, one real client and up to three scripted players; operated by the game-operator
reached: loads, objectives listed, spawned on all five; Burma1: rain, a scripted and then the real player took the documents and brought them, those of a dead player lay there after 54 s, his gun did not
reached: Burma2 documents at the radio set, Czech3 photograph (both by a scripted player, seen by the real one)
not tried: the real player with the camera or at the radio set; charges and the VIP's death on Africa1 and Arctic3
seen: "part of the map was not found" in the server's log (Burma1 206 triangles, Czech3 44, Burma2 10, Arctic3 8), no gap in the parts of the maps looked at
capture: local only
```

- The administrator, B17 (2026-12-25): `--admin-password`, then `adminlogin` and `svcmd` with `kickplayer`, `restart`, `nextmap` and `asay` in the client's console (`docs/reference/message-fields.md`, "The administrator").
  Two scripted games on the original and here: the same messages but for what differs on purpose, those to the administrator byte-exact. On the original anybody can give such orders without the password; here not.

```text
INTEROP B17-admin 2026-12-25 windows/native, HD2.exe 1.12.0 on this server at 1f49968, deathmatch on Africa1 and Burma1, --admin-password set, --master none, one real client and one scripted player; operated by the game-operator
reached: refusal without rights (by the client), wrong and right password, asay, kickplayer by number and by name, restart (also in the warm-up), nextmap with and without a name; spawned and walked after each
reached: the real client sent away says so and leaves by itself after 5.6 s; it can come back at once, without the rights
seen: "Nierozpoznane polecenie" (unknown command) after an svcmd with an argument that the server obeyed; also without this server's part, so it is the client's own
not tried: names with spaces, a player who is still loading, nextmap in the warm-up, other styles
capture: local only
```


- Sides evened out, B35 (2026-12-25): with `autoteambalance` the last players of a side that is too large change it when the map begins or begins again, the shares of the map (60/40 on Africa1, Africa4 and
  Czech2) count, also for a refused side, and the automatic choice counts like the original (`docs/reference/sides.md`, `session/sides.py`). Six recordings with up to six scripted
  players; the same plans end the same here. A real client was moved three times; equipment screen, start and countdown as on the original, the view behind the countdown not (`sides.md`).
- Wrecks of tanks count for explosions, B37 (2026-12-26): once the pieces lie still, their boxes from the wreck's model widen the reach, so that players on its edge die, and stop grenades
  (`docs/reference/session-transport-31568.md`, "Wrecks"; `gamefiles/map_bombs.py`, `session/explosions.py`). Model and time come from the game files. Only parts within the radius count now, for whole things too.
  Compared with lists read from the running original on Arctic3 and Africa1. Two scripted games of Arctic3 played in full on both: the same tanks go, and who throws at a wreck dies; one thrower without a wreck
  near lost 345 there and nothing here. In two other recordings the second player at a wreck was hurt 2.9 s late or not at all there: an explosion works through a list (B45, below). Not seen with a real client: no message is new.
- Voices, B30 (2026-12-27): not every wound is heard, by the rules of the program (`session/voices.py`); enemies say that they see somebody or that a shot just missed them (B56). The rules agree with 162 heard and 82 silent recorded wounds; the voice that a player gets is random by the program; the
  recordings agree that the voices differ. Not seen with a real client.
- An explosion is a front, B45 (2026-12-27): it hurts one thing after the other, as far as it has come, in the order in which the original finds them in the grid of `tree.klz` (`session/blasts.py`,
  `docs/reference/session-transport-31568.md`, "One after the other"). Who stood at a wreck before its pieces lay still is hurt up to seconds later. Of 52 lists read from the original before 49 agree (three of them in the
  tests), the other three are of one crowd, [UNKNOWN] why. Not checked with a new recording or a real client.
- Barrels, mounted guns, supply boxes, ladders and places of charges stand in the way, B36 (2026-12-25): shots and grenades went through them before (`docs/reference/session-transport-31568.md`, "Things in the
  way"; `gamefiles/obstacles.py`). Bullets destroy barrels, whose explosion now counts for nobody. Materials from the program, recorded on Normandy, Africa1 and Africa5; 49 of the same shots and the games of B31
  played again here. The same loss wherever both servers hit the victim. Shots between the shins hit here and not there, also without a box; behind low guns the part differs (both B44).
  Of the ten shots of one recording at boxes (`o-m5`) only three were played here.
  With a real client: a player behind a Flak 38 loses 120 less (trunk 299 for 419, leg 98 for 138). A barrel that the server blows up kills the player beside it but stays whole on the screen, on the original too.

```
INTEROP B36 2026-12-25 and 26 windows/native, HD2.exe 1.12.0, Normandy deathmatch, one real client and two active scripted players; operated by the game-operator
on this server at 61ff904 (--master none): shot through a Flak 38 PASS; two barrels, 3 hits each of an Enfield Mk. 4: player at 4.4 m dead, barrel whole on the screen
on the original HD2DS.exe (-domain local): two barrels, one by the real client: player dead ("explosion of the map", by nobody), barrel whole on the screen: the same, PASS
not tried: MG 42, manned guns, ladders, boxes and charges with a real client; a grenade at a barrel on the original; sound
capture: local only
```

- Tanks, planes and guns of the map stand in the way, B31 (2026-12-25): bullets and grenades went through them before. Bullets hurt them, their material takes a part of every
  hit, and their own explosion counts for nobody (`docs/reference/session-transport-31568.md`, "Things that explode"; `session/solids.py`). Numbers read from the running original on
  Arctic1, Arctic3 and Africa1; seven scripted games here destroy the same things after the same number of shots and grenades; who is hurt differs once tanks nearby are gone (B37). A real client saw a fuel tank explode, not a tank or gun of the map; no message is new.
- When scripts run, B34 (2026-12-25): one thing every 0.1 s and in the order of the original, instead of all at once (`docs/reference/objectives.md`, "When scripts run"). Read from
  the program and checked against recordings of six maps. The same scripted games on Ardennes1, Alps3, Africa1, Arctic3 and Czech1 end the same on both servers; objective 2 of Ardennes1 now fails like there,
  and so does objective 3 of Alps3 when the tank is lost after it came to the end.
  Not seen with a real client; no message is new.
- The rules by the administrator, B17 (2026-12-25): `svcmd pointlimit 7` and 14 other rules (`docs/reference/message-fields.md`, "Commands for the rules"), limits of the values and message 18 as
  on the original. Every command recorded there on Africa2 and Czech3 (LAN mode). The same scripted plans here gave the same supported rules, damage among friends (0, 10 and 100 percent; 30 and 50 only
  recorded there, unit test here), warm-up of 4 s, intervals of the waves, and end of the round by `roundlimit 1`, `pointlimit 1` and `-3`. Not the same: `pointlimit -3` for only 0.7 s ended the round here and not there (it probably looks less often); the first wave and the first round come earlier here, because the first
  player waits for no warm-up; and a scripted player whose side was refused can play there, here not.
  INTEROP B17-rules 2026-12-25 windows/native, HD2.exe on this server at 5c6d4c5, Africa1 deathmatch, `--master none --round-limit 20 --admin-password ...`, joined through the LAN list; operated by the
  game-operator: `pointlimit` (scoreboard), `allowcrosshair`, `3rdpersonview`, `roundlimit` 1 (round over at once), `warmup` 20 with `restart`, `fallingdmg` 0 and 1 (6 m; for this one the start position was replaced) all took effect. PASS.
  **Not seen:** message 18 right after the roster (added later, for who loads while a rule changes), a second client, the server information screen, a round that ends by reaching a changed point limit.
- Sabre Squadron, B32 (2026-12-25): `--sabre-squadron` plays its eight maps with its items (`docs/reference/map-objects.md`, "Sabre Squadron"; `objectives.md`, "Scripts of Sabre Squadron").
  Scripted games on `HD2DS_SabreSquadron.exe` in LAN mode and here; what still differs is written there.

```text
INTEROP B62, part 2 2026-12-27 windows/native, two HD2_SabreSquadron.exe on this server at 76b209e, --sabre-squadron, --style cooperative, Burgundy1 and Brest, --master none; operated by the game-operator
reached, Burgundy1: hud-stable-90s; a truck drives to the barrier and stops; soldiers fight; wounds and deaths by the players' bullets; panes; a grenade; objective 1 on both screens; objective 2 by two charges that a player laid (one screen); the mission lost, the next round
reached, Brest: rain on both, none indoors; lightning; four objectives with texts; a soldier shot while he sat; a grenade that killed two and broke a window; the warning at the edge of the mission
in the log only: the second truck, the barrier up, the motorcycle and its riders getting off
wrong, corrected afterwards and not yet seen again: soldiers saw and shot through cars, so they destroyed their own trucks with the crews; hidden objectives were told as open to who joined, so the two clients showed different icons
as on the original: hits on a car's part that is gone are told again; a box that gives nothing is silent; the fuses of Burgundy1 wait until both charges are laid (its script)
[UNKNOWN]: the fuse on the screen was about 5 s behind; the charges went off after 180 s, as the map says
how: a helper set start places and at times kept the players from losing health; it did no deed of the missions
not seen: the truck beyond the barrier, the end of the motorcycle's way, a launcher, the last two objectives of Burgundy1, those of Brest

INTEROP B62, part 1 2026-12-27 windows/native, two HD2_SabreSquadron.exe on this server at efc75a9, --sabre-squadron, --style occupation, Africa5, --master none; operated by the game-operator
reached: hud-stable-90s; a player run over by a jeep at 11 m/s (1st try; the kill in both HUDs and on both scoreboards); four crashes of the driver, health 515, 490, 463, 441, 409 in the HUD; a jeep left at 12 m/s rolls on for 3 and 5 m and stands
how: a helper set the start places; the driving was key presses
not tried: a building's outer wall at full speed, a crash with passengers. No recording of the original beside it
warnings: "part of the map was not found" (1 triangle)

INTEROP B43 2026-12-27 windows/native, two HD2_SabreSquadron.exe on this server at 120da29, --sabre-squadron, --style cooperative, Libya1, --master none; operated by the game-operator
reached: hud-stable-90s; the mission from start to end on both screens (966 s), the next round, one client left and joined again
seen on both: each other, a wound and what came back to the shooter, both deaths and the way back, 4 drawers shot out of the same cabinet (B54), the burnt radio, two wrecked lorries, all six objectives done on the scoreboard, four of them with their texts in the pictures;
  who joined again knew the objectives done meanwhile and saw the wrecks; the rounds in the HUD fitted the hits (B53)
how: a helper on the server did the deeds of the mission (explosions, deaths of the officers, the sniper and nearly all guards, photographs, players beside the prisoners); the players shot one guard; nobody lost health for most of the time. So not shown: that players win it by play alone
not seen: the texts of the sniper and of the photographs. The server sends them (tried without clients): the first gave way to that of the officers after 0.6 s, the second probably came as the round ended
not judged: sound, so no voices (B30, B56); whether an explosion hurts one thing after the other (B45); no text "won" in the pictures; falls, glass and chairs, a late player beside broken scenery
warnings: none new

INTEROP B35/B28/B31 2026-12-25 windows/native, HD2.exe 1.12.0 on this server at d2a669e and on the original HD2DS (LAN mode), Africa1 objectives, three scripted players; operated by the game-operator
reached: a player moved to the other side, new equipment, start on the new side; without a choice a green, broken equipment screen, the same on the original (`docs/reference/sides.md`)
reached: six restarts in five trials, some (not counted) while the client was choosing equipment: the client always went on from "ROZGRZEWKA 00:00" (B28)
seen: a fuel tank of the map shot by a scripted player burns, explodes and leaves a wreck (B31)
seen: sent away for inactivity 300 s after the last start; choosing a side or equipment does not count, as documented for the original
seen: the view behind the countdown after a move is another one than on the original, and the list of players shows ping 0 (original 4-5) [cause UNKNOWN]
not tried: a tank destroyed by the real client's own shots (about 14 fired, hits not known); leaving the equipment screen during a restart without a move
INTEROP B32-sabre 2026-12-25 windows/native, HD2_SabreSquadron.exe 1.12.0 on this server at 4cfa3c1, --sabre-squadron, --master none, one real client, joined through the LAN list; operated by the game-operator
reached: Libya1 and Poland deathmatch, Alps3 occupation, Alps3 and Ardennes1 objectives: spawned and walked on each, fired on all but Alps3 objectives
reached: real charges: the barricade of Alps3 (objective 1) and the middle gun of Ardennes1 (explosion, wreck of the gun, objective 2; there the start position was moved next to the charge)
reached: a G43 (item 262, only in the add-on) carried and fired
seen: HD2.exe shows the server grey in its list and cannot join, so its refusal by the server was not reached by a real client
seen: the player was sent away for inactivity after about 5 minutes in the equipment screen, without a message on the screen
seen: "part of the map was not found" in the log (Alps3 occupation 41 triangles, Poland 25, Ardennes1 3), no gap noticed
not tried: Burgundy3, Ardennes2 and Normandy4 with the real client (scripted only); the tank of Alps3 and its gun, taking a zone; reloading the G43 was tried once and not seen
capture: local only
```

### B44 — the body for shots (2026-12-26) DONE
```text
work:    gamefiles/figures.py reads the boxes of the body, the helmets and the animations; session/combat.py uses them for bullets, grenades and knives
found:   ten boxes on the bones, first in a fixed order; how the arms are held depends on the class of the weapon; gunners by the first digit of SEAT<nn>
checked: 317 recorded shots at players at rest: 313 the same part. 126 new shots on each server (Arctic3, Africa1, Burma1; 11 players and gunners): 88 of 89 hits of the original as computed, 74 of 77 the same on both; 9 hit here and not there, cause unknown (transport document, "The nine")
not:     bodies in motion, people in cars, gunners of a Flak or a lying gun, a real client; knives not repeated
capture: local only
```

## In progress

Nothing.

## Blockers

```text
INTEROP B83 2026-12-28 windows/native, one HD2_SabreSquadron.exe 1.12.0 in internet mode on this server at c5a17ff, --sabre-squadron, Africa1, deathmatch, default --master; same computer; operated by the game-operator
traffic: heartbeats sent, no answer of the master, as before; its list was one entry longer while the server ran, in two starts, and shorter again about 6 s after a clean stop
not seen: this server in the list of the client, which showed ten others
seen: with the server's private address typed in, the row, joining, shots and leaving; the exchange on base + 2 (c, challenge, r, m) for the first time with a real client, then the connection on base
not tested: a client behind another router. No firewall, router or game file was changed
capture: none; logs local only

INTEROP B82 2026-12-28 windows/native, two HD2_SabreSquadron.exe 1.12.0 on this server at c5a17ff, --sabre-squadron, LAN, --master none, --max-inactivity 0; cooperative; operated by the game-operator
seen, Burgundy2: both drivers stood on the ground beside their half-tracks, about 1.9 m from the middle, nobody in a hull; the two spolujezd by the log only. Health protected, 15 enemies removed by the helper
seen, Burgundy2: five hidden guards stayed hidden for 12 s with two clients near, and came out within about 1.2 s of a client's shot into the air, with three others; two of the five seen, the rest by the traffic
played, Brest: 16 min without protection and with nobody removed; start places from the helper in the last 4 min. The clients killed 3 and died 21 times, and got no farther than the east gate and its yard. Guards came out of hiding in groups, opened their gate, came out after the players and went back to their posts. No objective was tried
no crash: both clients left both maps while they ran
warnings: "part of the map was not found" (Burgundy2 1 triangle, Brest 294)
capture: none; logs local only

INTEROP B81 2026-12-28 windows/native, two HD2_SabreSquadron.exe 1.12.0 on this server at d4ac4ac, --sabre-squadron, LAN, --master none, --max-inactivity 0; cooperative; operated by the game-operator. A helper set start places, ended lives for new ones and protected health in the first two checks; it removed 2 enemies in the first round of Burgundy2 and 7 in the second, none on Brest
seen, Burgundy2: all twelve men got out of the two half-tracks although both clients shot on the way (12 shots, two of them surely within 60 m); each client photographed another car; nobody in the cars was hit
seen, Brest: one shot into the air from 33 m; the hidden venek3 stood there 1.5 s later and fired; eight more came out within 0.9 s by the traffic
traffic only, Burgundy2: five hidden guards stayed hidden for a minute with a silent client near, and came out within 1.5 s of a shot of another German; no client's shot was tried on them alone
wrong at d4ac4ac, corrected in B82: a driver who got out stood upright in the hull of his half-track
looked odd: a soldier knelt 19 m from a client with his back to it for three minutes, and turned at a shot; two others stood within 0.45 m of each other for 175 s (log only)
no crash: both clients left both maps while they ran. Little was fought on Brest. What the voices sound like was not heard
warnings: "part of the map was not found" (Burgundy2 1 triangle, Brest 294)
capture: none; logs local only

INTEROP B80 2026-12-28 windows/native, two HD2_SabreSquadron.exe 1.12.0 on this server at e13e1db, --sabre-squadron, LAN, --master none, --max-inactivity 0; cooperative; operated by the game-operator. A helper set start places, protected the clients' health and ended lives for new start places; it gave no items and touched no tank or objective
won, Sicily2, second round, 28:52: man at the detonator shot, six charges taken away, two Panzers and the Tiger wrecked with the bazooka, fewer than 3 of 58 alive, bridge whole; the helper removed 21 of 58. Goals 1, 2 and 4 seen on both screens, 3, 5 and the win only in the traffic; next round seen
lost, Sicily2, first round: the Tiger shot the bridge down 192 s after its crew boarded, as its script says
won, Burgundy2, first round, 24:32: Gestapo officer, collaborator alive, documents, 67 dead, meeting; five times SUKCES and the next round on both screens; the helper removed 45 of 67
won, Libya3, second round, 19:50: eight goals, Tiger wrecked with hand grenades, both jeeps came; eight times SUKCES and the next round on both screens; nobody removed
lost, Libya3, first round: a soldier shot Charon_1, by the traffic
wrong at e13e1db, corrected in B81: ten men stayed in the half-tracks of Burgundy2
looked odd, but as on the original (recordings): who joins Sicily2 later sees the tanks that wait hidden
looked odd, but the script's own: the second wave of Sicily2 does not come for three charges taken away; it asks for state 3, hidden
no crash: six times a client left a map, two of them with wrecks and bodies on it (Libya3); the crash of B79 did not come back
warnings: "part of the map was not found" (Sicily2 87 triangles, Burgundy2 1, Libya3 138)
capture: none; logs local only
```

```text
INTEROP B79 2026-12-28 windows/native, two HD2_SabreSquadron.exe 1.12.0 on this server at 1dc1005 and a1173ce, --sabre-squadron, LAN, --master none, --max-inactivity 0; cooperative; operated by the game-operator. A helper set start places, protected the clients' health, ended lives for new start places and cut the wait to 5 s; it removed no soldier and gave no items
won, Libya1: cells picked (2.0 s with 70 % lock picking) and opened, both prisoners alive, three officers, radio, two lorries, three photographs, sniper; six times SUKCES in 7:44, table and next round on both screens
won, Libya2, twice: crews of the guns dead, both at af2_obj, a car (opel4) brought to the goal; table and next round on both screens. In a third round all eight cars of the hidden objective destroyed, by the log
wrong at 1dc1005, corrected: the cells of Libya1 could not be opened
wrong: men who fight in one narrow place stand in each other
crash: one client once, 2.4 s after it chose to leave Libya2 after three rounds, access violation at 0x006105B5; not again in one short try. Cause [UNKNOWN]
not played with a real client: the last commit (711eef1, the byte that says which locks can be picked); the cells open under both rules
warnings: "part of the map was not found" (Libya2, 71 triangles)
capture: none; logs local only
```

```text
INTEROP B78 2026-12-28 windows/native, two HD2_SabreSquadron.exe 1.12.0 on this server at 627acfc, --sabre-squadron, LAN, --master none, --max-inactivity 0; cooperative; operated by the game-operator. A helper set start places and loss of health, and cut the wait for a new life to 5 s
right, one client for some 3 minutes each: Libya1, Libya2, Libya3, Burgundy2: joined, waited 60 s, started, walked, shot; no crash
right, Sicily2: six charges taken away, detonator used, no explosion, the bridge stands (two pictures), goal 2 stays reached
reached, Burgundy2 with two clients: goals 1 (Gestapo officer), 2 (collaborator) and 5 (documents) with their texts; lost when the client's own grenade killed the collaborator, table, new round for both
not reached, Burgundy2: goal 3 (67 dead; 11 were), goal 4, reinforcements, the win
wrong, corrected afterwards and not yet seen again: ge_cumil and ge_pobocnik in the same place, 0.0 m apart
looked odd, but is the game's own: a subtitle of Libya3 begins with "NOSUB" (the script shows this text, the word is a mark in the programs)
looked odd, but is the script's own: FRM_MorphSpeech with line 0 for ge_dilna and ge_motorka again and again: OnAlarm of ge_motorka says it at every shot that he hears
warnings: "part of the map was not found" (Libya2 71 triangles, Libya3 138, Burgundy2 1, Sicily2 87)
capture: none; logs local only
```

```text
INTEROP B77 2026-12-28 windows/native, two HD2_SabreSquadron.exe 1.12.0 on this server at d5baea0 and c9210f9, --sabre-squadron, LAN, --master none, --max-inactivity 0; Sicily2 and Burgundy3 cooperative; operated by the game-operator. A helper set start places and loss of health; every deed of the mission was done by a client
wrong at d5baea0: Sicily2 closed every client with an access violation about 11 s after it joined, three of three, one without any input; right at c9210f9 for 50 minutes with some 180 spoken lines
reached, Sicily2: it_7 shot before he blows the bridge up, bridge secured, six charges taken away, texts and icons on both screens, second wave with tanks, two Panzer III destroyed by an M1 Bazooka from behind (three hits from ahead did nothing), bridge destroyed with its text and the table, new rounds
not reached, Sicily2: objectives 3 to 5 and the win; the bridge was lost four times
wrong, corrected afterwards and not yet seen again: the detonator blows up charges that were taken away
wrong: at f_door_wood09 of Burgundy3 the leaf still goes through a soldier who notices the player at that moment; the step back of another in the server's log only
not tried: a PAK 40 used by a player; the Tiger was in no picture
warnings: "part of the map was not found" (Sicily2, 87 triangles)
capture: none; logs local only
```

```text
INTEROP B76 2026-12-28 windows/native, two HD2_SabreSquadron.exe 1.12.0 on this server at 09e1d9f, --sabre-squadron, LAN, --master none, --max-inactivity 0; Burgundy3 cooperative; operated by the game-operator. A helper set start places (two inside the bunker) and loss of health, off but for deaths that moved a player; every deed of the mission was done by a client
reached: both guards of the bunker shot from 7.4 and 8.3 m, all four prisoners alive with a player for 45 s at the dead guard's place, third objective with its text on both screens, radio, code tables, both prisoners of the farm; mission won after 933 s, table on both screens, next round after 15.5 s
seen: two soldiers in a fight stop at the closed f_door_wood09, the door opens, they shoot from it; whole passages through doors in the server's log only
seen: rockets of the M1 Bazooka go off at the closed f_door_wood09, which stays whole, once on each screen; the soldier behind it is wounded and by the next one killed
seen: a dropped M1 Bazooka lies at the same place on both screens, on a slope of about 19 degrees
wrong, corrected afterwards and not yet seen again: the leaf swings through the soldier who opened the door
warnings: none of the server; one traceback from a wrong direction that the helper set
capture: none; logs local only
```

```text
INTEROP B74 2026-12-28 windows/native, two HD2_SabreSquadron.exe 1.12.0 on this server at 6d800c2, --sabre-squadron, LAN, --master none, --max-inactivity 0; Sicily1 and Burgundy3 cooperative; operated by the game-operator. A helper set start places and loss of health; every deed of the missions was done by a client
reached, Sicily1: ten charges laid by both players, flags and texts of the fuel, the ammunition and a gun, mission won after 744 s, table on both screens, next round after 15.6 s with everything back; a client that joins again has the right flags, clock and dynamite. Soldiers took two charges away, which had to be laid again
reached, Burgundy3: radio blown up, code tables taken, both prisoners of the farm found, end of the round and table twice, everything back in the new round
not reached, Burgundy3: the third objective, prisoners in the bunker: once shot by the player himself, once executed by a dead guard (fault of this server), once by the living guard
wrong, corrected afterwards: the dead guard; soldiers walk through the closed door f_door_wood09 (both right in INTEROP B76)
seen: a dropped M1 Garand lies at the same place on both screens (floor nearly even; no slope tried)
seen on one screen: a grenade goes off at the closed wooden door, which stays whole; a soldier behind it is wounded
not tried: a rocket at a door; joining late on Burgundy3
warnings: "part of the map was not found" (Sicily1, 1 triangle)
capture: none; logs local only
```

```text
INTEROP B69 2026-12-28 windows/native, two HD2_SabreSquadron.exe 1.12.0 on this server at cc9c975 and f900115, --sabre-squadron, LAN, --master none, --max-inactivity 0; Africa1 deathmatch, Arctic1, Africa3 and Africa4 objectives, --round-limit 25; operated by the game-operator. A helper set start places, respawn time and loss of health; it did no deed of an objective
reached: a mine disarmed by another player and by its owner (4.0 s, gone without going off, nobody hurt afterwards; for the owner's one on the other screen by the log only)
  Arctic1: five charges taken away by the menu, 4.0 s each, one by an Axis player (it counts for the Allies); flags, texts, 15 points, won, table, next round with the charges back (two looked at, three by the state and the maps); fence cut with pliers; also won by the Axis when the only attacker died
  Africa3 won by the Allies and Africa4 by the Axis: wall blown open, zone, radio blown up, 6 points, table, next round; on Africa4 a fresh charge at the radio defused in time, no explosion, laid again
  a client that joins after an objective sees the same flags, the open wall (Africa3) and no charge where one was taken away (Arctic1)
wrong at cc9c975, corrected in f900115 and seen: taking a charge away was not answered, because the client sends the parameter 22
warnings: "part of the map was not found" (Arctic1 8 triangles, Africa3 6, Africa4 2)
not tried: defusing interrupted; a client that joins while a charge burns; the owner defusing its own charge; the change to another map
capture: local only
```

```text
INTEROP B68 2026-12-27 windows/native, two HD2_SabreSquadron.exe 1.12.0 on this server, --sabre-squadron, LAN, --master none, --max-inactivity 0; Burgundy1 (at a3717a2) and Brest (at a3717a2, cef8ce6, 4660e81) cooperative, Africa1 deathmatch (4660e81); operated by the game-operator. A helper set start places (on Brest also into the end area), respawn time and loss of health; every deed of the missions was done by a client
reached, Burgundy1: objectives 1 to 4 with their texts, the hidden charges, mission won, table of results, new round after 5.3 s with objective 1 open; a client that joins in the middle has the same objectives
reached, Brest: locks of object67 and object42 picked in 2.2 s (lock picking 70), the other client sees the gate open; mesh24 unlocked with its key; the fence cut with pliers in 3.9 s, down on both screens, passed crouched; radio put down; two charges at the tanks, four at the submarines; the last objective; mission won, table on both screens, new round after 5.3 s with open objectives, the fence whole and object67 locked
  who joins after the radio's box is empty or after the cut starts, and sees the hole; the way from the start to the fence walked in one life
reached, Africa1: a player's mine laid, goes off under the other player and not under its owner; the menu offers disarming to both
wrong, corrected afterwards and not yet seen again: disarming was not answered, because the client sends the parameter 2
warnings: "part of the map was not found" (Brest 294 triangles, Burgundy1 274); on Brest 276 of them belong to objects that the map does not have
not tried: disarming to its end; the switches of Brest; the way back to the end area on foot; locks other than object67 in the new round
capture: local only
```

```text
INTEROP B65 (second record) 2026-12-27 windows/native, HD2_SabreSquadron.exe 1.12.0 on this server at 04e6a06, --sabre-squadron, LAN, --master none, --max-inactivity 0; Burgundy1 cooperative with two clients, then Czech6 occupation with one; operated by the game-operator. A helper set start places, capped the respawn time at 5 s and switched loss of health off for part of the time
reached: start with bazooka, backpack and two spare rockets: seen; rockets shown in the backpack: seen; two reloads from it, 1/2 to 0/0: seen; first aid kit from the holsters into the backpack and back: seen; second client that joined later sees backpack and bazooka: seen; backpack dropped and taken again with both rockets: seen; la_opele_02 goes on 20 s after the barrier opened and parks in the depot: seen (server state, picture of the parked truck); one Panzerfaust shot wrecks an empty Krupp at 18 m: seen
warnings: a backpack left on the ground vanished with its content after 38 s, as things do; the civilian ci_03 died about 3 s after the first rocket: the script of the guard bu1_01 kills him at an alarm (HUMAN_Kill)
not tried: backpack taken by another player; client joining while it lies on the ground; mixed content taken back; Panzerfaust against a manned or moving truck
capture: none (datagram logs kept locally, not committed)
```

```text
INTEROP B65 2026-12-27 windows/native, two HD2_SabreSquadron.exe 1.12.0 on this server at 668eb3e, --sabre-squadron, LAN, --master none, --max-inactivity 0; Africa5 occupation (one run), Burgundy1 cooperative (three runs); operated by the game-operator. A helper set all start places, took away loss of health in the crash tests and in most of Burgundy1 (off for the door shots and own grenades), and capped the respawn time at 5 s
reached: car hit with its driver inside, relayed, moves on both screens: seen; part 11 also for an empty car: seen, not relayed; closed doors cost 90, 300 and 0, open doors (90 and 0) cost nothing: seen; same objective for both clients, also who joins second or again: seen; soldiers in front of a truck do not shoot at a player hidden behind it: seen; barrier opens: seen in 1 of 3 runs; bazooka wrecks a truck: seen
warnings: the truck does not go on through the open barrier (explained above); a player with rockets in the backpack never starts (corrected afterwards); a truck was still shot to a wreck by bullets that missed a player who could not die
not tried: last two objectives, Panzerfaust, open door of cost 300
capture: none (datagram logs kept locally, not committed)
```

```text
BLOCKER B8 on macOS - needs a human at the game menu (done on Windows, record below)
Done: B10 on macOS, Africa1. INTEROP B10 2026-12-22 macOS/CrossOver 26.3.0 commit=dac8cd7
  reached: hud, connected >=110 s after the spawn (server log + socket counters; no capture)
  doors: see *Done*; `docs/reference/session-transport-31568.md`, "Player action requests"
Setup: original DirectPlay from the game disc installed in the bottle (docs/platforms.md)
Unblock action for the human: docs/runbooks/client-interop-test.md, steps 2-6, `launch --sabre client`
```

```text
INTEROP B8 2026-12-24 windows/native, HD2_SabreSquadron.exe, Africa1 deathmatch, commit=1f4fa96, --master none
reached: hud-stable-90s (126 s in the game); walk, one shot, chat, scoreboard, leave with Esc
warnings: none
capture: local only
```

## Next actions

1. The known limitations below. The last release into `main`: 2026-12-28, pull request 101.
   With real clients: voices with sound (B30, B56), explosions with several people (B45), glass, falls.
2. For the human, B49: let a real client behind another router join this server from the internet list (default `--master`). A client on the same computer joined in internet mode, but only with the address typed in (INTEROP B83). If nobody gets in, UDP ports 31567 to 31570 have to be forwarded and allowed.
- For the human: `win_play/ServerList.bin` (2606 bytes, a list of community servers, used by no code) is in the public repository since b01c3d8. Removing it leaves it in
  the history; rewriting that needs the human's yes. Holds up nothing.

## Known limitations (honest scope)

- An explosion of 20 m in the middle of much scenery holds the server up for 5 to 13 ms (measured on london_mp, africa1_mp and africa5_mp, Windows), a shot beside it for 0.3 to 1.7 ms.
- In one of the recorded lives the original gave two magazines for the Bren the object number 65535 and skipped their own (56 and 57). The cause is not known; this server always numbers them.
- Bullets go through walls and doors without `--game-dir`. With it they go through an open door, as on
  Burgundy3; on Africa5 and Burma1 the original's go on being stopped. The body for shots is the one of the game's files at rest: walking, turning slowly and
  flinching are not followed; without the files it is made of cylinders. A client tells itself how hard it fell.
  Items that a player moves to the back or the head are not shown to others (nor by the original).
- Laid explosives (items 67 and 68) work only at the places for charges of the maps with objectives, as on the original.
- Objectives: Africa1 and Arctic3 were only entered with a real client; who leaves the game with the documents of Burma1 takes them along, as on the original.
- The original tells everybody where a dropped thing has come to rest; this server does not, because it does not follow the flight (`docs/reference/session-transport-31568.md`, "Dropped things"). It can lie at slightly different places for two clients [HYPOTHESIS].
- An empty car that another one hits stays where it is; on the original it goes up to 2 m (B64).
- Tanks and
  barrels explode only with `--game-dir`. A grenade ends about where the clients see it, not exactly, and
  without `--game-dir` there is no ground, so grenades do no damage on contact and those with a fuse go off far below.
- When the last player leaves within seconds after a map change, reading the next map can stop all answers for 1-3 s.
- The weather of Normandy, which stays off, is not sent.
- Without `--game-dir` Africa1 has room for 16 players and the other maps cannot be played.
- Soldiers who stop to fight in one narrow place can stand in each other for minutes (ten men in the cellar of Libya1, 0.2 to 0.4 m; INTEROP B79). No recording of the original shows such a crowd: what they do there is [UNKNOWN].
- Not every map was tried with a real client. Won with real clients: all nine missions, and with objectives Arctic1, Africa3 and Africa4.
- Who notices a player while the door before him opens begins to fight and leaves out the step back, so that the leaf goes through him (INTEROP B77); a door counts as open for looks from the first moment. What the original does then is [UNKNOWN].
- When a door closes by itself 15 s after a soldier opened it, one who stands in it is not asked: the client's leaf stops at him while the server calls it closed (INTEROP B76). What the original does is [UNKNOWN].
- Damage to cars: a player who joins late sees no broken windows or parts (as on the original), and parked
  cars can stand up to 14 cm higher or lower than on the original. All differences: "Damage to cars" in the
  transport document.
- Cars, mounted guns and taking things need `--game-dir`. A car whose driver gets out brakes about as on the original, but does not roll down a slope. The rate of fire of mounted guns is not checked.
- GameSpy requests are answered at most 5 times a second per address and 50 times in all, because their sender can be forged; a flood can
  keep the server out of browsers meanwhile.
- One address can hold all slots with handshakes for 30 s.
- The ping on the scoreboard is measured with the game's probes, not by DirectPlay as on the original. More than two real clients at once were not tested.
- Who destroys a car with a friend in it dies too: recorded with scripted clients, not seen with a real one.
- Cars that the server moves go through other cars (`docs/reference/session-transport-31568.md`, "Collisions").
- Differences with an entry of their own in `PLAN.md`: none open but B49, which needs a real client from the internet list.
- HD2.exe did not offer to lock or unlock doors on Czech4; on Brest a real client used a key and picked locks (INTEROP B68).
- Objects other than wires do not fall over.
- Public listing, GameSpy answers with players against a recording, ISD1 audio,
  most of the equipment that Sabre Squadron adds, other maps/styles: not verified.
- The repeat timing (0.25 s, doubling to 2 s) is local policy; the original server's is not measured.
- Under CrossOver (macOS) the client needs the original DirectPlay in the bottle; the built-in one
  has no network code (`docs/platforms.md`). On 2026-12-21 the LAN list did not open; on 2026-12-22
  it opened (human at the keyboard) and stayed empty. Use `--master none`
  for loopback or LAN-only runs; the default still announces to `78.47.255.224`.
