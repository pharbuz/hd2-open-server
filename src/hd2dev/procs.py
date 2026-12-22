"""Launch-command construction and management of processes started by this harness.

``build_launch`` is pure (unit-tested on every OS). ``start``/``stop`` only ever act on
processes recorded in this harness's own PID files.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from hd2dev.env import EnvironmentProblem, Runner, RunnerKind


class Program(StrEnum):
    CLIENT = "client"
    ORIGINAL_SERVER = "original-server"


EXECUTABLES: dict[tuple[Program, bool], str] = {
    (Program.CLIENT, False): "HD2.exe",
    (Program.CLIENT, True): "HD2_SabreSquadron.exe",
    (Program.ORIGINAL_SERVER, False): "HD2DS.exe",
    (Program.ORIGINAL_SERVER, True): "HD2DS_SabreSquadron.exe",
}


@dataclass(frozen=True)
class LaunchSpec:
    argv: tuple[str, ...]
    cwd: Path
    env: dict[str, str] = field(default_factory=dict)  # added to the inherited environment
    # Substring of the command line of processes Wine re-parents away from the launcher;
    # ``stop`` also terminates those (only if started after this launch).
    marker: str | None = None


def executable_for(game_dir: Path, program: Program, sabre: bool = False) -> Path:
    exe = game_dir / EXECUTABLES[(program, sabre)]
    if not exe.is_file():
        raise EnvironmentProblem(f"{exe.name} not found in {game_dir}")
    return exe


def wine_path(path: Path) -> str:
    """Windows path for a native absolute path via the ``Z:`` drive (Wine/CrossOver default)."""
    posix = path.resolve().as_posix()
    if not posix.startswith("/"):
        raise EnvironmentProblem(f"cannot map {path} to a Wine path")
    return "Z:" + posix.replace("/", "\\")


def _marker(exe: Path) -> str | None:
    """Wine command-line marker for ``exe``; ``None`` where Wine paths do not apply."""
    try:
        return wine_path(exe)
    except EnvironmentProblem:
        return None


def _app_args(runner: Runner, exe: Path, args: Sequence[str]) -> tuple[str, ...]:
    """Program and arguments as passed to wine, optionally inside a virtual desktop."""
    if runner.virtual_desktop:
        desktop = f"/desktop=HD2,{runner.virtual_desktop}"
        return ("explorer.exe", desktop, wine_path(exe), *args)
    return (str(exe), *args)


def build_launch(runner: Runner, exe: Path, args: Sequence[str] = ()) -> LaunchSpec:
    """Return the argv that runs ``exe`` with ``args`` through ``runner``."""
    cwd = exe.parent
    if runner.kind is RunnerKind.NATIVE:
        return LaunchSpec((str(exe), *args), cwd)
    if runner.executable is None:
        raise EnvironmentProblem(f"{runner.kind} runner has no wine executable")
    if runner.kind is RunnerKind.CROSSOVER:
        if runner.bottle is None:
            raise EnvironmentProblem("crossover runner has no bottle")
        # wine [--bottle B] [options] APP [args]: with no command, the first non-option
        # argument is the program and native paths are converted. (``--cx-app`` with a native
        # path looks the program up inside the bottle's drive_c instead — verified 2026-12-21.)
        argv = (
            str(runner.executable),
            "--bottle",
            runner.bottle,
            "--no-update",
            "--workdir",
            str(cwd),
            *_app_args(runner, exe, args),
        )
        return LaunchSpec(argv, cwd, marker=_marker(exe))
    env = {"WINEPREFIX": str(runner.wine_prefix)} if runner.wine_prefix else {}
    return LaunchSpec(
        (str(runner.executable), *_app_args(runner, exe, args)), cwd, env, _marker(exe)
    )


def _pid_file(log_dir: Path, name: str) -> Path:
    return log_dir / f"{name}.pid.json"


def start(spec: LaunchSpec, log_dir: Path, name: str) -> subprocess.Popen[bytes]:
    """Start ``spec`` detached, logging stdout/stderr to ``log_dir/<name>.log``."""
    log_dir.mkdir(parents=True, exist_ok=True)
    pid_file = _pid_file(log_dir, name)
    if pid_file.exists():
        raise EnvironmentProblem(
            f"{name} already recorded as running ({pid_file})", f"run: hd2dev stop {name}"
        )
    log_path = log_dir / f"{name}.log"
    env = {**os.environ, **spec.env}
    with log_path.open("ab") as log:
        # New process group/session so ``stop`` can terminate the whole tree it started.
        if sys.platform == "win32":
            proc = subprocess.Popen(
                list(spec.argv),
                cwd=spec.cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        else:
            proc = subprocess.Popen(
                list(spec.argv),
                cwd=spec.cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
    record = {
        "pid": proc.pid,
        "argv": list(spec.argv),
        "started": time.time(),
        "marker": spec.marker,
    }
    pid_file.write_text(json.dumps(record), encoding="utf-8")
    return proc


def check_alive(proc: subprocess.Popen[bytes], seconds: float, poll: float = 0.5) -> int | None:
    """Watch a process this harness just started; return its exit code if it dies early.

    ``None`` means it was still running after ``seconds`` (the minimum "operational" signal;
    the live-game policy requires further confirmation, see docs/workflows/live-game-validation.md).
    """
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        code = proc.poll()
        if code is not None:
            return code
        time.sleep(poll)
    return proc.poll()


def _record(log_dir: Path, name: str) -> dict[str, object] | None:
    pid_file = _pid_file(log_dir, name)
    if not pid_file.exists():
        return None
    data = json.loads(pid_file.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise EnvironmentProblem(f"{pid_file}: malformed PID record")
    return data


def recorded_pid(log_dir: Path, name: str) -> int | None:
    record = _record(log_dir, name)
    return None if record is None else int(str(record["pid"]))


def parse_etime(text: str) -> int:
    """Seconds from ``ps -o etime`` (``[[dd-]hh:]mm:ss``)."""
    days, _, rest = text.strip().rpartition("-")
    parts = [int(p) for p in rest.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    hours, minutes, seconds = parts
    return (int(days) if days else 0) * 86400 + hours * 3600 + minutes * 60 + seconds


def marked_pids(marker: str, started: float, ps_output: str, now: float) -> list[int]:
    """PIDs whose command line contains ``marker`` and that started after ``started``."""
    pids: list[int] = []
    for line in ps_output.splitlines():
        fields = line.split(None, 2)
        if len(fields) < 3 or marker not in fields[2]:
            continue
        try:
            pid, elapsed = int(fields[0]), parse_etime(fields[1])
        except ValueError:
            continue
        if pid != os.getpid() and now - elapsed >= started - 2:  # 2 s clock tolerance
            pids.append(pid)
    return pids


def is_running(pid: int) -> bool:
    """Whether ``pid`` exists (never signals or terminates it)."""
    if sys.platform == "win32":
        # Compared as bytes: localized output is in the OEM code page, not UTF-8.
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, check=False
        ).stdout
        return str(pid).encode("ascii") in out.split()
    else:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True


def log_tail(log_dir: Path, name: str, lines: int = 20) -> list[str]:
    path = log_dir / f"{name}.log"
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
    except OSError:
        return []


def stop(log_dir: Path, name: str, timeout: float = 10.0) -> bool:
    """Terminate a process this harness started. Returns False if none was recorded."""
    record = _record(log_dir, name)
    if record is None:
        return False
    pid = int(str(record["pid"]))
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False, timeout=timeout)
        else:
            os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    marker = record.get("marker")
    if isinstance(marker, str) and sys.platform != "win32":
        ps = subprocess.run(
            ["ps", "-A", "-o", "pid=,etime=,command="], capture_output=True, text=True, check=False
        ).stdout
        for orphan in marked_pids(marker, float(str(record["started"])), ps, time.time()):
            try:
                os.kill(orphan, signal.SIGTERM)
            except ProcessLookupError:
                pass
    _pid_file(log_dir, name).unlink()
    return True


@dataclass(frozen=True)
class PortStatus:
    port: int
    free: bool
    detail: str = ""


def check_udp_ports(host: str, ports: Sequence[int]) -> list[PortStatus]:
    """Try to bind each UDP port on ``host``; a failed bind means it is in use."""
    result: list[PortStatus] = []
    for port in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            try:
                sock.bind((host, port))
            except OSError as exc:
                result.append(PortStatus(port, False, exc.strerror or str(exc)))
            else:
                result.append(PortStatus(port, True))
    return result
