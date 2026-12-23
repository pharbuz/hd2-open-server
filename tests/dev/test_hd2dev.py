"""Dev harness: platform detection, settings, discovery and launch commands (pure, any OS)."""

from __future__ import annotations

import json
import logging
import sys
from io import StringIO
from pathlib import Path

import pytest

from hd2dev import jsonlog
from hd2dev.doctor import foreign_venv
from hd2dev.env import (
    EnvironmentProblem,
    OsKind,
    Runner,
    RunnerKind,
    Settings,
    bottle_game_dir,
    detect_os,
    load_settings,
    read_config_file,
    resolve_game_dir,
    resolve_runner,
)
from hd2dev.procs import Program, build_launch, check_udp_ports, executable_for


def _make_game(path: Path, *names: str) -> Path:
    path.mkdir(parents=True)
    for name in names or ("HD2.exe", "HD2DS.exe"):
        (path / name).write_bytes(b"MZ")
    return path


def _make_crossover(home: Path) -> Path:
    wine = home / "Applications" / "CrossOver.app" / "Contents" / "SharedSupport"
    wine = wine / "CrossOver" / "bin" / "wine"
    wine.parent.mkdir(parents=True)
    wine.write_text("#!/bin/sh\n")
    return wine


def _bottles(home: Path) -> Path:
    return home / "Library" / "Application Support" / "CrossOver" / "Bottles"


def _no_which(_: str) -> str | None:
    return None


def _resolve_mac(settings: Settings, home: Path) -> Runner:
    """Resolve on a simulated Mac whose only filesystem is ``home`` (no host leakage)."""
    return resolve_runner(
        settings, OsKind.MACOS, home=home, which=_no_which, system_root=home / "sysroot"
    )


@pytest.mark.parametrize(
    ("platform", "expected"),
    [("win32", OsKind.WINDOWS), ("darwin", OsKind.MACOS), ("linux", OsKind.LINUX)],
)
def test_detect_os(platform: str, expected: OsKind) -> None:
    assert detect_os(platform) is expected


def test_detect_os_rejects_unknown() -> None:
    with pytest.raises(EnvironmentProblem):
        detect_os("sunos5")


def test_settings_precedence(tmp_path: Path) -> None:
    cfg = tmp_path / "cfg.toml"
    cfg.write_text('[hd2dev]\nrunner = "wine"\ncrossover_bottle = "FromFile"\n')
    settings = load_settings(
        environ={"HD2_CROSSOVER_BOTTLE": "FromEnv"}, config_file=cfg, runner="crossover"
    )
    assert settings.runner is RunnerKind.CROSSOVER  # override beats file
    assert settings.crossover_bottle == "FromEnv"  # env beats file


def test_settings_reject_bad_values(tmp_path: Path) -> None:
    with pytest.raises(EnvironmentProblem):
        load_settings(environ={"HD2_RUNNER": "dosbox"}, config_file=None)
    cfg = tmp_path / "cfg.toml"
    cfg.write_text('[hd2dev]\nbottle_nme = "typo"\n')
    with pytest.raises(EnvironmentProblem, match="unknown key"):
        read_config_file(cfg)


def test_missing_config_file_is_empty(tmp_path: Path) -> None:
    assert read_config_file(tmp_path / "absent.toml") == {}


def test_game_dir_explicit_must_contain_game(tmp_path: Path) -> None:
    with pytest.raises(EnvironmentProblem):
        resolve_game_dir(Settings(game_dir=tmp_path))
    game = _make_game(tmp_path / "game")
    assert resolve_game_dir(Settings(game_dir=game)) == game


def test_native_runner_only_on_windows() -> None:
    assert resolve_runner(Settings(), OsKind.WINDOWS).kind is RunnerKind.NATIVE
    with pytest.raises(EnvironmentProblem):
        resolve_runner(Settings(runner=RunnerKind.NATIVE), OsKind.LINUX)


def test_crossover_discovers_unique_bottle(tmp_path: Path) -> None:
    wine = _make_crossover(tmp_path)
    bottles = _bottles(tmp_path)
    game = _make_game(bottles / "Any Name" / "drive_c" / "Program Files (x86)" / "Vendor" / "HD2")
    (bottles / "Other").mkdir()
    runner = _resolve_mac(Settings(), tmp_path)
    assert runner == Runner(
        RunnerKind.CROSSOVER, wine, "Any Name", bottles / "Any Name", virtual_desktop="1024x768"
    )
    assert bottle_game_dir(runner) == game


def test_crossover_refuses_ambiguous_bottles(tmp_path: Path) -> None:
    _make_crossover(tmp_path)
    bottles = _bottles(tmp_path)
    _make_game(bottles / "A" / "drive_c" / "HD2")
    _make_game(bottles / "B" / "drive_c" / "HD2")
    with pytest.raises(EnvironmentProblem, match="HD2_CROSSOVER_BOTTLE"):
        _resolve_mac(Settings(), tmp_path)
    runner = _resolve_mac(Settings(crossover_bottle="B"), tmp_path)
    assert runner.bottle == "B"


def test_crossover_missing_is_actionable(tmp_path: Path) -> None:
    with pytest.raises(EnvironmentProblem, match="HD2_CROSSOVER_APP"):
        _resolve_mac(Settings(), tmp_path)


def test_wine_runner_from_path_or_setting() -> None:
    runner = resolve_runner(Settings(), OsKind.LINUX, which=lambda n: f"/usr/bin/{n}")
    assert runner.executable == Path("/usr/bin/wine")
    with pytest.raises(EnvironmentProblem, match="HD2_WINE"):
        resolve_runner(Settings(), OsKind.LINUX, which=_no_which)


def test_build_launch_per_runner(tmp_path: Path) -> None:
    game = _make_game(tmp_path / "g")
    exe = executable_for(game, Program.CLIENT)
    args = ("-join", "127.0.0.1", "-port", "31567")

    native = build_launch(Runner(RunnerKind.NATIVE), exe, args)
    assert native.argv == (str(exe), *args) and native.cwd == game

    cx = build_launch(Runner(RunnerKind.CROSSOVER, Path("/cx/wine"), "Bottle X"), exe, args)
    assert cx.argv[:4] == (str(Path("/cx/wine")), "--bottle", "Bottle X", "--no-update")
    assert cx.argv[4:7] == ("--workdir", str(game), str(exe))
    assert cx.argv[-4:] == args

    wine = build_launch(Runner(RunnerKind.WINE, Path("/w"), wine_prefix=Path("/p")), exe, args)
    assert wine.argv == (str(Path("/w")), str(exe), *args)
    assert wine.env == {"WINEPREFIX": str(Path("/p"))}


def test_executable_for_sabre_and_missing(tmp_path: Path) -> None:
    game = _make_game(tmp_path / "g", "HD2.exe", "HD2DS_SabreSquadron.exe")
    assert executable_for(game, Program.ORIGINAL_SERVER, sabre=True).name == (
        "HD2DS_SabreSquadron.exe"
    )
    with pytest.raises(EnvironmentProblem):
        executable_for(game, Program.ORIGINAL_SERVER)


def test_check_udp_ports_detects_busy_port() -> None:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as busy:
        busy.bind(("127.0.0.1", 0))
        port = busy.getsockname()[1]
        (status,) = check_udp_ports("127.0.0.1", [port])
    assert not status.free


@pytest.mark.parametrize(
    ("home", "os_kind", "foreign"),
    [
        (r"C:\Users\x\python", OsKind.MACOS, True),
        (r"C:\Users\x\python", OsKind.WINDOWS, False),
        ("/opt/homebrew/bin", OsKind.MACOS, False),
        ("/usr/bin", OsKind.WINDOWS, True),
    ],
)
def test_foreign_venv(tmp_path: Path, home: str, os_kind: OsKind, foreign: bool) -> None:
    (tmp_path / "pyvenv.cfg").write_text(f"home = {home}\nversion_info = 3.15.3\n")
    assert (foreign_venv(tmp_path, os_kind) is not None) is foreign


def test_json_log_lines() -> None:
    stream = StringIO()
    jsonlog.configure(logging.INFO, stream)
    logging.getLogger("hd2dev.test").info("started", extra={"pid": 42})
    record = json.loads(stream.getvalue())
    assert record["msg"] == "started" and record["pid"] == 42 and record["level"] == "info"


def test_cli_command_separates_flags_from_program_args(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: ``--sabre`` after the program name must be a flag, not a program argument."""
    from hd2dev import __main__ as cli

    game = _make_game(tmp_path / "g", "HD2.exe", "HD2DS_SabreSquadron.exe")
    monkeypatch.setattr(cli, "resolve_runner", lambda _settings: Runner(RunnerKind.NATIVE))
    argv = ["--game-dir", str(game), "command", "original-server", "--sabre", "--", "-cmd"]
    assert cli.main(argv) == 0
    out = capsys.readouterr().out.strip()
    assert out.endswith("HD2DS_SabreSquadron.exe -cmd")


def test_start_and_stop_own_process(tmp_path: Path) -> None:
    import sys
    import time

    from hd2dev.procs import LaunchSpec, check_alive, is_running, recorded_pid, start, stop

    spec = LaunchSpec((sys.executable, "-c", "import time; time.sleep(30)"), tmp_path)
    proc = start(spec, tmp_path / "logs", "probe")
    pid = proc.pid
    assert check_alive(proc, 0.3, poll=0.05) is None
    assert recorded_pid(tmp_path / "logs", "probe") == pid and is_running(pid)
    assert (tmp_path / "logs" / "probe.pid.json").is_file()
    with pytest.raises(EnvironmentProblem, match="already recorded"):
        start(spec, tmp_path / "logs", "probe")
    assert stop(tmp_path / "logs", "probe") is True
    assert stop(tmp_path / "logs", "probe") is False  # nothing recorded any more
    if sys.platform == "win32":
        proc.wait(timeout=5)
        assert not is_running(pid)
    else:
        import os

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            done, _ = os.waitpid(pid, os.WNOHANG)
            if done:
                break
            time.sleep(0.05)
        else:
            pytest.fail("process still running after stop")


def test_check_alive_reports_early_exit(tmp_path: Path) -> None:
    import sys

    from hd2dev.procs import LaunchSpec, check_alive, log_tail, start, stop

    spec = LaunchSpec((sys.executable, "-c", "print('boom'); raise SystemExit(7)"), tmp_path)
    proc = start(spec, tmp_path, "crash")
    assert check_alive(proc, 10, poll=0.05) == 7
    assert log_tail(tmp_path, "crash") == ["boom"]
    assert stop(tmp_path, "crash") is True  # PID file cleaned up even though it already exited


def test_virtual_desktop_defaults_and_override(tmp_path: Path) -> None:
    _make_crossover(tmp_path)
    _make_game(_bottles(tmp_path) / "B" / "drive_c" / "HD2")
    assert _resolve_mac(Settings(), tmp_path).virtual_desktop == "1024x768"
    assert _resolve_mac(Settings(virtual_desktop="off"), tmp_path).virtual_desktop is None
    assert _resolve_mac(Settings(virtual_desktop="800x600"), tmp_path).virtual_desktop == "800x600"
    wine = resolve_runner(Settings(), OsKind.LINUX, which=lambda n: f"/usr/bin/{n}")
    assert wine.virtual_desktop is None
    with pytest.raises(EnvironmentProblem, match="WIDTHxHEIGHT"):
        load_settings(environ={"HD2_VIRTUAL_DESKTOP": "big"}, config_file=None)


@pytest.mark.skipif(sys.platform == "win32", reason="Wine paths map POSIX paths")
def test_build_launch_inside_virtual_desktop(tmp_path: Path) -> None:
    from hd2dev.procs import wine_path

    game = _make_game(tmp_path / "g")
    exe = executable_for(game, Program.CLIENT)
    runner = Runner(RunnerKind.CROSSOVER, Path("/cx/wine"), "B", virtual_desktop="1024x768")
    spec = build_launch(runner, exe, ("-join", "1.2.3.4"))
    assert spec.argv[6:] == (
        "explorer.exe",
        "/desktop=HD2,1024x768",
        wine_path(exe),
        "-join",
        "1.2.3.4",
    )
    assert wine_path(exe).startswith("Z:\\") and wine_path(exe).endswith("\\g\\HD2.exe")


def test_parse_etime() -> None:
    from hd2dev.procs import parse_etime

    assert parse_etime("05") == 5
    assert parse_etime("01:05") == 65
    assert parse_etime("2-01:00:00") == 2 * 86400 + 3600


def test_marked_pids_only_after_launch() -> None:
    from hd2dev.procs import marked_pids

    ps = "\n".join(
        [
            "  101 00:10 Z:\\game\\HD2.exe",  # started 10 s ago: ours
            "  102 05:00 Z:\\game\\HD2.exe",  # started 5 min ago: someone else's
            "  103 00:10 /bin/other",  # different program
            "garbage",
        ]
    )
    assert marked_pids("Z:\\game\\HD2.exe", started=990.0, ps_output=ps, now=1000.0) == [101]
