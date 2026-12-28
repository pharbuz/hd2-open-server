# HD2 Server

An independent, clean-room reimplementation of the Hidden & Dangerous 2 / Sabre Squadron
dedicated multiplayer server, aiming at interoperability with original, unmodified game
clients. Written in Python using only the standard library.

## Status

Early development. Implemented and covered by tests:

- DirectPlay 8 host: LAN enumeration, reliable-layer handshake, connect-info exchange.
- HD2 game-session transport: record codec, join sequence, periodic ticks and heartbeat.
- GameSpy query responder and QR2 heartbeat/challenge to a community master.
- Parsers for `.dta` (ISD0, ISD1) archives and `mpmaplist.txt`.
- Session setup generated from `mpmaplist.txt`, map rotation, JSON logs, clean shutdown.
- Several players: teams, spawn places, movement, shots, weapon changes, doors, chat, joining and
  leaving during a round.
- Hits, damage by weapon, distance and part of the body, helmets, death, score and respawn.
- Panzerfaust, bazooka and Panzerschreck (with `--game-dir`).
- Knives, falls, and the weapon that a player takes out of the bags during the game.
- Grenades and mines (with `--game-dir`), and the gun that a player hangs on the shoulder.
- Walls and other things that weaken or stop bullets, read from your own copy of the game (`--game-dir`).
- Deathmatch and occupation: zones that a side takes and holds, points of the sides, no way to hurt a friend without being hurt.
- Objectives on all ten maps: charges that players lay and defuse, a VIP, zones, points and rounds.
- The eight maps of Sabre Squadron that are not cooperative, its weapons and items (`--sabre-squadron`).
- An administrator who sends players away, changes the map, begins it again and changes the rules during the game.
- All eight deathmatch maps and all twelve occupation maps with their own start positions, doors, guns, cars and weather, read from your copy of the game.
- Driving cars and firing mounted guns, cars that can be shot and blown up, also by heavy mines (with `--game-dir`); weapons that players drop, lose and take up.
- Cooperative missions of Sabre Squadron with soldiers who walk where their scripts send them, who fight, search for the players and go back to their work, or give up (`--style cooperative`).
- Doors that are locked and unlocked with a key or a lock pick (real clients did both), and things taken from the dead (tried with scripted clients only).
- Rounds that end by time or points and begin again after a warm-up; the next map after some rounds.

Verified with real clients: two Windows clients on one LAN played Africa1 deathmatch together,
saw each other move and shoot, killed each other, respawned, chatted, and left and rejoined. One client also started and walked on Burma1 and started on Africa5.
More than two were only tested with scripted clients.
Two real clients sat in one moving truck and in a Tiger, and saw its cannon wreck another tank. One real client also drove a truck, fired mounted guns and dropped and took up its weapon, and took grenades and ammunition out of the boxes of Burma1. Not verified: public server-list visibility. Two real clients saw the mission Libya1 from start to end, while a helper on the server carried out its deeds; since then two have won all nine missions themselves. The helper set start places, respawn time and loss of health; on Sicily2 it also removed 21 of 58 enemies and on Burgundy2 45 of 67. Of Sicily2 the table of the win was not photographed. One real client laid both charges of Czech1; one was the VIP of Czech2 and saw it from the other side; one brought the documents of Burma1, and saw the objectives of Burma2 and Czech3 reached by scripted clients. Arctic3 and Africa1 were only entered; Africa3, Africa4 and Arctic1 were played to the end by two. With the Sabre Squadron client Africa1, Libya1, Poland, Alps3 and Ardennes1 were tried (Windows). Burgundy3, Ardennes2 and Normandy4 were played by scripted clients only, and most of the equipment that the add-on brings was not tried. Most of the administrator's commands, among them six of the 15 rules, were typed in the console of a real client.
Details: [`STATUS.md`](STATUS.md) and [`PLAN.md`](PLAN.md).

## Platforms

The server runs wherever Python 3.15 runs. For interoperability testing the original
Windows game is run natively on Windows, with CrossOver on macOS and with Wine on Linux.
Verified versus expected support is tracked in [`docs/platforms.md`](docs/platforms.md).

## Prerequisites

- Python 3.15
- [uv](https://docs.astral.sh/uv/)
- For interop testing only: a local copy of the game, and CrossOver (macOS) or Wine (Linux)

## Quick start

```bash
uv sync --extra dev
uv run python -m hd2server.server --port 31567 --name testgame
```

The server uses UDP `port` (DirectPlay 8), `port + 1` (game session), `port + 3`
(GameSpy), and with a master also `port + 2` (players of the internet list, before they join). On hosts with several network interfaces, bind the LAN address with `--host`.
It announces itself to a community master server; use `--master none` to stay unlisted. For the announcement nothing has to be opened. It names the local addresses of the computer (up to 8, also those of VPNs), as the original does; with `--host` only that one. Players from outside connect straight to your computer,
so behind a router the four UDP ports usually have to be forwarded to it and allowed in its firewall. That a player from outside gets in was not tested yet.
Events are logged to stderr as JSON lines. Ctrl+C or SIGTERM stops the server cleanly.

To offer other deathmatch maps, point the server at the map list of your own game copy:

```bash
uv run python -m hd2server.server --game-dir "game" --map-list "game/mpmaplist.txt" --map Africa1 --map Normandy
```

`--game-dir` is the folder of your copy of the game. Without it only Africa1 is playable, for 16 players,
and bullets go through walls. With it the default server is started like this:

```bash
uv run python -m hd2server.server --game-dir "game"
```

`--style occupation` plays the occupation maps of the list instead (`--game-dir` and `--map-list` are needed):

```bash
uv run python -m hd2server.server --game-dir "game" --map-list "game/mpmaplist.txt" --style occupation --map Burma1
```

`--style objectives` works the same way; maps that this server cannot play yet are left out, and the log says why.

`--sabre-squadron` plays the maps and items of the add-on, which your copy of the game must have. It brings its own map list, so
without `--map-list`; only players with Sabre Squadron can join. Without the option a server also takes them, but plays the base game's maps:

```bash
uv run python -m hd2server.server --game-dir "game" --sabre-squadron --style objectives --map Alps3
```

`--style cooperative` plays the nine missions of the add-on for up to 6 players. The scripts of a mission run: objectives, start zones,
subtitles, doors, explosions. Scripted players won all nine in the tests, where nobody can hurt them and soldiers and cars are put in place; two real clients at a time have won all nine too, with a helper that set start places and loss of health, and on Sicily2 and Burgundy2 took part of the enemies away. The enemies walk where their scripts send them and can be shot, and they see the players and hear their shots and those of their comrades, which starts the alarm of their script. Whom his script then lets fight attacks or defends himself, looks for them when he does not see them any more, and goes back to his work. With enough shots past him he makes a last stand, raises his hands or runs away. He uses mounted machine guns and cannons. Soldiers drive cars and tanks where their scripts send them, and fire their guns. `--coop-lives LIVES` (default 30, -1: no limit) are for all players together,
besides the first one of each; `--coop-difficulty 1` to `4` (default 3).

```bash
uv run python -m hd2server.server --game-dir "game" --sabre-squadron --style cooperative --map Libya1
```

The files are only read. Doors that players open do not stop bullets.

`--round-limit MINUTES` (default 0, in occupation 30, with objectives 5) and `--point-limit POINTS` of one player (default 20; in occupation of a side for its zones, default 0)
end a round; 0 means no limit. The next round begins about 15 seconds later, in occupation and with objectives 20.
`--round-count ROUNDS` (default 3): after so many rounds the players go to the next map, where they choose team and
equipment again; 0 means never. Maps that cannot be played are skipped.
`--admin-password PASSWORD`: a player who types `adminlogin PASSWORD` in the game's console (`~`) can then use `svcmd kickplayer NAME` (or the slot), `svcmd restart`,
`svcmd nextmap` (or `nextmap MAP`) and `svcmd asay TEXT`, or change a rule while the others play, as with `svcmd pointlimit 7` ([list](docs/reference/message-fields.md)). The password goes over the network as plain text, as in the original: use one that you use nowhere else.
It has 6 to 32 characters, begins with a letter and has no spaces. `kickplayer` asks the client to leave, as on the original: a changed client could stay.
The client may answer "unknown command" to an `svcmd` that the server has obeyed.

`--max-inactivity SECONDS` (default 300, as in the original) and `--max-ping MILLISECONDS` (default 0): players who do nothing
for so long, or whose connection is slower, have to leave; 0 means never.

The rotation also advances when the last player has left. Reading a map takes 1 to 3 seconds.

## Development

```bash
uv run python tools/check.py          # Black, Ruff, mypy, pytest, config validation
uv run python tools/check.py --fix    # apply formatting and autofixes first
uv run python -m hd2dev doctor        # check the local environment and game setup
uv run python -m hd2dev decode FILE   # show the packets of a recording with named fields
```

| Folder | What is there |
|---|---|
| `src/hd2server/session/` | the game: packets, messages, players, rules |
| `src/hd2server/directplay/`, `gamespy/` | connection and LAN list; internet list |
| `src/hd2server/gamefiles/` | readers of your game copy |
| `src/hd2dev/`, `tools/` | development tools, among them the packet decoder |
| `tests/` | tests, in folders of the same names (`dev/` for the tools) |

## Local game installation

Place your own copy of the game in `game/` (the folder that contains `HD2.exe`), or point
`HD2_GAME_DIR` at it. The directory is excluded from version control; never commit game
files. Launch it through the test harness:

```bash
uv run python -m hd2dev launch client --check-alive 20
uv run python -m hd2dev stop client
```

Runner settings (`HD2_*` variables or a local `.hd2dev.toml`) are described in
[`docs/platforms.md`](docs/platforms.md).

## Documentation

- [`AGENTS.md`](AGENTS.md): project rules for contributors and AI agents
- [`docs/protocol.md`](docs/protocol.md): network protocol specification
- [`docs/reverse-engineering.md`](docs/reverse-engineering.md): findings with evidence
- [`docs/workflows/lifecycle.md`](docs/workflows/lifecycle.md): development process
- [`docs/workflows/live-game-validation.md`](docs/workflows/live-game-validation.md): testing with the running game
- [`docs/runbooks/client-interop-test.md`](docs/runbooks/client-interop-test.md): real-client test procedure

## Legal

This is an unofficial fan project, not affiliated with the game's developers or
publishers. It contains no original game code or assets; you need your own copy of the
game for interoperability testing.

The code and documentation of this project are licensed under the
[MIT License](LICENSE). The license does not cover the original game, its
files or its trademarks, which belong to their owners.
