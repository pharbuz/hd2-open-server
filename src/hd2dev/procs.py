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


def executable_for(game_dir: Path, program: Program, sabre: bool = False) -> Path:
    exe = game_dir / EXECUTABLES[(program, sabre)]
    if not exe.is_file():
        raise EnvironmentProblem(f"{exe.name} not found in {game_dir}")
    return exe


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
        # Documented form: wine --bottle B --cx-app FILE [options] [application arguments]
        argv = (
            str(runner.executable),
            "--bottle",
            runner.bottle,
            "--no-update",
            "--cx-app",
            str(exe),
            "--workdir",
            str(cwd),
            *args,
        )
        return LaunchSpec(argv, cwd)
    env = {"WINEPREFIX": str(runner.wine_prefix)} if runner.wine_prefix else {}
    return LaunchSpec((str(runner.executable), str(exe), *args), cwd, env)


def _pid_file(log_dir: Path, name: str) -> Path:
    return log_dir / f"{name}.pid.json"


def start(spec: LaunchSpec, log_dir: Path, name: str) -> int:
    """Start ``spec`` detached, logging stdout/stderr to ``log_dir/<name>.log``; return PID."""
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
    record = {"pid": proc.pid, "argv": list(spec.argv), "started": time.time()}
    pid_file.write_text(json.dumps(record), encoding="utf-8")
    return proc.pid


def stop(log_dir: Path, name: str, timeout: float = 10.0) -> bool:
    """Terminate a process this harness started. Returns False if none was recorded."""
    pid_file = _pid_file(log_dir, name)
    if not pid_file.exists():
        return False
    pid = int(json.loads(pid_file.read_text(encoding="utf-8"))["pid"])
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False, timeout=timeout)
        else:
            os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    pid_file.unlink()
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
