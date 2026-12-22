# Runbook — real client interoperability test (LAN)

Purpose: verify that an unmodified HD2 client works with `hd2server`. When and how the game
must be running, and what to do if it will not start, is defined by
`docs/workflows/live-game-validation.md`. Local network only.

## Preconditions

- `uv run python tools/check.py` green on the commit under test.
- `uv run python -m hd2dev doctor` shows `runner` and `game_dir` OK and UDP ports free.
- A player profile exists in the client (multiplayer is greyed out without one).
- Windows: start GUI programs on the interactive desktop, not from a service/agent shell
  (Session 0 kills them). Multi-homed hosts: bind the server to the LAN IP (`--host`).

## Steps

1. Start a capture on the interface that owns the server IP **before** starting the server
   (otherwise the startup heartbeat is missed):
   `tshark -i <iface> -f "udp portrange 31567-31570" -w captures/<task>-<date>.pcapng`
2. Start the server: `uv run python -m hd2server.server --host <lan-ip> --port 31567 --name testgame --master none`
   (`--master none` keeps it off the public list). To test another map add
   `--map-list game/mpmaplist.txt --map Normandy`; the client should load the map and reach team
   selection, but it cannot spawn there yet. stderr has one JSON line per event
   (`player joined`, `player spawned`, `player timed out`).
3. Start the client: `uv run python -m hd2dev launch client --check-alive 20`
   (macOS/Linux via CrossOver/Wine; Windows natively). Skip the multi-part intro as described
   in `docs/workflows/live-game-validation.md` (pre-flight step 5).
4. Menu → multiplayer → LAN; join `testgame`; choose team/equipment; accept.
5. Observe ≥ 90 s in the HUD. Note any "Problemy z połączeniem" / connection warnings.
6. Stop: `uv run python -m hd2dev stop client`, stop the server (Ctrl+C), stop tshark.

## Two clients on one Windows computer

1. Start the server with `--round-limit 20` and the LAN address, then the first client (step 3).
2. `uv run python tools/game_input.py PID second-copy`, then start `HD2.exe` again in the game folder.
3. Operate each window with `tools/game_input.py PID ...`, by hand or as an agent. Positions in the
   1024x768 menus: LAN `740,491`; refresh `180,151`; first server `250,239`; join `720,660`; list of
   ready-made equipment `457,209`, its scroll arrow `410,421`; accept `640,649`. In the game: Esc,
   leave `512,561`, yes `400,451`. Take a screenshot (`shot:FILE`) before choosing equipment: the
   list does not always scroll equally far, and an empty preset cannot be accepted.
4. Keys (default set): arrows, left button = fire, Enter = reload, S = scoreboard with the remaining
   time, right Ctrl = crouch, right Shift = lie down (the ZB 26 fires only then), T = say to all, Y = say to the team, M = map, right button = use.
5. Check: both on the scoreboard, time counting down, chat both ways, movement and shots visible;
   leave with one: the other sees it at once; join again.
6. Round end: with `--round-limit 1 --point-limit 1` both see the scoreboard after a minute or a kill, then
   "Rozgrzewka", and return by themselves with scores 0.

## Record (append to STATUS.md under the task)

```text
INTEROP <task-id> <date> <os>/<runner> commit=<sha>
reached: menu | lan-list | connecting | map-load | team-select | hud | hud-stable-90s
warnings: <text or none>
capture: captures/<file> (git-ignored, local)
```

Never commit captures or screenshots (they may contain host addresses); reference them.
