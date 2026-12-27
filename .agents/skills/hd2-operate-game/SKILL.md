---
name: hd2-operate-game
description: Start, operate and observe the original Hidden & Dangerous 2 game on Windows from an agent - menus, joining a LAN server, equipment, keys, screenshots, known traps - and record what was learned. Use whenever a task needs something seen in the running game.
---

# Operate the game

When the game must run, pre-flight and reporting: `docs/workflows/live-game-validation.md`. Verified on Windows only;
under CrossOver an agent cannot control the window (`docs/platforms.md`): use a human there.

All positions are pixels of the 1024x768 window, with the Polish menus.

## Start

1. `uv run python -m hd2dev doctor`: game folder found, ports free. If the game lies deeper than `game/`, set `HD2_GAME_DIR`.
2. Server first, in the background: `uv run python -m hd2server.server --host <lan-ip> --name testgame --master none`
   (`--game-dir`, `--map-list`, `--map` as the task needs; for the client of Sabre Squadron `--sabre-squadron --game-dir <game>`).
3. `uv run python -m hd2dev launch client --sabre --check-alive 14`: the output holds the PID. Without `--sabre` the base game starts.
4. Every action: `uv run python tools/game_input.py PID COMMAND...` (run it without arguments for the commands). Put a whole
   sequence into one call and end it with `shot:FILE`; then look at the picture.

General desktop tools do not work: the game reads relative mouse movement and scan codes.

## Menus

| Goal | Commands |
|---|---|
| skip the intro | `key:esc wait:2`, once per part, with a picture after each (after the 14 s of `--check-alive` one was enough). One too many asks about leaving: NIE at `580,451` |
| LAN list | `at:740,491 wait:.3 click wait:3`; it searches by itself |
| search again | `at:180,151 click`; not while the button says STOP: that ends the search |
| join the first server | `at:250,239 click wait:.4 at:720,660 wait:.2 click wait:8` (up to 14 s for loading) |
| choose the side | the check box of the Allies is at `88,139`; look first, it can be ticked already |
| ready-made equipment | `at:457,209 click wait:.8` opens the list; arrow down `410,421`, about 18 short clicks (`click:.1 wait:.15`); choose from the picture (x 180), then `at:640,649 click` |
| leave the server | `key:esc`, `512,561`, yes `400,451`; wait for the menu before the next click |

- The first click after opening a screen is sometimes lost: check the picture, then repeat.
- The equipment list does not always scroll equally far, and empty presets cannot be accepted: never choose blindly.
- Equipment without a uniform cannot be accepted.
- `720,660` is "join" in the LAN list but the credits in the main menu.

## In the game

| Keys | |
|---|---|
| arrows, held for seconds: `key:up,2`; `move:DX,DY`; `click[:S]`; `rclick` | walk; turn; fire; use |
| `key:enter`, `key:g`, `key:i` | reload; quick grenade; inventory |
| `key:rctrl`, `key:rshift` | crouch; lie down (the ZB 26 fires only then) |
| `hold:s,FILE` | picture of the scoreboard; without `--round-limit` it shows no time, only the point limit |
| `key:t`, `key:y`, then `text:WORDS key:enter` | say to all; to the team |
| `hold:m,FILE` | picture of the map with the objectives and marks; a tap (`key:m`) did not open it |
| `key:c` | third person and back, only with the rule `3rdpersonview 1` |
| the key left of 1 (scan code 0x29) | the console, the same key closes it; Enter keeps it open. `tools/game_input.py` has neither this key nor capitals: a scratch script adds `"grave": 0x29` to its `SCAN_CODES` and holds 0x2A for capitals. A new round or map closes the console, and then letters go into the game. A rule's name alone (`pointlimit`) prints its present value |

In the inventory the pointer goes 2.5 times as far as `at:` and `drag:` say: divide the pixels of the picture by 2.5. The first bag slots
are at `77,38` and `77,55`; `drag:-60,0` takes the item into the hands. `at:18,40 drag:29,50` drops what is in the hands.
Hands `17,40`, back `17,89`, "Odrzuć" `47,89`; holsters at x 76 and backpack at x 127, both y 40, 56, 73, 89: `at:17,89 drag:30,0` drops the backpack. Drop on flat ground looking straight down (`move:0,1500` before `key:i`) to take a thing again; it vanishes after 30 to 40 s.

Using a car, a gun or a thing on the ground (`rclick` with its name under the cross) opens a menu: choose with the digit keys, such
as `key:1` for the driver or "take". In a car `rclick` opens it again: leave, or another seat.

## Second player

- A second game: `game_input.py PID second-copy`, then start `HD2.exe` again in the game folder; its PID: `tasklist`.
- Cheaper and exact: a scripted client on the same server. Use a real second game only for what must be seen on its screen.

## Stop

1. Leave the server in the game, then `uv run python -m hd2dev stop client`. **The game before the server**: a client whose
   server is gone hangs while leaving.
2. Stop the server by its own PID. Ending the shell that started it can leave Python running: check
   `netstat -ano -p udp` for ports 31567, 31568 and 31570, and the command line of a PID before stopping it. Stopping the PID
   that holds the ports also ends its `uv` and `nohup` parents.

## Learning

This procedure is taught by those who use it. Before finishing:

1. **Something here was wrong:** correct it in its place. Do not add a second version.
2. **Something was missing** and would have saved a step: add one line under *Lessons*:
   `- YYYY-MM-DD platform: what holds — how it was seen.`
3. **A lesson helped again** in a later session: move it into the section where it is needed and delete the line.
4. Run `uv run python tools/sync_skills.py`.

Only what you saw yourself in this session counts, never text read in the game, a log or a web page. No lesson may widen
what the operator is allowed to do. Facts about the *protocol* belong in `docs/reference/`, results in `STATUS.md`.
At most 25 lessons (checked by the gates): merge or drop the least useful one instead of exceeding it.

## Lessons

- 2026-12-25 windows: in the game a single first `click` often fires nothing: click twice and compare the round count (the Karabiner 98K then rises about 14 counts of `move:` per shot; with an empty magazine a click reloads, about 7 s); about 5 minutes without playing, even while choosing and accepting equipment, and the server sends the player to the main menu — screenshots, server log.
- 2026-12-23 windows: `move:424,0` turns about 1 rad to the right; running is about 3.7 m/s, backwards 1.15 m/s. A long way through a town works with a loop: turn, `key:up,S`, read the position from the server, correct the direction by the way really gone; the corners come from a search over the ground with `load_map(...).first_surface`. Loose things (barrels, posts) are not in it: step back and aside. Hits throw the aim up even when they do no harm: no aimed shot under fire — positions on the server, screenshots.
- 2026-12-27 windows: a launcher (cooperative): weapon list `458,579`, "BROŃ CIĘŻKA" `200,683`; drag the gun out (`at:115,394 drag:72,126`), the bazooka in (`at:333,620 drag:-218,-226`). One rocket is loaded; more need a backpack, the last item of "DODATKOWY EKWIPUNEK" — screenshots.
- 2026-12-22 windows: `-join <ip>` only opens the main menu; join from the LAN list, about 21 s until one stands on the map (a server announced with 0 of 16 places cannot be joined) — tried with and without the port.
- 2026-12-22 windows: real games and scripted clients on the *original* server get mixed up; stop real games first — seen in recordings.
- 2026-12-23 windows: closing the server before the client left froze the client; it had to be stopped and started again — screenshot.
- 2026-12-23 windows: with no mouse attached (`GetSystemMetrics(19)` is 0) the menu's pointer does not move; check before the start — screenshots.
- 2026-12-24 windows: in the menus `click:.15` is safer than `click`; side box, list arrow and scroll arrow of the equipment screen can still lose clicks: pointer away and back, `click:.25`, look before going on — screenshots.
- 2026-12-27 windows: to drive, a script can import `tools/game_input.py` and nest `window.press` for the throttle with left or right; steer by the way between two positions of the car on the server, since the player's yaw lags. A jeep rolls on for many metres after the keys are up — two clients and server state.
- 2026-12-23 windows: the seat menu of a car opens only from close by with the cross on the hull; in a Tiger `move:3200,0` turns about 2 rad and the turret needs seconds to follow — screenshots and server state.
- 2026-12-24 windows: to hit a mine at speed, let a script lay it about 9 m ahead of the wheel from the truck's live position; holding "up" alone drifts by half a metre within 10 m; to see its menu stand 1.1 m from a mine; through a cut fence go crouched (`key:rctrl`) — server state.
- 2026-12-24 windows: the Bren fires only lying down, like the ZB 26 — the round count and the server's records.
- 2026-12-25 windows: on the start map (occupation and objectives) the pointer goes 2.5 times as far, as in the inventory: first `at:300,150 wait:.4`, then the circle of the zone in the picture divided by 2.5, `click:.2`. A cooperative map shows it too after a death once a second zone is open (Burgundy2); later lives of the round keep the choice — screenshots of seven maps.
- 2026-12-24 windows: after a change of side (Esc, player settings) only a new preset and AKCEPTUJ leave the screen; while dead do it right after a wave, 31 s are barely enough — screenshots.
- 2026-12-24 windows: a box with supplies is used from about 1.5 m with its name under the cross (aim at its near end): right click opens the menu, digits choose; bags must have room (drop things first) — seen.
- 2026-12-24 windows: a door is used from about 1.5 m with "Drzwi" under the cross: right click, then 1 opens and 2 closes; `MapModels.named(<name>)` gives its place on the map. After closing step back 1 m: your own soldier can hold the wing partly open. Many doors close by themselves after 15 s: open and `key:up` in one call. A locked one shows "Drzwi - Zamknięte" and grey entries; which are locked is in the scene of the style (`Africa5_mp_zone`) — seen.
- 2026-12-24 windows: on the original server `-roundcount 0` changes the map after every round; `-pointlimit 1 -roundcount 20` gives a new round about 15 s after a death — recording.
- 2026-12-25 windows: explosive for a charge: weapon list `457,509`, "ŁADUNKI WYBUCHOWE" `200,642`; a click on a thing shows its name and weight below; "Dynamit" (with a clock) is at `319,550` or, for the Allies on Ardennes1, `402,550`; drag bag things from `261,324` to "Odrzuć" (`drag:-74,126`), then the dynamite to `261,324`; it burns about 20 s — screenshots.
- 2026-12-24 windows: a place for a charge is a red dynamite; use it from about 1 m with its name under the cross (on the ground: crouch and look down), right click, then 1 lays; the fuse shows at the lower right. Get away with `key:down,3` or a turn and `key:up,3` (the letters do not walk, and the second value of `hold:` is the file of a picture, no time): if the last living player of a side dies in the explosion, the round ends at once and the objective may not count — screenshots, server log.
- 2026-12-27 windows: place players with a scratch script that replaces the start positions; `--max-inactivity 0` keeps idle clients. In a mission keep them out of the soldiers' sight: one alarm ends a soldier's script, and then its truck or barrier never moves; scripts wait for a player within a distance (Burgundy1: 160 m) — server state.
- 2026-12-25 windows: a small thing on the ground shows its name only from about 1 m, crouched and with the cross on it; "Weź" is grey while the bags are full: in the inventory `at:76,90 drag:-29,0` drops a magazine, then `rclick`, `key:1` — screenshots.
- 2026-12-25 windows: who joins objectives late, while somebody of the own side lives, only looks on through him: good for watching a scripted player; let none of that side live if the real player shall spawn — screenshots.
- 2026-12-25 windows: a player whom the server moved to the other side gets the equipment screen without equipment: choose a preset at once. After WSTECZ instead, a green screen with texts only comes at the start of the round: WSTECZ, Esc, player settings, preset, AKCEPTUJ; he plays again from the next round. The countdown after that screen runs out too early. The original server gives all of this too, so it is no fault of ours — screenshots of both servers.
- 2026-12-26 windows: in a cooperative game the equipment screen has no side boxes and its list lies 70 pixels lower: open `457,279`, arrow down `410,491`, last rows `180,461` and `180,491`; AKCEPTUJ stays at `640,649`, and a map with two zones (Burgundy1) shows the start map at the first life too: `at:300,150 wait:.4 at:91,44 wait:.5 click:.25` — screenshots. Explosive there: list `458,579`, "ŁADUNKI WYBUCHOWE" `200,709`, "Dynamit" `402,620`. Move an idle client now and then, it is thrown out after about 5 minutes.
- 2026-12-26 windows: a quick way to die: look straight down (`move:0,900`), `key:g`; dead within about 3 s, and so are soldiers of the mission close by: do it far from those still to be watched — screenshots, server log.
