# Platform support matrix

"Verified" = observed on a real machine, with date and evidence. "Expected" = designed and
unit-tested for, not observed. Update only from real runs.

| Capability | Windows (native) | macOS (CrossOver) | Linux (Wine) |
|---|---|---|---|
| Quality gates (`tools/check.py`) | Verified 2026-12-22 (Windows 11, Python 3.15.3) | Verified 2026-12-21 (macOS 27, arm64, Python 3.15.3) | Verified 2026-12-23 (CI job `ubuntu-latest`) |
| `hd2server` runs (asyncio UDP) | Verified 2026-12-18 (real client joined over LAN) | Expected (unit/loopback tests pass) | Expected (unit/loopback tests pass) |
| `hd2dev doctor` | Verified 2026-12-22 | Verified 2026-12-21 (all checks OK; warns on the copied Windows `.venv`) | Expected |
| Runner discovery + execution | Verified 2026-12-22 (native; launch, status and stop of `HD2.exe`) | Verified 2026-12-21 (CrossOver 26.3: bottle auto-discovered; `wine --bottle … --no-update --cx-app cmd.exe /c ver` → `Microsoft Windows 10.0.19045`, exit 0) | Expected (`wine` on PATH / `HD2_WINE`) |
| Original client starts under the runner | Verified 2026-12-18 | Verified 2026-12-21 (CrossOver 26.3, `hd2dev launch client --check-alive 20` → alive; `game/Log.txt`: 1024x768, textures and sound initialized; clean `hd2dev stop`). LAN menu reached by a human 2026-12-22 | Unverified |
| Original client under runner joins our server | Verified 2026-12-18, again 2026-12-22 with simulated packet loss (LAN, single client) | Verified 2026-12-22 (LAN, Africa1, >=110 s in the HUD; needs the original DirectPlay, see caveats) | Unverified |
| Original dedicated server `HD2DS.exe` | Verified 2026-12-11 (ran, captured) | Fails 2026-12-22: access violation `0xC0000005` at `0x0079D17F` within 5 s (2 of 2 runs, with and without the virtual desktop) | Unverified |
| CI | GitHub Actions matrix; green since 2026-12-23; red before because of three tests that depended on the machine | same | same |

## Configuration (all optional; discovery fills gaps)

| Setting | Env var / `.hd2dev.toml` key | Default |
|---|---|---|
| Game directory (read-only copy) | `HD2_GAME_DIR` / `game_dir` | repo-local `game/`, else the game folder found in the CrossOver bottle |
| Runner | `HD2_RUNNER` / `runner` | Windows `native`, macOS `crossover`, Linux `wine` |
| CrossOver app | `HD2_CROSSOVER_APP` / `crossover_app` | `/Applications/CrossOver.app`, `~/Applications/CrossOver.app` |
| CrossOver bottles dir | `HD2_CROSSOVER_BOTTLES_DIR` / `crossover_bottles_dir` | `~/Library/Application Support/CrossOver/Bottles` |
| CrossOver bottle | `HD2_CROSSOVER_BOTTLE` / `crossover_bottle` | the unique bottle containing `HD2.exe` |
| Wine binary | `HD2_WINE` / `wine` | `wine`, then `wine64` on `PATH` |
| Wine prefix | `WINEPREFIX` / `wine_prefix` | Wine default |
| Virtual desktop | `HD2_VIRTUAL_DESKTOP` / `virtual_desktop` (`WIDTHxHEIGHT` or `off`) | CrossOver `1024x768`; Wine off |
| Log / PID directory | `HD2_LOG_DIR` / `log_dir` | repo `logs/` (git-ignored) |

Example `.hd2dev.toml` (git-ignored, per machine):

```toml
[hd2dev]
runner = "crossover"
crossover_bottle = "My HD2 Bottle"
```

Live game runs follow `docs/workflows/live-game-validation.md`.

## Known platform caveats

- Windows: GUI programs started from a non-interactive (Session 0) shell exit immediately.
- Windows: the game reads relative mouse movement and scan codes, so tools that set an absolute
  pointer position cannot use its menus. `tools/game_input.py` can (run it without arguments for
  help). `-join <ip>` and `-join <ip>:<port>` only opened the main menu (2026-12-22): join from the
  LAN list.
- Windows: a second copy of the game exits at once until the first one's mutex is closed:
  `tools/game_input.py PID second-copy`. This changes no game file.
- Windows: `hd2dev` looks for the game directly in `game/`. If the copy is one folder deeper, set
  `HD2_GAME_DIR` or `game_dir` in `.hd2dev.toml`.
- Windows: the original `HD2DS.exe` bound DirectPlay on IPv6 link-local only on the test host;
  the historical workaround (disabling IPv6 bindings) is a system change requiring approval.
- macOS (Retina): at the native mode (e.g. 1512x982) the engine stops with
  `IGraph::Init() - Error. Useful BackBuffer format not found` — also for the copy installed
  inside the bottle. Running inside a Wine virtual desktop (`explorer /desktop=HD2,1024x768`,
  per launch, no bottle change) fixes it; `hd2dev` does this by default for CrossOver.
- CrossOver: `wine --cx-app <native path>` looks the program up inside the bottle and fails;
  pass the program as the first non-option argument instead (what `hd2dev` does).
- Wine re-parents the Windows processes away from the launcher; `hd2dev stop` also stops
  processes whose command line contains the launched executable's Wine path and that started
  after the launch.
- CrossOver 26.3.0 (macOS): the client's LAN list opens but stays empty, and it cannot join any
  server. The game loads CrossOver's built-in `dpnet.dll`, which imports only `WSAStartup` and
  `WSACleanup` from `ws2_32.dll` and so cannot send packets; the client had no UDP socket while
  searching. `hd2server` answered the same query sent to `255.255.255.255`. Fix verified
  2026-12-22: copy `dpnet.dll`, `dpnhpast.dll`, `dpnhupnp.dll` and `dpnsvr.exe` from
  `DirectX/DXNT.cab` on the game disc to `drive_c/windows/syswow64` and register the three DLLs
  with the `regsvr32` there (back up the bottle; needs approval). The June 2010 DirectX package has no DirectPlay.
  With several network interfaces the LAN list shows the server once per interface.
  Plain Wine on Linux: unverified. CrossOver may update a bottle on launch; `hd2dev` passes
  `--no-update`.
- CrossOver: the game runs as a bare `HD2.exe` process without a bundle identifier, so desktop
  agents that grant access per application cannot be allowed to control its window (2026-12-22).
- The original dedicated server uses `domain internet` after a `port` command and then registers
  with the community master. Put `-domain local` after `-port`, and launch it only with the
  human's approval, given for the task at hand (an earlier task's yes does not count). In LAN mode it always uses ports 31567 and 31568.
- Original dedicated server under CrossOver [CONFIRMED: experiment, 2026-12-22]: it crashed at
  `0x0079D17F` because DirectPlay `Host` returned `0x80158185` (`dpnsvr.exe` not available) while
  DirectPlay was talking UPnP to the router, and it chose an unreachable IPv6 tunnel address. It
  runs with two values under `HKLM\Software\Wow6432Node\Microsoft\DirectPlay8` in the bottle:
  `DisableDPNHGatewaySupport` = 1 and `IPAddressFamilySettings\DefaultIPAddressFamily` = 2
  (DWORDs; changing a bottle needs approval).
- Recording a session with the original server: `tools/capture_relay.py`. Start the server, then
  the relay, then the client.
- A `.venv` copied from another OS is unusable; `hd2dev doctor` warns. Recreate it with
  `uv sync`.
