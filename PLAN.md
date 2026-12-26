# PLAN.md — milestones, dependencies, acceptance criteria

Adaptive working plan. Re-evaluate after each milestone. Current state and task registry:
`STATUS.md`. Process: `docs/workflows/lifecycle.md`.

## M0 — Project scaffolding (DONE)
- uv + Python 3.15, Black/Ruff/mypy/pytest, core docs.

## M1 — Config & file-format parsers (DONE)
- `.dta` ISD0 reader, `mpmaplist.txt`. (Parsers for `ServerLauncher.dat` and the original's command line were removed
  on 2026-12-23: nothing used them.)

## M2 — DirectPlay 8 network layer (DONE, single-client verified)
- Reliable frames, handshake, KeepAlive, SACK; Core 0xC1/0xC2/0xC3; LAN enumeration; host.
- Acceptance met: an original client enumerates and connects over LAN (2026-12-18).

## M3 — GameSpy query / master (PARTIAL)
- Done: query responder (byte-exact), QR2 heartbeat + challenge (`gs_encrypt`/`gs_encode`).
- Open acceptance: server visible in a patched client's internet list via the community
  master. Blocked on a responding master (78.47.255.224 did not answer, 2026-12-18).

## M4 — Game-session protocol (PARTIAL)
- Done: base+1 transport codec, record 0 built from the map list, all join records built from named fields, repetition of lost records, ticks, `febb` heartbeat; per-peer DPNID/spawn. Two real clients in one round, round timer, chat, leave/rejoin (2026-12-22).
- Damage, death, score, respawn (B12), knives and falls (part of B15), round end and restart (B14, 2026-12-22), walls (B13).

## M5 — AI-native development workflow (DONE 2026-12-21)
- Repository-as-memory, role definitions, shared skills, least-privilege agent settings,
  `tools/check.py`, workflow validator, CI matrix, `hd2dev` cross-platform harness,
  Hermes project integration. ADRs 0001/0002.
- Acceptance: gates green on macOS; Hermes loads `AGENTS.md` and `hd2-*` skills; CrossOver
  runner executes a program in the bottle. CI green on Windows, macOS and Linux since 2026-12-23.

## Backlog (ordered; source: docs/knowledge/history.md §8)

| ID | Item | Depends on | Acceptance |
|---|---|---|---|
| B1 | ~~Two-client LAN test: round timer, distinct spawns~~ DONE 2026-12-22 | — | INTEROP record in `STATUS.md` |
| B2 | ~~Decode round start and player messages from the original server~~ DONE 2026-12-22 (scripted clients) | — | `docs/reference/session-transport-31568.md`, "Session messages" |
| B3 | Confirm the live community master. Address re-confirmed 2026-12-22 (`docs/protocol.md` §3); **open:** challenge received | human runs the server with the master enabled | a challenge received |
| B4 | GameSpy records. Live `numplayers` DONE 2026-12-22; players and teams DONE 2026-12-24 from the original's program; empty answers and heartbeats DONE 2026-12-26 against recordings. An answer with players stays unrecorded: the original declines scripted clients there, which have no CD key (`docs/protocol.md`, 2c) | — | byte-exact tests against the recorded answers |
| B5 | Maps and styles. All deathmatch maps DONE 2026-12-22 (real client on Burma1 and Africa5); occupation 2026-12-24 (`docs/reference/occupation.md`); objectives on all ten maps 2026-12-25 (`docs/reference/objectives.md`); cooperative: B33 | original-server captures | client plays another style on our server |
| B6 | ~~Decode join records~~ DONE 2026-12-22 | — | fields documented; tests build records from fields |
| B7 | ~~ISD1 (Sabre Squadron) archive format~~ DONE 2026-12-22 (audio block codec not decoded) | — | reader + real-file test |
| B8 | Sabre Squadron executables interop. Client on Windows DONE 2026-12-24 (Africa1); its maps with B32 2026-12-25; **open:** most of the added equipment with a real client, macOS | B5 | INTEROP record with `HD2_SabreSquadron.exe` |
| B9 | ~~Structured logging, graceful shutdown, config validation~~ DONE 2026-12-22 | — | JSON log lines; SIGINT closes sockets; invalid CLI rejected with tests |
| B10 | Interop under CrossOver (macOS) and Wine (Linux) | `hd2dev` | INTEROP record per platform; `docs/platforms.md` updated |
| B12 | ~~Damage, death, score and respawn by firearms~~ DONE 2026-12-22 | — | byte-exact tests; INTEROP record in `STATUS.md` |
| B13 | ~~Walls stop bullets: read the map's collision shape from the game copy~~ DONE 2026-12-22 | — | unit tests; INTEROP record in `STATUS.md` |
| B14 | ~~End of the round by time or points, and the restart~~ DONE 2026-12-22 | — | byte-exact tests; INTEROP record in `STATUS.md` |
| B16 | Next map with players connected (subtype 6 after `roundcount` rounds). DONE 2026-12-23 | B5; recordings of B14 | byte-exact tests; real clients load the next map |
| B17 | Small gaps found in the program: ping in the scores DONE 2026-12-24 (one above 0 not yet seen on a real client's scoreboard); removal for ping and inactivity, answer of a full server DONE 2026-12-24; removal for team kills 2026-12-24 (with B5; static); an administrator who sends players away, begins the round again, changes the map and speaks, and his commands for the rules 2026-12-25 | recordings | byte-exact tests; real client |
| B15 | Knives, falls and the item in the hands DONE 2026-12-22; grenades, mines and the gun on the shoulder DONE 2026-12-22 (the stab from behind is dead code); exploding tanks, plane and barrels DONE 2026-12-23 (laid explosives do nothing on the original either); dropped things, cars and mounted guns DONE 2026-12-23; heavy mine and damage to cars DONE 2026-12-23 | original server in LAN mode | byte-exact tests; real client |
| B18 | ~~Every message field by field, and a decoder for recordings~~ DONE 2026-12-23; states of mounted guns and cars DONE 2026-12-23 | recordings | `docs/reference/message-fields.md`; `hd2dev decode` |
| B19 | DONE 2026-12-23 (`session/fight.py`). Split `session/host.py` (1065 lines): fighting (shots, grenades, explosions, mines, deaths) into a module of its own. Found by the structure review of 2026-12-23 | before the rest of B15 | same datagrams for recorded input before and after; gates |
| B20 | DONE 2026-12-24: `tests/session/test_gamesession.py` (2863 lines) split into `test_datagram.py` and `test_session_host.py`, `_rounds`, `_fight`, `_things`; what they share is in `tests/scripted_players.py` | — | the same 117 tests, all passing |
| B21 | DONE 2026-12-23. What B15 left out of the damage to cars: broken windows, parts and tyres for the other players, turning guns, a wreck next to people in another car | B15 | recorded shots replayed; seen by two real clients |
| B22 | DONE 2026-12-24; the windows look the same on the original. What a late joiner learns of broken parts and mines, mines that wheels miss, cracked windows after a new round, a tank's cannon at the truck | B21 | recorded on the original server; seen by a real client |
| B23 | DONE 2026-12-24. The fuel in cars: the driver's client counts it, the server keeps and tells it | — | bytes of real clients; seen by a real client |
| B24 | DONE 2026-12-24. Occupation, what was left: supplies out of the boxes, the barrier of Czech4, damage to a friend in a wreck | recordings of the original server | byte-exact tests; real client, but the friend in a wreck with scripted clients only |
| B25 | DONE 2026-12-24. Structure review of 2026-12-24 (commit cf747e6), each step a commit without a change of behaviour, in this order: (4) the host makes `Occupation` and gives it to `Fight`; (1) rounds out of `session/host.py` into `session/rounds.py`, with one place that forgets them, tests of presence into a file of their own; (2) the choice of side and place of a start into `Occupation`; (3) what clients say out of `session/messages.py` into `session/reports.py`; (5) the places named in `message-fields.md` and `occupation.md`; (6) one copy of record 0 in the tests; (8) `Loadout.head_gear` is not used | B24, before the next style of B5 | the same reliable bodies per client from a scripted run before and after; gates |
| B26 | DONE 2026-12-24. Doors can be closed (action 28); locks: left out, since the maps in `mpmaplist.txt` give players no way to work them; cooperative and Sabre Squadron maps not looked at | found by the real client in B24 | recorded bytes; real client |
| B27 | DONE 2026-12-24. The roster has an empty entry for every lower slot that somebody has left; without it a client that joined later mixed up names, sides, points and the numbers in the corner | real client in B5 | recorded bytes; real client with up to three gaps |
| B28 | DONE 2026-12-25 (five restarts at that moment with a real client without a hang; six more on Africa1, only some of them at that moment, and that map does not have the empty record). It was: a round that began again while a client was still choosing its equipment left it at "ROZGRZEWKA 00:00", and the next change of the map did not help. Seen once in five such restarts (2026-12-24). After the change five restarts without a hang. For 99 s the client did not take one record: the empty one (`13`) that this server sent after a restart on maps without guns and cars. The original never does, and now neither does this server. That it was the cause is a [HYPOTHESIS] | real client in B5 | several restarts at that moment without a hang |
| B29 | Things whose parts are exchanged by an explosion (rails of Czech1, group 166): the original tells the clients, and who joins later (`docs/reference/objectives.md`); what decides it is [UNKNOWN] | recordings in B5 | specification; recorded bytes |
| B30 | Voices of the wounded: the original sends none if the same soldier was heard about a second before, and none for deaths by a shot in the neck; this server always sends one. The exact time is [UNKNOWN] | recordings, 2026-12-24 | static or recorded limits; recorded bytes |
| B31 | DONE 2026-12-25 (scripted clients). Tanks, planes and guns of the map stop bullets and grenades, and their material takes a part of every hit. It was: the first one destroys it here and not on the original, the second one kills here who is only wounded there (`docs/reference/objectives.md`, "Signals") | recordings, 2026-12-25 | what is different is found; the same game gives the same result |
| B32 | DONE 2026-12-25. The eight maps that Sabre Squadron adds (its own `mpmaplist.txt` in `SabreSquadron.dta`: deathmatch Burgundy3, Libya1, Poland; occupation Ardennes2, Alps3, Normandy4; objectives Alps3, Ardennes1) and its 26 more items. | B5 | recordings of `HD2DS_SabreSquadron.exe` in LAN mode; its real client on one of them |
| B33 | DONE 2026-12-25 (specification and split, no code): `docs/reference/cooperative.md`. The nine `Co_*` missions of Sabre Squadron were too large for one task; B38 to B43 in this order | B32 | recordings of the original; the unknown parts are named, with the task that each one stops |
| B34 | DONE 2026-12-25 (scripted clients). Scripts run as on the original: one thing every 0.1 s, a `Whenever` looked at every 0.5 s (`docs/reference/objectives.md`, "When scripts run") | review of B32 | the delays measured on several maps; the same game ends the same |
| B35 | DONE 2026-12-25 (scripted clients; `docs/reference/sides.md`). It was: with `autoteambalance` the original moves players to the smaller side when the map begins again, the last slots first [static, 0x78A850]; this server only refuses a side that would be too large | B5 | recording with four players on two servers; test |
| B36 | DONE 2026-12-26 (scripted clients, real client at barrels and a Flak 38; `session-transport-31568.md`, "Things in the way"). It was: other things of the maps that `tree.klz` does not have and that shots and grenades passed here: barrels, mounted guns, boxes with ammunition, ladders, laid charges (kinds 5, 21, 9, 8, 22). Whether bullets hurt barrels, what their material takes, and for whom their explosion counts | B31 | recordings; the same shots end the same |
| B37 | DONE 2026-12-26 (scripted clients; `session-transport-31568.md`, "Wrecks"). It was: after tanks were destroyed, explosions near them reach farther on the original: more things are on its list, probably the flying pieces. A thrower 6 m away was wounded or killed, on Arctic3 that can be the VIP | B31 | what the things are is found; the same game hurts the same players, or the reason why not |
| B38 | Part 1 DONE 2026-12-26 (scripted clients on the original, all nine missions; `cooperative.md`, "The roster"): the maps load with their soldiers, the decoder reads roster and clock, object numbers begin after those of the map (step 3 of B47). Parts 2 and 3 DONE 2026-12-26 (compared with recordings and with the program): states, hiding, waking, shots, points, lives, end of the round, new beginning. The whole: cooperative without thinking enemies: the maps load, soldiers of the map are in the roster and the states, hidden until a script wakes them, and can be shot; the common supply of lives, the end of the round, the clock; the recording decoder reads all of it | B33 | roster recorded and read; recorded bytes; the real Sabre Squadron client stays on Libya1 for 90 s; the start of the server says that enemies do nothing yet |
| B39 | Begun with B38: `script_language.py` reads every script, `script_machine.py` runs them, waking and signals on Libya1 are as recorded. Open: the calls for objectives, zones, faces, sounds and animations, and the old reader. The whole: the language of the scripts as a whole (variables, jumps, `Whenever`, signals, alarm blocks) in place of the fixed kinds of blocks, for the nine missions and the maps that already work | B38 | the maps with objectives behave as before; every script of the nine missions is read; waking, zones and signals on Libya1 as recorded |
| B40 | Soldiers walk: `check2.bin`, `HUMAN_Move` and what belongs to it, turning, animations | B39 | the four guards on the walls of Libya1 pass the same points as recorded, at most 1 m beside the track and 1 s off after a minute (limits set for this task, not taken from the game) |
| B41 | Soldiers see, hear, raise the alarm and shoot. The rules are in the program only; without evidence no code; then the human decides, and B42 and B43 wait too | B40 | static finding; ten runs at each of three set distances on both servers: seen or not is the same, and the median times to the alarm and to the first shot differ by at most 1 s (limits set for this task) |
| B42 | The rest of the missions: vehicles that soldiers drive, mounted guns, speech and subtitles, dogs (Burgundy1), the loader of Burgundy1 and Burgundy2 | B41 | each of the nine missions can be finished by scripted players |
| B43 | A cooperative game with two real clients | B42 | one mission from start to end |
| B44 | DONE 2026-12-26 (scripted clients; `session-transport-31568.md`, "The body"), for all players, not only gunners. It was: the body of a gunner follows the pose of his seat (`SEAT<nn>` in the model names it), and the parts of a mounted gun turn with him: on the original a shot at the knees behind a low MG 42 hits the trunk, here the leg. The legs of a standing player have a gap there, here they are one cylinder | B36 | recordings at three kinds of guns and at the shins; the same shots hit the same parts |
| B48 | Soldiers 65 to 72 of Sabre Squadron: `HumanStore.def` gives six of them a health of 750 to 850 and one 515, this server 800 to all; the table of the others was measured on the server without Sabre Squadron. Read health and abilities from the file | B38 | the same as the original Sabre Squadron server answers for every number |
| B45 | An explosion hurts the things on its list one after the other; a player behind a piece of a wreck is hurt up to several seconds later on the original, or not at all in the recorded time (`session-transport-31568.md`, "One after the other"). In which order the engine finds the things is [UNKNOWN] | B37 | the order is found; two players at a wreck are hurt at the same times, or the reason why not |
| B46 | DONE 2026-12-26 (1845 reliable messages of 133 test games of all three styles the same before and after). Structure review of d18d191, before B38, each a commit without a change of behaviour: (1) what a soldier is (health, items, stance, place) as `Body` in `session/bodies.py`, of which `Peer` is one kind, so that soldiers of the map can be others; (2) what a style of game decides in one place: the pause between rounds, the kind of map. Left to B38: a start that is refused in silence, as in a cooperative game without lives, the only style that needs it | structure review | same messages of the same scripted players before and after |
| B47 | The same review, each with the task that needs it: (3) DONE with part 1 of B38: the first free object number from the map itself, the same as before on the other maps that load, and as on the original on Czech2 with objectives, where it was 0 instead of 12; (4) before B40 the scene part of `gamefiles/game_map.py` into `gamefiles/scene.py`; (5) before B41 the mines of `session/fight.py` into `session/mines.py`; (6) before B39 the charges in `tests/session/test_objectives.py` into a file of their own | structure review | same messages before and after |
| B49 | The code DONE 2026-12-26 (scripted exchange); open: a real client. Joining from the internet list: the exchange on UDP base + 2 before the DirectPlay connection (`docs/protocol.md`, 2c), without which a real client may not get in. This server has no way to check CD keys and lets everybody in | — | a scripted exchange gets a challenge and then `m`; the bytes of the challenge as recorded; at most 100 waiting, each for 15 s; a real client joins from the internet list (needs the human, with B3) |
| B11 | ~~Normalize line endings~~ DONE 2026-12-21 (`.gitattributes`, `* text=auto`) | — | no CRLF-only diffs across Windows/macOS |

## Cross-cutting risks
- Remaining game-session semantics are reverse-engineered from few captures; each new feature
  needs a fresh capture with the original server.
- The community master's availability is outside the project's control.
- DirectPlay under Wine on Linux is unproven; under CrossOver it works with the original DirectPlay (`docs/platforms.md`).
